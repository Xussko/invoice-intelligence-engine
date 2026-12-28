"""Exercise durable Bedrock attempts using only synthetic data and provider doubles."""

import json
from pathlib import Path

import pytest

from invoice_engine.adapters.bedrock import LIMIT, PROMPT_VERSION, classify, totals
from invoice_engine.adapters.cloud import Cloud
from invoice_engine.adapters.local import Store, log
from invoice_engine.application import worker
from invoice_engine.domain.catalog import Policy
from invoice_engine.domain.contracts import Evidence, Invoice, Item
from invoice_engine.domain.duplicates import Conflict
from invoice_engine.entrypoints import cloud

policy = Policy.read()
invoice = Invoice(
    Vendor="Synthetic Supplies",
    InvoiceID="SYN-1",
    InvoiceDate="2026-02-17",
    Currency="USD",
    Items=[
        Item(
            LineID="L1",
            Description="Notebooks",
            Quantity="1",
            UnitPrice="10.00",
            Evidence=[Evidence(ID="e", Page=1, Text="Notebooks 1 10.00")],
        )
    ],
)
answer = {
    "line_id": "L1",
    "category_id": "STATIONERY",
    "evidence_ids": ["e"],
    "reason_code": "match",
    "short_explanation": "Catalog match",
}
lookup = {"name": "search_categories", "input": {"query": "notebooks"}, "toolUseId": "t"}


class Interrupted(BaseException):
    pass


class Provider:
    def __init__(self):
        self.outputs = iter([lookup, json.dumps([answer])])
        self.sent = 0
        self.crash = False

    def converse(self, **kwargs):
        self.sent += 1
        if self.crash:
            raise Interrupted
        response = next(self.outputs)
        lookup_call = isinstance(response, dict)
        return {
            "usage": {"inputTokens": 5, "outputTokens": 3},
            "stopReason": "tool_use" if lookup_call else "end_turn",
            "output": {
                "message": {
                    "role": "assistant",
                    "content": [{"toolUse": response} if lookup_call else {"text": response}],
                }
            },
        }


@pytest.fixture(params=["local", "cloud"])
def backend(request, tmp_path, monkeypatch):
    now = [1000]
    store: Store | Cloud
    if request.param == "local":
        store = Store(tmp_path, clock=lambda: now[0])
        monkeypatch.setattr(worker, "isolated", lambda _: [])
        monkeypatch.setattr(worker, "parse", lambda _: invoice)
    else:
        store = request.getfixturevalue("store")
        monkeypatch.setattr(cloud.time, "time", lambda: now[0])

    jid = (
        store.submit(
            "owner", "synthetic.pdf", Path("data/clean.pdf").read_bytes(), policy, mode="bedrock"
        )
        if isinstance(store, Store)
        else store.submit("owner", "synthetic.pdf", b"synthetic", policy)
    )
    provider = Provider()

    def factory():
        return provider, "model", "region"

    if isinstance(store, Store):
        monkeypatch.setattr(worker, "configured", factory)
    else:
        job = store.read("J#" + jid)
        job["extracted"] = store.blob("normalized", invoice.model_dump_json().encode())
        store.save(job, "CLASSIFYING", delay=0)

    def run():
        if isinstance(store, Store):
            return worker.work(store, jid)
        cloud.process(
            store, {"id": jid, "generation": store.read("J#" + jid)["generation"]}, None, factory
        )
        return store.result("owner", jid)

    def ledger():
        if isinstance(store, Cloud):
            return store.read("J#" + jid).get("ledger", [])
        # Reconstruct the durable history independently of the live worker.
        attempts = {}
        with store.tx(False) as db:
            for row in db.execute(
                "SELECT payload FROM events WHERE job=? AND kind IN ('MODEL_RESERVED','MODEL_RECEIPT') ORDER BY seq",
                (jid,),
            ):
                entry = json.loads(row[0])
                attempts[entry["attempt_id"]] = entry
        return list(attempts.values())

    return store, jid, provider, run, ledger, now


@pytest.mark.parametrize(
    ("boundary", "sent", "first_totals"),
    [
        ("before_send", 0, (None, None)),
        ("after_send", 1, (None, None)),
        ("after_receipt", 1, (5, 3)),
    ],
)
def test_worker_interruption(backend, monkeypatch, boundary, sent, first_totals):
    store, _, provider, run, ledger, now = backend
    meter = store.meter
    old: list[dict] = []

    def interrupt(job, call):
        meter(job, call)
        if (boundary == "before_send" and call.get("state") == "reserved") or (
            boundary == "after_receipt" and call.get("state") == "received"
        ):
            raise Interrupted
        old[:] = [dict(job), call]

    provider.crash = boundary == "after_send"
    with monkeypatch.context() as patch, pytest.raises(Interrupted):
        patch.setattr(store, "meter", interrupt)
        run()
    before = ledger()
    assert len(before) == 1 and provider.sent == sent
    assert totals(before) == first_totals
    assert before[0]["prompt"] == PROMPT_VERSION
    now[0] += 181
    provider.crash = False
    provider.outputs = iter([lookup, json.dumps([answer])])
    if old:
        with pytest.raises(Conflict):
            store.meter(*old)

    def reject_foreign_lease(job, call):
        with pytest.raises(Conflict):
            meter(dict(job, owner="another owner"), call)
        if old:
            with pytest.raises(Conflict):
                meter(old[0], call)
        meter(job, call)

    monkeypatch.setattr(store, "meter", reject_foreign_lease)
    result = run()
    assert result.Status == "COMPLETED" and result.InvoicePostTaxTotals == "10.50", result.Issues
    after = ledger()
    assert after[0] == before[0] and len({c["attempt_id"] for c in after}) == len(after) == 3
    assert provider.sent == sent + 2
    expected = (15, 9) if boundary == "after_receipt" else (None, None)
    assert totals(after) == expected
    assert (result.AIPromptTokens, result.AICompletionTokens) == expected
    assert result.usage_status == ("complete" if expected[0] is not None else "incomplete")


def test_reservation_cap_and_receipt_replay(backend, monkeypatch):
    store, _, provider, run, ledger, now = backend
    meter = store.meter
    provider.outputs = iter([lookup] * LIMIT)
    leases: list[dict] = []

    def replay(job, call):
        meter(job, call)
        leases[:] = [dict(job)]
        if call["state"] == "received":
            meter(job, call)
            if len(ledger()) == LIMIT:
                reserve = dict(call, attempt_id="extra", state="reserved", input=None, output=None)
                with pytest.raises(Conflict):
                    meter(job, reserve)
            if len(ledger()) == 2 and not interrupted[0]:
                interrupted[0] = True
                raise Interrupted

    interrupted = [False]
    monkeypatch.setattr(store, "meter", replay)
    with pytest.raises(Interrupted):
        run()
    assert provider.sent == len(ledger()) == 2
    now[0] += 181
    result = run()
    assert provider.sent == len(ledger()) == LIMIT
    assert totals(ledger()) == (30, 18) and "model_budget" in result.Issues
    stale = leases[0]
    with pytest.raises(Conflict):
        classify(invoice, policy, provider, "model", "region", [], lambda call: meter(stale, call))
    assert provider.sent == LIMIT


def test_failed_reservation_prevents_provider_send(backend, monkeypatch):
    store, _, provider, run, ledger, _ = backend

    def reject(*args):
        raise Conflict("reservation rejected")

    monkeypatch.setattr(store, "meter", reject)
    with pytest.raises(Conflict):
        run()
    assert provider.sent == 0 and not ledger()


def test_legacy_receipt_usage_is_preserved(backend):
    store, jid, provider, run, _, _ = backend
    old = {
        "request": "old",
        "input": 7,
        "output": 4,
        "model": "model",
        "region": "region",
        "prompt": PROMPT_VERSION,
    }
    if isinstance(store, Store):
        with store.tx() as db:
            log(db, jid, "MODEL_CALL", **old)
    else:
        job = store.read("J#" + jid)
        job["ledger"] = [old]
        store.save(job, "CLASSIFYING", delay=0)
    result = run()
    assert provider.sent == 2 and result.Status == "COMPLETED"
    assert (result.AIPromptTokens, result.AICompletionTokens) == (17, 10)
