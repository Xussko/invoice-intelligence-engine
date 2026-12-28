from aws_cdk import App
from aws_cdk.assertions import Template

from .stack import InvoiceStack


def test_infra(tmp_path):
    app = App(outdir=str(tmp_path), analytics_reporting=False)
    stack = InvoiceStack(app, "Offline")
    template = Template.from_stack(stack)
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
    app.synth()
