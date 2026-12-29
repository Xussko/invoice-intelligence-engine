# Decisions

## Python and offline operation

Use the same Python 3.12 runtime family on workstations and [Lambda](https://docs.aws.amazon.com/lambda/latest/dg/lambda-python.html). A locked uv project avoids drift between contributors. The infra group isolates CDK and cloud emulators from runtime dependencies. Default tests block outbound network access to prevent accidental paid calls. Windows event-loop tests allow loopback.

## Cloud revision storage

Keep versioned, immutable result and input snapshots in a private S3 prefix. A DynamoDB transaction publishes small pointers, state, version, audit event and completion together. This avoids splitting an ordered export across size-limited items. A failed transaction can leave unreferenced objects. Reconcile references before cleanup. DynamoDB owner and status indexes are eventually consistent. Direct reads use strong consistency. An offline Moto test verifies a 410,000-character evidence value, multi-page query, exact key replay, ownership and a stale write.
