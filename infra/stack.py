"""One region. Account-agnostic synthesis never looks up live resources."""

import os

from aws_cdk import App, CfnOutput, Duration, RemovalPolicy, Stack
from aws_cdk import aws_apigatewayv2 as gateway
from aws_cdk import aws_apigatewayv2_authorizers as authorizers
from aws_cdk import aws_apigatewayv2_integrations as integrations
from aws_cdk import aws_cloudwatch as cw
from aws_cdk import aws_cognito as cognito
from aws_cdk import aws_dynamodb as ddb
from aws_cdk import aws_events as events
from aws_cdk import aws_events_targets as targets
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as fn
from aws_cdk import aws_lambda_event_sources as sources
from aws_cdk import aws_logs as logs
from aws_cdk import aws_s3 as s3
from aws_cdk import aws_sns as sns
from aws_cdk import aws_sns_subscriptions as subscriptions
from aws_cdk import aws_sqs as sqs
from constructs import Construct


class InvoiceStack(Stack):
    def __init__(self, scope: Construct, name: str):
        super().__init__(scope, name)
        origin = os.getenv("INVOICE_ORIGIN", "http://127.0.0.1:3000")
        model = os.getenv("INVOICE_MODEL", "")
        region = os.getenv("INVOICE_REGION", "")
        if model and (
            not region or os.getenv("INVOICE_APPROVED") != region + "/" + model or "*" in model
        ):
            raise ValueError("Explicit model approval required")
        bucket = s3.Bucket(
            self,
            "Documents",
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            enforce_ssl=True,
            versioned=True,
            encryption=s3.BucketEncryption.S3_MANAGED,
            removal_policy=RemovalPolicy.RETAIN,
            lifecycle_rules=[
                s3.LifecycleRule(
                    abort_incomplete_multipart_upload_after=Duration.days(1),
                    noncurrent_version_expiration=Duration.days(30),
                )
            ],
        )

        def key(label, numeric=False):
            return ddb.Attribute(
                name=label, type=ddb.AttributeType.NUMBER if numeric else ddb.AttributeType.STRING
            )

        table = ddb.Table(
            self,
            "Records",
            partition_key=key("pk"),
            sort_key=key("sk"),
            billing_mode=ddb.BillingMode.PAY_PER_REQUEST,
            stream=ddb.StreamViewType.NEW_IMAGE,
            removal_policy=RemovalPolicy.RETAIN,
            point_in_time_recovery_specification=ddb.PointInTimeRecoverySpecification(
                point_in_time_recovery_enabled=True
            ),
        )
        for index in ("owner", "scope_status", "pending"):
            table.add_global_secondary_index(
                index_name=index,
                partition_key=key(index),
                sort_key=key("due", True) if index == "pending" else key("sort"),
                projection_type=ddb.ProjectionType.INCLUDE,
                non_key_attributes=["id", "generation"],
            )
        dead = sqs.Queue(self, "DeadLetters", retention_period=Duration.days(14), enforce_ssl=True)

        def queue(label):
            return sqs.Queue(
                self,
                label,
                visibility_timeout=Duration.seconds(720),
                retention_period=Duration.days(4),
                enforce_ssl=True,
                dead_letter_queue=sqs.DeadLetterQueue(queue=dead, max_receive_count=4),
            )

        work = queue("Work")
        callbacks = queue("Callbacks")
        topic = sns.Topic(self, "Finished", topic_name="AmazonTextract-" + self.stack_name)
        topic.add_subscription(subscriptions.SqsSubscription(callbacks, raw_message_delivery=True))
        role = iam.Role(
            self,
            "NotificationRole",
            assumed_by=iam.ServicePrincipal(
                "textract.amazonaws.com",
                conditions={
                    "StringEquals": {"aws:SourceAccount": self.account},
                    "ArnLike": {
                        "aws:SourceArn": f"arn:{self.partition}:textract:{self.region}:{self.account}:*"
                    },
                },
            ),
        )
        topic.grant_publish(role)
        code = fn.Code.from_asset("work/lambda.zip")

        def handler(label, method, timeout, env):
            return fn.Function(
                self,
                label,
                code=code,
                handler="invoice_engine.entrypoints.cloud." + method,
                runtime=fn.Runtime.PYTHON_3_12,
                architecture=fn.Architecture.X86_64,
                timeout=Duration.seconds(timeout),
                memory_size=1024,
                reserved_concurrent_executions=5 if method == "worker" else 2,
                environment={"TABLE": table.table_name, "BUCKET": bucket.bucket_name, **env},
                log_group=logs.LogGroup(
                    self,
                    label + "Log",
                    retention=logs.RetentionDays.TWO_WEEKS,
                    removal_policy=RemovalPolicy.DESTROY,
                ),
            )

        api = handler("Gateway", "http", 28, {"ORIGIN": origin})
        dispatch = handler("Dispatch", "dispatch", 25, {"QUEUE": work.queue_url})
        worker = handler(
            "Worker",
            "worker",
            120,
            {
                "TOPIC": topic.topic_arn,
                "TEXTRACT_ROLE": role.role_arn,
                "INVOICE_MODEL": model,
                "INVOICE_REGION": region,
                "INVOICE_APPROVED": region + "/" + model if model else "",
            },
        )
        for function in (api, worker):
            function.add_to_role_policy(
                iam.PolicyStatement(
                    actions=["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:ConditionCheckItem"],
                    resources=[table.table_arn],
                )
            )
            for prefix in ("source/*", "results/*"):
                function.add_to_role_policy(
                    iam.PolicyStatement(
                        actions=["s3:GetObject"], resources=[bucket.arn_for_objects(prefix)]
                    )
                )
            bucket.grant_put(function, "results/*")
        # Only the HTTP inbox reads these indexes. Recovery uses the dispatch
        # role and its separate pending-index grant.
        api.add_to_role_policy(
            iam.PolicyStatement(
                actions=["dynamodb:Query"],
                resources=[
                    table.table_arn,
                    table.table_arn + "/index/owner",
                    table.table_arn + "/index/scope_status",
                ],
            )
        )
        api.add_to_role_policy(
            iam.PolicyStatement(
                actions=["dynamodb:DeleteItem"],
                resources=[table.table_arn],
                conditions={
                    "ForAnyValue:StringEquals": {
                        "dynamodb:EnclosingOperation": "TransactWriteItems"
                    }
                },
            )
        )
        bucket.grant_put(api, "source/*")
        role.grant_pass_role(worker)
        worker.add_to_role_policy(
            iam.PolicyStatement(
                actions=["textract:StartExpenseAnalysis", "textract:GetExpenseAnalysis"],
                resources=["*"],
            )
        )
        if model:
            worker.add_to_role_policy(
                iam.PolicyStatement(
                    actions=["bedrock:InvokeModel"],
                    resources=[f"arn:{self.partition}:bedrock:{region}::foundation-model/{model}"],
                )
            )
        dispatch.add_to_role_policy(
            iam.PolicyStatement(
                actions=["dynamodb:Query"], resources=[table.table_arn + "/index/pending"]
            )
        )
        work.grant_send_messages(dispatch)
        dispatch.add_event_source(
            sources.DynamoEventSource(
                table,
                starting_position=fn.StartingPosition.TRIM_HORIZON,
                batch_size=10,
                retry_attempts=3,
                filters=[
                    fn.FilterCriteria.filter(
                        {
                            "eventName": ["INSERT"],
                            "dynamodb": {"NewImage": {"kind": {"S": ["dispatch"]}}},
                        }
                    )
                ],
            )
        )
        events.Rule(
            self,
            "Recover",
            schedule=events.Schedule.rate(Duration.minutes(2)),
            targets=[targets.LambdaFunction(dispatch)],
        )
        for q in (work, callbacks):
            worker.add_event_source(sources.SqsEventSource(q, batch_size=1, max_concurrency=2))
        pool = cognito.UserPool(
            self,
            "Identities",
            self_sign_up_enabled=False,
            sign_in_aliases=cognito.SignInAliases(email=True),
            removal_policy=RemovalPolicy.RETAIN,
        )
        for group in ("reviewer", "operator"):
            cognito.CfnUserPoolGroup(self, group, user_pool_id=pool.user_pool_id, group_name=group)
        browser = pool.add_client(
            "Browser",
            generate_secret=False,
            o_auth=cognito.OAuthSettings(
                flows=cognito.OAuthFlows(authorization_code_grant=True),
                callback_urls=[origin + "/"],
                logout_urls=[origin + "/"],
                scopes=[cognito.OAuthScope.OPENID],
            ),
        )
        pool.add_domain(
            "SignIn",
            cognito_domain=cognito.CognitoDomainOptions(
                domain_prefix="ledgerleaf-" + self.account + "-" + self.region
            ),
        )
        auth = authorizers.HttpUserPoolAuthorizer("Access", pool, user_pool_clients=[browser])
        http = gateway.HttpApi(
            self,
            "Http",
            cors_preflight=gateway.CorsPreflightOptions(
                allow_origins=[origin],
                expose_headers=["X-Pages", "Review-Decision"],
                allow_headers=[
                    "authorization",
                    "content-type",
                    "idempotency-key",
                    "review-decision",
                ],
                allow_methods=[gateway.CorsHttpMethod.GET, gateway.CorsHttpMethod.POST],
            ),
        )
        integration = integrations.HttpLambdaIntegration(
            "Proxy", api, payload_format_version=gateway.PayloadFormatVersion.VERSION_2_0
        )
        http.add_routes(
            path="/v1/{proxy+}",
            methods=[gateway.HttpMethod.GET, gateway.HttpMethod.POST],
            integration=integration,
            authorizer=auth,
            authorization_scopes=["openid"],
        )
        http.add_routes(path="/healthz", methods=[gateway.HttpMethod.GET], integration=integration)
        assert http.default_stage is not None
        stage = http.default_stage.node.default_child
        assert isinstance(stage, gateway.CfnStage)
        stage.add_property_override(
            "DefaultRouteSettings", {"ThrottlingBurstLimit": 5, "ThrottlingRateLimit": 2}
        )
        for label, metric, threshold in [
            ("QueueAge", work.metric_approximate_age_of_oldest_message(), 600),
            ("DeadDepth", dead.metric_approximate_number_of_messages_visible(), 1),
            ("WorkerErrors", worker.metric_errors(), 1),
            ("ApiErrors", api.metric_errors(), 1),
            ("DispatchErrors", dispatch.metric_errors(), 1),
        ]:
            cw.Alarm(
                self,
                label,
                metric=metric,
                threshold=threshold,
                evaluation_periods=1,
                treat_missing_data=cw.TreatMissingData.NOT_BREACHING,
            )
        CfnOutput(self, "Endpoint", value=http.api_endpoint)
        CfnOutput(self, "Client", value=browser.user_pool_client_id)
        CfnOutput(self, "Pool", value=pool.user_pool_id)


if __name__ == "__main__":
    app = App(analytics_reporting=False)
    InvoiceStack(app, "Ledgerleaf")
    app.synth()
