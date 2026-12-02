"""Authenticate and forward each valid measurement to the SQS queue."""

import os

from common import client, guarded_http, http_body, response, validate_measurement


def accept(event):
    raw = http_body(event)
    validate_measurement(raw)
    result = client("sqs").send_message(QueueUrl=os.environ["QUEUE_URL"], MessageBody=raw)
    return response(202, {"message_id": result["MessageId"]})


def handler(event, context):
    return guarded_http(accept, event)
