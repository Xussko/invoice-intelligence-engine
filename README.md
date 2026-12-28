# Ledgerleaf

An independent invoice review workbench for fictional imports. Reviewers can trace the inputs to each decision. All tax rates are invented. Use synthetic documents only.

The [working branch](https://github.com/Xussko/invoice-intelligence-engine/tree/codex/invoice-intelligence) contains the implementation. Development uses AI assistance. [Five-minute demo and code map](docs/walkthrough.md) · [Verification log](docs/implementation-status.md) · [Executive brief](docs/brief.pdf) · [Evaluation](docs/evaluation.md) · [Cloud walkthrough](docs/aws.md).

```mermaid
flowchart LR
    Browser --> API
    CLI --> SQLite
    API --> SQLite
    SQLite --> Worker
    Worker --> PDFium
    PDFium -->|sparse page| Tesseract
    Worker --> Policy
    Policy --> Reconciliation
    Reconciliation --> SQLite
```

## Container quick start

From a fresh checkout with Docker Compose v2, use PowerShell or a POSIX shell. Build steps download pinned application dependencies and system packages. These containers use offline processing. GitHub Actions exercises the container build, health checks, native and OCR batch processing and tests on Ubuntu. The evaluation command was verified separately on Windows.

```sh
docker compose up --build -d --wait
docker compose run --rm cli generate --seed 42 --out /work/samples
docker compose run --rm cli process /work/samples/clean.pdf --mode offline
docker compose run --rm cli process /work/samples --mode offline --out /work/results
docker compose run --rm cli evaluate --split holdout --mode offline
docker compose run --rm test
docker compose down
```

Visit [inbox](http://127.0.0.1:3000) and [interactive API](http://127.0.0.1:8000/docs) before shutdown. The application uses a named invoices volume. Stopping containers leaves it intact. The second processing command sends clean.pdf again, which should enter duplicate review. If the API is unreachable check `docker compose ps` and `docker compose logs api worker` for health and worker errors. Avoid using localhost in place of 127.0.0.1 because the allowed origin is exact.

## Local checks

Install uv 0.14.0 and Python 3.12 first. For [OCR](docs/documents.md), install Tesseract with English data on Linux or run `uv run python tools/ocr_setup.py` once on Windows. From this directory run the same commands in PowerShell or a POSIX shell.

```sh
uv sync --locked
uv run --locked ruff format --check
uv run --locked ruff check
uv run --locked mypy src tests
uv run --locked pytest
```

Installation needs network access. Default tests block outbound network access. The API suite allows loopback to initialize the Windows event loop.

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

## Process a synthetic PDF

```sh
uv run python -m invoice_engine process data/clean.pdf --mode offline
uv run python -m invoice_engine generate --seed 42 --out work/samples
```

Use `uv run python -m invoice_engine get JOB_ID` to retrieve a saved result. The first clean upload should give USD 111.30 net, 15.65 tax and 126.95 gross. Repeated uploads create separate review jobs. INVOICE_HOME selects the private state directory and defaults to work/local. Pass --catalog with a CSV path to apply an alternative fictional policy to a new submission.

## Review workspace

![Invoice review with linked evidence](docs/review.png)

Start the [API and worker](docs/api.md). Use Node 24 and pnpm 11.25.0. From web run `pnpm install --frozen-lockfile --ignore-scripts`, then `pnpm build`. From the project root serve with `uv run python -m http.server 3000 --bind 127.0.0.1 --directory web/out`. Open [the inbox](http://127.0.0.1:3000). NEXT_PUBLIC_API overrides the API origin at build time.

Generate samples as above. Upload ambiguous.pdf, select Bundle X to see its location, and use the synthetic order detail that it contains a USB keyboard. Choose Electronics, add the reason, preview 749.59 and confirm. Check revision 1 in Activity. [Watch the browser run](docs/review.webm).

Completed means the result and its completion record were committed.
The sample consumer demonstrates deduplicated replay into SQLite.
External completion delivery and recipient acknowledgement are outside this demo.

With the three services running and samples generated, run `pnpm exec playwright install chromium --only-shell` then `pnpm test` in web. The tests create synthetic jobs. Run against a separate development database.
