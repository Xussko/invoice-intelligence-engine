# Following an invoice from upload to export

## From source to decision

Follow the [five-minute demo](../README.md#five-minute-demo) to reproduce both outcomes on a fresh store. The [captioned review video](review.mp4) shows the local app resolving a hold on a synthetic invoice. The clip is silent. The [review steps](../README.md#resolve-the-held-invoice) provide a text alternative. See the [inbox before review](inbox.png) and the [mobile inbox after confirmation](mobile.png). The examples below trace the checked-in keyboard and the held bundle through the same code.

### Where the evidence comes from

```mermaid
flowchart TD
    Type{"Document format"}
    Type -->|PDF| Text["Read text and image bounds"]
    Type -->|PNG or JPEG| Scan["OCR the image"]
    Text --> Mix{"Native lines and images?"}
    Mix -->|Yes| Crop["OCR regions"]
    Mix -->|No| Short{"Sparse or garbled?"}
    Short -->|Yes| Full["Try page OCR"]
    Short -->|No| Native["Use native rows"]
    Crop --> Merge["Check OCR overlap"]
    Merge --> Rows["Combine evidence"]
    Native --> Rows
    Full --> Rows
    Scan --> Rows
    Rows --> Facts["Parse fields and lines"]
```

The [isolated reader](../src/invoice_engine/adapters/sandbox.py) checks for mixed content before testing text length. A page can have a complete native header and an entire payable row embedded in an image. Matching text at the same position counts once. An identical row at a different position can be a second charge. Unresolved regions block invoice totals. With no eligible regions or no native lines, fewer than 40 characters or a replacement glyph triggers full-page OCR. Empty OCR output falls back to any native rows.

The [region reader](../src/invoice_engine/adapters/regions.py) maps recognized boxes back to the page. Select a line in the UI to open its source page and inspect the excerpt. Some native excerpts lack a precise highlight. [Reader limits and OCR assumptions](documents.md)

## Trace the keyboard

| Code | Responsibility | What to inspect |
|---|---|---|
| [CLI](../src/invoice_engine/__main__.py) and [HTTP](../src/invoice_engine/entrypoints/api.py) | Submit a file and read status | The source name is only for display. The job UUID differs from BL-042-0000. |
| [Local adapter](../src/invoice_engine/adapters/local.py) and [schema](../src/invoice_engine/adapters/001.sql) | Own transactional state and snapshots | The raw policy, content hash, private bytes, work lease, prior revisions and events survive restart. |
| [Worker](../src/invoice_engine/application/worker.py) | Claim and advance one job | Parsing runs outside the write transaction, then every write rechecks the lease. |
| [Document reader](../src/invoice_engine/adapters/document.py) and [OCR](../src/invoice_engine/adapters/ocr.py) | Recover page text with geometry | In `clean.pdf`, the second row reads USB keyboard 1 80.00 80.00. The evidence points to page 1. |
| [Parser](../src/invoice_engine/application/parse.py) | Identify fields from labels and table positions | L2 retains the raw excerpt, quantity 1, unit price 80.00 and printed amount 80.00. |
| [Baseline](../src/invoice_engine/application/classify.py) and [model](../src/invoice_engine/adapters/bedrock.py) | Propose categories using only the current invoice and catalog | The keyboard matches ELECTRONICS. A keyboard cover is excluded. No provider arithmetic is accepted. |
| [Policy](../src/invoice_engine/domain/catalog.py) and [calculator](../src/invoice_engine/domain/money.py) | Look up rates and round each line | Rate 0.18 gives tax 14.40, gross 94.40. The three-line basket sums to 126.95. |
| [Result schema](../contracts/result.v1.json) and [review](../src/invoice_engine/application/review.py) | Preserve facts and immutable revisions | Inspect InvoiceLineItems[1].Evidence, TaxAmount and Deltas. A correction at an outdated version fails with 409. |
| [Browser](../web/app/review.tsx) and [typed contract](../web/api.d.ts) | Display the source beside server-calculated fields | Inspect the normalized box and server preview. The browser does no payable arithmetic. |
| [Completion consumer](../src/invoice_engine/application/consumer.py) | Replay a stored completion into a sample SQLite table | A repeated event ID or business version cannot produce a second receipt. |
| [Cloud handlers](../src/invoice_engine/entrypoints/cloud.py) and [stack](../infra/stack.py) | Replace local scheduling and evidence providers | Use the [proposed stack](aws.md) for the queue, policies, identity and retry triggers. |

## From a hold to a saved revision

The HTTP API accepts a document and returns a job ID and polling URL. The local adapter stores the bytes under that ID in `work/local/sources/` and records a queue row with a content hash and a policy snapshot in `work/local/jobs.sqlite`. A repeated request using the same key, bytes and options returns the same job. A fresh submission of identical content can trigger duplicate review.

The [CLI](../src/invoice_engine/__main__.py) tries to claim its own job. The [polling worker](../src/invoice_engine/entrypoints/worker.py) can also win the claim. Both call the [same processing function](../src/invoice_engine/application/worker.py). The store checks the lease again before publication so a worker that lost its claim cannot replace a newer result.

For the ambiguous invoice, the catalog matcher finds no unique category for Bundle X. The 343.08 line amount is known, but the engine cannot calculate its tax. The [calculator](../src/invoice_engine/domain/money.py) rounds each line with Decimal and ROUND_HALF_UP. It computes the invoice from the rounded lines and compares calculated amounts with printed amounts. A discrepancy of one cent is enough to hold the invoice.

```mermaid
sequenceDiagram
    participant R as Reviewer
    participant A as Local API
    participant D as SQLite
    R->>A: Preview L1 edit and reason
    A->>D: Read v1 and related claims
    A-->>R: Return preview and decision
    R->>A: Confirm same edit and decision
    A->>D: Recheck under write lock
    alt Decision changed
        A-->>R: 409, preview again
    else Decision matches
        A->>D: Save v2 and audit entry
        A-->>R: Return saved v2
    end
```

The [decision check](../src/invoice_engine/domain/duplicates.py) includes the relevant peer, issues and financial outcome. A competing reviewer can move a matching invoice while the candidate stays at v1. If the decision changes, the API returns 409. The browser keeps the draft and asks for a fresh preview. [Direct API example](api.md#confirming-a-review)

![Bundle X is highlighted on the source at 343.08 USD while the reviewer chooses its category](review.png)

For this exercise Electronics adds 61.75 on the first line. The other lines contribute 0.00, 2.10 and 1.04. The reviewer can compare the two revisions after confirming the 749.59 total. A still-held correction can also produce a new revision. Only a completed revision gets a completion record in the same transaction.

![Confirmed gross of 749.59 USD matches the printed total and activity lists downloads for revisions 1 and 2](confirmed.png)

## Check the OCR path

Generate the seeded samples in the [quick start](../README.md#five-minute-demo) first. To see native and scanned evidence in one invoice, run this from the repository root.

```sh
uv run --locked python -m invoice_engine process work/samples/mixed.pdf --mode offline
```

Inspect the first evidence entry for each line. On the Windows check, six lines on page 1 used native text and three on page 2 used OCR. This case exercises routing between pages. The [mixed-content tests](../tests/test_mixed_content.py) also check a native row and an embedded charge on the same page. For a printed mismatch, upload `work/samples/conflict.pdf` and compare the calculated and printed gross amounts.

## Optional recovery exercise

Stop the three [demo services](../README.md#start-the-review-workspace) first. Use a shared, empty state directory for the recovery exercise. In PowerShell set `$env:INVOICE_HOME="work/recovery"` in all terminals. In a POSIX shell use `export INVOICE_HOME=work/recovery`. Run the following from the repository root before starting the worker.

```sh
uv run --locked python tools/demo.py --simulate-failure
uv run --locked python tools/demo.py
```

Restart the API, worker and static server with that directory. Visit the [inbox](http://127.0.0.1:3000). The first command stages **Sample simulated failure**. Inspect its first attempt, choose **Retry processing** and check that recovery keeps the same source and job ID. Upload the second command's new PDF and inspect the last of 36 lines on its second page. Uploading it twice with different keys exercises duplicate review. [Worker recovery rules](api.md#state-and-recovery)

## Why these boundaries exist

SQLite keeps the laptop demo durable. The process that accepted the request can stop while a separate worker recovers queued work. Separate source files let each revision refer to the same document. The [proposed cloud design](aws.md) uses queues and conditional writes across Lambda invocations. The optional provider tools propose categories from invoice evidence. Server code uses the saved policy to calculate amounts. See the [model boundary](model.md) and [synthetic evaluation](evaluation.md).

## Safe changes and regression exercises

- **Add a category.** Copy [demo-v1.csv](../src/invoice_engine/domain/demo-v1.csv) into work/demo-v2.csv. Add a unique uppercase ID with a fractional rate, definition, examples and explicit exclusions. Pass the new file through --catalog. Test a positive and an overlapping negative term before using it in the UI. Keep the original snapshot intact.
- **Change a rule.** Run `uv run --locked pytest tests/test_recovery.py -k policy`. The test changes the 5% rows to 7% in a second policy. Confirm the old tax remains 15.65 and the new tax is 16.15. Modify that example and calculate the expected answer independently. Do not rewrite old jobs.
- **Recover a job.** Run `uv run --locked pytest tests/test_api.py -k crash` and inspect the test clock and generation checks. For the browser drill above, set INVOICE_DRILL=1 only after a fresh simulated failure is staged. Pass it to the web test process to enable the recovery scenario.
- **Change an API field.** Regenerate using `uv run python tools/contracts.py`, then `pnpm client` inside web. Review the schema diff, compatibility and historical readers together. A breaking change needs a new version.

## Regression history

| Observation | Change | Verification | Commit |
|---|---|---|---|
| A product starting with Notebook ended table parsing. | Recognize notes at a word boundary. | Scanned, mixed, JPEG and rotated cases | de02735 |
| The phone status strip clipped controls. | Wrap narrow-screen filters. | 390 px screenshot and browser flow | 6e64fc8 |
| Another worker can win the CLI claim. | Wait for its durable result. | Batch and recovery tests | 21a5e0e |
| Gateway fixture left a Windows event loop open. | Shut down the executor and close the loop. | Clean pytest process exit and replay tests | f46780a |
| Long documents and recovery needed a repeatable exercise. | Add an independent generator and labelled failure drill. | Two-page, 36-row Chromium workflow | a8f97e2 |

These are engineering observations. No external reviewer feedback has been collected.
