# Ledgerleaf

**Which tax rate applies to a USD 343.08 line marked “Bundle X”?**

Four units at 85.77 establish the net amount. The label leaves the tax rate open.
Ledgerleaf shows the source line and holds the invoice with a calculated
subtotal. A reviewer can check the order, preview the total and retrieve both
revisions after confirmation.

[Try it locally](#five-minute-demo) · [Watch the captioned review (45 sec)](docs/review.mp4) · [Inspect the clean control](data/clean.pdf) · [Read the brief](docs/brief.pdf) · [Trace the code](docs/walkthrough.md)

This is an independent portfolio project built with AI assistance. Use synthetic
documents only. The demo runs locally with a fictional tax policy and offline
catalog matching. You can run it without an account or API key. The engine completed 21 of 30
synthetic holdout invoices correctly and flagged nine for review. Three holds
were unnecessary. [Evaluation](docs/evaluation.md)

## Five-minute demo

Allow extra time for dependency installation on the first run. Choose a new checkout location and keep ports 3000 and 8000 free. Install
Git, Python 3.12 and uv 0.14.0. The browser also needs Node.js 24 and
pnpm 11.25.0. [Pinned frontend tools](web/package.json)
The commands below use PowerShell on Windows. For Linux, install Tesseract
with English data, skip the Windows OCR script and use `export INVOICE_LOCAL=1` to enable the loopback API.
The first install downloads dependencies and the English OCR model unless they are cached.

```powershell
git clone --branch codex/invoice-intelligence --single-branch https://github.com/Xussko/invoice-intelligence-engine.git
cd invoice-intelligence-engine
uv sync --locked
uv run --locked python tools/ocr_setup.py
uv run --locked python -m invoice_engine generate --seed 42 --out work/samples
uv run --locked python -m invoice_engine process data/clean.pdf --mode offline
```

**Check the first result here.** The CLI processes the invoice itself and prints
JSON. Look for `BL-042-0000`, `COMPLETED` and **111.30 net + 15.65 tax = 126.95 USD**.
The USB keyboard contributes 14.40 in tax, the notebooks 1.25 and the rice 0.00.
If you only want to inspect the calculation, you can stop here. The next steps let you review a different invoice in the browser.

### Start the review workspace

Build the browser client once from the repository root.

```powershell
cd web
pnpm install --frozen-lockfile --ignore-scripts
pnpm build
cd ..
```

Use this terminal and two more at the repository root. Leave one process running in each. The local API trusts one synthetic user. Bind it to loopback only.

**Terminal 1 · API**

```powershell
$env:INVOICE_LOCAL = "1"
uv run --locked python -m uvicorn invoice_engine.entrypoints.api:local_app --factory --host 127.0.0.1 --port 8000 --no-access-log
```

**Terminal 2 · Worker**

```powershell
uv run --locked python -m invoice_engine.entrypoints.worker
```

**Terminal 3 · Web**

```powershell
uv run --locked python -m http.server 3000 --bind 127.0.0.1 --directory web/out
```

Open the [invoice inbox](http://127.0.0.1:3000). Select **BL-042-0000** and
compare the calculated totals with the source. **Result JSON** downloads the
displayed revision. Return using **Invoice inbox**.

### Resolve the held invoice

1. Choose **Upload invoice**, select `work/samples/ambiguous.pdf` and click **Process invoice**. Open **BL-042-0001** if you return to the list.
2. Select **Bundle X**. Check the source for four units at 85.77. Revision 1 shows a 684.70 subtotal. The invoice prints a gross of 749.59 USD. Calculated tax and gross are pending because line L1 has no unique category.
3. For this exercise, the fictional purchase order identifies the bundle as a USB keyboard. Choose **Electronics** for L1 and enter “Order confirms a USB keyboard” under **Reason for correction**.
4. Select **Preview changes**. At 18%, the first line contributes 61.75 tax. Check the proposed total of **749.59** before clicking **Confirm revision**.
5. Verify revision 2 shows **684.70 net + 64.89 tax = 749.59 USD**. Expand **Activity & revisions** and use **Download revision 1** and **Download revision 2** to compare the original hold and the saved result.

![Held invoice BL-042-0001 with Bundle X highlighted at 343.08 USD on the source and no unique category in the review panel](docs/review.png)

Stop each process with **Ctrl+C**. Restart the same three commands and open
the reviewed invoice again. To retrieve it with the services stopped, replace
`JOB_ID` with the UUID from the review URL after `#` and run
`uv run --locked python -m invoice_engine get JOB_ID`. SQLite history and original documents persist in
`work/local/`. Keep that folder private. For another clean run use a fresh
checkout or set the same new `INVOICE_HOME` in every terminal before starting.
Submitting the same PDF again can trigger a duplicate hold.

If a job stays queued, check the worker terminal and its state directory.
For a connection error, open [API health](http://127.0.0.1:8000/healthz) and
use the exact browser address above. For a missing sample, run the seed
command and upload from `work/samples/`. A fresh Windows installation worked with pnpm’s default isolated linker and a cached package store. If the installer reports a store or link error, check write and link permissions on the checkout and the directory from `pnpm store path`.

## How a decision is recorded

The local API accepts an upload and returns a polling URL. The worker claims the job in SQLite. The CLI can process its own submission using that same worker code.

```mermaid
flowchart TD
    Web["Browser upload"] --> API["Loopback API"]
    API --> Intake["Save source and queue job"]
    CLI["Offline CLI"] --> Intake
    Intake --> State[("SQLite jobs and policies")]
    State --> Worker["Worker or CLI claims a lease"]
    Worker --> Read["Read PDF text and images"]
    Worker --> Raster["PNG or JPEG"]
    Read -->|Native text| Parse["Parse lines with evidence"]
    Read -->|Page or crop| OCR["Tesseract OCR"]
    Raster --> OCR
    OCR --> Parse
    Parse --> Classify["Match catalog examples"]
    Classify --> Check["Reconcile totals and duplicates"]
    Check --> Version["Store an immutable revision"]
    Version -->|Needs review| Edit["Preview reviewer edits"]
    Edit -->|Confirm| Check
    Version -->|Completed| Done["Record completion in SQLite"]
```

The server rechecks the preview against the current invoice, its saved policy and any matching invoice. If a peer changes the decision, the API returns 409 and the reviewer must preview again. A completed revision includes one stored
completion record. The sample consumer demonstrates deduplicated replay into SQLite.
External delivery and acknowledgement are outside this demo.

[Local architecture and source links](docs/walkthrough.md) · [OCR limits](docs/documents.md) · [HTTP contract](docs/api.md) · [Proposed AWS design](docs/aws.md)

## Docker Compose alternative

With Docker Compose v2, use a fresh checkout from the clone step above. Choose a
unique project name and reuse it for each command. These steps follow the
Ubuntu container job in [CI](.github/workflows/checks.yml). The named volume
keeps container data separate from the native demo. Use a recent Compose v2
with `--wait` support. First builds require network access.

```sh
docker compose -p invoices-demo42 config --quiet
docker compose -p invoices-demo42 up --build -d --wait
docker compose -p invoices-demo42 run --rm cli generate --seed 42 --out /work/samples
docker compose -p invoices-demo42 run --rm cli process /work/samples/clean.pdf --mode offline
```

Look for the same 126.95 total. Visit the [inbox](http://127.0.0.1:3000) before
shutdown. To try the review above, copy the sample out of the running API
container so the browser can open it.

```sh
docker compose -p invoices-demo42 cp api:/work/samples/ambiguous.pdf ./ambiguous.pdf
```

Select the copied file in the upload dialog. The copy step is a manual
alternative. The Ubuntu job covers startup, CLI processing, batch processing,
tests and shutdown. For the CI batch run use a separate project or expect
duplicate holds on files already submitted.

```sh
docker compose -p invoices-demo42 run --rm cli process /work/samples --mode offline --out /work/results
docker compose -p invoices-demo42 run --rm test
docker compose -p invoices-demo42 down
```

Run `docker compose -p invoices-demo42 ps` or
`docker compose -p invoices-demo42 logs api worker` to investigate startup.
The named volume retains sources and revisions after `down`. Starting the
same project reopens it. The copied PDF stays on the host.

## Local checks

Run these from the repository root after the locked sync and English OCR setup.

```sh
uv run --locked ruff format --check
uv run --locked ruff check
uv run --locked mypy src tests
uv run --locked pytest
```

Tests block outbound traffic by default and use synthetic files. The API tests
allow loopback for Windows event-loop initialization.

For the [browser tests and retry drill](docs/implementation-status.md#follow-up-verification), use a separate development store. With the three services running and samples generated, run `pnpm exec playwright install chromium --only-shell` then `pnpm test` in web. The tests create synthetic jobs.

[Browser walkthrough](docs/walkthrough.md) · [Inbox showing held and completed invoices](docs/inbox.png) · [Confirmed totals and revision history](docs/confirmed.png) · [Mobile inbox after confirmation](docs/mobile.png) · [Verification log](docs/implementation-status.md) · [Hosted service proposal](docs/aws.md)

## Configuration

Set variables in the process environment. The [example](.env.example) contains no credentials. A cloud build requires a separate [sandbox procedure](docs/aws.md).

| Variable | When to set it |
|---|---|
| INVOICE_LOCAL | Set to 1 to opt into the loopback API with a synthetic identity. |
| INVOICE_HOME | Share one private state directory across local processes. Default work/local. |
| INVOICE_CATALOG | Optional API CSV path, read on submission. CLI users pass --catalog. |
| TESSDATA_PREFIX | Windows language directory override. Defaults to .tessdata in the current directory. |
| NEXT_PUBLIC_API | Browser API origin at build time. Default http://127.0.0.1:8000. |
| NEXT_TELEMETRY_DISABLED | Set to 1 during frontend tooling. |
| NEXT_PUBLIC_COGNITO_ORIGIN, NEXT_PUBLIC_COGNITO_CLIENT | Cloud builds only. Hosted origin and public client ID. |
| INVOICE_MODEL, INVOICE_REGION, INVOICE_APPROVED | Deliberate [live model opt-in](docs/model.md) only. Leave unset for offline operation. |
