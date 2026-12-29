import { expect, test } from "@playwright/test";
import { upload } from "./fixtures";

test("Navigate to a final page without any mapped line or header", async ({ page }) => {
  await upload(
    page,
    ["Notebooks 1 10.00"],
    "Terms: Deliver to dock B and quote our order on the shipment.",
  );
  await page.getByRole("button", { name: "Notebooks" }).click();
  await expect(page.locator(".highlight")).toBeVisible();
  const next = page.getByRole("button", { name: "Next page" });
  await expect(next).toBeEnabled();
  const response = page.waitForResponse((r) => r.url().endsWith("preview?page=2"));
  await next.click();
  expect((await response).status()).toBe(200);
  const image = page.getByRole("img", { name: "Invoice page 2" });
  await image.evaluate((el: HTMLImageElement) => el.decode());
  await expect(next).toBeDisabled();
  await page.getByRole("button", { name: "Notebooks" }).click();
  await expect(page.getByRole("img", { name: "Invoice page 1" })).toBeVisible();
  await expect(page.locator(".highlight")).toBeVisible();
});

test("Unresolved prices and competing printed values remain inspectable", async ({ page }) => {
  await upload(page, ["Notebooks 1 10.00", "Pens 2", "Total 10.50", "Amount due 10.49"]);
  await expect(page.getByRole("button", { name: "Next page" })).toBeDisabled();
  await expect(page.locator(".totals")).toContainText("Pending");
  await expect(page.locator(".totals").getByText("Pending", { exact: true })).toHaveCount(3);
  await page.getByRole("button", { name: "Pens", exact: true }).click();
  await expect(page.locator(".caption")).toContainText("Pens 2");
  for (const value of ["Total 10.50", "Amount due 10.49"]) {
    await page.getByRole("button", { name: value, exact: true }).click();
    await expect(page.locator(".caption")).toContainText(value);
  }
});
