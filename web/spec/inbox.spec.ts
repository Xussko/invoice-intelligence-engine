import { test, expect, type Page } from "@playwright/test";
import fs from "node:fs";
async function upload(page: Page, file: string) {
  await page.getByRole("button", { name: "Upload invoice" }).click();
  await page.locator("input[type=file]").setInputFiles("../work/samples/" + file);
  await page.getByRole("button", { name: "Process invoice" }).click();
  await expect(page.getByText("Invoice details", { exact: true })).toBeVisible({ timeout: 30000 });
}
test("Review, locate, recalculate, download and retrieve", async ({ page }) => {
  await page.goto("/");
  await page.keyboard.press("Tab");
  await expect(page.getByRole("link", { name: "Ledgerleaf" })).toBeFocused();
  await upload(page, "ambiguous.pdf");
  await page.getByRole("button", { name: "Bundle X" }).click();
  await expect(page.locator(".highlight")).toBeVisible();
  await page.locator(".paper img").evaluate((img: HTMLImageElement) => img.decode());
  await page.screenshot({ path: "../work/review.png" });
  await page.getByLabel("Category L1").selectOption("ELECTRONICS");
  for (const box of await page.getByRole("checkbox").all()) await box.check();
  await page
    .getByPlaceholder("What did you verify?")
    .fill("Verified the keyboard against the synthetic order.");
  await page.getByText("Preview changes").click();
  await expect(page.getByText("All issues resolved")).toBeVisible();
  await page.getByText("Confirm revision").click();
  await expect(page.getByText("Completed", { exact: true })).toBeVisible();
  await page.reload();
  await page.getByText("Activity & revisions").click();
  await expect(page.getByText("Download revision 1")).toBeVisible();
  const download = page.waitForEvent("download");
  await page.getByText("Result JSON").click();
  const data = JSON.parse(fs.readFileSync(await (await download).path(), "utf8"));
  expect(data.ResultVersion).toBe(2);
  expect(data.InvoicePostTaxTotals).toBe("749.59");
  await page.getByText("Invoice inbox").click();
  await expect(page.locator(".row").first()).toBeVisible();
  await page.screenshot({ path: "../work/inbox.png" });
});
test("Small screen and real OCR", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await expect(page.locator(".row").first()).toBeVisible();
  await page.screenshot({ path: "../work/mobile.png" });
  await page.getByText("Upload invoice").click();
  await page
    .locator("input[type=file]")
    .setInputFiles({ name: "broken.pdf", mimeType: "application/pdf", buffer: Buffer.from("bad") });
  await page.getByText("Process invoice").click();
  await expect(page.getByRole("dialog").getByRole("alert")).toContainText("Choose a PDF");
  await page.getByText("Cancel").click();
  await upload(page, "scan.pdf");
  await page.getByRole("button", { name: "Notebook computer" }).click();
  await expect(page.locator(".caption")).toContainText("ocr");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});
