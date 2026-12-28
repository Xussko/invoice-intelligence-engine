# Following an invoice from upload to export

## A five-minute demonstration

Use a fresh INVOICE_HOME for this demonstration. All steps use synthetic documents. Start at the repository root after the [local setup](../README.md). In PowerShell set `$env:INVOICE_HOME="work/walkthrough"` in each terminal. In POSIX shells use `export INVOICE_HOME=work/walkthrough`.

1. With the worker stopped, run `uv run python tools/demo.py --simulate-failure`. This creates a single fictional invoice with an intentionally failed attempt in the local queue. Run `uv run python tools/demo.py` separately to generate an independent new two-page document with a fresh reference. Keep the second path for upload.
2. Generate the seven seeded cases with `uv run python -m invoice_engine generate --seed 42 --out work/samples`. Start the [API and worker](api.md) in separate terminals and serve the web export. Visit [the inbox](http://127.0.0.1:3000). The inbox is scoped to loaded history. Filter or search after loading older pages as needed.
3. Choose **Upload invoice**. Select the second file from step 1. Check EUR 378.00 and the last of 36 lines. Select it to jump to the second page. Upload the same file again with a new submission to see duplicate review. A repeated network request with the original key instead resolves to the original job.
4. Upload ambiguous.pdf. Select Bundle X and explain why a generic label cannot establish a tax rate. For this seeded demonstration the fictional purchasing record identifies USB keyboards. Choose Electronics, give the reason, preview 749.59 and confirm. Reload and download the current and original JSON from Activity. The first version has no final tax amount. [Watch a recorded correction](review.webm).
5. Open conflict.pdf to inspect a one-cent hold, then scan.pdf to inspect OCR evidence. A review hold leaves the source available and does not spend retries. Find **Sample simulated failure**, inspect the first attempt, and use **Retry processing**. The worker reuses the original bytes and job ID. Check its timeline and navigate to an older result.
6. Stop the API and restart it with the same INVOICE_HOME. Open a previously bookmarked job URL or call `uv run python -m invoice_engine get JOB_ID`. The output comes from SQLite. Stop the local processes with Ctrl+C when done. Keep the private state directory only while needed.

## Trace the keyboard

| Code | Responsibility | What to inspect |
|---|---|---|
| [CLI](../src/invoice_engine/__main__.py) and [HTTP](../src/invoice_engine/entrypoints/api.py) | Submit a file and read status | The source name is only for display. The job UUID differs from BL-042-0000. |
| [Local adapter](../src/invoice_engine/adapters/local.py) and [schema](../src/invoice_engine/adapters/001.sql) | Own transactional state and snapshots | The raw policy, content hash, private bytes, work lease, prior revisions and events survive restart. |
| [Worker](../src/invoice_engine/application/worker.py) | Claim and advance one job | Parsing runs outside the write transaction, then every write rechecks the lease. |
| [Document reader](../src/invoice_engine/adapters/document.py) and [OCR](../src/invoice_engine/adapters/ocr.py) | Recover page text with geometry | In clean.pdf, the second row reads USB keyboard 1 80.00 80.00. A native excerpt is available on page 1. |
| [Parser](../src/invoice_engine/application/parse.py) | Identify fields from labels and table positions | L2 retains the raw excerpt, quantity 1, unit price 80.00 and printed amount 80.00. |
| [Baseline](../src/invoice_engine/application/classify.py) and [model](../src/invoice_engine/adapters/bedrock.py) | Propose categories using only the current invoice and catalog | The keyboard matches ELECTRONICS. A keyboard cover is excluded. No provider arithmetic is accepted. |
| [Policy](../src/invoice_engine/domain/catalog.py) and [calculator](../src/invoice_engine/domain/money.py) | Look up rates and round each line | Rate 0.18 gives tax 14.40, gross 94.40. The three-line basket sums to 126.95. |
| [Result schema](../contracts/result.v1.json) and [review](../src/invoice_engine/application/review.py) | Preserve facts and immutable revisions | Inspect InvoiceLineItems[1].Evidence, TaxAmount and Deltas. A correction at an outdated version fails with 409. |
| [Browser](../web/app/review.tsx) and [typed contract](../web/api.d.ts) | Display the source beside server-calculated fields | Inspect the normalized box and server preview. The browser does no payable arithmetic. |
| [Completion consumer](../src/invoice_engine/application/consumer.py) | Replay a stored completion into a sample SQLite table | A repeated event ID or business version cannot produce a second receipt. |
| [Cloud handlers](../src/invoice_engine/entrypoints/cloud.py) and [stack](../infra/stack.py) | Replace local scheduling and evidence providers | Use the [stack walkthrough](aws.md) for the queue, policies, identity and retry triggers. |

## Why these boundaries exist

SQLite makes a laptop demonstration durable without a local service dependency. A dedicated polling process recovers work after the HTTP process exits. Separate source files avoid copying binary documents into each revision. The cloud path adds a processing queue and conditional writes because a single SQLite file cannot coordinate independent Lambda containers.

Using direct tool calls makes the allowed actions and cost limits observable. Matching catalog examples is deliberately conservative. Unseen synonyms may require review even when a model proposes the right class. A changed policy needs a new run because old output must remain explainable. See [limitations](documents.md) and [evaluation](evaluation.md).

```mermaid
flowchart TD
    Intake --> Queue
    Queue --> Claim
    Claim --> Parse
    Parse --> Classify
    Classify --> Validate
    Validate -->|resolved| Commit
    Validate -->|data issue| Review
    Review -->|expected version and reason| Validate
    Classify -->|transport error| Retry
    Retry -->|budget remains| Queue
    Retry -->|exhausted| Failed
    Failed -->|eligible operator action| Queue
    Claim -->|expired lease| Queue
    Commit --> Receipt
    Receipt -->|same event ID| Ignore
```

## Safe changes and regression exercises

- **Add a category.** Copy [demo-v1.csv](../src/invoice_engine/domain/demo-v1.csv) into work/demo-v2.csv. Add a unique uppercase ID with a fractional rate, definition, examples and explicit exclusions. Pass the new file through --catalog. Test a positive and an overlapping negative term before using it in the UI. Keep the original snapshot intact.
- **Change a rule.** Run `uv run pytest tests/test_recovery.py -k policy`. The test changes the 5% rows to 7% in a second policy. Confirm the old tax remains 15.65 and the new tax is 16.15. Modify that example and calculate the expected answer independently. Do not rewrite old jobs.
- **Recover a job.** Run `uv run pytest tests/test_api.py -k crash` and inspect the test clock and generation checks. For the browser drill above, set INVOICE_DRILL=1 only after a fresh simulated failure is staged. Pass it to the web test process to enable the fourth scenario.
- **Change an API field.** Regenerate using `uv run python tools/contracts.py`, then `pnpm client` inside web. Review the schema diff, compatibility and historical readers together. A breaking change needs a new version.

## Internal feedback log

| Observation | Change | Verification | Commit |
|---|---|---|---|
| A product starting with Notebook ended table parsing. | Recognize notes at a word boundary. | Scanned, mixed, JPEG and rotated cases | de02735 |
| The phone status strip clipped controls. | Wrap narrow-screen filters. | 390 px screenshot and browser flow | 6e64fc8 |
| Another worker can win the CLI claim. | Wait for its durable result. | Batch and recovery tests | 21a5e0e |
| Gateway fixture left a Windows event loop open. | Shut down the executor and close the loop. | Clean pytest process exit and replay tests | f46780a |
| Long documents and recovery needed a repeatable exercise. | Add an independent generator and labelled failure drill. | Two-page, 36-row Chromium workflow | a8f97e2 |

These are engineering observations. No external reviewer feedback has been collected.
