"""Create the PostgreSQL measurement table at deployment."""

from pathlib import Path

from common import data_api


def handler(event, context):
    statement = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
    data_api("execute_statement", sql=statement)
    return {"initialized": True}
