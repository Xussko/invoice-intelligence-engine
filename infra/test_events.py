import base64
import json
from pathlib import Path

import pytest

from invoice_engine.adapters.bedrock import ProviderError
from invoice_engine.domain.catalog import Policy
from invoice_engine.entrypoints.cloud import http, process


def field(key, text):
    return {
        "Type": {"Text": key},
        "ValueDetection": {"Text": text, "Confidence": 97},
        "Currency": {"Code": "USD"},
        "PageNumber": 1,
    }


class Expense:
    def start_expense_analysis(self, **kw):
        assert len(kw["ClientRequestToken"]) == 64
        return {"JobId": "expense"}

    def get_expense_analysis(self, **kw):
        if "NextToken" not in kw:
            return {
                "JobStatus": "SUCCEEDED",
                "ExpenseDocuments": [
                    {
                        "SummaryFields": [
                            field("VENDOR_NAME", "Haven"),
                            field("INVOICE_RECEIPT_ID", "A"),
                            field("INVOICE_RECEIPT_DATE", "2026-02-17"),
                        ]
                    }
                ],
                "NextToken": "more",
            }
        return {
            "JobStatus": "SUCCEEDED",
            "ExpenseDocuments": [
                {
                    "LineItemGroups": [
                        {
                            "LineItems": [
                                {
                                    "LineItemExpenseFields": [
                                        field("ITEM", "Printer paper"),
                                        field("UNIT_PRICE", "10"),
                                        field("QUANTITY", "1"),
                                    ]
                                }
                            ]
                        }
                    ]
                }
            ],
        }


def test_callback_fencing(store, monkeypatch):
    monkeypatch.setenv("TOPIC", "demo")
    monkeypatch.setenv("TEXTRACT_ROLE", "demo")
    jid = store.submit("a", "one", Path("data/clean.pdf").read_bytes(), Policy.read())

    def fire(msg):
        process(store, msg, Expense())

    notice = {"JobTag": jid, "JobId": "expense"}
    with pytest.raises(RuntimeError):
        fire(notice)
    fire({"id": jid, "generation": 1})
    fire({"id": jid, "generation": 1})
    fire({**notice, "JobId": "late"})
    assert not store.read("J#" + jid).get("extracted")
    fire(notice)
    fire(notice)
    job = store.read("J#" + jid)
    assert b"Printer paper" in store.blob(job["extracted"])

    def outage():
        raise ProviderError

    process(store, {"id": jid, "generation": int(job["generation"])}, Expense(), outage)
    assert store.read("J#" + jid)["status"] == "RETRY_PENDING"


def test_gateway_form_bytes(store, monkeypatch):
    import asyncio

    asyncio.set_event_loop(asyncio.new_event_loop())
    monkeypatch.setattr("invoice_engine.entrypoints.cloud.backend", lambda: store)
    monkeypatch.setenv("ORIGIN", "https://example.org")
    raw = Path("data/clean.pdf").read_bytes()
    form = (
        b'--AP\r\nContent-Disposition: form-data; name="file"; filename="test.pdf"\r\nContent-Type: application/pdf\r\n\r\n'
        + raw
        + b"\r\n--AP--\r\n"
    )
    ctx = {
        "http": {"method": "POST", "path": "/v1/invoices", "sourceIp": "127.0.0.1"},
        "authorizer": {"jwt": {"claims": {"sub": "a", "token_use": "access"}}},
    }
    event = {
        "version": "2.0",
        "rawPath": "/v1/invoices",
        "rawQueryString": "",
        "headers": {
            "content-type": "multipart/form-data; boundary=AP",
            "content-length": str(len(form)),
        },
        "requestContext": ctx,
        "isBase64Encoded": True,
        "body": base64.b64encode(form).decode(),
    }
    result = http(event, None)
    assert result["statusCode"] == 202
    assert store.source("a", json.loads(result["body"])["job_id"]) == raw
    del ctx["authorizer"]
    assert http(event, None)["statusCode"] == 401


test_gateway_form_bytes = pytest.mark.allow_hosts(["127.0.0.1", "::1"])(test_gateway_form_bytes)
