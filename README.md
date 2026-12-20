# Ledgerleaf

An independent invoice review workbench for fictional imports. Reviewers can trace the inputs to each decision. All tax rates are invented. Use synthetic documents only.

Development in progress on `codex/invoice-intelligence`. See [verification notes](docs/implementation-status.md). Development uses AI assistance.

## Local checks

Install uv 0.14.0 and Python 3.12, then run from this directory.

```sh
uv sync --locked
uv run --locked ruff format --check
uv run --locked ruff check
uv run --locked mypy src tests
uv run --locked pytest
```

Installation needs network access. The default test suite blocks network connections.
