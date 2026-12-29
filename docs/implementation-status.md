# Verification log

| Check | Evidence and outstanding work |
|---|---|
| C0 Setup | Independent Git root, Python 3.12 and uv lock. Ruff format and lint, mypy and one offline installation test passed on Windows. |
| C1 Domain | 22 pytest cases passed, including JSON Schema round trips and integer property oracle. Repeat delivery belongs to C5. |
| C2 CLI | 27 tests passed including renamed independent PDFs, changed products, process restart, lease fencing and replay. CLI clean PDF gross 126.95. Fixed 90/30 split in data/manifest.json. |
| C3 Documents | 39 tests passed on Windows, including real Tesseract 5.5.4 scans, mixed PDF, JPEG and rotation. See documents.md. |
| C4 Classification | 8 focused model tests passed with a simulated Converse client. Real Bedrock remains unverified. |
| C5 API | 51 pytest cases passed. Newman local collection passed 12 assertions on a separate loopback server with the real worker. |
| C6 Browser | Static Next build, TypeScript and four Chromium scenarios passed at 1440 and 390 px. Includes real scan, failed-job recovery, cancellation and 36-row navigation. |
| C7 Infrastructure | Five emulator, synthetic event and CDK tests passed including synthesis. Linux ZIP integrity passed. Cloud behavior remains unverified. See aws.md. |
| C8 Live | Offline holdout measured at b446406. 21 correct completions, nine held and no wrong completions in 30. Live model, sandbox, cost approval and deployment pending. |
| C9 Handoff | Clean public clone a8f97e2, 55 application tests, five infrastructure tests, fresh lockfile sync, schema and client regeneration, full CLI demo and production UI build. [PR CI](https://github.com/Xussko/invoice-intelligence-engine/actions/runs/50643436683) passed the offline, review and container jobs. |

## Follow-up verification

Payable-looking rows after a table closes now retain their source and hold the invoice with pending final totals when the columns cannot be assigned. Invoice-wide percentage discounts require review in both percentage-first and discount-first wording. Parser and reconciliation regressions cover delivery prose, explicit line discounts, unrelated edits and rows on a later page.

Rows can place quantity or price before the description. The parser uses the preceding table layout to recognize those rows after a boundary, including after a subtotal. Three variants without fractional amounts now retain the source and hold with unknown totals.

The main result download now follows the revision shown on screen. Both browser winner orders preserved the other reviewer's pending revision until the reviewer opened the latest result. The totals table shows the server's signed calculated-minus-printed delta and distinguishes zero from an unavailable comparison. The production browser suite passed 14 cases, including the two revision orders, mobile discrepancy checks, OCR and the enabled simulated retry drill.

The production browser suite passed 11 cases twice on separate fresh stores with retries disabled. The two new lifecycle cases also passed individually on empty stores. They compare uploaded bytes, source download, job identity, displayed money, downloaded results and audit history. The authentication unit test uses a stub. The empty-list and pagination tests intercept list responses. The retry scenario starts with an injected failure.

For a focused run, follow the README local setup and start the API, worker and static site with a fresh shared INVOICE_HOME. In web run `pnpm test spec/lifecycle.spec.ts --retries=0`, or select one case with `-g "Native basket"` or `-g "Reasoned correction"`. The fixture generator uses the project virtual environment unless INVOICE_TEST_PYTHON points to another interpreter with the locked dependencies.

For the full suite, generate the README samples and run `uv run --locked python tools/demo.py --simulate-failure` before starting the worker. Use the same fresh INVOICE_HOME for the drill and services. In the web test shell set `$env:INVOICE_DRILL="1"` on PowerShell or `export INVOICE_DRILL=1` on POSIX. Run `pnpm test --retries=0`. Stage a new failure on a fresh store before each repeat.

The nine browser scenarios passed in CI order with a staged retry and a Newman upload. On an empty store the mobile OCR scenario initially failed before uploading. It now checks its own inbox row after the scan, including horizontal overflow on both screens. It passed alone on an empty store with the generated samples and the real local worker.

The original checkpoint results below apply to the examples exercised at the time. They do not establish safe approval for arbitrary layouts. The local parser now retains short rows, preserves each competing printed observation under Fields and withholds a disputed comparison. Unsupported charge, discount, credit and inclusive tax evidence requires review. The same safeguards cover simulated expense summaries and raw lines. The application suite passed 73 cases, including 18 new parser and evidence checks. These changes do not reprocess prior revisions.

Reference matching now runs during initial processing, preview and confirmed review. Duplicate cases include concurrent corrections, reverse worker order, tied timestamps and tax changes on equal net amounts. The application suite passed 80 tests and the packaged offline infrastructure suite passed seven. DynamoDB and S3 were simulated. Existing records remain readable. Recheck older decisions before relying on them, since publication does not retroactively repair historical links.

The browser associates a preview with the exact review submission. Two production-build Chromium regressions verified delayed responses, competing reviewers, download equality and draft restoration. Unsaved edits live only in the mounted tab session for a specific job and version. Back and Forward restore them. A full page reload still requires the operator to heed the unsaved-work warning.

The document viewer reads the page count from the renderer. Chromium decoded a terms-only second page and followed the evidence link back to page one. The single-page check displayed both disputed gross observations and showed pending totals for a missing price. Local CORS and the synthesized gateway expose the page count. A deployed gateway remains untested.

The inbox refreshes the loaded history through its oldest visible page. A 57-job local run with 52 queued retained a search hit through three refreshes and reflected the worker's change to review. A separate browser test simulated a failed page fetch and retry. All nine production-build Chromium scenarios and the offline authentication test passed. Newman passed 12 assertions in ten requests including polling.

Combining a note-like prefix with a missing price exposed another omission. Three truncated product examples now retain their evidence and withhold all invoice totals. Three numbered prose controls still complete. All 86 application cases passed at this checkpoint.

Content acknowledgements now return to reference matching. A corrected copy linked to another invoice stayed held through preview and commit with zero completion records. Explicit resolution produced one event. A linked primary still under review must settle or move its claim first. The latest local run passed 88 application, eight packaged offline infrastructure and nine Chromium cases. Newman passed 11 assertions over nine requests. Its totals vary with polling. The synthetic evaluation retained 65/90 and 21/30 correct automatic results with 25 and nine held respectively, including seven and three unnecessary holds.

The [captioned review](review.mp4) was recorded in the local production UI with a fresh synthetic store. It follows a 343.08 USD line with no unique category through preview and confirmation at 749.59 USD. Revision 1 stayed byte-identical and both revisions remained downloadable. Chromium played the silent 1440 × 1024 MP4 through to the end. The 390 px [mobile inbox](mobile.png) showed the completed job without horizontal overflow.

## Original acceptance evidence

| ID | Status | Reproduction or remaining proof |
|---|---|---|
| A01 | verified | CLI single and folder runs, random name and separately authored new layout. See test_native.py and test_demo.py. |
| A02 | verified | Seven sample variants, fixed 120-invoice manifest and strict policy tests. |
| A03 | pending | Simulated Converse requests, tool restrictions, coverage, usage and repair passed. A real model must still request a lookup in the selected region. |
| A04 | verified | Versioned schema, immutable snapshots, separate process reload and revision downloads. |
| A05 | verified | Golden decimal cases, integer oracle, one-cent discrepancy and null handling. |
| A06 | pending | Gateway multipart byte equality, stack synthesis and a simulated cloud lifecycle passed. Authenticated deployment and provider calls remain untested. |
| A07 | verified | Local GET, list, pagination, error paths and [Newman collection](../contracts/collection.json). |
| A08 | verified | Browser evidence selection, mandatory reason, preview, revision 2 download and original revision reload. |
| A09 | verified | Local and emulated outages, deadline recovery, stale claims, duplicate delivery and unique completion. Live DLQ redrive is untested. |
| A10 | verified | [Brief](brief.pdf), [editable source](../tools/brief.py), [walkthrough](walkthrough.md), [operations](api.md) and [deployment guide](aws.md). |
| A11 | verified | [Offline report](evaluation.md) with held-out failures and raw counts. No live performance figures. |

## Limits and pending operations

Docker was unavailable on the Windows host. Ubuntu CI exercised Compose and Linux imports. Starlette currently emits a deprecation warning for the test client's HTTP transport. Migration remains open. The collection was run with Newman. Desktop Postman and browser sign-in with a real issuer have not been exercised.

No AWS resources were created. Live model evaluation, authorized deployment, alert delivery, spending controls, retention cleanup, permissions under real Cognito groups, and a full sandbox recovery drill remain pending. The repository has no paid workflow or automatically enabled deployment. Never enable them without a named sandbox, identity, model, region and cost approval. See the [AWS procedure](aws.md).

The runtime uses heuristics for invoice layouts and conservative catalog evidence. It cannot guarantee detection of multiple invoices with missing references, hidden PDF text or every unsupported charge. Contradictory printed amounts can require replacement documents. Local shell access grants access to the synthetic database. This project is a demonstration only.

### Mixed PDF verification

A native text layer no longer establishes coverage of embedded images.
The worker renders once for candidate regions, limits crops to one page of
pixels and 16 regions, and uses display coordinates to reconcile overlaps.
Small decorative marks under 52 points on both axes are excluded. Missing,
conflicting or timed-out region evidence requires a corrected source.
Synthetic native, mixed and scanned two-row worker controls each yielded
20.00 net, 1.00 tax, 21.00 gross and one completion. The offline suite
passed 110 tests including a real OCR overlay and a failed recognition.

### Expense evidence verification

Keep observations per cell and compare numeric values as Decimals. Resolve raw
payable lines once per physical match within the source document. An expense
index joins provider fragments. Across separate indices we require the same
supplier and reference on disjoint item pages with consistent headers.
An unresolved group or contradictory payable evidence requires a replacement
source. The offline package and 21 infrastructure checks passed with simulated
expense and classification responses and emulated storage. Only the clean
single-row control emitted a completion at 10.50. Extra raw money, competing
prices and an unidentified second expense retained unknown totals after a
purchase-order edit. The application suite passed 110 tests.

### Confirmation verification

The peer-move replay held 10.50 in preview and used to publish a completion
at that same amount. Now the stale request returns 409 with revision 1 and
no event. A fresh preview followed by deliberate confirmation emits one
completion at revision 2. Local review checks inside the write transaction.
Emulated cloud tests also move claims or publish a pending original inside
the final transaction boundary. The browser keeps the draft and download.

Locked offline checks passed 117 application tests and 32 infrastructure
tests after packaging. Two independent browser campaigns each verified
nine journeys, 87 jobs, 12 completion records and 30 downloads against
stored revisions. The first browser suite run selected the original job
twice before list refresh. The history test now requires the edited invoice
at the top before the existing click. All 15 tests passed on a fresh store
with retries disabled, including recovery. Newman passed 11 assertions.
The unchanged dev and holdout corpora matched all prior case outcomes.
These checks used synthetic data, real local OCR and emulated cloud storage.

### Compact image verification

A 48 by 16 point tax stamp remains a candidate for region OCR. Only tiny,
thin image marks are excluded by size. The original cutoff silently ignored
the stamp and completed at 10.50. The permanent worker test now requires
inspectable evidence, a hold and zero completion records. The application
suite passed 118 tests and the package passed 32 offline infrastructure tests.

### Paginated expense verification

Provider index equality permits fragments to share a page. Each payable page
in a multi-page or multi-group result requires supplier and reference
evidence. Geometry and page still constrain which raw observations can
corroborate structured items. Conflicting cells and currencies remain
available to the reviewer with source locations. Tests reproduced the
unidentified same-index page and missing currency observations before the
fix. All 36 packaged offline infrastructure tests passed, including the
archived synthetic response controls. The application suite passed 118
tests. Both final local campaigns passed J01 through J09.

### Inbox and business-claim verification

Offline synthesis verified the gateway's table-scoped transactional
DeleteItem grant. Moto exercised fresh-preview rekeying, denied writes and
old-claim ownership conflicts. Failed writes left the claim, current
revision, activity and completion records intact.

The emulated Lambda response fell from 6,588,178 to 9,890 bytes for 17
synthetic records and from 20,172,299 to 28,536 bytes for 50. Newly
published rows used their stored summaries without loading evidence.
Legacy records remained readable and version-pinned downloads retained
their evidence. A stale-only status page advanced past stale and foreign
hits to the next eligible row. The private browser replay passed J01,
J03, J06 and J07. J07 matched 63 distinct inbox IDs against API pages.

### Model interruption and completion scope

The original synthetic interruption produced three provider sends and two
recorded calls. Each adapter now commits a reservation under the worker lease
before a send and finalizes the same attempt on receipt. In the after-send
recovery test, three sends leave three attempts. Missing usage stays unknown
and successful receipts retain their counts. The six-slot cap spans recovery
and legacy receipts count toward it. Repeating a receipt adds no usage.
Offline tests cover all three interruption boundaries, stale and foreign
leases, rejection before send and a successful result. See the model
boundary for the distinction between reservations and confirmed responses.

### Offline security checks

The preview boundary test exercised an oversized page, excess page count,
cumulative pixel overflow, malformed PDF, oversized raster, animation and
byte overflow. It guarded rendering and conversion to catch premature
allocation. The first run reproduced nine failures across preview and
request checks. The final 138 application tests and 62 packaged infrastructure
tests passed, including simulated gateway claims, cross-owner reads and
mutations, sanitized failures, pre-provider input limits and synthesis of
the restricted worker and gateway policies. PKCE and corrupt or expired
session tests passed against offline browser storage and a stub exchange.
The tracked file scanner covers additional sensitive names and token patterns.
Its pattern coverage is finite. Native parser containment, hosted authorization
and package vulnerability monitoring require separate operational checks.

### Repository hygiene verification

Reviewed the tracked tree and reachable branch history with location-only
scanning. The generated frontend, packaged function, synthetic PDFs,
screenshots and a frame sample of the demonstration video were included.
The public media are intentional examples. The tracked-file gate now
rejects sensitive configuration names, database companions, symlinks and
more token patterns. The container test image includes the scanner for
its synthetic checks. The original SQL migration remains tracked.
Frozen contract generation, the production static build, two auth cases,
12 Newman assertions and all 15 browser cases passed locally. A locked
offline build used the existing cached web dependencies. The repository
retains read-only CI permissions and locked client and Python inputs.

## Clean documentation walkthrough

A fresh Windows checkout of a63d9f1 installed the locked Python environment
and all 208 web packages into new directories using cached packages. The CLI
returned 111.30 net, 15.65 tax and 126.95 gross on the checked-in PDF. The built
browser client showed the same amounts. The seeded Bundle X invoice held tax
and gross pending. Preview and confirmation returned 684.70 net, 64.89 tax
and 749.59 gross. The original download stayed intact. A process restart and
a stopped-server CLI retrieval confirmed that SQLite retained both revisions.

Mermaid diagrams rendered locally for the overall flow, OCR branching,
review confirmation and proposed AWS stack. The tested path uses native
Windows services. The Ubuntu CI container job covers Compose building,
startup, batch processing and shutdown. Compose browser review and volume
restart were outside that job and the local Windows walkthrough.
