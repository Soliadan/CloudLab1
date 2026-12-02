"""Issue a short-lived, conditional S3 PUT URL for one camera image."""

import os
from uuid import uuid4

from common import (
    IMAGE_EXTENSIONS,
    MAX_IMAGE_BYTES,
    PRESIGN_SECONDS,
    InvalidRequest,
    camera_prefix,
    client,
    guarded_http,
    http_body,
    parse_object,
    response,
    validated_text,
)


def presign(event):
    data = parse_object(http_body(event))
    sensor_id = validated_text(data.get("sensor_id"), "sensor_id")
    content_type = validated_text(data.get("content_type"), "content_type")
    size = data.get("size_bytes")
    if content_type not in IMAGE_EXTENSIONS:
        raise InvalidRequest("content_type must be image/jpeg or image/png")
    if type(size) is not int or not 1 <= size <= MAX_IMAGE_BYTES:
        raise InvalidRequest(f"size_bytes must be an integer within 1–{MAX_IMAGE_BYTES}")

    object_key = f"{camera_prefix(sensor_id)}{uuid4().hex}.{IMAGE_EXTENSIONS[content_type]}"
    upload_url = client("s3").generate_presigned_url(
        "put_object",
        Params={
            "Bucket": os.environ["BLOB_BUCKET"],
            "Key": object_key,
            "ContentType": content_type,
            "ContentLength": size,
            "IfNoneMatch": "*",
        },
        ExpiresIn=PRESIGN_SECONDS,
    )
    return response(
        200,
        {
            "object_key": object_key,
            "upload_url": upload_url,
            "headers": {
                "Content-Type": content_type,
                "Content-Length": str(size),
                "If-None-Match": "*",
            },
            "expires_in": PRESIGN_SECONDS,
        },
    )


def handler(event, context):
    return guarded_http(presign, event)
