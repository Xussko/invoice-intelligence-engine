import { expect, test } from "@playwright/test";

test("Refresh older pages and keep the current search across polls", async ({ page }) => {
  let refreshes = 0;
  let interrupt = true;
  // A deterministic clock for the queue is supplied by each page request.
  // The operator's oldest item settles while the first page is still busy.
  const rows = Array.from({ length: 57 }, (_, i) => ({
    job_id: String(i),
    name: i === 56 ? "Oldest match" : "Invoice " + i,
    created: "2026-08-19T12:00:00Z",
    status: i < 5 ? "COMPLETED" : "QUEUED",
    retry_after: i < 5 ? null : 2,
    result:
      i < 5
        ? {
            Vendor: "Paper Works",
            InvoiceID: "REF-" + i,
            Currency: "USD",
            InvoicePostTaxTotals: "10.50",
            Issues: [],
          }
        : null,
    error: null,
  }));
  await page.route("**/v1/invoices?limit=50**", async (route) => {
    const older = new URL(route.request().url()).searchParams.has("cursor");
    if (older && interrupt) {
      interrupt = false;
      await route.fulfill({ status: 503, json: { detail: "Temporary interruption" } });
      return;
    }
    if (older && ++refreshes === 2) {
      rows[56].status = "COMPLETED";
      rows[56].retry_after = null;
      rows[56].result = {
        Vendor: "Harbor Office",
        InvoiceID: "REF-OLDEST",
        Currency: "USD",
        InvoicePostTaxTotals: "19.95",
        Issues: [],
      };
    }
    await route.fulfill({
      json: { items: older ? rows.slice(50) : rows.slice(0, 50), cursor: older ? null : "older" },
    });
  });
  await page.goto("/");
  await page.getByText("Load older invoices").click();
  await expect(page.getByRole("button", { name: "Reconnect" })).toBeVisible();
  await expect(page.locator(".row")).toHaveCount(50);
  await page.getByText("Load older invoices").click();
  await expect(page.locator(".row")).toHaveCount(57);
  await page.getByLabel("Search invoices").fill("Oldest match");
  await expect(page.locator(".row")).toHaveCount(1);
  await expect.poll(() => refreshes, { timeout: 9000 }).toBeGreaterThanOrEqual(3);
  await expect(page.locator(".row .badge")).toHaveText("Completed");
  await expect(page.locator(".row")).toContainText("USD 19.95");
  await page.getByLabel("Search invoices").fill("REF-OLDEST");
  await expect(page.locator(".row")).toHaveCount(1);
  await page.getByLabel("Search invoices").fill("Harbor Office");
  await expect(page.locator(".row")).toHaveCount(1);
  await page.getByRole("button", { name: /Processing/ }).click();
  await expect(page.locator(".row")).toHaveCount(0);
  await page.getByLabel("Search invoices").clear();
  await expect(page.locator(".row")).toHaveCount(51);
  await page.getByRole("button", { name: /All invoices/ }).click();
  const ids = await page
    .locator(".row")
    .evaluateAll((links) => links.map((l) => l.getAttribute("href")));
  expect(new Set(ids).size).toBe(57);
  expect(ids.length).toBe(57);
});
