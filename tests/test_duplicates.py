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


def test_content_acknowledgement_cannot_cover_a_new_reference(tmp_path):
    s = Store(tmp_path)
    first = save(s, "first")
    other = save(s, "other", ref="OTHER")
    for key, ref, expected in [
        ("copy", "OTHER", "NEEDS_REVIEW"),
        ("different", "NEW", "COMPLETED"),
        ("unchanged", "R-1", "COMPLETED"),
    ]:
        jid = s.submit("operator", key, b"first", Policy.read(), key)
        job = s.claim(jid)
        s.move(job, "CLASSIFYING")
        s.move(job, "VALIDATING")
        facts = Invoice.model_validate_json(s.get("operator", first)["facts"])
        assert s.publish(job, facts).Issues == ["duplicate_content"]
        change = edit(ref).model_copy(update={"acknowledge": ["duplicate_content"]})
        assert s.review("operator", jid, change, True).Status == expected
        result = s.review("operator", jid, change)
        assert result.Status == expected
        if ref == "OTHER":
            assert s.get("operator", jid)["duplicate"] == other
            assert result.Issues == ["duplicate_reference"]
            with s.tx(False) as db:
                assert not db.execute("SELECT job FROM completions WHERE job=?", (jid,)).fetchall()
            ack = Review(expected_version=2, reason="Separate order", acknowledge=result.Issues)
            assert s.review("operator", jid, ack).Status == "COMPLETED"
        elif ref == "NEW":
            later = save(s, "later", ref=ref)
            assert s.get("operator", later)["duplicate"] == jid


def test_acknowledgement_cannot_preempt_an_unresolved_primary(tmp_path):
    s = Store(tmp_path)
    first = save(s, "original", date=None)
    second = save(s, "other")
    ack = Review(expected_version=1, reason="Separate order", acknowledge=["duplicate_reference"])
    assert s.review("operator", second, ack).Status == "NEEDS_REVIEW"
    assert s.review("operator", first, edit("moved")).Status == "COMPLETED"
    assert (
        s.review("operator", second, ack.model_copy(update={"expected_version": 2})).Status
        == "COMPLETED"
    )
    assert s.get("operator", save(s, "later"))["duplicate"] == second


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
        if reverse and j == jobs[-1]:
            early = Review(
                expected_version=1, reason="Separate order", acknowledge=["duplicate_content"]
            )
            assert s.review("a", j, early).Issues == ["duplicate_content"]
    assert s.result("a", jobs[0]).Status == "COMPLETED"
    assert s.get("a", jobs[0])["duplicate"] is None
    for j in jobs[1:]:
        assert s.get("a", j)["duplicate"] == jobs[0]
        assert s.result("a", j).Issues == ["duplicate_content"]
    with s.tx() as db:
        assert db.execute("SELECT count(*) FROM completions").fetchone()[0] == 1
