import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from invoice_engine.adapters.local import Store
from invoice_engine.application.worker import work
from invoice_engine.domain.catalog import Policy
from invoice_engine.entrypoints.api import ROOT, app_for
from invoice_engine.lab.generate import render

# Windows ProactorEventLoop builds its internal socket pair over loopback.
pytestmark = pytest.mark.allow_hosts(["127.0.0.1", "::1"])
clean = Path("data/clean.pdf").read_bytes()


@pytest.fixture
def system(tmp_path):
    s = Store(tmp_path)
    return s, TestClient(app_for(s, local=True))


def post(c, data=clean, key="one"):
    return c.post(
        ROOT,
        files={"file": ("outside.pdf", data, "application/pdf")},
        headers={"Idempotency-Key": key},
    )


def test_request_keys_scope_and_pagination(system):
    store, c = system
    a = post(c)
    assert a.status_code == 202
    url = a.headers["location"]
    assert c.get(url + "/source").content == clean
    assert c.get(url + "/result").status_code == 409
    assert post(c).json() == a.json()
    assert post(c, clean + b" ").status_code == 409
    b = post(c, key="two")
    assert b.json() != a.json()
    store.submit("other", "clean.pdf", clean, Policy.read(), "one")
    foreign = store.history("other", None, 1, None)[0][0]["id"]
    for suffix in ("", "/source", "/result", "/events", "/preview"):
        assert c.get(ROOT + "/" + foreign + suffix).status_code == 404
    page = c.get(ROOT, params={"limit": 1}).json()
    assert page["items"][0]["job_id"] == b.json()["job_id"]
    assert len(c.get(ROOT, params={"cursor": page["cursor"]}).json()["items"]) == 1
    assert c.get(ROOT + "?cursor=wrong").status_code == 400
    assert TestClient(app_for(store)).get(url).status_code == 401
    assert c.get(url, headers={"Origin": "https://example.org"}).status_code == 403


def test_preview_recompute_and_audit(system):
    s, c = system
    a = post(c, render(1, 42, "ambiguous", "native")[0])
    url = a.headers["location"]
    r = work(s, a.json()["job_id"])
    assert r.InvoicePostTaxTotals is None
    preview = c.get(url + "/preview", headers={"Origin": "http://127.0.0.1:3000"})
    assert preview.content.startswith(bytes.fromhex("ffd8"))
    assert preview.headers["X-Pages"] == "1"
    assert "X-Pages" in preview.headers["Access-Control-Expose-Headers"]
    body = {
        "expected_version": 1,
        "reason": "Matched purchase record",
        "changes": [{"field": "TaxCategory", "line_id": "L1", "value": "STATIONERY"}],
    }
    route = url + "/reviews"
    assert c.post(route, json={**body, "reason": ""}).status_code == 422
    assert (
        c.post(
            route,
            json={**body, "changes": [{"field": "TaxCategory", "line_id": "L1", "value": "FAKE"}]},
        ).status_code
        == 422
    )
    proposal = c.post(
        route + "?preview=true", json=body, headers={"Origin": "http://127.0.0.1:3000"}
    )
    assert c.post(route, json=body).status_code == 409
    assert "Review-Decision" in proposal.headers["Access-Control-Expose-Headers"]
    headers = {"Review-Decision": proposal.headers["Review-Decision"]}
    assert (
        c.post(route, json={**body, "reason": "Different audit note"}, headers=headers).status_code
        == 409
    )
    calc = proposal.json()
    assert calc["InvoicePostTaxTotals"] is not None
    assert c.get(url).json()["version"] == 1
    result = c.post(route, json=body, headers=headers).json()
    assert result["ResultVersion"] == 2
    assert c.post(route, json=body).status_code == 409
    assert c.get(url + "/result?version=1").json() == json.loads(r.model_dump_json())
    assert c.get(url + "/result").json() == result
    row = c.get(ROOT, params={"status": result["Status"]}).json()["items"][0]
    assert row["version"] == 2
    assert row["result"]["InvoicePostTaxTotals"] == result["InvoicePostTaxTotals"]
    assert row["result"]["Issues"] == result["Issues"][:1]
    assert "Matched purchase record" in c.get(url + "/events").text
    assert c.get(url + "/events?limit=1").json()["cursor"]


def test_history_projects_legacy_sqlite_revisions(system, monkeypatch):
    store, c = system
    jid = post(c).json()["job_id"]
    original = work(store, jid)
    pinned = c.get(f"{ROOT}/{jid}/result?version=1").content
    with store.tx() as db:
        db.execute("ALTER TABLE jobs DROP COLUMN summary")
        db.execute("PRAGMA user_version=1")
    legacy = Store(store.root)
    client = TestClient(app_for(legacy, local=True))

    def unexpected(*args):
        pytest.fail("The inbox loaded a full revision")

    with monkeypatch.context() as patch:
        patch.setattr(legacy, "result", unexpected)
        page = client.get(ROOT, params={"status": "COMPLETED"})
        assert page.status_code == 200
        (row,) = page.json()["items"]
        assert row["job_id"] == jid and row["version"] == 1 and row["retry_after"] is None
        assert row["result"] == {
            "Vendor": original.Vendor,
            "InvoiceID": original.InvoiceID,
            "Currency": original.Currency,
            "InvoicePostTaxTotals": "126.95",
            "Issues": [],
        }
    assert client.get(f"{ROOT}/{jid}/result?version=1").content == pinned


def test_invalid_intake(system):
    s, c = system
    assert post(c, b"text").status_code == 415
    assert post(c, b"x" * 3200000).status_code == 413
    a = post(c, b"%PDF-broken")
    work(s, a.json()["job_id"])
    url = a.headers["location"]
    assert c.get(url).json()["error"] == "invalid_document"
    assert c.post(url + "/retry").status_code == 409


def test_crash_exhaustion_and_replay(system):
    store, c = system
    t = [1]
    store.clock = lambda: t[0]
    url = post(c).headers["location"]
    for _ in range(3):
        assert store.claim()
        t[0] += 181
    assert store.claim() is None
    assert c.get(url).json()["can_retry"]
    for _ in range(2):
        assert c.post(url + "/retry").status_code == 202
    assert work(store).Status == "COMPLETED"
    assert c.get(url).json()["attempt"] == 4
