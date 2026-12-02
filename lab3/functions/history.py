"""Serve descending history from Aurora or raw DynamoDB."""

import json
import os
import re

from common import (
    PRESIGN_SECONDS,
    InvalidRequest,
    client,
    data_api,
    guarded_http,
    parse_time,
    response,
    sql_parameter,
    time_key,
    validated_text,
)

SELECT_MEASUREMENTS = """
    SELECT sensor_id, sensor_type, value, unit, latitude, longitude,
           to_char(measured_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"')
               AS measured_at,
           is_anomaly, object_key
    FROM measurements
    WHERE sensor_id = :sensor_id
"""


def sql_history(sensor_id, start, end, limit):
    statement = SELECT_MEASUREMENTS
    parameters = [sql_parameter("sensor_id", sensor_id), sql_parameter("limit", limit)]
    if start:
        statement += " AND measured_at >= CAST(:start_time AS timestamptz)"
        parameters.append(sql_parameter("start_time", start))
    if end:
        statement += " AND measured_at <= CAST(:end_time AS timestamptz)"
        parameters.append(sql_parameter("end_time", end))
    statement += " ORDER BY measurements.measured_at DESC LIMIT :limit"
    result = data_api(
        "execute_statement", sql=statement, parameters=parameters, formatRecordsAs="JSON"
    )
    rows = json.loads(result["formattedRecords"])
    for row in rows:
        row["location"] = {"lat": row.pop("latitude"), "lon": row.pop("longitude")}
        if not row["object_key"]:
            del row["object_key"]
    return rows


def nosql_history(sensor_id, start, end, limit):
    conditions = "sensor_id = :sensor_id"
    values = {":sensor_id": {"S": sensor_id}}
    if start:
        values[":start_time"] = {"S": start}
    if end:
        values[":end_time"] = {"S": end}
    if start and end:
        conditions += " AND measured_at BETWEEN :start_time AND :end_time"
    elif start:
        conditions += " AND measured_at >= :start_time"
    elif end:
        conditions += " AND measured_at <= :end_time"

    options = {
        "TableName": os.environ["RAW_TABLE"],
        "KeyConditionExpression": conditions,
        "ExpressionAttributeValues": values,
        "ConsistentRead": True,
        "ScanIndexForward": False,
    }
    rows = []
    while len(rows) < limit:
        page = client("dynamodb").query(**options, Limit=limit - len(rows))
        rows.extend(json.loads(item["payload"]["S"]) for item in page["Items"])
        if not page.get("LastEvaluatedKey"):
            break
        options["ExclusiveStartKey"] = page["LastEvaluatedKey"]
    return rows


def get_history(event):
    path = event.get("pathParameters") or {}
    sensor_id = validated_text(path.get("sensor_id"), "sensor_id")
    query = event.get("queryStringParameters") or {}
    source = query.get("source", "sql")
    if source not in {"sql", "nosql"}:
        raise InvalidRequest("source must be sql or nosql")
    limit_text = query.get("limit", "100")
    if not re.fullmatch(r"[0-9]{1,3}", limit_text) or not 1 <= int(limit_text) <= 200:
        raise InvalidRequest("limit must be an integer within 1–200")
    limit = int(limit_text)
    start = time_key(parse_time(query["from"], "from")) if "from" in query else None
    end = time_key(parse_time(query["to"], "to")) if "to" in query else None
    if start is not None and end is not None and start > end:
        raise InvalidRequest("from must be before or equal to to")

    read = sql_history if source == "sql" else nosql_history
    rows = read(sensor_id, start, end, limit)
    for row in rows:
        if row["sensor_type"] == "camera":
            row["download_url"] = client("s3").generate_presigned_url(
                "get_object",
                Params={
                    "Bucket": os.environ["BLOB_BUCKET"],
                    "Key": row["object_key"],
                    "ResponseContentDisposition": "attachment",
                },
                ExpiresIn=PRESIGN_SECONDS,
            )
    return response(200, rows)


def handler(event, context):
    return guarded_http(get_history, event)
