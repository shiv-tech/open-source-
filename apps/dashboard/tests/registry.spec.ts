import { test, expect } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

test.use({ baseURL: "http://127.0.0.1:18767" });

test("browse, search and inspect an entry beyond both summary windows", async ({
  page,
}, testInfo) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/#sensors");
  const rows = page.locator(".registry a.device");
  const search = page.getByRole("textbox", { name: "Search registry" });
  await expect(page.locator(".inventory-note")).toBeVisible();
  await expect(rows).toHaveCount(50);
  const first = await rows.evaluateAll((links) =>
    links.map((a) => a.getAttribute("href")),
  );
  await page.getByRole("button", { name: "Next", exact: true }).click();
  await expect(page.getByText("Page 2 · 50 shown")).toBeVisible();
  const second = await rows.evaluateAll((links) =>
    links.map((a) => a.getAttribute("href")),
  );
  expect(new Set([...first, ...second]).size).toBe(100);
  await page.getByRole("button", { name: "Previous" }).click();
  await expect(page.getByText("Page 1 · 50 shown")).toBeVisible();
  await expect(rows.first()).toHaveAttribute("href", first[0]!);
  await search.fill("probe-05001");
  await expect(rows).toHaveCount(1);
  await expect(rows.first()).toContainText("Probe 5001");
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(390);
  await page.screenshot({ path: testInfo.outputPath("registry-mobile.png") });
  await rows.first().click();
  await expect(page.getByRole("heading", { name: "Probe 5001" })).toBeVisible();
  await expect(page.locator(".measurements tbody tr")).toHaveCount(1);
  await expect(page.locator(".measurements")).toContainText("21.50");
  await page.setViewportSize({ width: 1440, height: 960 });
  await page.goto("/#devices");
  await search.fill("rack-05001");
  await expect(rows).toHaveCount(1);
  await rows.first().click();
  await expect(page.getByRole("heading", { name: "Rack 5001" })).toBeVisible();
  await expect(rows).toHaveCount(1);
  await expect(rows.first()).toContainText("Probe 5001");
  await page.getByRole("button", { name: "Register sensor" }).click();
  await expect(
    page
      .getByRole("dialog")
      .getByRole("combobox", { name: "Device", exact: true }),
  ).toHaveValue("rack-05001");
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await page.goto("/#sensors");
  await search.fill("not_registered%");
  await expect(page.getByText("No matching entries")).toBeVisible();
  await search.clear();
  await expect(rows).toHaveCount(50);
  await page.screenshot({ path: testInfo.outputPath("registry-desktop.png") });
  const results = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
    .analyze();
  expect(results.violations.map((item) => item.id)).toEqual([]);
  expect(errors).toEqual([]);
});
