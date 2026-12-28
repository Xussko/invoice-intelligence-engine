import pytest
from aws_cdk import App
from aws_cdk.assertions import Template

from .stack import InvoiceStack


@pytest.fixture(scope="module")
def template(tmp_path_factory):
    tmp_path = tmp_path_factory.mktemp("synth")
    app = App(outdir=str(tmp_path), analytics_reporting=False)
    stack = InvoiceStack(app, "Offline")
    template = Template.from_stack(stack)
    app.synth()
    return template


def test_infra(template):
    template.has_resource_properties(
        "AWS::ApiGatewayV2::Api",
        {"CorsConfiguration": {"ExposeHeaders": ["X-Pages", "Review-Decision"]}},
    )
    template.resource_count_is("AWS::Lambda::Function", 3)
    template.resource_count_is("AWS::CloudWatch::Alarm", 5)
    template.resource_count_is("AWS::Lambda::EventSourceMapping", 3)
    template.has_resource_properties(
        "AWS::Cognito::UserPool", {"AdminCreateUserConfig": {"AllowAdminCreateUserOnly": True}}
    )
    template.has_resource_properties("AWS::ApiGatewayV2::Authorizer", {"AuthorizerType": "JWT"})
    template.has_resource_properties(
        "AWS::S3::Bucket",
        {
            "PublicAccessBlockConfiguration": {
                "BlockPublicAcls": True,
                "BlockPublicPolicy": True,
                "IgnorePublicAcls": True,
                "RestrictPublicBuckets": True,
            }
        },
    )
    template.has_resource_properties("AWS::SQS::Queue", {"MessageRetentionPeriod": 1209600})
    for q in template.find_resources("AWS::SQS::Queue").values():
        config = q["Properties"]
        if "RedrivePolicy" in config:
            assert (
                config["VisibilityTimeout"] >= 720
                and config["RedrivePolicy"]["maxReceiveCount"] == 4
            )
    assert "AdministratorAccess" not in str(template.to_json())


def test_gateway_rekey_grant(template):
    functions = template.find_resources("AWS::Lambda::Function")
    policies = template.find_resources("AWS::IAM::Policy")
    (table,) = template.find_resources("AWS::DynamoDB::Table")
    table_arn = {"Fn::GetAtt": [table, "Arn"]}

    def statements(handler):
        (role,) = [
            f["Properties"]["Role"]["Fn::GetAtt"][0]
            for f in functions.values()
            if f["Properties"]["Handler"].endswith("." + handler)
        ]
        return [
            statement
            for policy in policies.values()
            if {"Ref": role} in policy["Properties"]["Roles"]
            for statement in policy["Properties"]["PolicyDocument"]["Statement"]
        ]

    gateway = statements("http")
    deletes = [s for s in gateway if "dynamodb:DeleteItem" in s["Action"]]
    assert deletes == [
        {
            "Action": "dynamodb:DeleteItem",
            "Effect": "Allow",
            "Resource": table_arn,
            "Condition": {
                "ForAnyValue:StringEquals": {"dynamodb:EnclosingOperation": "TransactWriteItems"}
            },
        }
    ]
    assert all("dynamodb:DeleteItem" not in s["Action"] for s in statements("worker"))
    for action in ("dynamodb:PutItem", "dynamodb:ConditionCheckItem"):
        assert any(
            action in s["Action"] and s["Effect"] == "Allow" and table_arn in s["Resource"]
            for s in gateway
            if isinstance(s["Resource"], list)
        )
