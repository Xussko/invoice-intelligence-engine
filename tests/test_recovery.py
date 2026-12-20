import json
from pathlib import Path

import jsonschema

from invoice_engine.adapters.bedrock import ProviderError
from invoice_engine.adapters.local import Store
from invoice_engine.application import worker
from invoice_engine.application.consumer import consume
from invoice_engine.domain.catalog import Policy
from invoice_engine.lab.generate import render


def test_consumer_receives_only_one_effect_after_restart(tmp_path):
    store = Store(tmp_path)
    jid = store.submit("a", "a.pdf", Path("data/clean.pdf").read_bytes(), Policy.read())
    worker.work(store, jid)
    assert worker.work(Store(tmp_path), jid) is None
    with store.tx() as db:
        (event,) = db.execute("SELECT body FROM completions").fetchall()
        body = event["body"]
        schema = json.loads(Path("contracts/completion.v1.json").read_text())
        jsonschema.validate(json.loads(body), schema)
        assert consume(tmp_path / "downstream.sqlite", body)
        assert not consume(tmp_path / "downstream.sqlite", body)


def test_provider_failure_exhaustion_and_operator_recovery(tmp_path, monkeypatch):
    time = [0]
    store = Store(tmp_path, clock=lambda: time[0])
    jid = store.submit(
        "a", "doc.pdf", Path("data/clean.pdf").read_bytes(), Policy.read(), mode="bedrock"
    )

    def outage():
        raise ProviderError

    monkeypatch.setattr(worker, "configured", outage)
    for i in range(3):
        worker.work(store, jid)
        job = store.get("a", jid)
        assert job["status"] == ("FAILED" if i == 2 else "RETRY_PENDING")
        assert not store.claim()
        time[0] += 60
    assert not job["version"]
    assert store.source("a", jid) == Path("data/clean.pdf").read_bytes()
    store.retry("a", jid)
    assert store.get("a", jid)["status"] == "QUEUED"


def test_policy_snapshot_and_changed_reference(tmp_path):
    store = Store(tmp_path)
    a = Policy.read()
    b = Policy.parse(a.raw.replace(b"0.05", b"0.07"), "demo-v2")
    original = Path("data/clean.pdf").read_bytes()
    first = store.submit("a", "one", original, a)
    r1 = worker.work(store, first)
    second = store.submit("a", "two", original, b)
    r2 = worker.work(store, second)
    assert r1.InvoiceTaxTotals == "15.65" and r2.InvoiceTaxTotals == "16.15"
    assert store.get("a", second)["duplicate"] == first and store.result("a", first) == r1
    other = store.submit("a", "reissue", render(0, 42, "conflict", "native")[0], a)
    assert "conflicting_revision" in worker.work(store, other).Issues
