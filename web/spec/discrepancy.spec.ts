import { expect, test } from "@playwright/test";
import { upload } from "./fixtures";

test("Totals expose the signed difference and distinguish unavailable comparisons", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  for (const [lines, values] of [
    [["Total 10.49"], ["Total", "10.49", "10.50", "+0.01"]],
    [["Total 10.51"], ["Total", "10.51", "10.50", "-0.01"]],
    [["Total 10.50"], ["Total", "10.50", "10.50", "+0.00"]],
    [[], ["Total", "—", "10.50", "—"]],
    [
      ["Pens 2", "Total 10.50"],
      ["Total", "10.50", "Pending", "—"],
    ],
    [
      ["Total 10.50", "Amount due 10.49"],
      ["Total", "—", "10.50", "—"],
    ],
  ]) {
    await upload(page, ["Notebooks 1 10.00", ...lines]);
    const table = page.getByRole("table", { name: /Calculated minus printed/i });
    await expect(table.getByRole("columnheader")).toHaveText(["USD", "Printed", "Calculated", "Delta"]);
    const total = table
      .getByRole("row")
      .filter({ has: page.getByRole("rowheader", { name: "Total", exact: true }) });
    await expect(total.getByRole("rowheader")).toHaveText(values[0]);
    await expect(total.getByRole("cell")).toHaveText(values.slice(1));
    if (values[3] === "—") await expect(total.getByRole("cell", { name: "Unavailable" })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  }
});
