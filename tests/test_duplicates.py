"""Run the same business rules against durable local revisions."""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from invoice_engine.adapters.local import Store
from invoice_engine.application.review import Change, Review
from invoice_engine.application.worker import work
from invoice_engine.domain.catalog import Policy
from invoice_engine.domain.contracts import Evidence, Invoice, Item
from invoice_engine.domain.duplicates import Conflict


def commit(store, owner, jid, edit):
    preview = store.review(owner, jid, edit, True)
    return store.review(owner, jid, edit, decision=preview.decision)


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
    assert commit(s, "operator", jid, rev).Status == "NEEDS_REVIEW"
    with pytest.raises(Conflict):
        commit(s, "operator", jid, rev)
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
    assert commit(s, "operator", jid, ack).Status == "COMPLETED"
    with pytest.raises(Conflict):
        commit(s, "operator", jid, ack)
    with s.tx() as db:
        assert db.execute("SELECT count(*) FROM completions where job=?", (jid,)).fetchone()[0] == 1


def test_concurrent_reference_changes(tmp_path):
    s = Store(tmp_path)
    jobs = [save(s, k, ref=k, date=None) for k in ("a", "b")]

    def race(jid):
        # One contender may have seen an empty reference before the other acquired it.
        try:
            return commit(s, "operator", jid, edit("same"))
        except Conflict:
            assert s.get("operator", jid)["version"] == 1
            followup = s.review("operator", jid, edit("same"), True)
            assert "duplicate_reference" in followup.Issues
            return s.review("operator", jid, edit("same"), decision=followup.decision)

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(race, jobs))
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
        result = commit(s, "operator", jid, change)
        assert result.Status == expected
        if ref == "OTHER":
            assert s.get("operator", jid)["duplicate"] == other
            assert result.Issues == ["duplicate_reference"]
            with s.tx(False) as db:
                assert not db.execute("SELECT job FROM completions WHERE job=?", (jid,)).fetchall()
            ack = Review(expected_version=2, reason="Separate order", acknowledge=result.Issues)
            assert commit(s, "operator", jid, ack).Status == "COMPLETED"
        elif ref == "NEW":
            later = save(s, "later", ref=ref)
            assert s.get("operator", later)["duplicate"] == jid


def test_acknowledgement_cannot_preempt_an_unresolved_primary(tmp_path):
    s = Store(tmp_path)
    first = save(s, "original", date=None)
    second = save(s, "other")
    ack = Review(expected_version=1, reason="Separate order", acknowledge=["duplicate_reference"])
    assert commit(s, "operator", second, ack).Status == "NEEDS_REVIEW"
    assert commit(s, "operator", first, edit("moved")).Status == "COMPLETED"
    assert (
        commit(s, "operator", second, ack.model_copy(update={"expected_version": 2})).Status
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
            assert commit(s, "a", j, early).Issues == ["duplicate_content"]
    assert s.result("a", jobs[0]).Status == "COMPLETED"
    assert s.get("a", jobs[0])["duplicate"] is None
    for j in jobs[1:]:
        assert s.get("a", j)["duplicate"] == jobs[0]
        assert s.result("a", j).Issues == ["duplicate_content"]
    with s.tx() as db:
        assert db.execute("SELECT count(*) FROM completions").fetchone()[0] == 1


@pytest.mark.parametrize(
    "drift", ["depart", "arrive", "replace", "unrelated", "stable", "new_revision"]
)
def test_preview_tracks_only_the_matching_peer(tmp_path, drift):
    s = Store(tmp_path)
    jid = save(s, "candidate", ref="candidate", date=None)
    peer = None
    if drift != "arrive":
        peer = save(s, "peer", ref="target", date=None)
    old = s.result("operator", jid, 1)
    packet = edit("target")
    preview = s.review("operator", jid, packet, True)
    assert preview.Status == ("COMPLETED" if drift == "arrive" else "NEEDS_REVIEW")
    if drift in ("depart", "replace", "new_revision"):
        commit(s, "operator", peer, edit("target" if drift == "new_revision" else "away"))
    if drift in ("arrive", "replace", "unrelated"):
        save(s, "additional", ref="other" if drift == "unrelated" else "target", date=None)
    if drift in ("unrelated", "stable"):
        assert s.review("operator", jid, packet, decision=preview.decision).Issues == preview.Issues
        return
    before = s.get("operator", jid)
    with pytest.raises(Conflict):
        s.review("operator", jid, packet, decision=preview.decision)
    assert s.get("operator", jid) == before
    assert s.result("operator", jid) == old
    with s.tx(False) as db:
        assert db.execute("SELECT count(*) FROM completions WHERE job=?", (jid,)).fetchone()[0] == 0
    updated = s.review("operator", jid, packet, True)
    assert updated.decision != preview.decision
    assert updated.InvoicePostTaxTotals == preview.InvoicePostTaxTotals
    final = s.review("operator", jid, packet, decision=updated.decision)
    assert final.Status == updated.Status
    assert s.result("operator", jid, 1) == old
    with s.tx(False) as db:
        assert db.execute("SELECT count(*) FROM completions WHERE job=?", (jid,)).fetchone()[
            0
        ] == int(drift == "depart")


def test_preview_scope_and_changes(tmp_path):
    s = Store(tmp_path)
    a, b = [save(s, key, ref=key, date=None) for key in ("one", "two")]
    packet = edit("NEW")
    for wrong in (
        None,
        "bogus",
        s.review("operator", b, packet, True).decision,
        s.review("operator", a, edit("OTHER"), True).decision,
    ):
        with pytest.raises(Conflict):
            s.review("operator", a, packet, decision=wrong)
    assert s.get("operator", a)["version"] == 1
