import io
import json
import subprocess
import sys
from pathlib import Path

import pytest
from reportlab.pdfgen.canvas import Canvas

from invoice_engine.adapters.local import Store
from invoice_engine.application.worker import work
from invoice_engine.domain.catalog import Policy
from invoice_engine.domain.duplicates import Conflict


def independent(product="Printer paper"):
    output = io.BytesIO()
    canvas = Canvas(output)
    for i, s in enumerate(
        [
            "Supplier: Cloudberry Orchard",
            "Invoice No: Z-912",
            "Date: 27/01/2026",
            "Currency: EUR",
            "Product Quantity Price Amount",
            f"{product} 2 4,00 8,00",
            "Subtotal 8,00",
        ]
    ):
        canvas.drawString(60, 730 - 32 * i, s)
    canvas.save()
    return output.getvalue()


def test_product_changes_with_content(tmp_path):
    for name, product, tax in [
        ("one", "Printer paper", "0.40"),
        ("two", "Edible rice paper", "0.00"),
    ]:
        store = Store(tmp_path / name)
        data = independent(product)
        jid = store.submit("local", "../../arbitrary.pdf", data, Policy.read())
        result = work(store, jid)
        assert result.Status == "COMPLETED" and result.InvoiceTaxTotals == tax
        assert result.InvoiceDate == "2026-01-27" and result.FileName == "arbitrary.pdf"
        assert result.InvoiceLineItems[0].Evidence[0].Box
        assert Store(tmp_path / name).result("local", jid) == result
        assert (store.files / jid).read_bytes() == data
        assert work(store, jid) is None
        with store.tx() as db:
            assert db.execute("select count(*) from completions").fetchone()[0] == 1


def test_fencing_and_key_scope(tmp_path):
    t = [0]
    store = Store(tmp_path, clock=lambda: t[0])
    data = independent()
    policy = Policy.read()
    jid = store.submit("a", "doc", data, policy, "abc")
    assert store.submit("a", "doc", data, policy, "abc") == jid
    with pytest.raises(Conflict):
        store.submit("a", "doc", b"changed", policy, "abc")
    with pytest.raises(KeyError):
        store.get("b", jid)
    stale = store.claim(jid)
    with pytest.raises(Conflict):
        store.move(stale, "VALIDATING")
    assert not store.claim(jid)
    t[0] += 181
    assert work(store, jid).Status == "COMPLETED"
    with pytest.raises(Conflict):
        store.move(stale, "FAILED")
    duplicate = store.submit("a", "doc", data, policy)
    assert "duplicate_content" in work(store, duplicate).Issues


def test_cli_folder_and_reload(tmp_path, monkeypatch):
    monkeypatch.setenv("INVOICE_HOME", str(tmp_path / "state"))
    folder = tmp_path / "docs"
    folder.mkdir()
    (folder / "random.pdf").write_bytes(Path("data/clean.pdf").read_bytes())
    (folder / "something.pdf").write_bytes(independent())
    base = [sys.executable, "-m", "invoice_engine"]
    out = tmp_path / "out"
    subprocess.run(
        [*base, "process", str(folder), "--out", str(out)], capture_output=True, check=True
    )
    assert len(list(out.glob("*.json"))) == 2
    for path in out.glob("*.json"):
        saved = json.loads(path.read_text())
        assert saved == json.loads(subprocess.check_output([*base, "get", path.stem]))
        assert saved["Status"] == "COMPLETED"
