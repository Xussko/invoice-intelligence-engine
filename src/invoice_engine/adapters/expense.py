"""Normalize asynchronous Textract pages without trusting provider arithmetic."""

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


def normalize(responses):
    items: list[Item] = []
    fields: dict[str, Evidence] = {}
    printed: dict = {}
    values: dict = {"Vendor": None, "InvoiceID": None, "Currency": None, "InvoiceDate": None}
    issues = []
    seq = 0

    def evidence(f):
        nonlocal seq
        seq += 1
        detection = f.get("ValueDetection", {})
        rect = detection.get("Geometry", {}).get("BoundingBox")
        box = None
        if rect:
            x, y = rect["Left"], rect["Top"]
            box = (x, y, min(1, x + rect["Width"]), min(1, y + rect["Height"]))
        if detection.get("Confidence", 0) < 85:
            issues.append("low_ocr_quality")
        if code := f.get("Currency", {}).get("Code"):
            if values["Currency"] and values["Currency"] != code:
                issues.append("currency_conflict")
            values["Currency"] = code
        return Evidence(
            ID=f"T{seq}",
            Page=f.get("PageNumber", 1),
            Source="textract",
            Quality=detection.get("Confidence"),
            Text=detection.get("Text", "").strip() or "[missing]",
            Box=box,
        )

    for response in responses:
        if response["JobStatus"] == "PARTIAL_SUCCESS":
            issues.append("partial_ocr")
        for doc in response.get("ExpenseDocuments", []):
            for f in doc.get("SummaryFields", []):
                key = SUMMARY.get(f.get("Type", {}).get("Text", ""))
                if not key:
                    continue
                ev = evidence(f)
                if key in ("total", "tax", "subtotal"):
                    label = f.get("LabelDetection", {}).get("Text") or key
                    shown = ev.model_copy(update={"Text": f"{label} {ev.Text}"})
                    printed_value(fields, printed, issues, key, number(ev.Text, True), shown)
                    continue
                if key in fields and fields[key].Text != ev.Text:
                    issues.append(
                        "multiple_invoices" if key == "InvoiceID" else "conflicting_" + key
                    )
                fields[key] = ev
                values[key] = parse_date(ev.Text) if key == "InvoiceDate" else ev.Text
            for group in doc.get("LineItemGroups", []):
                for row in group.get("LineItems", []):
                    data: dict = {
                        "Description": "",
                        "Quantity": None,
                        "UnitPrice": None,
                        "Extra": {},
                        "Evidence": [],
                    }
                    for f in row.get("LineItemExpenseFields", []):
                        ev = evidence(f)
                        data["Evidence"].append(ev)
                        name = f["Type"]["Text"]
                        if name in LINES:
                            key = LINES[name]
                            data[key] = (
                                number(ev.Text, key in ("Discount", "PrintedAmount"))
                                if key in ("Quantity", "UnitPrice", "Discount", "PrintedAmount")
                                else ev.Text
                            )
                        else:
                            data["Extra"][name] = ev.Text
                    items.append(Item(LineID=f"L{len(items) + 1}", **data))
            for block in doc.get("Blocks", []):
                if block["BlockType"] == "LINE":
                    text = block.get("Text", "").lower()
                    if any(w in text for w in ("ignore", "system prompt", "instructions")):
                        issues.append("instruction_like_text")
                    if risks := financial_issues(text):
                        issues.extend(risks)
                        ev = evidence({"ValueDetection": block, "PageNumber": block.get("Page", 1)})
                        fields["risk." + ev.ID] = ev
    return Invoice(
        **values,
        Fields=fields,
        Printed=printed,
        Issues=list(dict.fromkeys(issues)),
        Items=[] if "multiple_invoices" in issues else items,
    )
