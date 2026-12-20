# Ledgerleaf

An independent invoice review workbench for fictional imports. Reviewers can trace the inputs to each decision. All tax rates are invented. Use synthetic documents only.

Development in progress on `codex/invoice-intelligence`. See [verification notes](docs/implementation-status.md). Development uses AI assistance.

## Local checks

For [OCR](docs/documents.md), install Tesseract with English data on Linux or run `uv run python tools/ocr_setup.py` once on Windows. Install uv 0.14.0 and Python 3.12, then run from this directory.

```sh
uv sync --locked
uv run --locked ruff format --check
uv run --locked ruff check
uv run --locked mypy src tests
uv run --locked pytest
```

Installation needs network access. The default test suite blocks network connections.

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

With the three services running and samples generated, run `pnpm exec playwright install chromium --only-shell` then `pnpm test` in web. The tests create synthetic jobs. Run against a separate development database.
