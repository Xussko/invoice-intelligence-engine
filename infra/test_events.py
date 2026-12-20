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


@pytest.fixture
def gateway_loop():
    import asyncio

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        yield loop
    finally:
        loop.run_until_complete(loop.shutdown_asyncgens())
        loop.run_until_complete(loop.shutdown_default_executor())
        loop.close()
        asyncio.set_event_loop(None)


def test_gateway_form_bytes(store, monkeypatch, gateway_loop):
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


def test_end_to_end_cloud_recovery_and_duplicate_delivery(store, monkeypatch, capsys):
    from unittest.mock import Mock

    from invoice_engine.adapters.cloud import pack
    from invoice_engine.entrypoints.cloud import dispatch

    class Converse:
        def converse(self, **params):
            if len(params["messages"]) == 1:
                block: dict = {
                    "toolUse": {
                        "toolUseId": "t",
                        "name": "search_categories",
                        "input": {"query": "paper"},
                    }
                }
                stop = "tool_use"
            else:
                block = {
                    "text": json.dumps(
                        [
                            {
                                "line_id": "L1",
                                "category_id": "STATIONERY",
                                "evidence_ids": ["T4"],
                                "reason_code": "match",
                                "short_explanation": "Printing supplies",
                            }
                        ]
                    )
                }
                stop = "end_turn"
            return {
                "stopReason": stop,
                "output": {"message": {"role": "assistant", "content": [block]}},
                "usage": {"inputTokens": 20, "outputTokens": 3},
            }

    monkeypatch.setenv("TOPIC", "demo")
    monkeypatch.setenv("TEXTRACT_ROLE", "demo")
    monkeypatch.setenv("QUEUE", "demo")
    queue = Mock()
    monkeypatch.setattr("invoice_engine.entrypoints.cloud.client", lambda _: queue)
    monkeypatch.setattr("invoice_engine.entrypoints.cloud.backend", lambda: store)
    jid = store.submit("a", "one", Path("data/clean.pdf").read_bytes(), Policy.read())
    event = {
        "Records": [
            {"eventName": "INSERT", "dynamodb": {"NewImage": pack(store.read("J#" + jid, "OUT#1"))}}
        ]
    }
    queue.send_message.side_effect = TimeoutError
    with pytest.raises(TimeoutError):
        dispatch(event, None)
    queue.send_message.side_effect = None
    dispatch({}, None)
    first = json.loads(queue.send_message.call_args.kwargs["MessageBody"])
    assert first == {"id": jid, "generation": 1}
    dispatch(event, None)
    process(store, first, Expense())
    process(store, first, Expense())
    process(store, {"JobTag": jid, "JobId": "expense"}, Expense())
    msg = {"id": jid, "generation": int(store.read("J#" + jid)["generation"])}
    for _ in range(2):
        process(store, msg, Expense(), lambda: (Converse(), "test", "sandbox"))
    result = store.result("a", jid)
    assert result.ResultVersion == 1 and result.InvoicePostTaxTotals == "10.50"
    assert result.AIPromptTokens == 40 and result.AICompletionTokens == 6
    assert store.read("J#" + jid, "DONE#1") and not store.read("J#" + jid, "DONE#2")
    logs = capsys.readouterr().out
    assert "InputTokens" in logs and "Printer paper" not in logs and "one.pdf" not in logs
