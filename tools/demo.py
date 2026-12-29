"""Create new synthetic input or stage an isolated, explicitly simulated retry drill."""

import argparse
import io
import os
from pathlib import Path
from secrets import token_hex

from reportlab.pdfgen.canvas import Canvas

from invoice_engine.adapters.local import Store
from invoice_engine.domain.catalog import Policy


def document(ref: str, rows: int = 36) -> bytes:
    """An independently composed layout, with no corresponding truth file."""
    buf = io.BytesIO()
    c = Canvas(buf, pagesize=(595, 842), invariant=1)
    for offset in range(0, rows, 18):
        c.setFont("Helvetica-Bold", 16)
        c.drawString(30, 796, "Invoice")
        c.setFont("Helvetica", 12)
        c.drawString(30, 762, "Supplier: Silverbay Office and Warehouse Provisioning Cooperative")
        c.drawString(30, 741, "Invoice number: " + ref)
        c.drawString(30, 720, "Date: 18/09/2026")
        c.drawString(30, 699, "Currency: EUR")
        c.setFont("Courier", 11)
        c.drawString(
            30, 648, "Code     Details                         Qty     Unit price     Amount"
        )
        c.line(30, 636, 540, 636)
        for i in range(offset, min(offset + 18, rows)):
            c.drawString(
                30,
                615 - (i - offset) * 26,
                f"BP{i:04}   Blue printer paper {i + 1:02}                 2           5,00      10,00",
            )
        if offset + 18 >= rows:
            c.drawString(310, 108, f"Subtotal {rows * 10},00")
            c.drawString(310, 87, f"Tax {rows // 2},{'50' if rows % 2 else '00'}")
            c.drawString(310, 66, f"Total {rows * 10 + rows // 2},{'50' if rows % 2 else '00'}")
        c.showPage()
    c.save()
    return buf.getvalue()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=Path("work/demo-inputs"))
    parser.add_argument(
        "--simulate-failure", action="store_true", help="Run while the demo worker is stopped"
    )
    args = parser.parse_args()
    args.out.mkdir(exist_ok=True, parents=True)
    ref = "SB-" + token_hex(4).upper()
    data = document(ref)
    path = args.out / (ref + ".pdf")
    path.write_bytes(data)
    print(path)
    if args.simulate_failure:
        store = Store(Path(os.getenv("INVOICE_HOME", "work/local")))
        jid = store.submit("local", "Sample simulated failure " + path.name, data, Policy.read())
        job = store.claim(jid)
        if not job:
            raise RuntimeError(
                "A worker claimed this new sample. Pause the worker before the drill."
            )
        store.move(job, "FAILED", "simulated_outage")
        print("Simulated failure", jid)


if __name__ == "__main__":
    main()
