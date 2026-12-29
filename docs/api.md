# API and operations

In separate shells at the repository root run the API and polling worker. On Windows set `$env:INVOICE_LOCAL="1"` in the first shell. On POSIX use `export INVOICE_LOCAL=1`.

```sh
uv run uvicorn invoice_engine.entrypoints.api:local_app --factory --host 127.0.0.1 --port 8000 --no-access-log
uv run python -m invoice_engine.entrypoints.worker
```

Use the same private INVOICE_HOME for both. Stop with Ctrl+C. Loopback development trusts a single synthetic identity. Never expose this listener. GET /healthz returns ok and /docs exposes the interactive contract.

Import contracts/collection.json and local.postman_environment.json. Select local, reselect data/clean.pdf in Upload → Body → file and run the whole collection. For a custom port edit baseUrl. The runner polls at most 25 times, expects the synthetic basket and exercises conflicts. To submit a genuine correction replace the stale version with the current version of a held invoice, choose an actual line and pinned category, and provide a reason. Append ?preview=true to preview without persisting. The retry example expects refusal on settled data. For a recoverable failure use its job ID instead. Cloud requires its own base URL and a current access token supplied privately through inherited authorization.

## State and recovery

| From | Allowed successor |
|---|---|
| QUEUED or RETRY_PENDING | EXTRACTING |
| EXTRACTING | CLASSIFYING |
| CLASSIFYING | VALIDATING |
| VALIDATING | COMPLETED or NEEDS_REVIEW |
| NEEDS_REVIEW | VALIDATING with expected version |
| Active | RETRY_PENDING or FAILED |
| FAILED | QUEUED on eligible manual retry |

SQLite jobs double as durable work items. Stop the worker and submit a file to verify queuing. Restart to recover. Expired 180 second claims are fenced by attempt, token, stage and version. Three crashes exhaust the automatic budget. Fix provider access before retry. Invalid documents need replacement. A retry preserves source identity. The transaction that commits a completed revision also stores its unique completion record. External delivery is outside this demo. The sample replay uses event_id to deduplicate its local projection.

Resolve the original invoice before acknowledging a duplicate against it. A pending original can still change its reference. Acknowledging identical content triggers a fresh comparison of the corrected vendor, reference, currency and amounts. If that comparison points to another invoice or reveals a financial conflict, inspect the new link and issue before making a separate decision. A reviewer may authorize a distinct order, which creates its own completion. Inspect the returned status after each revision.

The key lasts for the lifetime of the owner’s local job. Same content under another key produces a distinct held job. List cursors encode the last creation time and ID. Events use sequence offsets. All queries reapply owner scope. Source downloads return original bytes. Use the JPEG preview for display. Invalid form, unsupported signature and size return 400, 415 and 413 before acceptance. Field validation returns 422. Deep decoding failures are persisted after 202. Stale edits and premature downloads return 409. Absent and inaccessible records return 404. Cloud additionally requires identity and appropriate roles (401/403). Throttling is a gateway concern.

Snapshots and event history can contain sensitive source data. Keep local state private and synthetic. No automatic local expiry. Archive the entire state directory with processes stopped before removing any local data.

### Inbox

`GET /v1/invoices` returns up to 50 job summaries per page. Each published row
includes the vendor, invoice reference, currency, gross total and first issue
from that revision. Display fields have bounded lengths as specified in OpenAPI.
Use `GET /v1/invoices/{job_id}` for the full result and review categories.
Use `GET /v1/invoices/{job_id}/result?version=N` to download a pinned revision.

Follow a non-null cursor even when a page has no items. Cloud indexes can lag
behind recent writes. History rechecks the current owner and requested status
before returning a job. A job that recently entered the requested status may
appear on a later refresh.

### Confirming a review

Both requests use the identical Review JSON and authenticated owner. First
POST to /v1/invoices/{job_id}/reviews?preview=true and display the returned
result and issues. Keep the response's Review-Decision header with that draft.
After explicit confirmation POST to the same route with preview=false and
echo the value in the Review-Decision request header. A valid edit sent by
an older client without the header receives 409. A malformed edit still
receives 422. On conflict discard the decision, keep the edits and pinned
download, compare the current revision and preview again. Never retry an
approval by silently fetching a replacement decision.

Equality uses a SHA-256 digest of canonical JSON for the owner, job, revision,
audit reason, ordered edits, acknowledgement set, effective identity, existing
link, matched job and its observed revision, comparison result and candidate
result. Both include the pinned policy digest, normalized issues, status,
category choices, printed amounts, deltas and calculated financials. Random
storage identifiers and processing clocks are excluded. This is an optimistic
concurrency precondition. The API derives all amounts and status and still
enforces reviewer authorization. A late cloud transaction conflict can leave
unreferenced staged objects. Only the transaction publishes a revision.

```python
route = f"/v1/invoices/{job_id}/reviews"
proposal = client.post(route, params={"preview": True}, json=packet)
proposal.raise_for_status()
if reviewer_confirms(proposal.json()):
    saved = client.post(
        route, json=packet, headers={"Review-Decision": proposal.headers["Review-Decision"]}
    )
    saved.raise_for_status()
```
