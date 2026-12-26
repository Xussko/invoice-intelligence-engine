import boto3
import pytest
from moto import mock_aws

from invoice_engine.adapters.cloud import Cloud


@pytest.fixture
def store():
    with mock_aws():
        db = boto3.client("dynamodb", region_name="us-east-1")
        s3 = boto3.client("s3", region_name="us-east-1")
        s3.create_bucket(Bucket="demo-receipts")

        def schema(a, b):
            return [
                {"AttributeName": a, "KeyType": "HASH"},
                {"AttributeName": b, "KeyType": "RANGE"},
            ]

        db.create_table(
            TableName="test",
            BillingMode="PAY_PER_REQUEST",
            KeySchema=schema("pk", "sk"),
            AttributeDefinitions=[
                {"AttributeName": name, "AttributeType": "N" if name == "due" else "S"}
                for name in ("pk", "sk", "owner", "sort", "scope_status", "pending", "due")
            ],
            GlobalSecondaryIndexes=[
                {
                    "IndexName": name,
                    "KeySchema": schema(name, "due" if name == "pending" else "sort"),
                    "Projection": {"ProjectionType": "ALL"},
                }
                for name in ("owner", "scope_status", "pending")
            ],
        )
        yield Cloud(db, s3, "test", "demo-receipts")
