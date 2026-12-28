import fs from "node:fs";
import { expect, test } from "@playwright/test";
import { upload } from "./fixtures";

for (const [category, gross] of [
  ["STATIONERY", "10.50"],
  ["ELECTRONICS", "11.80"],
]) {
  test(`Downloads follow each reviewer's displayed revision at ${gross}`, async ({ page, browser }) => {
    await upload(page, ["Bundle X 1 10.00"]);
    const href = await page.getByRole("link", { name: "Result JSON" }).getAttribute("href");
    if (!href) throw new Error("Missing result link");
    const api = new URL(href);
    api.search = "";
    const get = async (url: string) => {
      const response = await page.request.get(url);
      expect(response.status()).toBe(200);
      return response.json();
    };
    const read = async (screen = page, name = "Result JSON") => {
      const waiting = screen.waitForEvent("download");
      await screen.getByRole("link", { name }).click();
      return JSON.parse(fs.readFileSync(await (await waiting).path(), "utf8"));
    };
    const original = await get(`${api}?version=1`);
    const other = await browser.newContext();
    try {
      const stale = await other.newPage();
      await stale.goto(page.url());
      for (const [reviewer, choice] of [
        [page, category],
        [stale, category === "STATIONERY" ? "ELECTRONICS" : "STATIONERY"],
      ] as const) {
        await reviewer.getByLabel("Category L1").selectOption(choice);
        await reviewer.getByPlaceholder("What did you verify?").fill("Checked purchasing record");
        await reviewer.getByText("Preview changes").click();
        await expect(reviewer.getByText("Proposed total")).toBeVisible();
      }
      await expect(page.locator(".edit aside")).toContainText(gross);
      await page.getByText("Confirm revision").click();
      await expect(page.locator(".heading .COMPLETED")).toBeVisible();
      const committed = await get(`${api}?version=2`);
      expect(committed.InvoicePostTaxTotals).toBe(gross);
      expect(await read()).toEqual(committed);
      await expect(stale.locator(".heading")).toContainText("v1");
      expect(await read(stale)).toEqual(original);
      await stale.getByText("Confirm revision").click();
      await expect(stale.getByText(/Version changed/)).toBeVisible();
      expect(await read(stale)).toEqual(original);
      const newTab = stale.waitForEvent("popup");
      await stale.getByText("Compare latest in new tab").click();
      const latest = await newTab;
      await expect(latest.locator(".heading")).toContainText("v2");
      expect(await read(latest)).toEqual(committed);
      await latest.getByText("Activity & revisions").click();
      expect(await read(latest, "Download revision 1")).toEqual(original);
      expect(await get(api.href)).toEqual(committed);
    } finally {
      await other.close();
    }
  });
}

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
  const edited = await upload(page, ["Bundle X 1 10.00"]);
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
  // The previous window can still be visible while navigation reloads the list.
  // Require the expected newest invoice before exercising the original click.
  await expect(page.locator(".row").first()).toContainText(edited);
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

test("A moved peer invalidates confirmation while preserving the draft and download", async ({
  page,
  browser,
}) => {
  const context = await browser.newContext();
  try {
    const primary = await context.newPage();
    const ref = await upload(primary, ["Bundle Y 1 10.00"]);
    await upload(page, ["Bundle Z 1 10.00"]);
    const file = page.getByRole("link", { name: "Result JSON" });
    const first = await file.getAttribute("href");
    if (!first) throw new Error("No revision URL");
    const original = await (await page.request.get(first)).json();
    const confirm = page.getByRole("button", { name: "Confirm revision" });
    const preview = page.getByRole("button", { name: "Preview changes" });
    for (const [screen, id] of [
      [page, ref],
      [primary, "moved-" + ref],
    ] as const) {
      await screen.getByText("Correct extracted values").click();
      await screen.getByLabel("InvoiceID", { exact: true }).fill(id);
      if (screen === page) await page.getByLabel("Category L1").selectOption("STATIONERY");
      await screen.getByPlaceholder("What did you verify?").fill("Checked the order");
      await screen.getByText("Preview changes").click();
      await expect(screen.getByText("Confirm revision")).toBeVisible();
    }
    await expect(page.locator(".edit aside")).toContainText("Conflicting revision");
    await primary.getByText("Confirm revision").click();
    await expect(primary.locator(".heading")).toContainText("v2");
    const failed = page.waitForResponse((r) => r.url().endsWith("/reviews?preview=false"));
    await confirm.click();
    expect((await failed).status()).toBe(409);
    await expect(page.locator(".edit [role=alert]")).toContainText("Preview again");
    await expect(confirm).toHaveCount(0);
    await expect(page.getByLabel("InvoiceID", { exact: true })).toHaveValue(ref);
    await expect(page.getByLabel("Category L1")).toHaveValue("STATIONERY");
    await expect(page.getByPlaceholder("What did you verify?")).toHaveValue("Checked the order");
    await expect(file).toHaveAttribute("href", first);
    expect(await (await page.request.get(first)).json()).toEqual(original);
    await preview.click();
    await expect(page.locator(".edit aside")).toContainText("All issues resolved");
    await expect(page.locator(".heading")).toContainText("v1");
    await confirm.click();
    await expect(page.locator(".heading .COMPLETED")).toBeVisible();
    expect(await (await page.request.get(first)).json()).toEqual(original);
  } finally {
    await context.close();
  }
});
