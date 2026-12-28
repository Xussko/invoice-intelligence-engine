"""Normalize asynchronous Textract pages without trusting provider arithmetic."""

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from invoice_engine.application.parse import financial_issues, number, parse_date, printed_value
from invoice_engine.domain.contracts import Evidence, Invoice, Item

SUMMARY = {
    "VENDOR_NAME": "Vendor",
    "INVOICE_RECEIPT_ID": "InvoiceID",
    "INVOICE_RECEIPT_DATE": "InvoiceDate",
    "PO_NUMBER": "PurchaseOrder",
    "SUBTOTAL": "subtotal",
    "TAX": "tax",
    "TOTAL": "total",
}
LINES = {
    "ITEM": "Description",
    "QUANTITY": "Quantity",
    "UNIT_PRICE": "UnitPrice",
    "PRICE": "PrintedAmount",
    "PRODUCT_CODE": "SKU",
    "UNIT": "Unit",
    "DISCOUNT": "Discount",
}


def pages(client, job_id):
    args = {"JobId": job_id}
    for _ in range(100):
        response = client.get_expense_analysis(**args)
        yield response
        if not response.get("NextToken"):
            return
        args["NextToken"] = response["NextToken"]
    raise ValueError("Pagination limit")


AMOUNTS = {"Quantity", "UnitPrice", "Discount", "PrintedAmount"}
TOKEN = re.compile(r"(?<!\w)\d+(?:[.,]\d+)*(?!\w)")
MONEY = re.compile(r"[$€£]\s*\d|\b(?:USD|EUR|GBP)\s*\d|\d+[.,]\d\d\b", re.IGNORECASE)


def cell(name, text):
    if name in AMOUNTS:
        value = number(text, name in ("Discount", "PrintedAmount"))
        return Decimal(value) if value is not None else None
    return None if text == "[missing]" else text


def line_item(row, line_id, evidence, fields, issues):
    # Consensus is per cell. Neither provider order nor confidence is a tie breaker.
    observations = defaultdict(list)
    data: dict = {
        "Description": "",
        "Quantity": None,
        "UnitPrice": None,
        "Evidence": [],
        "Extra": {},
    }
    for f in row.get("LineItemExpenseFields", []):
        ev = evidence(f)
        data["Evidence"].append(ev)
        name = f["Type"]["Text"]
        if name in LINES:
            key = LINES[name]
            observations[key].append(ev)
        else:
            data["Extra"][name] = ev.Text
    for key, sources in observations.items():
        observed = {cell(key, ev.Text) for ev in sources}
        if len(observed) > 1:
            fields.update({"risk." + ev.ID: ev for ev in sources})
            issues.append(f"{line_id}.conflicting_{key}")
            data[key] = "" if key == "Description" else None
            issues.append("unresolved_expense_evidence")
        else:
            value = next(iter(observed))
            data[key] = (
                format(value, "f")
                if isinstance(value, Decimal)
                else (value or "" if key == "Description" else value)
            )
    return Item(LineID=line_id, **data)


def same_position(raw, observations):
    nearby = [e for e in observations if e.Page == raw.Page]
    if not nearby:
        return False
    boxes = [e.Box for e in nearby if e.Box]
    if not raw.Box or not boxes:
        return True
    x, y, r, b = raw.Box
    return any(
        min(b, bottom) > max(y, top) and min(r, right) > max(x, left)
        for left, top, right, bottom in boxes
    )


def numbers(text):
    return Counter(Decimal(n) for token in TOKEN.findall(text) if (n := number(token)) is not None)


def covered(raw, item):
    """Consume one physical row, including its numeric multiplicity."""
    if not same_position(raw, item.Evidence):
        return False
    text = " ".join(raw.Text.casefold().split())
    description = " ".join(item.Description.casefold().split())
    if (
        not description
        or not re.search(r"(?<!\w)" + re.escape(description) + r"(?!\w)", text)
        or item.Quantity is None
        or item.UnitPrice is None
    ):
        return False
    rest = text.replace(description, "", 1)
    if item.SKU:
        rest = rest.replace(item.SKU.casefold(), "", 1)
    if re.search(r"[-−(]\s*[$€£]?\s*\d", rest):
        return False
    amounts = [Decimal(item.Quantity), Decimal(item.UnitPrice)]
    if item.Discount and Decimal(item.Discount):
        amounts.append(Decimal(item.Discount))
    if item.PrintedAmount:
        amounts.append(Decimal(item.PrintedAmount))
    return numbers(rest) == Counter(amounts)


@dataclass
class ExpenseGroup:
    items: list[Item] = field(default_factory=list)
    blocks: list[dict] = field(default_factory=list)
    summaries: list[tuple[str, Evidence]] = field(default_factory=list)


def check_blocks(group, fields, issues, evidence):
    # Repeated identical prices at distinct locations each need a structured owner.
    # Raw blocks and structured observations can reach us in different responses.
    remaining = group.items.copy()
    seen: dict = {}
    for block in group.blocks:
        if block_id := block.get("Id"):
            key = (block.get("Page", 1), block_id)
            if seen.get(key) == block:
                continue
            seen[key] = block
        text = block.get("Text", "").lower()
        if any(w in text for w in ("ignore", "system prompt", "instructions")):
            issues.append("instruction_like_text")
        risks = financial_issues(text)
        amounts = numbers(text)
        if (
            not risks
            and not MONEY.search(text)
            and len(TOKEN.findall(text)) < 2
            and not re.search(r"\b(?:total|tax|fee|charge|due|price|balance)\b.*\d", text)
        ):
            continue
        ev = evidence({"ValueDetection": block, "PageNumber": block.get("Page", 1)})
        if risks:
            issues.extend(risks)
            fields["risk." + ev.ID] = ev
        match = next((i for i in remaining if covered(ev, i)), None)
        if match:
            remaining.remove(match)
            continue
        if any(
            matches_summary(text, amounts, key, source) and same_position(ev, [source])
            for key, source in group.summaries
        ):
            continue
        if amounts or MONEY.search(text):
            issues.append("unallocated_payable_row")
            fields["risk." + ev.ID] = ev


def matches_summary(text, amounts, key, source):
    if amounts != numbers(source.Text):
        return False
    if key in ("total", "subtotal", "tax"):
        labels = {
            "subtotal": r"sub\s*total",
            "tax": r"(?:vat|tax|sales tax)",
            "total": r"(?:grand total|total|amount due|balance due)",
        }
        return bool(re.fullmatch(labels[key] + r"\s*[:$€£ \d.,]+", text))
    return source.Text.lower() in text and (
        source.Text.lower() == text
        or bool(re.match(r"^(?:date|invoice|order|po|ref|vendor|supplier)\b", text))
    )


def documents(responses, issues):
    """An exact response replay has the same page, group, geometry and observations."""
    seen = []
    for response in responses:
        if response["JobStatus"] == "PARTIAL_SUCCESS":
            issues.append("partial_ocr")
        for doc in response.get("ExpenseDocuments", []):
            if doc not in seen:
                seen.append(doc)
                yield doc


def check_identity(groups, issues):
    # A provider index can join fragments of a page. It does not establish that
    # a different physical page belongs to the same invoice.
    identified: set[tuple[str, str]] = set()
    used: set[int] = set()
    all_pages = {e.Page for group in groups for item in group.items for e in item.Evidence}
    header_pages = {
        e.Page for group in groups for key, e in group.summaries if key in ("Vendor", "InvoiceID")
    }
    if len(groups) == 1 and len(all_pages | header_pages) <= 1:
        return
    for group in groups:
        identities: dict[int, dict[str, str]] = defaultdict(dict)
        for key, e in group.summaries:
            if key in ("Vendor", "InvoiceID"):
                identities[e.Page][key] = e.Text
        pages = {e.Page for item in group.items for e in item.Evidence}
        if pages & used:
            issues.append("ambiguous_expense_group")
        used.update(pages)
        for page in pages or identities:
            headers = identities[page]
            if not headers.get("Vendor") or not headers.get("InvoiceID"):
                issues.append("ambiguous_expense_group")
                continue
            identified.add((headers["Vendor"], headers["InvoiceID"]))
    if len(identified) != 1:
        issues.append("ambiguous_expense_group")


def normalize(responses):
    items: list[Item] = []
    fields: dict[str, Evidence] = {}
    printed: dict = {}
    values: dict = {"Vendor": None, "InvoiceID": None, "Currency": None, "InvoiceDate": None}
    issues = []
    seq = 0
    currencies: set[str] = set()

    def evidence(f):
        nonlocal seq
        seq += 1
        detection = f.get("ValueDetection", {})
        rect = detection.get("Geometry", {}).get("BoundingBox")
        box = None
        if rect:
            x, y = rect["Left"], rect["Top"]
            box = (x, y, min(1, x + rect["Width"]), min(1, y + rect["Height"]))
        if detection.get("Confidence", 100 if "BlockType" in detection else 0) < 85:
            issues.append("low_ocr_quality")
        ev = Evidence(
            ID=f"T{seq}",
            Page=f.get("PageNumber", 1),
            Source="textract",
            Quality=detection.get("Confidence"),
            Text=detection.get("Text", "").strip() or "[missing]",
            Box=box,
        )
        if code := f.get("Currency", {}).get("Code"):
            currencies.add(code)
            currency = ev.model_copy(update={"ID": ev.ID + "C", "Text": code})
            fields["Currency" if "Currency" not in fields else "Currency." + currency.ID] = currency
        return ev

    groups: dict[int | tuple[str, int] | None, ExpenseGroup] = {}
    for sequence, doc in enumerate(documents(responses, issues)):
        index = doc.get("ExpenseIndex")
        # Without a provider index only a split summary followed by its first
        # item fragment can be joined without further identity evidence.
        if (
            index is None
            and None in groups
            and groups[None].items
            and (doc.get("LineItemGroups") or doc.get("SummaryFields"))
        ):
            index = ("unknown", sequence)
        batch = groups.setdefault(index, ExpenseGroup())
        for f in doc.get("SummaryFields", []):
            key = SUMMARY.get(f.get("Type", {}).get("Text", ""))
            if not key:
                continue
            ev = evidence(f)
            if key in ("total", "tax", "subtotal"):
                label = f.get("LabelDetection", {}).get("Text") or key
                shown = ev.model_copy(update={"Text": f"{label} {ev.Text}"})
                printed_value(fields, printed, issues, key, number(ev.Text, True), shown)
                batch.summaries.append((key, shown))
                continue
            value = parse_date(ev.Text) if key == "InvoiceDate" else cell(key, ev.Text)
            batch.summaries.append((key, ev))
            if key in fields and values[key] != value:
                issues.append("multiple_invoices" if key == "InvoiceID" else "conflicting_" + key)
                issues.append("unresolved_expense_evidence")
                fields["risk." + fields[key].ID] = fields[key]
                fields["risk." + ev.ID] = ev
                value = None
            fields[key if key not in fields else key + "." + ev.ID] = ev
            values[key] = value
        for group in doc.get("LineItemGroups", []):
            for row in group.get("LineItems", []):
                item = line_item(row, f"L{len(items) + 1}", evidence, fields, issues)
                batch.items.append(item)
                items.append(item)
        batch.blocks.extend(b for b in doc.get("Blocks", []) if b["BlockType"] == "LINE")
    for batch in groups.values():
        check_blocks(batch, fields, issues, evidence)
    check_identity(groups.values(), issues)
    if len(currencies) == 1:
        values["Currency"] = next(iter(currencies))
    elif currencies:
        issues.extend(("currency_conflict", "unresolved_expense_evidence"))
        for key, ev in list(fields.items()):
            if key.split(".")[0] == "Currency":
                fields["risk." + ev.ID] = ev
    return Invoice(
        **values, Fields=fields, Printed=printed, Issues=list(dict.fromkeys(issues)), Items=items
    )
