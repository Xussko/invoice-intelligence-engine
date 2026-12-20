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
