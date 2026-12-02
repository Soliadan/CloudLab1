"""Shared validation and HTTP helpers for the Lambda handlers."""

import base64
import hashlib
import hmac
import json
import logging
import math
import os
import re
import time
from datetime import datetime, timedelta, timezone
from functools import lru_cache

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

SENSOR_TYPES = {"temperature", "humidity", "illuminance", "camera"}
IMAGE_EXTENSIONS = {"image/jpeg": "jpg", "image/png": "png"}
MAX_IMAGE_BYTES = 1_000_000
MAX_MESSAGE_BYTES = 4096
PRESIGN_SECONDS = 300
TIMESTAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]{1,6})?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)
LOGGER = logging.getLogger()
LOGGER.setLevel(logging.INFO)


class InvalidRequest(ValueError):
    """An invalid HTTP request or SQS payload."""


@lru_cache
def client(service):
    if service == "s3":
        return boto3.client(
            service, config=Config(signature_version="s3v4", s3={"addressing_style": "virtual"})
        )
    return boto3.client(service)


def response(status, data):
    return {
        "statusCode": status,
        "headers": {"content-type": "application/json", "cache-control": "no-store"},
        "body": json.dumps(data, separators=(",", ":"), allow_nan=False),
    }


_cached_key = None
_key_expiry = 0


def authorized(event):
    headers = event.get("headers") or {}
    supplied = next((value for key, value in headers.items() if key.lower() == "x-api-key"), "")
    if not supplied:
        return False

    global _cached_key, _key_expiry
    now = time.monotonic()
    if now >= _key_expiry:
        secret = client("secretsmanager").get_secret_value(SecretId=os.environ["API_KEY_SECRET_ARN"])
        _cached_key = secret["SecretString"].encode("utf-8")
        _key_expiry = now + 300
    return hmac.compare_digest(supplied.encode("utf-8"), _cached_key)


def guarded_http(action, event):
    try:
        if not authorized(event):
            return response(401, {"error": "Invalid or missing x-api-key"})
        return action(event)
    except InvalidRequest as error:
        return response(400, {"error": str(error)})
    except Exception:
        LOGGER.exception("HTTP handler failed")
        return response(503, {"error": "Service temporarily unavailable"})


def http_body(event):
    body = event.get("body")
    if not isinstance(body, str):
        raise InvalidRequest("A JSON request body is required")
    if event.get("isBase64Encoded"):
        try:
            return base64.b64decode(body, validate=True).decode("utf-8")
        except ValueError as error:
            raise InvalidRequest("A UTF-8 JSON body is required") from error
    return body


def parse_object(raw):
    try:
        if len(raw.encode("utf-8")) > MAX_MESSAGE_BYTES:
            raise InvalidRequest(f"JSON body exceeds {MAX_MESSAGE_BYTES} bytes")
        body = json.loads(raw, parse_float=json_number, parse_constant=json_number)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as error:
        raise InvalidRequest("A UTF-8 JSON body is required") from error
    if not isinstance(body, dict):
        raise InvalidRequest("JSON body must be an object")
    return body


def json_number(value):
    number = float(value)
    if not math.isfinite(number):
        raise InvalidRequest("JSON numbers must be finite")
    return number


def validated_text(value, field):
    if not isinstance(value, str) or not value.strip() or "\x00" in value or len(value) > 128:
        raise InvalidRequest(f"{field} must be a nonempty string of at most 128 characters")
    try:
        value.encode("utf-8")
    except UnicodeError as error:
        raise InvalidRequest(f"{field} must contain valid Unicode") from error
    return value


def parse_time(value, field, *, utc_only=False):
    if not isinstance(value, str) or not TIMESTAMP.fullmatch(value):
        raise InvalidRequest(f"{field} must be an ISO 8601 timestamp with a time zone")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if utc_only and parsed.utcoffset() != timedelta(0):
            raise InvalidRequest(f"{field} must be expressed in UTC")
        return parsed.astimezone(timezone.utc)
    except InvalidRequest:
        raise
    except (ValueError, OverflowError) as error:
        raise InvalidRequest(f"{field} must be a valid timestamp") from error


def time_key(timestamp):
    return timestamp.isoformat(timespec="microseconds").replace("+00:00", "Z")


def finite_number(value, field):
    if type(value) not in (float, int):
        raise InvalidRequest(f"{field} must be a finite number")
    try:
        number = float(value)
    except OverflowError as error:
        raise InvalidRequest(f"{field} must be a finite number") from error
    if not math.isfinite(number):
        raise InvalidRequest(f"{field} must be a finite number")
    return number


def camera_prefix(sensor_id):
    sensor_hash = hashlib.sha256(sensor_id.encode("utf-8")).hexdigest()
    return f"cameras/{sensor_hash}/"


def validate_measurement(raw):
    data = parse_object(raw)
    sensor_id = validated_text(data.get("sensor_id"), "sensor_id")
    sensor_type = validated_text(data.get("sensor_type"), "sensor_type")
    if sensor_type not in SENSOR_TYPES:
        raise InvalidRequest("sensor_type must be temperature, humidity, illuminance or camera")
    value = finite_number(data.get("value"), "value")
    unit = validated_text(data.get("unit"), "unit")
    location = data.get("location")
    if not isinstance(location, dict):
        raise InvalidRequest("location must be an object with lat and lon")
    lat = finite_number(location.get("lat"), "location.lat")
    lon = finite_number(location.get("lon"), "location.lon")
    if not -90 <= lat <= 90 or not -180 <= lon <= 180:
        raise InvalidRequest("location coordinates must lie within ±90 and ±180 degrees")
    measured_at = time_key(parse_time(data.get("measured_at"), "measured_at", utc_only=True))
    object_key = data.get("object_key")
    if sensor_type == "camera":
        prefix = camera_prefix(sensor_id)
        if (
            not isinstance(object_key, str)
            or not object_key.startswith(prefix)
            or not re.fullmatch(r"[0-9a-f]{32}\.(?:jpg|png)", object_key.removeprefix(prefix))
        ):
            raise InvalidRequest("camera object_key must be issued for this sensor")
        if unit != "B" or not value.is_integer() or not 1 <= value <= MAX_IMAGE_BYTES:
            raise InvalidRequest(f"camera value must be an image size in B within 1–{MAX_IMAGE_BYTES}")
    elif "object_key" in data:
        raise InvalidRequest("object_key is only allowed for camera measurements")
    return {
        "sensor_id": sensor_id,
        "sensor_type": sensor_type,
        "value": value,
        "unit": unit,
        "lat": lat,
        "lon": lon,
        "measured_at": measured_at,
        "object_key": object_key,
    }


def database():
    return {
        "resourceArn": os.environ["DB_CLUSTER_ARN"],
        "secretArn": os.environ["DB_SECRET_ARN"],
        "database": os.environ["DB_NAME"],
    }


def data_api(operation, **parameters):
    execute = getattr(client("rds-data"), operation)
    deadline = time.monotonic() + 18
    while True:
        try:
            return execute(**database(), **parameters)
        except ClientError as error:
            if (
                error.response["Error"]["Code"] != "DatabaseResumingException"
                or time.monotonic() >= deadline
            ):
                raise
            time.sleep(2)


def sql_parameter(name, value):
    if value is None:
        field = {"isNull": True}
    elif isinstance(value, bool):
        field = {"booleanValue": value}
    elif isinstance(value, int):
        field = {"longValue": value}
    elif isinstance(value, float):
        field = {"doubleValue": value}
    else:
        field = {"stringValue": value}
    return {"name": name, "value": field}
