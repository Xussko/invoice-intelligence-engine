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


def invoice(ref="INV", category="ELECTRONICS", date="2026-08-19"):
    return Invoice(
        Vendor="Paper  Works",
        InvoiceID=ref,
        InvoiceDate=date,
        Currency="USD",
        Items=[
            Item(
                LineID="L1",
                Description="Supply",
                Quantity="1",
                UnitPrice="19.00",
                TaxCategory=category,
                Evidence=[Evidence(ID="r", Page=1, Text="Supply 1 19.00")],
            )
        ],
    )


def publish(store, key, doc, owner="a"):
    jid = store.submit(owner, key, key.encode(), Policy.read(), key)
    return store.publish(store.read("J#" + jid), doc, [0, 0])


def test_cloud_rekeys_review_and_fences_stale_writes(store):
    first = publish(store, "one", invoice())
    temp = publish(store, "two", invoice("TEMP", date=None))
    jid = str(temp.JobID)
    edit = Review.model_validate(
        {
            "expected_version": 1,
            "reason": "Confirmed against order",
            "changes": [
                {"field": "InvoiceID", "value": " inv "},
                {"field": "Vendor", "value": "paper works"},
                {"field": "InvoiceDate", "value": "2026-08-19"},
            ],
        }
    )
    assert store.review("a", jid, edit, True).Issues == ["duplicate_reference"]
    assert store.result("a", jid) == temp
    stale = store.read("J#" + jid)
    assert store.review("a", jid, edit).Issues == ["duplicate_reference"]
    assert store.get("a", jid)["duplicate"] == str(first.JobID)
    assert not store.read("J#" + jid, "DONE#2")
    with pytest.raises(Conflict):
        store.publish(stale, invoice("TEMP"), [0, 0])
    assert publish(store, "three", invoice("TEMP")).Status == "COMPLETED"
    assert publish(store, "other", invoice(), owner="b").Status == "COMPLETED"
    ack = Review(
        expected_version=2, reason="Verified separate orders", acknowledge=["duplicate_reference"]
    )
    assert store.review("a", jid, ack).Status == "COMPLETED"
    with pytest.raises(Conflict):
        store.review("a", jid, ack)
    assert store.read("J#" + jid, "DONE#3") and store.result("a", jid, 1) == temp


def test_cloud_content_order_and_calculated_amounts(store):
    data = b"identical bytes"
    a, b = [store.submit("a", key, data, Policy.read(), key) for key in ("old", "new")]
    second = store.publish(store.read("J#" + b), invoice(), [0, 0])
    assert second.Issues == ["duplicate_content"] and store.get("a", b)["duplicate"] == a
    early = Review(expected_version=1, reason="Separate order", acknowledge=["duplicate_content"])
    assert store.review("a", b, early).Issues == ["duplicate_content"]
    assert not store.read("J#" + b, "DONE#2")
    first = store.publish(store.read("J#" + a), invoice(), [0, 0])
    assert first.Status == "COMPLETED" and not store.get("a", a)["duplicate"]
    assert publish(store, "same", invoice()).Issues == ["duplicate_reference"]
    changed = publish(store, "different", invoice(category="STATIONERY"))
    assert (first.InvoicePostTaxTotals, changed.InvoicePostTaxTotals) == ("22.42", "19.95")
    assert changed.Issues == ["conflicting_revision"]
    publish(store, "unknown", invoice("other", None))
    assert publish(store, "zero", invoice("other", "FOOD_BASIC")).Issues == ["conflicting_revision"]


def test_cloud_exact_copy_corrected_to_another_reference(store):
    first = publish(store, "first", invoice())
    other = publish(store, "other", invoice("OTHER"))
    jid = store.submit("a", "copy", b"first", Policy.read(), "copy")
    assert store.publish(store.read("J#" + jid), invoice(), [0, 0]).Issues == ["duplicate_content"]
    change = Review.model_validate(
        {
            "expected_version": 1,
            "reason": "Matched separate order",
            "changes": [{"field": "InvoiceID", "value": "OTHER"}],
            "acknowledge": ["duplicate_content"],
        }
    )
    assert store.review("a", jid, change, True).Issues == ["duplicate_reference"]
    assert store.get("a", jid)["duplicate"] == str(first.JobID)
    assert store.review("a", jid, change).Issues == ["duplicate_reference"]
    assert store.get("a", jid)["duplicate"] == str(other.JobID)
    assert not store.read("J#" + jid, "DONE#2")
    ack = Review(expected_version=2, reason="Separate order", acknowledge=["duplicate_reference"])
    assert store.review("a", jid, ack).Status == "COMPLETED"
