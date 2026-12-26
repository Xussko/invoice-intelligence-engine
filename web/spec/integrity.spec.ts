import fs from "node:fs";
import { expect, test } from "@playwright/test";
import { upload } from "./fixtures";

test("Only the latest matching preview can be confirmed", async ({ page, context }) => {
  await upload(page, ["Bundle X 1 10.00"]);
  const category = page.getByLabel("Category L1");
  const submit = page.getByText("Preview changes");
  const confirm = page.getByText("Confirm revision");
  const reason = page.getByPlaceholder("What did you verify?");
  const other = await context.newPage();
  await other.goto(page.url());
  await other.getByLabel("Category L1").selectOption("STATIONERY");
  await other.getByPlaceholder("What did you verify?").fill("Checked alternative paperwork");
  await other.getByText("Preview changes").click();
  await expect(other.getByText("Proposed total")).toBeVisible();
  let release!: () => void, arrived!: () => void;
  const held = new Promise<void>((r) => {
    release = r;
  });
  const ready = new Promise<void>((r) => {
    arrived = r;
  });
  let oldGross: string | undefined;
  await page.route(
    "**/reviews?preview=true",
    async (route) => {
      const response = await route.fetch();
      oldGross = (await response.json()).InvoicePostTaxTotals;
      arrived();
      await held;
      await route.fulfill({ response });
    },
    { times: 1 },
  );
  await category.selectOption("STATIONERY");
  await reason.fill("Checked invoice against supplier record");
  await submit.click();
  await ready;
  expect(oldGross).toBe("10.50");
  await category.selectOption("ELECTRONICS");
  await expect(confirm).toHaveCount(0);
  const latest = page.waitForRequest((r) => r.url().endsWith("reviews?preview=true"));
  await submit.click();
  const packet = (await latest).postDataJSON();
  expect(packet.changes[0].value).toBe("ELECTRONICS");
  await expect(page.locator(".edit aside")).toContainText("11.80");
  const late = page.waitForResponse((r) => r.url().endsWith("reviews?preview=true"));
  release();
  await (await late).finished();
  await expect(page.locator(".edit aside")).toContainText("11.80");
  const commit = page.waitForResponse((r) => r.url().endsWith("reviews?preview=false"));
  await confirm.click();
  const response = await commit;
  expect(response.request().postDataJSON()).toEqual(packet);
  expect((await response.json()).InvoicePostTaxTotals).toBe("11.80");
  await expect(page.locator(".heading .COMPLETED")).toBeVisible();
  await other.getByText("Confirm revision").click();
  await expect(other.getByText(/Version changed/)).toBeVisible();
  await other.close();
  await page.reload();
  await expect(page.locator(".totals")).toContainText("11.80");
  const event = page.waitForEvent("download");
  await page.getByText("Result JSON").click();
  const result = JSON.parse(fs.readFileSync(await (await event).path(), "utf8"));
  expect([
    result.ResultVersion,
    result.InvoicePostTaxTotals,
    result.InvoiceLineItems[0].TaxCategory,
  ]).toEqual([2, "11.80", "ELECTRONICS"]);
});

test("History restores the draft only for its own invoice and version", async ({ page }) => {
  const other = await upload(page, ["Bundle X 1 10.00"]);
  await upload(page, ["Bundle X 1 10.00"]);
  const category = page.getByLabel("Category L1");
  const reason = page.getByPlaceholder("What did you verify?");
  await category.selectOption("STATIONERY");
  await reason.fill("Pending review");
  await page.goBack();
  await page.locator(".row").first().waitFor();
  await page.getByText(other, { exact: true }).click();
  await expect(reason).toHaveValue("");
  await expect(category).toHaveValue("");
  await page.goBack();
  await page.locator(".row").first().waitFor();
  await page.locator(".row").first().click();
  await expect(reason).toHaveValue("Pending review");
  await page.goBack();
  await page.locator(".row").first().waitFor();
  await page.goForward();
  await expect(category).toHaveValue("STATIONERY");
  await expect(reason).toHaveValue("Pending review");
  await page.getByText("Preview changes").click();
  await expect(page.locator(".edit aside")).toContainText("10.50");
  await page.getByText("Confirm revision").click();
  await expect(page.locator(".heading .COMPLETED")).toBeVisible();
  await page.goBack();
  await page.locator(".row").first().waitFor();
  await page.goForward();
  await expect(page.locator(".heading .COMPLETED")).toBeVisible();
  await expect(reason).toHaveCount(0);
});
