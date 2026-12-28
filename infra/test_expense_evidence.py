"""Synthetic provider observations through the offline publication adapter."""

import json
from copy import deepcopy
from pathlib import Path

import pytest

from invoice_engine.adapters.expense import normalize
from invoice_engine.application.review import Change, Review
from invoice_engine.domain.catalog import Policy
from invoice_engine.entrypoints.cloud import process


def commit(store, owner, jid, edit):
    preview = store.review(owner, jid, edit, True)
    return store.review(owner, jid, edit, decision=preview.decision)


def val(key, text, page=1):
    return {
        "Type": {"Text": key},
        "ValueDetection": {"Text": text, "Confidence": 98},
        "PageNumber": page,
    }


def expense(with_block=False, with_conflict=False, second=False):
    fields = [
        val("VENDOR_NAME", "Review Office"),
        val("INVOICE_RECEIPT_ID", "A-1"),
        val("INVOICE_RECEIPT_DATE", "2026-09-18"),
    ]
    fields.append({**val("VENDOR_NAME", "Review Office"), "Currency": {"Code": "USD"}})
    line = [val("ITEM", "Notebooks"), val("QUANTITY", "1"), val("UNIT_PRICE", "10.00")]
    if with_conflict:
        line.append(val("UNIT_PRICE", "20.00"))

    def group(data):
        return [{"LineItems": [{"LineItemExpenseFields": data}]}]

    docs = [
        {
            "ExpenseIndex": 1,
            "SummaryFields": fields,
            "LineItemGroups": group(line),
            "Blocks": [{"BlockType": "LINE", "Text": "Notebooks 1 10.00", "Page": 1}],
        }
    ]
    if with_block:
        docs[0]["Blocks"].append(
            {"BlockType": "LINE", "Text": "Notes pad 2 5.00", "Page": 1, "Confidence": 98}
        )
    if second:
        docs.append(
            {
                "ExpenseIndex": 2,
                "SummaryFields": [],
                "LineItemGroups": group(
                    [
                        val("ITEM", "Notebooks", 2),
                        val("QUANTITY", "1", 2),
                        val("UNIT_PRICE", "20.00", 2),
                    ]
                ),
            }
        )
    return [{"JobStatus": "SUCCEEDED", "ExpenseDocuments": docs}]


def documents(payload):
    return payload[0]["ExpenseDocuments"]


def row(doc):
    return doc["LineItemGroups"][0]["LineItems"][0]["LineItemExpenseFields"]


def test_order_and_multiplicity():
    packet = expense(with_conflict=True)
    fields = row(documents(packet)[0])
    for _ in range(2):
        fields.reverse()
        doc = normalize(packet)
        assert doc.Items[0].UnitPrice is None
        assert {e.Text for e in doc.Items[0].Evidence} >= {"10.00", "20.00"}
        assert "L1.conflicting_UnitPrice" in doc.Issues
        assert {"10.00", "20.00"} <= {
            e.Text for k, e in doc.Fields.items() if k.startswith("risk.")
        }
    fields[-1 if fields[-1]["ValueDetection"]["Text"] == "20.00" else 0] = val("UNIT_PRICE", "10.0")
    assert not normalize(packet).Issues
    packet = expense()
    first = documents(packet)[0]
    first["Blocks"] *= 2
    assert "unallocated_payable_row" in normalize(packet).Issues
    group = first["LineItemGroups"][0]
    group["LineItems"] *= 2
    assert len(normalize(packet).Items) == 2 and not normalize(packet).Issues


@pytest.mark.parametrize("kind", ["ITEM", "QUANTITY", "DISCOUNT", "PRICE", "UNIT_PRICE"])
def test_conflicting_cells(kind):
    packet = expense()
    fields = row(documents(packet)[0])
    fields.extend([val(kind, "11"), val(kind, "12")])
    assert any("conflicting" in code for code in normalize(packet).Issues)


def test_continuations_and_repeats():
    packet = expense(second=True)
    first, second = documents(packet)
    assert "ambiguous_expense_group" in normalize(packet).Issues
    second["SummaryFields"] = deepcopy(first["SummaryFields"])
    for field in second["SummaryFields"]:
        field["PageNumber"] = 2
    assert len(normalize(packet).Items) == 2 and not normalize(packet).Issues
    second["SummaryFields"][1]["ValueDetection"]["Text"] = "B-77"
    doc = normalize(packet)
    assert "multiple_invoices" in doc.Issues
    assert {e.Text for e in doc.Fields.values()} >= {"A-1", "B-77"}
    packet = expense()
    packet.append(deepcopy(packet[0]))
    assert len(normalize(packet).Items) == 1 and not normalize(packet).Issues


def test_page_geometry_and_raw_money():
    packet = expense()
    doc = documents(packet)[0]
    block = doc["Blocks"][0]
    block["Confidence"] = 99
    block["Geometry"] = {"BoundingBox": {"Top": 0.6, "Left": 0.1, "Width": 0.6, "Height": 0.03}}
    for f in row(doc):
        f["ValueDetection"]["Geometry"] = {
            "BoundingBox": {"Top": 0.15, "Left": 0.1, "Width": 0.1, "Height": 0.03}
        }
    invoice = normalize(packet)
    assert "unallocated_payable_row" in invoice.Issues
    assert any(ev.Box and ev.Box[1] == 0.6 for ev in invoice.Fields.values())
    for text in ("Notebooks 2 10.00", "Extra 7.25", "Total 19.00", "Notebooks 1 10.00 25.00"):
        block["Text"] = text
        block.pop("Geometry", None)
        assert "unallocated_payable_row" in normalize(packet).Issues


class SimulatedExpense:
    def __init__(self, payload):
        self.payload = payload

    def start_expense_analysis(self, **kwargs):
        return {"JobId": "expense"}

    def get_expense_analysis(self, **kwargs):
        return self.payload[0]


class SimulatedClassification:
    def __init__(self, items):
        self.items = items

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
                            "line_id": item.LineID,
                            "category_id": "STATIONERY",
                            "evidence_ids": [item.Evidence[0].ID],
                            "reason_code": "match",
                            "short_explanation": "Printing supplies",
                        }
                        for item in self.items
                    ]
                )
            }
            stop = "end_turn"
        return {
            "stopReason": stop,
            "output": {"message": {"role": "assistant", "content": [block]}},
            "usage": {"inputTokens": 20, "outputTokens": 3},
        }


@pytest.mark.parametrize(
    ("flags", "issue"),
    [
        ({}, None),
        ({"with_block": True}, "unallocated_payable_row"),
        ({"with_conflict": True}, "L1.conflicting_UnitPrice"),
        ({"second": True}, "ambiguous_expense_group"),
    ],
)
def test_published_expense(store, monkeypatch, flags, issue):
    monkeypatch.setenv("TOPIC", "demo")
    monkeypatch.setenv("TEXTRACT_ROLE", "demo")
    raw = Path("data/clean.pdf").read_bytes()
    jid = store.submit("a", "one", raw, Policy.read())
    provider = SimulatedExpense(expense(**flags))
    process(store, {"id": jid, "generation": 1}, provider)
    process(store, {"JobTag": jid, "JobId": "expense"}, provider)
    msg = {"id": jid, "generation": int(store.read("J#" + jid)["generation"])}
    process(
        store,
        msg,
        provider,
        lambda: (SimulatedClassification(normalize(provider.payload).Items), "test", "sandbox"),
    )
    result = store.result("a", jid)
    if issue is None:
        assert result.Status == "COMPLETED" and result.InvoicePostTaxTotals == "10.50"
        assert store.read("J#" + jid, "DONE#1") and not store.read("J#" + jid, "DONE#2")
        return
    edit = Review(
        expected_version=1,
        reason="Order record checked",
        changes=[Change(field="PurchaseOrder", value="PO9")],
    )
    assert issue in result.Issues
    assert result.InvoicePostTaxTotals is None
    for r in (result, commit(store, "a", jid, edit)):
        assert r.Status == "NEEDS_REVIEW" and issue in r.Issues and r.InvoicePostTaxTotals is None
        assert not store.read("J#" + jid, "DONE#" + str(r.ResultVersion))
    assert store.result("a", jid, 1) == result


def test_raw_summaries_and_page_fragments():
    packet = expense()
    first = documents(packet)[0]
    first["SummaryFields"].append(val("TOTAL", "10.50"))
    first["Blocks"].extend(
        [
            {"BlockType": "LINE", "Text": text, "Page": 1, "Confidence": 99}
            for text in ("Total 10.50", "Date 2026-09-18", "Invoice A-1")
        ]
    )
    assert not normalize(packet).Issues
    first["Blocks"][-3]["Text"] = "Tax 10.50"
    assert "unallocated_payable_row" in normalize(packet).Issues
    packet = expense(second=True)
    first, second = documents(packet)
    del first["ExpenseIndex"], second["ExpenseIndex"]
    assert "ambiguous_expense_group" in normalize(packet).Issues


@pytest.mark.parametrize("same_fragment", [False, True])
def test_index_alone_cannot_attach_an_unidentified_page(same_fragment):
    packet = expense(second=True)
    first, second = documents(packet)
    second["ExpenseIndex"] = first["ExpenseIndex"]
    if same_fragment:
        first["LineItemGroups"].extend(second["LineItemGroups"])
        documents(packet).pop()
    doc = normalize(packet)
    assert "ambiguous_expense_group" in doc.Issues
    assert {e.Page for line in doc.Items for e in line.Evidence} == {1, 2}
    addition = deepcopy(first["SummaryFields"])
    for field in addition:
        field["PageNumber"] = 2
    (first if same_fragment else second)["SummaryFields"].extend(addition)
    assert not normalize(packet).Issues


def test_block_and_structured_fragments_share_only_the_same_group_and_page():
    packet = expense()
    first = documents(packet)[0]
    block = first.pop("Blocks")[0]
    block["Id"] = "same-observation"
    packet.append(
        {
            "JobStatus": "SUCCEEDED",
            "ExpenseDocuments": [{"ExpenseIndex": 1, "Blocks": [block, deepcopy(block)]}],
        }
    )
    assert not normalize(packet).Issues
    packet[1]["ExpenseDocuments"][0]["ExpenseIndex"] = 2
    assert "unallocated_payable_row" in normalize(packet).Issues
    packet[1]["ExpenseDocuments"][0]["ExpenseIndex"] = 1
    block["Page"] = 2
    packet[1]["ExpenseDocuments"][0]["Blocks"] = [block]
    assert "unallocated_payable_row" in normalize(packet).Issues


def test_currency_observations_keep_source_locations():
    packet = expense()
    doc = documents(packet)[0]
    conflict = val("VENDOR_NAME", "Review Office", 2)
    conflict["Currency"] = {"Code": "EUR"}
    conflict["ValueDetection"]["Geometry"] = {
        "BoundingBox": {"Top": 0.2, "Left": 0.1, "Width": 0.1, "Height": 0.03}
    }
    doc["SummaryFields"].append(conflict)
    for _ in range(2):
        doc["SummaryFields"].reverse()
        facts = normalize(packet)
        assert facts.Currency is None and "unresolved_expense_evidence" in facts.Issues
        evidence = [
            e for k, e in facts.Fields.items() if k == "Currency" or k.startswith("Currency.")
        ]
        assert {(e.Text, e.Page) for e in evidence} == {("USD", 1), ("EUR", 2)}
        assert any(e.Text == "EUR" and e.Box and e.Box[1] == 0.2 for e in evidence)
        assert {e.Text for k, e in facts.Fields.items() if k.startswith("risk.")} == {"USD", "EUR"}
