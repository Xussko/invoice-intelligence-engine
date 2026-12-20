"""Parse labelled fields and tables from ordered evidence, independent of file names."""

import re
from datetime import datetime
from decimal import Decimal

from invoice_engine.domain.contracts import Evidence, Invoice, Item, Note

COLUMNS = {
    "Description": "description|item|product|details|goods",
    "Quantity": "qty|quantity|units",
    "UnitPrice": "price|cost|rate|unitprice",
    "Discount": "discount|disc",
    "PrintedAmount": "amount|net|total|extended",
    "SKU": "sku|code",
    "Unit": "unit|uom",
}
ALIASES = {word: key for key, v in COLUMNS.items() for word in v.split("|")}
REF = r"\b(?:invoice\s*(?:number|no\.?|id|#|ref)|reference|inv\s*#)\s*[:#-]?\s*([a-z0-9][\w./-]*)"
DATE = r"\bdate\s*:?\s*(\d{4}-\d\d-\d\d|\d{1,2}[-./]\d{1,2}[-./]\d{4}|\d{1,2}\s+[a-z]{3}\s+\d{4})"
UNSUPPORTED = r"\b(?:credit note|tax inclusive|inclusive of tax|shipping fee|freight charge|invoice discount|surcharge|vat included)\b"
INJECTION = r"\b(?:ignore|override|instructions|system prompt|approve everything)\b"


def parse_date(value: str) -> str | None:
    for fmt in ("%Y-%m-%d", "%d %b %Y", "%d/%m/%Y", "%m/%d/%Y"):
        try:
            if "/" in fmt:
                value = re.sub(r"[.-]", "/", value)
                a, b, _ = map(int, value.split("/"))
                if a != b and max(a, b) <= 12:
                    return None
            return datetime.strptime(value, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def number(text: str, money: bool = False) -> str | None:
    text = text.strip("$€")
    if "," in text and "." in text:
        if re.fullmatch(r"\d{1,3}(,\d{3})+\.\d+", text):
            text = text.replace(",", "")
        elif re.fullmatch(r"\d{1,3}(\.\d{3})+,\d+", text):
            text = text.replace(".", "").replace(",", ".")
        else:
            return None
    elif "," in text:
        if not re.fullmatch(r"\d+,\d{1,2}", text):
            return None
        text = text.replace(",", ".")
    if not re.fullmatch(r"\d{1,15}(?:\.\d{1,12})?", text):
        return None
    if money:
        val = Decimal(text)
        return f"{val:.2f}" if val == val.quantize(Decimal(".01")) else None
    return text


def header(text: str) -> list[str]:
    words = re.sub(
        r"unit\s+(price|cost)|line\s+total", lambda m: m[1] or "total", text.lower()
    ).split()
    cols = [ALIASES.get(w.strip(":."), w) for w in words]
    return cols if "Description" in cols and "Quantity" in cols and "UnitPrice" in cols else []


def parse_row(cols: list[str], row: Evidence, n: int, wrapped: list[Evidence]) -> Item | None:
    tokens = row.Text.split()
    if len(tokens) < len(cols):
        return None
    start = cols.index("Description")
    end = len(tokens) - len(cols) + start + 1
    values = tokens[:start] + [" ".join(tokens[start:end])] + tokens[end:]
    fields = dict(zip(cols, values, strict=True))
    desc = " ".join([w.Text for w in wrapped] + [fields["Description"]])
    extra = {k: v for k, v in fields.items() if k not in COLUMNS}
    return Item(
        LineID=f"L{n}",
        Description=desc,
        Quantity=number(fields["Quantity"]),
        UnitPrice=number(fields["UnitPrice"]),
        Discount=number(fields.get("Discount", "0"), True),
        PrintedAmount=number(fields.get("PrintedAmount", ""), True),
        SKU=fields.get("SKU"),
        Unit=fields.get("Unit"),
        Extra=extra,
        Evidence=[*wrapped, row],
    )


def parse(rows: list[Evidence]) -> Invoice:
    fields: dict[str, Evidence] = {}
    values: dict[str, str | None] = dict.fromkeys(
        ["Vendor", "InvoiceID", "InvoiceDate", "Currency", "PurchaseOrder"]
    )
    items: list[Item] = []
    issues: list[str] = []
    notes = []
    printed: dict = {}
    cols: list[str] = []
    wrapped: list[Evidence] = []
    currencies = set()

    def field(key: str, value: str | None, row: Evidence):
        if key in fields and value != values[key]:
            issues.append("multiple_invoices" if key == "InvoiceID" else "conflicting_" + key)
        else:
            fields[key] = row
            values[key] = value

    for row in rows:
        s = row.Text.strip()
        if row.Quality is not None and row.Quality < 85:
            issues.append("low_ocr_quality")
        if re.search(INJECTION, s, re.IGNORECASE):
            issues.append("instruction_like_text")
        if re.search(UNSUPPORTED, s, re.IGNORECASE):
            issues.append("unsupported_terms")
        currencies.update(re.findall(r"\b(?:USD|EUR|GBP|CAD|AUD|JPY)\b", s.upper()))
        if "$" in s:
            currencies.add("USD")
        if "€" in s:
            currencies.add("EUR")
        if currencies and "Currency" not in fields:
            field("Currency", min(currencies), row)
        if match := header(s):
            cols = match
            if len(cols) != len(set(cols)):
                issues.append("ambiguous_columns")
            continue
        if m := re.match(
            r"^(subtotal|sub total|tax|vat|grand total|total|amount due)\s*:?[\s$€]*(?:USD|EUR)?\s*([0-9.,]+)\s*(?:USD|EUR)?$",
            s,
            re.IGNORECASE,
        ):
            key = {
                "vat": "tax",
                "grand total": "total",
                "amount due": "total",
                "sub total": "subtotal",
            }.get(m[1].lower(), m[1].lower())
            amount = number(m[2], True)
            if amount is None or (key in printed and printed[key] != amount):
                issues.append("ambiguous_" + key)
            elif amount:
                printed[key] = amount
                fields[key] = row
            cols = []
            continue
        if re.match(r"^(notes?|terms)\b", s, re.IGNORECASE):
            notes.append(Note(Source="extracted", Text=s))
            cols = []
            continue
        found = False
        for key, pattern in [
            ("InvoiceID", REF),
            ("InvoiceDate", DATE),
            ("PurchaseOrder", r"\bP\.?O\.?\s*[:#]\s*(\S+)"),
        ]:
            for m in re.finditer(pattern, s, re.IGNORECASE):
                field(key, parse_date(m[1]) if key == "InvoiceDate" else m[1], row)
                found = True
        if found or re.match(r"^(currency|page \d|invoice$)", s, re.IGNORECASE):
            cols = []
            continue
        if m := re.match(r"^(?:vendor|supplier|from)\s*:\s*(.+)", s, re.IGNORECASE):
            field("Vendor", m[1], row)
            continue
        if "Vendor" not in fields and not cols and re.search("[a-z]", s, re.IGNORECASE):
            field("Vendor", re.sub(r"\s+INVOICE$", "", s, flags=re.IGNORECASE), row)
            continue
        if s.lower().endswith(" invoice") and row.Page > 1:
            cols = []
            continue
        if cols:
            if not re.search(r"\d", s):
                wrapped.append(row)
                continue
            item = parse_row(cols, row, len(items) + 1, wrapped)
            if item is None:
                issues.append("unparsed_row")
                notes.append(Note(Source="generated", Text="Check row " + row.ID))
            else:
                if item.Extra or ("PrintedAmount" in cols and item.PrintedAmount is None):
                    issues.append(item.LineID + ".check_columns")
                items.append(item)
            wrapped = []
        elif re.search(r"\d+[.,]\d\d\b", s):
            issues.append("unallocated_amount")
    if wrapped:
        issues.append("incomplete_row")
    if len(currencies) > 1:
        issues.append("currency_conflict")
    if "multiple_invoices" in issues:
        items = []
    return Invoice.model_validate(
        {
            **values,
            "Items": items,
            "Fields": fields,
            "Printed": printed,
            "Issues": issues,
            "SpecialNotes": notes,
        }
    )
