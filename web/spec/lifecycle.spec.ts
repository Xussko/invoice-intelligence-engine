import { createHash } from "node:crypto";
import fs from "node:fs";
import { expect, type Page, test } from "@playwright/test";
import { invoiceFile } from "./fixtures";

async function download(page: Page, name: string) {
  const pending = page.waitForEvent("download");
  await page.getByRole("link", { name, exact: true }).click();
  return fs.readFileSync(await (await pending).path());
}

async function ingest(page: Page, lines: string[]) {
  const file = invoiceFile(lines);
  await page.goto("/");
  await page.getByRole("button", { name: "Upload invoice" }).click();
  await page.locator("input[type=file]").setInputFiles(file);
  const accepted = page.waitForResponse(
    (r) => r.request().method() === "POST" && r.url().endsWith("/v1/invoices"),
  );
  await page.getByRole("button", { name: "Process invoice" }).click();
  const res = await accepted;
  expect(res.status()).toBe(202);
  const { job_id, polling_url } = await res.json();
  expect(polling_url).toBe("/v1/invoices/" + job_id);
  expect(res.headers().location).toBe(polling_url);
  const url = new URL(polling_url, res.url()).href;
  await expect(page.getByText("Invoice details", { exact: true })).toBeVisible({ timeout: 30000 });
  expect(new URL(page.url()).hash).toBe("#" + job_id);
  const read = async (path = "") => {
    const result = await page.request.get(url + path);
    expect(result.status()).toBe(200);
    return result.json();
  };
  const job = await read();
  expect(job.job_id).toBe(job_id);
  expect(job.version).toBe(1);
  expect(job.result.JobID).toBe(job_id);
  expect(job.digest).toBe(createHash("sha256").update(file.buffer).digest("hex"));
  expect(await download(page, "Source")).toEqual(file.buffer);
  expect(JSON.parse((await download(page, "Result JSON")).toString())).toEqual(job.result);
  return { job, read };
}

test("Native basket matches its source, displayed totals and downloaded revision", async ({ page }) => {
  const { job, read } = await ingest(page, [
    "Notebooks 2 12.50",
    "USB keyboard 1 80.00",
    "Rice 3 2.10",
    "Total 126.95",
  ]);
  expect(job.status).toBe("COMPLETED");
  expect(job.result).toMatchObject({
    InvoicePreTaxTotals: "111.30",
    InvoiceTaxTotals: "15.65",
    InvoicePostTaxTotals: "126.95",
    InvoiceLineItems: [{ TaxAmount: "1.25" }, { TaxAmount: "14.40" }, { TaxAmount: "0.00" }],
  });
  await expect(page.locator(".totals strong:last-child")).toHaveText(["111.30", "15.65", "126.95"]);
  expect(await read("/result?version=1")).toEqual(job.result);
});

test("Reasoned correction preserves the original download and audits one decision", async ({ page }) => {
  const { job, read } = await ingest(page, ["Bundle X 1 10.00"]);
  expect(job.result).toMatchObject({
    Status: "NEEDS_REVIEW",
    InvoicePreTaxTotals: "10.00",
    InvoiceTaxTotals: null,
    InvoicePostTaxTotals: null,
  });
  await page.getByRole("button", { name: "Bundle X" }).click();
  await expect(page.locator(".caption")).toContainText("Bundle X 1 10.00");
  await page.getByLabel("Category L1").selectOption("STATIONERY");
  const reason = "Confirmed stationery from the order";
  const notes = page.getByPlaceholder("What did you verify?");
  const preview = page.getByRole("button", { name: "Preview changes" });
  await expect(preview).toBeDisabled();
  await notes.fill("   ");
  await expect(preview).toBeDisabled();
  await expect(page.getByText("Confirm revision")).toHaveCount(0);
  await notes.fill(reason);
  const response = page.waitForResponse((r) => r.url().endsWith("/reviews?preview=true"));
  await preview.click();
  const proposal = await (await response).json();
  expect(proposal).toMatchObject({
    JobID: job.job_id,
    ResultVersion: 2,
    InvoiceTaxTotals: "0.50",
    InvoicePostTaxTotals: "10.50",
  });
  await expect(page.locator(".edit aside")).toContainText("10.50");
  expect((await read()).result).toEqual(job.result);
  await page.getByText("Confirm revision").click();
  await expect(page.locator(".heading .COMPLETED")).toBeVisible();
  await expect(page.locator(".totals strong:last-child")).toHaveText(["10.00", "0.50", "10.50"]);
  const current = await read();
  expect(current.version).toBe(2);
  expect(current.result).toMatchObject({
    JobID: job.job_id,
    ResultVersion: 2,
    InvoicePreTaxTotals: "10.00",
    InvoiceTaxTotals: "0.50",
    InvoicePostTaxTotals: "10.50",
    InvoiceLineItems: [{ TaxCategory: "STATIONERY" }],
  });
  expect(JSON.parse((await download(page, "Result JSON")).toString())).toEqual(current.result);
  await page.getByText("Activity & revisions").click();
  await expect(page.getByText(reason, { exact: false })).toBeVisible();
  expect(JSON.parse((await download(page, "Download revision 1")).toString())).toEqual(job.result);
  expect(await read("/result?version=1")).toEqual(job.result);
  const events = (await read("/events")).items;
  const decisions = events.filter((e: { details: { reason?: string } }) => e.details.reason);
  expect(decisions).toMatchObject([
    {
      details: {
        reason,
        actor: "local",
        expected_version: 1,
        changes: [{ field: "TaxCategory", line_id: "L1", value: "STATIONERY" }],
      },
    },
  ]);
  expect(events.filter((e: { kind: string }) => e.kind === "COMPLETED")).toHaveLength(1);
});
