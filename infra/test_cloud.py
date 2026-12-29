import asyncio
import json
from pathlib import Path

import pytest
from botocore.exceptions import ClientError

from invoice_engine.adapters.cloud import pack, unpack
from invoice_engine.application.review import Review
from invoice_engine.domain.catalog import Policy
from invoice_engine.domain.contracts import Evidence, Invoice, Item
from invoice_engine.domain.duplicates import Conflict
from invoice_engine.entrypoints import cloud


def commit(store, owner, jid, edit):
    preview = store.review(owner, jid, edit, True)
    return store.review(owner, jid, edit, decision=preview.decision)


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
    assert commit(store, "a", jid, review).InvoicePostTaxTotals == "10.50"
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


def test_cloud_rekey_transaction_is_atomic(store, monkeypatch):
    old = publish(store, "held", invoice("OLD", category=None))
    jid = str(old.JobID)
    meta = store.read("J#" + jid)
    old_key = meta["business"]
    edit = reference("NEW")
    preview = store.review("a", jid, edit, True)
    assert preview.InvoiceID == "NEW"
    peer = publish(store, "peer", invoice("PEER"))
    peer_edit = reference("PEER")
    peer_preview = store.review("a", jid, peer_edit, True)
    transact = store.db.transact_write_items
    transactions = []

    def denied(**kwargs):
        transactions.append(kwargs["TransactItems"])
        raise ClientError({"Error": {"Code": "AccessDeniedException"}}, "TransactWriteItems")

    def assert_unpublished(new_key):
        assert store.read(old_key)["id"] == jid
        assert not store.read(new_key)
        assert store.read(meta["pk"]) == meta
        assert not store.read(meta["pk"], "V#2")
        assert not store.read(meta["pk"], "DONE#2")
        assert not store.read(meta["pk"], f"EV#{int(meta['generation']) + 1:09}")
        assert store.result("a", jid, 1) == old

    monkeypatch.setattr(store.db, "transact_write_items", denied)
    with pytest.raises(ClientError, match="AccessDeniedException"):
        store.review("a", jid, peer_edit, decision=peer_preview.decision)
    assert {op for step in transactions[-1] for op in step} == {"Delete", "Put", "ConditionCheck"}
    assert store.read(store.get("a", str(peer.JobID))["business"])["id"] == str(peer.JobID)
    with pytest.raises(ClientError, match="AccessDeniedException"):
        store.review("a", jid, edit, decision=preview.decision)
    steps = transactions[-1]
    delete = next(step["Delete"] for step in steps if "Delete" in step)
    assert unpack(delete["Key"]) == {"pk": old_key, "sk": "META"}
    assert delete["ConditionExpression"] == "#id = :id"
    assert unpack(delete["ExpressionAttributeValues"]) == {":id": jid}
    (new_key,) = [
        item["pk"]
        for step in steps
        if "Put" in step and (item := unpack(step["Put"]["Item"]))["pk"].startswith("B#")
    ]
    assert_unpublished(new_key)

    def stale_claim(**kwargs):
        # Fail the old-claim ownership predicate inside the real Moto transaction.
        store.db.put_item(
            TableName=store.table, Item=pack({"pk": old_key, "sk": "META", "id": "peer"})
        )
        try:
            return transact(**kwargs)
        finally:
            store.db.put_item(
                TableName=store.table, Item=pack({"pk": old_key, "sk": "META", "id": jid})
            )

    monkeypatch.setattr(store.db, "transact_write_items", stale_claim)
    with pytest.raises(Conflict):
        store.review("a", jid, edit, decision=preview.decision)
    assert_unpublished(new_key)

    monkeypatch.setattr(store.db, "transact_write_items", transact)
    assert commit(store, "a", jid, edit).InvoiceID == "NEW"
    assert not store.read(old_key)
    assert store.read(new_key)["id"] == jid
    assert store.read(meta["pk"])["summary"]["InvoiceID"] == "NEW"
    assert store.result("a", jid, 1) == old
    assert store.result("a", jid, 2).InvoiceID == "NEW"
    with pytest.raises(Conflict):
        store.review("a", jid, edit, decision=preview.decision)


def test_cloud_status_history_skips_stale_and_foreign_hits(store, monkeypatch):
    valid = publish(store, "valid", invoice("VALID", category=None))
    stale = publish(store, "stale", invoice("STALE", category=None))
    stale_id = str(stale.JobID)
    stale_meta = store.get("a", stale_id)
    foreign = publish(store, "foreign", invoice("FOREIGN", category=None), owner="b")
    with pytest.raises(KeyError):
        store.get("a", str(foreign.JobID))
    edit = Review.model_validate(
        {
            "expected_version": 1,
            "reason": "Checked SKU",
            "changes": [{"line_id": "L1", "field": "TaxCategory", "value": "STATIONERY"}],
        }
    )
    assert commit(store, "a", stale_id, edit).Status == "COMPLETED"
    query = store.db.query
    last_key = pack({k: stale_meta[k] for k in ("pk", "sk", "sort", "scope_status")})

    def lagged_query(**kwargs):
        if ":before" not in kwargs["ExpressionAttributeValues"]:
            return {
                "Items": [pack({"id": str(foreign.JobID)}), pack({"id": stale_id})],
                "LastEvaluatedKey": last_key,
            }
        assert unpack(kwargs["ExpressionAttributeValues"])[":before"] == stale_meta["sort"]
        return query(**kwargs)

    with monkeypatch.context() as lag:
        lag.setattr(store.db, "query", lagged_query)
        rows, cursor = store.history("a", "NEEDS_REVIEW", 2, None)
        assert rows == []
        assert cursor == stale_meta["sort"].split("#", 1)
        rows, cursor = store.history("a", "NEEDS_REVIEW", 2, cursor)
        assert [(row["id"], row["status"]) for row in rows] == [(str(valid.JobID), "NEEDS_REVIEW")]
        assert cursor is None
    rows, _ = store.history("a", "COMPLETED", 2, None)
    assert [row["id"] for row in rows] == [stale_id]


@pytest.mark.allow_hosts(["127.0.0.1", "::1"])
def test_gateway_history_envelope_and_cursors(store, monkeypatch):
    def accept(ref, size):
        doc = invoice(ref, category="STATIONERY").model_copy(
            update={
                "Vendor": "Review Office",
                "InvoiceDate": "2026-09-18",
                "Items": [
                    Item(
                        LineID="L1",
                        Description="Notebooks",
                        Quantity="1",
                        UnitPrice="10.00",
                        TaxCategory="STATIONERY",
                        Evidence=[Evidence(ID="A", Page=1, Text="E" * size)],
                    )
                ],
            }
        )
        return str(publish(store, ref + ".pdf", doc, owner="owner").JobID)

    def fetch(path="/v1/invoices", query="limit=50"):
        envelope = cloud.http(
            {
                "version": "2.0",
                "rawPath": path,
                "rawQueryString": query,
                "headers": {},
                "requestContext": {
                    "http": {"method": "GET", "path": path, "sourceIp": "127.0.0.1"},
                    "authorizer": {"jwt": {"claims": {"sub": "owner", "token_use": "access"}}},
                },
            },
            None,
        )
        assert envelope["statusCode"] == 200
        return json.loads(envelope["body"]), len(json.dumps(envelope).encode())

    monkeypatch.setenv("ORIGIN", "https://example.invalid")
    monkeypatch.setattr(cloud, "backend", lambda: store)
    ids = [accept(f"LOAD-{i}", 410000) for i in range(16)]
    control = accept("CONTROL", 20)
    ids.append(control)
    result = store.result
    loads = []

    def track_result(owner, jid, version=None):
        loads.append((owner, jid, version))
        return result(owner, jid, version)

    monkeypatch.setattr(store, "result", track_result)
    with asyncio.Runner() as runner:
        runner.get_loop()
        first, size17 = fetch()
        assert {row["job_id"] for row in first["items"]} == set(ids)
        assert first["cursor"] is None
        assert first["items"][0]["result"] == {
            "Vendor": "Review Office",
            "InvoiceID": "CONTROL",
            "Currency": "USD",
            "InvoicePostTaxTotals": "10.50",
            "Issues": [],
        }
        ids.extend(accept(f"LOAD-{i}", 410000) for i in range(17, 50))
        full, size50 = fetch()
        print(f"Serialized Lambda envelopes: 17={size17} bytes, 50={size50} bytes")
        assert size17 < 20000 and size50 < 50000
        assert [row["job_id"] for row in full["items"]] == ids[::-1]
        assert loads == []

        # A legacy META is projected from its pinned result. No revision is rewritten.
        store.db.update_item(
            TableName=store.table,
            Key=pack({"pk": "J#" + control, "sk": "META"}),
            UpdateExpression="REMOVE summary",
        )
        extra = accept("OVERFLOW", 20)
        page, _ = fetch()
        assert len(page["items"]) == 50 and page["cursor"]
        tail, _ = fetch(query="limit=50&cursor=" + page["cursor"])
        assert [row["job_id"] for row in page["items"] + tail["items"]] == [extra, *ids[::-1]]
        assert tail["cursor"] is None
        assert loads == [("owner", control, 1)]
        assert (
            next(row["result"] for row in page["items"] if row["job_id"] == control)
            == (first["items"][0]["result"])
        )
        download, _ = fetch(f"/v1/invoices/{ids[0]}/result", "version=1")
        assert download == result("owner", ids[0], 1).model_dump(mode="json")
        assert len(download["InvoiceLineItems"][0]["Evidence"][0]["Text"]) == 410000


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
    assert commit(store, "a", jid, edit).Issues == ["duplicate_reference"]
    assert store.get("a", jid)["duplicate"] == str(first.JobID)
    assert not store.read("J#" + jid, "DONE#2")
    with pytest.raises(Conflict):
        store.publish(stale, invoice("TEMP"), [0, 0])
    assert publish(store, "three", invoice("TEMP")).Status == "COMPLETED"
    assert publish(store, "other", invoice(), owner="b").Status == "COMPLETED"
    ack = Review(
        expected_version=2, reason="Verified separate orders", acknowledge=["duplicate_reference"]
    )
    assert commit(store, "a", jid, ack).Status == "COMPLETED"
    with pytest.raises(Conflict):
        commit(store, "a", jid, ack)
    assert store.read("J#" + jid, "DONE#3") and store.result("a", jid, 1) == temp


def test_cloud_content_order_and_calculated_amounts(store):
    data = b"identical bytes"
    a, b = [store.submit("a", key, data, Policy.read(), key) for key in ("old", "new")]
    second = store.publish(store.read("J#" + b), invoice(), [0, 0])
    assert second.Issues == ["duplicate_content"] and store.get("a", b)["duplicate"] == a
    early = Review(expected_version=1, reason="Separate order", acknowledge=["duplicate_content"])
    assert commit(store, "a", b, early).Issues == ["duplicate_content"]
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
    assert commit(store, "a", jid, change).Issues == ["duplicate_reference"]
    assert store.get("a", jid)["duplicate"] == str(other.JobID)
    assert not store.read("J#" + jid, "DONE#2")
    ack = Review(expected_version=2, reason="Separate order", acknowledge=["duplicate_reference"])
    assert commit(store, "a", jid, ack).Status == "COMPLETED"


def reference(ref):
    return Review.model_validate(
        {
            "expected_version": 1,
            "reason": "Checked supplier",
            "changes": [
                {"field": "InvoiceID", "value": ref},
                {"field": "InvoiceDate", "value": "2026-08-19"},
            ],
        }
    )


@pytest.mark.parametrize("phase", ["before", "during"])
@pytest.mark.parametrize("drift", ["depart", "arrive", "replace", "unrelated", "stable"])
def test_cloud_decision_and_publication_fence(store, monkeypatch, phase, drift):
    candidate = publish(store, "candidate", invoice("candidate", date=None))
    jid = str(candidate.JobID)
    if drift != "arrive":
        peer = str(publish(store, "peer", invoice("target", date=None)).JobID)
    packet = reference("target")
    proposal = store.review("a", jid, packet, True)
    assert proposal.Status == ("COMPLETED" if drift == "arrive" else "NEEDS_REVIEW")
    meta = store.read("J#" + jid)

    def interleave():
        if drift in ("replace", "depart"):
            commit(store, "a", peer, reference("away"))
        if drift in ("arrive", "replace", "unrelated"):
            publish(
                store, "extra", invoice("other" if drift == "unrelated" else "target", date=None)
            )

    if phase == "before":
        interleave()
    else:
        transact = store.db.transact_write_items

        def race(**kwargs):
            monkeypatch.setattr(store.db, "transact_write_items", transact)
            interleave()
            return transact(**kwargs)

        monkeypatch.setattr(store.db, "transact_write_items", race)

    if drift in ("unrelated", "stable"):
        assert store.review("a", jid, packet, decision=proposal.decision).Issues == proposal.Issues
        return
    with pytest.raises(Conflict):
        store.review("a", jid, packet, decision=proposal.decision)
    assert store.read("J#" + jid) == meta
    assert store.result("a", jid) == candidate
    assert not store.read("J#" + jid, "V#2") and not store.read("J#" + jid, "DONE#2")
    latest = store.review("a", jid, packet, True)
    assert latest.decision != proposal.decision
    assert latest.InvoicePostTaxTotals == proposal.InvoicePostTaxTotals
    assert store.review("a", jid, packet, decision=latest.decision).Status == latest.Status
    assert bool(store.read("J#" + jid, "DONE#2")) == (drift == "depart")
    assert store.result("a", jid, 1) == candidate
    with pytest.raises(Conflict):
        store.review("a", jid, packet, decision=latest.decision)


def test_original_publication_during_acknowledgement(store, monkeypatch):
    data = b"pending original"
    first, copy_id = [store.submit("a", k, data, Policy.read(), k) for k in ("first", "copy")]
    old = store.publish(store.read("J#" + copy_id), invoice(), [0, 0])
    packet = Review(expected_version=1, reason="Separate orders", acknowledge=["duplicate_content"])
    seen = store.review("a", copy_id, packet, True)
    assert seen.Issues == ["duplicate_content"]
    transact = store.db.transact_write_items

    def publish_first(**kwargs):
        monkeypatch.setattr(store.db, "transact_write_items", transact)
        store.publish(store.read("J#" + first), invoice(), [0, 0])
        return transact(**kwargs)

    monkeypatch.setattr(store.db, "transact_write_items", publish_first)
    with pytest.raises(Conflict):
        store.review("a", copy_id, packet, decision=seen.decision)
    assert store.result("a", copy_id) == old and not store.read("J#" + copy_id, "DONE#2")
    assert commit(store, "a", copy_id, packet).Status == "COMPLETED"
    assert store.read("J#" + copy_id, "DONE#2")


def test_foreign_completed_record_is_private(store):
    row = publish(store, "owner-check", invoice())
    jid = str(row.JobID)
    for read in (
        lambda: store.get("other", jid),
        lambda: store.result("other", jid, 1),
        lambda: store.timeline("other", jid, 0, 10),
        lambda: store.source("other", jid),
        lambda: store.retry("other", jid),
        lambda: store.review("other", jid, reference("another"), True),
        lambda: store.review("other", jid, reference("another")),
    ):
        with pytest.raises(KeyError):
            read()
    assert store.history("other", None, 20, None)[0] == []
    assert store.result("a", jid, 1) == row
