"""Validate SQS records, retain raw events and batch-write normalized measurements."""

import os

from botocore.exceptions import ClientError

from common import (
    IMAGE_EXTENSIONS,
    LOGGER,
    InvalidRequest,
    client,
    data_api,
    sql_parameter,
    validate_measurement,
)

METRICS = {
    "temperature": ("C", -50, 60),
    "humidity": ("%", 0, 100),
    "illuminance": ("lx", 0, 120000),
}

INSERT_MEASUREMENT = """
    INSERT INTO measurements (
        sensor_id, sensor_type, measured_at, value, unit,
        latitude, longitude, is_anomaly, object_key
    )
    VALUES (
        :sensor_id, :sensor_type, CAST(:measured_at AS timestamptz),
        :value, :unit, :lat, :lon, :is_anomaly, :object_key
    )
    ON CONFLICT (sensor_id, measured_at) DO NOTHING
"""


def normalize(data):
    sensor_type = data["sensor_type"]
    if sensor_type == "camera":
        object_key = data["object_key"]
        metadata = client("s3").head_object(Bucket=os.environ["BLOB_BUCKET"], Key=object_key)
        extension = IMAGE_EXTENSIONS.get(metadata.get("ContentType"))
        if (
            metadata["ContentLength"] != data["value"]
            or extension is None
            or not object_key.endswith(f".{extension}")
        ):
            raise InvalidRequest("camera metadata does not match the uploaded image")
        data["is_anomaly"] = False
        return

    expected_unit, lower, upper = METRICS[sensor_type]
    if sensor_type == "temperature" and data["unit"] == "F":
        data["value"] = (data["value"] - 32) / 1.8
        data["unit"] = "C"
    if data["unit"] != expected_unit:
        raise InvalidRequest(f"Unsupported unit for {sensor_type}")
    data["is_anomaly"] = not lower <= data["value"] <= upper


def store_raw(data, raw):
    # The same SQS body can be retried even if Aurora failed after this write.
    # Another body at the same sensor and instant cannot replace this measurement.
    try:
        client("dynamodb").put_item(
            TableName=os.environ["RAW_TABLE"],
            Item={
                "sensor_id": {"S": data["sensor_id"]},
                "measured_at": {"S": data["measured_at"]},
                "payload": {"S": raw},
            },
            ConditionExpression="attribute_not_exists(sensor_id) OR #payload = :payload",
            ExpressionAttributeNames={"#payload": "payload"},
            ExpressionAttributeValues={":payload": {"S": raw}},
        )
    except ClientError as error:
        if error.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        raise InvalidRequest("Conflicting measurement for this sensor and timestamp") from error


def handler(event, context):
    pending = []
    failures = []
    for record in event["Records"]:
        message_id = record["messageId"]
        try:
            raw = record["body"]
            data = validate_measurement(raw)
            normalize(data)
            store_raw(data, raw)
            pending.append((message_id, data))
        except InvalidRequest as error:
            LOGGER.warning("Rejected queue message id=%s error=%s", message_id, error)
            failures.append({"itemIdentifier": message_id})
        except Exception:
            LOGGER.exception("Could not prepare queue message id=%s", message_id)
            failures.append({"itemIdentifier": message_id})

    processed = 0
    if pending:
        try:
            data_api(
                "batch_execute_statement",
                sql=INSERT_MEASUREMENT,
                parameterSets=[
                    [sql_parameter(name, value) for name, value in data.items()]
                    for _, data in pending
                ],
            )
            processed = len(pending)
        except Exception:
            LOGGER.exception("Could not write measurement batch of %d", len(pending))
            failures.extend({"itemIdentifier": message_id} for message_id, _ in pending)
    LOGGER.info("Queue batch processed=%d retry=%d", processed, len(failures))
    return {"batchItemFailures": failures}
