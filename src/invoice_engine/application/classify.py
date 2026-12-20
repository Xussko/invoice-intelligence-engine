"""Conservative offline baseline. A tied strongest phrase requires review."""

import re

from invoice_engine.domain.catalog import Policy
from invoice_engine.domain.contracts import Invoice


def phrase(text: str) -> str:
    return " " + " ".join(re.findall(r"\w+", text.casefold())) + " "


def matches(text: str, policy: Policy) -> list[str]:
    query = phrase(text)
    ranks = {}
    for key, cat in policy.categories.items():
        if any(phrase(term) in query for term in cat.exclusions.split("|")):
            continue
        score = max(
            (len(term.split()) for term in cat.examples.split("|") if phrase(term) in query),
            default=0,
        )
        if score:
            ranks[key] = score
    return [k for k, v in ranks.items() if v == max(ranks.values())]


def offline(invoice: Invoice, policy: Policy) -> Invoice:
    items = []
    for item in invoice.Items:
        options = matches(item.Description, policy)
        key = options[0] if len(options) == 1 else None
        items.append(
            item.model_copy(
                update={
                    "TaxCategory": key,
                    "Explanation": "Matched catalog example" if key else "No unique catalog match",
                }
            )
        )
    return invoice.model_copy(update={"Items": items})
