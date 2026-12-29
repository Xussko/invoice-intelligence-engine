# Sandbox walkthrough

**Offline template only.** No resources have been provisioned. Treat the following as an unverified rehearsal until a sandbox owner approves the region, spending limit, identity and exact model. Never use real invoices.

This diagram follows one upload through the proposed AWS stack. In the
[local demo](../README.md#five-minute-demo), SQLite holds the queue and local
PDFium and Tesseract supply the source evidence.

```mermaid
flowchart TD
    Client["Cognito access token"] --> Gateway["HTTP API verifies JWT"]
    Gateway --> API["API checks owner and role"]
    API --> Source[("S3 sources")]
    API --> Meta[("DynamoDB jobs and events")]
    Meta -->|New dispatch rows| Dispatch["Dispatch Lambda"]
    Timer["Scheduled recovery"] --> Dispatch
    Dispatch --> Work["Work queue"]
    Work --> Worker["Worker Lambda"]
    Worker -->|Start and poll| Expense["Textract expense OCR"]
    Expense --> Topic["SNS notifications"]
    Topic --> Callback["Callback queue"]
    Callback --> Worker
    Worker -->|Approved model| Model["Bedrock model"]
    Worker --> Artifacts[("S3 facts and results")]
    Worker -->|Conditional commit| Meta
```

Every two minutes the dispatcher checks the pending index for overdue work.
The worker reads the source for validation and loads staged evidence between
steps. S3 supplies the original bytes to Textract. Review uses the API and the
same stored facts and policy. The worker and API store version pointers and
completion records in DynamoDB. The stream filter forwards work dispatches.
Both processing queues have dead-letter handling. See the
[handlers](../src/invoice_engine/entrypoints/cloud.py) and
[offline stack definitions](../infra/stack.py).

## Build first

Use uv 0.14.0, Python 3.12, Node 24 and CDK v2. From the project root:

```sh
uv sync --locked --all-groups
uv run --all-groups python tools/package.py
uv run --all-groups pytest infra
uv run --all-groups python -m infra.stack
```

The build verifies locked hashes and ELF libraries, then archives application code and compatible Linux wheels. Stack assertions synthesize offline without account lookups. A successful Windows simulation cannot prove Lambda importability. Verify imports in Linux CI. Inspect the CloudFormation diff before provisioning.

## Follow one request

1. **Identity and intake.** Cognito permits administrator-created accounts only. The client has no secret. The HTTP API protects both verbs on /v1/{proxy+} and validates issuer, client and openid scope. The Lambda requires an access token, derives ownership from sub and checks reviewer and operator membership. Only health is public. Allow only the chosen origin and two requests per second with a burst of five. A [3 MiB limit before base64](https://docs.aws.amazon.com/lambda/latest/dg/gettingstarted-limits.html) leaves room for the event envelope. Mangum decodes the binary v2 event once.
2. **Storage.** Gateway writes source/UUID, then a DynamoDB transaction creates job metadata, the scoped request fingerprint, an exact-content link, event and outbox row. No client filename becomes a key. Records uses on-demand capacity and point-in-time recovery. J# partitions group META, EV#, OUT#, V# and DONE# rows. K#, D# and B# track request, digest and business identity. Owner and owner/status indexes order by creation time and ID. The sparse pending index orders unfinished jobs by due time. Private versioned S3 enforces TLS. Result snapshots and raw OCR stay in results/. Current objects are retained until an approved purge.
3. **Dispatch.** The stream filter reacts only to new dispatch rows. Lambda sends ID and generation to SQS. Every two minutes the scheduled function queries up to 25 overdue entries, covering lost sends and expired claims. Delivery can repeat. Conditional generation checks exclude stale publications. Quantify backlog before scaling. SQS receives one record at a time with two concurrent invocations per queue. The 720-second visibility window is six worker timeouts. Four failed receives redrive to a 14-day queue.
4. **Extraction.** The worker checks page sizes before starting [asynchronous expense analysis](https://docs.aws.amazon.com/textract/latest/dg/api-async.html). A digest of job and recovery cycle pins the start token. JobTag binds callbacks to the source. A scoped Textract role publishes to the same-region AmazonTextract topic and its raw SQS subscription. Early notifications retry and mismatched IDs are ignored. A scheduled check covers missing callbacks. IN_PROGRESS has a finite polling limit. The reader follows NextToken and keeps summary and per-line geometry. Partial success requires review.
5. **Classification and validation.** A separate queue stage reloads normalized evidence. The optional IAM grant allows only the specified regional foundation model. The [model boundary](model.md) records call counts and request IDs. Validation uses the same Decimal calculator and immutable facts as local processing. After S3 writes succeed, a transaction records the revision and its unique completion. The dispatcher sends processing work to SQS. Completion records stay in DynamoDB. External completion delivery and recipient acknowledgements are outside this standalone demo.
6. **Operations.** Gateway, dispatch and worker use separate roles. Dispatch can query overdue items and send work. Only the worker can pass the notification role or invoke Textract and the selected model. QueueAge, DeadDepth, WorkerErrors, ApiErrors and DispatchErrors alarms distinguish infrastructure faults from ordinary review holds. Wire alarms to a sandbox-owned destination before leaving anything running. Logs expire after two weeks. Worker logs include the job correlation ID and Embedded Metric Format values in Ledgerleaf for latency, completion and review counts, failures, retries, OCR pages, calls and reported token use. These metrics cover worker deliveries. The API review path and dead-letter handling require separate audit queries. Do not log tokens, presigned URLs, payloads or filenames.

## Authorized deployment procedure

- Confirm AWS_PROFILE, AWS_REGION, INVOICE_REGION and INVOICE_MODEL with the owner. Check the selected identity locally using aws sts get-caller-identity and compare against the approved account. Do not include the response in Git. Verify tool support, region availability, model access, quotas, Cognito callback URL and reserved concurrency headroom. Set INVOICE_APPROVED to region/model and INVOICE_ORIGIN to the exact allowed browser origin. Do not deploy without a configured model.
- Use a short-lived role limited to the dedicated environment. Review CDK bootstrap resources and permissions before any approved bootstrap. Use `cdk --app "uv run --all-groups python -m infra.stack" diff Ledgerleaf`. After approval of the specific changes, substitute `deploy Ledgerleaf --require-approval any-change`. Review outputs privately.
- Add two synthetic users to the pool, assigning only required groups. Use authorization code with PKCE and openid scope. For the static web build, set NEXT_PUBLIC_API to the HTTPS API origin, NEXT_PUBLIC_COGNITO_CLIENT to the public app client ID and NEXT_PUBLIC_COGNITO_ORIGIN to the HTTPS hosted sign-in origin, without trailing slashes. Use the configured callback origin. The optional browser build uses [PKCE with S256](https://docs.aws.amazon.com/cognito/latest/developerguide/authorization-endpoint.html), verifies per-tab state and keeps the access token in session storage. Sign out after use. A script injection could expose this token, so never use this demo for sensitive documents. Set the cloud environment base URL and collection-level bearer auth in Postman. Submit an unfamiliar document and a two-page scan. Verify a missing token fails, the second user cannot read history, source or events, and non-operators cannot retry. Compare local SHA-256 to the stored bytes and API digest, inspect job and completion rows, console metrics, ledger and old revisions. Never put a token into an exported environment.
- **Recovery.** Check oldest message age, receive count and Lambda errors. Trace by job ID, inspect generation, due time and last EV# row. Confirm IAM, notification subscription, model access and concurrency. Allow the scheduled query to run before retrying. Preserve dead letters and immutable inputs. Reproduce the issue in emulation first. An operator may POST retry on an eligible failure. Never reset a completed record. Roll back by synthesizing a previously verified commit and reviewing its diff. Use a separate restored table for data recovery.
- **Stop costs.** Disable triggers and restrict the API if costs deviate. Obtain explicit approval for stack-specific teardown and review `cdk destroy Ledgerleaf` with the same app argument. Bucket versions, DynamoDB, backups, Cognito and bootstrap assets may remain billable. Inventory them before and after. Reconcile orphaned source and result keys against all committed pointers after an agreed retention period. No automatic deletion of current sources or abandoned objects is implemented.

## Cost exercise, 20 December 2026

For illustration only, 10 invoices with two pages each at the [Oregon Analyze Expense example rate](https://aws.amazon.com/textract/pricing/) of USD 0.01 per page would cost USD 0.20 for OCR before retries. At hypothetical model ceilings of USD 5 per million input and USD 15 per million output tokens, 100,000 input and 15,000 output tokens add USD 0.725. This is a workload example, not a cap. Confirm [model prices](https://aws.amazon.com/bedrock/pricing/), [Lambda](https://aws.amazon.com/lambda/pricing/), [gateway](https://aws.amazon.com/api-gateway/pricing/), [storage](https://aws.amazon.com/s3/pricing/), [database](https://aws.amazon.com/dynamodb/pricing/) and [monitoring](https://aws.amazon.com/cloudwatch/pricing/) plus messaging, authentication and data transfer in the actual region. Idle alarms, stored versions and backups can incur charges. Configure budget alerts and stop manually at the approved limit. Alerts do not cap spending.

The gateway reads the owner and scope_status indexes for the inbox and queries
the table for history. Dispatch queries the pending index. API and worker read
only source and result objects by key. The API can upload sources and both
roles can stage results. The transaction-only DeleteItem condition permits
review rekeying. Offline template assertions check these grants, JWT routes,
bucket settings and table recovery. Validate effective role policies in an
approved environment before enabling a hosted deployment.
