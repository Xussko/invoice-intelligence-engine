import json
from pathlib import Path

import pytest

from invoice_engine.adapters.bedrock import ProviderError, classify, decisions, totals
from invoice_engine.adapters.document import extract
from invoice_engine.application.parse import parse
from invoice_engine.domain.catalog import Policy

doc = parse(extract(Path("data/clean.pdf").read_bytes()))
doc = doc.model_copy(update={"Items": doc.Items[:1]})
policy = Policy.read()
answer = {
    "line_id": "L1",
    "category_id": "STATIONERY",
    "reason_code": "match",
    "short_explanation": "catalog",
    "evidence_ids": [doc.Items[0].Evidence[0].ID],
}


class Fake:
    def __init__(self, outputs):
        self.outputs = iter(outputs)

    def converse(self, **kw):
        value = next(self.outputs)
        if value is None:
            raise TimeoutError
        if isinstance(value, dict):
            block = {"toolUse": value}
        else:
            block = {"text": value}
        return {
            "usage": {"inputTokens": 5, "outputTokens": 3},
            "stopReason": "tool_use" if "toolUse" in block else "end_turn",
            "output": {"message": {"role": "assistant", "content": [block]}},
        }


lookup = {"name": "search_categories", "input": {"query": "notebooks"}, "toolUseId": "t"}


def run(values, ledger):
    return classify(doc, policy, Fake(values), "test", "test", ledger, lambda c: None)


def test_lookup_repair_and_usage():
    ledger: list = []
    result = run([lookup, "bad", json.dumps([answer])], ledger)
    assert result.Items[0].TaxCategory == "STATIONERY"
    assert totals(ledger) == (15, 9)
    assert totals([{"input": None, "output": 4}]) == (None, 4)


@pytest.mark.parametrize(
    "bad",
    [
        [],
        [answer, answer],
        [dict(answer, category_id="FAKE")],
        [dict(answer, evidence_ids=["unknown"])],
        [dict(answer, rate="0")],
        [dict(answer, line_id="L3")],
    ],
)
def test_refuse_inventions(bad):
    with pytest.raises(ValueError):
        decisions([{"text": json.dumps(bad)}], doc, policy, {"STATIONERY"})


def test_invalid_actions_and_limits():
    assert "invalid_tool" in run([dict(lookup, name="write")], []).Issues
    assert "invalid_tool" in run([dict(lookup, input={"query": 3})], []).Issues
    assert "model_budget" in run([lookup] * 6, []).Issues
    assert "invalid_decision" in run(["bad", "bad"], []).Issues
    ledger: list = []
    with pytest.raises(ProviderError):
        run([None], ledger)
    assert totals(ledger) == (None, None)
