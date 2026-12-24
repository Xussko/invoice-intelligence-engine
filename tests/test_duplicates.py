"""Run the same business rules against durable local revisions."""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from invoice_engine.adapters.local import Conflict, Store
from invoice_engine.application.review import Change, Review
from invoice_engine.application.worker import work
from invoice_engine.domain.catalog import Policy
from invoice_engine.domain.contracts import Evidence, Invoice, Item


def save(store, key, category="STATIONERY", ref="R-1", date="2026-08-19", owner="operator"):
    jid = store.submit(owner, key, key.encode(), Policy.read(), key)
    job = store.claim(jid)
    store.move(job, "CLASSIFYING")
    store.move(job, "VALIDATING")
    doc = Invoice(
        Vendor="Paper   Works",
        InvoiceID=ref,
        Currency="USD",
        InvoiceDate=date,
        Items=[
            Item(
                LineID="L1",
                Description="Test supply",
                Quantity="1",
                UnitPrice="19.00",
                TaxCategory=category,
                Evidence=[Evidence(ID="e", Page=1, Text="Test supply 1 19.00")],
            )
        ],
    )
    store.publish(job, doc)
    return jid


def edit(ref):
    return Review(
        expected_version=1,
        reason="Compared supplier copy",
        changes=[
            Change(field="InvoiceID", value=ref),
            Change(field="InvoiceDate", value="2026-08-19"),
        ],
    )


def test_corrected_duplicate_and_resolution(tmp_path):
    s = Store(tmp_path)
    first = save(s, "one")
    jid = save(s, "two", ref="TEMP", date=None)
    old = s.result("operator", jid)
    rev = edit("r-1")
    preview = s.review("operator", jid, rev, True)
    assert "duplicate_reference" in preview.Issues
    assert s.get("operator", jid)["duplicate"] is None
    assert s.review("operator", jid, rev).Status == "NEEDS_REVIEW"
    with pytest.raises(Conflict):
        s.review("operator", jid, rev)
    s = Store(tmp_path)
    job = s.get("operator", jid)
    assert job["duplicate"] == first
    assert json.loads(job["business"]) == ["paper works", "r-1", "usd"]
    assert s.result("operator", jid, 1) == old
    with s.tx() as db:
        assert db.execute("SELECT count(*) FROM completions").fetchone()[0] == 1
    assert s.get("operator", save(s, "three", ref="TEMP"))["duplicate"] is None
    assert s.get("other", save(s, "one", owner="other"))["duplicate"] is None
    ack = Review(
        expected_version=2, reason="Confirmed separate order", acknowledge=["duplicate_reference"]
    )
    assert s.review("operator", jid, ack).Status == "COMPLETED"
    with pytest.raises(Conflict):
        s.review("operator", jid, ack)
    with s.tx() as db:
        assert db.execute("SELECT count(*) FROM completions where job=?", (jid,)).fetchone()[0] == 1


def test_concurrent_reference_changes(tmp_path):
    s = Store(tmp_path)
    jobs = [save(s, k, ref=k, date=None) for k in ("a", "b")]
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda j: s.review("operator", j, edit("same")), jobs))
    assert sorted(r.Status for r in results) == ["COMPLETED", "NEEDS_REVIEW"]


@pytest.mark.parametrize(
    ("original", "changed", "code"),
    [
        ("ELECTRONICS", "STATIONERY", "conflicting_revision"),
        ("STATIONERY", "PACKAGING", "duplicate_reference"),
        (None, "FOOD_BASIC", "conflicting_revision"),
    ],
)
def test_calculated_change(tmp_path, original, changed, code):
    s = Store(tmp_path)
    a = save(s, "first", original)
    b = save(s, "second", changed)
    assert s.get("operator", b)["duplicate"] == a
    assert code in s.result("operator", b).Issues


@pytest.mark.parametrize("reverse", [True, False])
def test_digest_order_with_equal_timestamps(tmp_path, monkeypatch, reverse):
    s = Store(tmp_path)
    monkeypatch.setattr("invoice_engine.adapters.local.now", lambda: "2026-01-01T00:00:00+00:00")
    data = Path("data/clean.pdf").read_bytes()
    jobs = [s.submit("a", k, data, Policy.read(), k) for k in ("one", "two", "three")]
    for j in reversed(jobs) if reverse else jobs:
        work(s, j)
        assert work(s, j) is None
    assert s.result("a", jobs[0]).Status == "COMPLETED"
    assert s.get("a", jobs[0])["duplicate"] is None
    for j in jobs[1:]:
        assert s.get("a", j)["duplicate"] == jobs[0]
        assert s.result("a", j).Issues == ["duplicate_content"]
    with s.tx() as db:
        assert db.execute("SELECT count(*) FROM completions").fetchone()[0] == 1
