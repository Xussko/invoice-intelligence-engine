from pathlib import Path

import pytest

from invoice_engine.adapters.local import Conflict
from invoice_engine.application.review import Review
from invoice_engine.domain.catalog import Policy
from invoice_engine.domain.contracts import Evidence, Invoice, Item


def test_cloud_contract_and_large_publication(store):
    policy = Policy.read()
    data = Path("data/clean.pdf").read_bytes()
    jid = store.submit("a", "one.pdf", data, policy, "request")
    assert store.submit("a", "other.pdf", data, policy, "request") == jid
    with pytest.raises(Conflict):
        store.submit("a", "one.pdf", b"changed", policy, "request")
    assert store.source("a", jid) == data
    with pytest.raises(KeyError):
        store.source("b", jid)
    store.submit("a", "again.pdf", data, policy)
    page, cursor = store.history("a", "QUEUED", 1, None)
    assert page[0]["duplicate"] == jid and cursor
    assert store.history("a", "QUEUED", 1, cursor)[0][0]["id"] == jid
    job = store.read("J#" + jid)
    stale = dict(job)
    doc = Invoice(
        Vendor="V",
        InvoiceID="ABC",
        InvoiceDate="2026-01-01",
        Currency="USD",
        Items=[
            Item(
                LineID="L1",
                Description="Printer paper",
                Quantity="1",
                UnitPrice="10",
                Evidence=[Evidence(ID="r", Page=1, Text="x" * 410000)],
            )
        ],
    )
    store.publish(job, doc, [12, 4])
    assert len(store.result("a", jid, 1).model_dump_json()) > 400000
    with pytest.raises(Conflict):
        store.save(stale, "FAILED")
    review = Review.model_validate(
        {
            "expected_version": 1,
            "reason": "Checked SKU",
            "changes": [{"line_id": "L1", "field": "TaxCategory", "value": "STATIONERY"}],
        }
    )
    assert store.review("a", jid, review).InvoicePostTaxTotals == "10.50"
    assert store.result("a", jid).ResultVersion == 2
    assert store.read("J#" + jid, "DONE#2")["event"]["type"] == "invoice.completed.v1"
    assert store.timeline("a", jid, 0, 1)["cursor"] == 1
