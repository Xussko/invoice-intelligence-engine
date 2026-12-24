import { execFileSync } from "node:child_process";
import { randomUUID } from "node:crypto";
import { expect, type Page } from "@playwright/test";

// Standalone native PDFs keep browser tests independent of the evaluation corpus.
export async function upload(page: Page, lines: string[], extraPage?: string) {
  const ref = randomUUID();
  const python =
    process.env.INVOICE_TEST_PYTHON ||
    (process.platform === "win32" ? "../.venv/Scripts/python.exe" : "../.venv/bin/python");
  const bytes = execFileSync(python, [
    "-c",
    `
import json, sys
from reportlab.pdfgen.canvas import Canvas
c = Canvas(sys.stdout.buffer, pagesize=(612,792))
for i,line in enumerate(json.loads(sys.argv[1])):
    c.drawString(40,740-30*i,line)
if sys.argv[2]:
    c.showPage()
    c.drawString(40,700,sys.argv[2])
c.save()
`,
    JSON.stringify([
      "Supplier: North Branch",
      "Invoice Ref: " + ref,
      "Currency: USD",
      "Date: 2026-08-19",
      "Product Qty Price",
      ...lines,
    ]),
    extraPage || "",
  ]);
  await page.goto("/");
  await page.getByRole("button", { name: "Upload invoice" }).click();
  await page
    .locator("input[type=file]")
    .setInputFiles({ name: ref + ".pdf", mimeType: "application/pdf", buffer: bytes });
  await page.getByText("Process invoice").click();
  await expect(page.getByText("Invoice details", { exact: true })).toBeVisible({ timeout: 25000 });
  return ref;
}
