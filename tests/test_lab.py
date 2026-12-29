import json
from pathlib import Path

from invoice_engine.lab.generate import generate, manifest, render
from invoice_engine.lab.score import score


def test_manifest_is_fixed():
    rows = manifest()
    assert rows == json.loads(Path("data/manifest.json").read_text())
    held = [r for r in rows if r["split"] == "holdout"]
    assert len(rows) == 120 and len(held) == 30
    assert {r["family"] for r in held} == {6, 7}
    assert not any(r["family"] in (6, 7) for r in rows if r["split"] == "dev")


def test_oracle_and_failures(tmp_path):
    data, facts = render(0, 42, "standard", "native")
    assert facts["totals"] == ["111.30", "15.65", "126.95"]
    assert data == Path("data/clean.pdf").read_bytes()
    generate(tmp_path / "docs")
    truth = json.loads((tmp_path / "docs-truth/clean.pdf.json").read_text())
    assert not list((tmp_path / "docs").glob("*.json"))
    r = score([(truth, None)])
    assert r["counts"]["failed"] == 1 and r["end_to_end"] == 0
    line = {
        "Description": "A5 notebooks",
        "Quantity": "2",
        "UnitPrice": "12.50",
        "TaxCategory": "STATIONERY",
    }
    counts = score([(truth, {"InvoiceLineItems": [line, line]})])["counts"]
    assert counts["matched"] == 1 and counts["extra"] == 1
