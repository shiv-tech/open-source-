import { test, expect } from "@playwright/test";

for (const [width, height] of [
  [1440, 960],
  [820, 1060],
  [390, 844],
]) {
  test("monitor " + width, async ({ page }, testInfo) => {
    await page.setViewportSize({ width, height });
    const errors: string[] = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.goto("/");
    await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();
    await expect(page.getByText("Live", { exact: true }).first()).toBeVisible();
    await expect(page.locator("canvas").first()).toBeVisible();
    await expect(page.locator(".stat")).toHaveCount(4);
    await page.evaluate(() => document.fonts.ready);
    const stamp = page.locator("tbody tr:first-child td").first();
    const initial = await stamp.textContent();
    await expect(stamp).not.toHaveText(initial!);
    await page.screenshot({
      path: testInfo.outputPath("overview.png"),
      fullPage: true,
    });
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth),
    ).toBeLessThanOrEqual(width);
    await page.getByRole("button", { name: "Pause", exact: true }).click();
    await page.getByRole("button", { name: "Resume", exact: true }).click();
    await page.getByRole("button", { name: "15s", exact: true }).click();
    await expect(page.getByRole("button", { name: "15s" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await page.getByRole("button", { name: "Expand chart" }).click();
    await page.getByRole("button", { name: "Collapse chart" }).click();
    await page.getByRole("button", { name: "Switch to light theme" }).click();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
    await page.locator(".stat").first().click();
    await expect(
      page.getByRole("heading", { name: "Motor temperature" }),
    ).toBeVisible();
    await page.getByRole("link", { name: "All sensors" }).click();
    await page
      .getByRole("textbox", { name: "Search registry" })
      .fill("motor-vib");
    await expect(page.locator(".registry a")).toHaveCount(1);
    if (width <= 1000)
      await page.getByRole("button", { name: "Open menu" }).click();
    await page
      .getByRole("navigation")
      .getByRole("link", { name: "Simulator", exact: true })
      .click();
    await page.getByRole("button", { name: "Stop", exact: true }).click();
    await expect(page.getByText("Stopped", { exact: true })).toBeVisible();
    await page
      .getByRole("combobox", { name: "Scenario" })
      .selectOption("water");
    await page.getByRole("button", { name: "Start scenario" }).click();
    await expect(
      page.getByRole("heading", { name: "Water treatment" }),
    ).toBeVisible();
    await page
      .getByRole("combobox", { name: "Scenario" })
      .selectOption("motor");
    await page.getByRole("button", { name: "Start scenario" }).click();
    await expect(
      page.getByRole("heading", { name: "Motor test bench" }),
    ).toBeVisible();
    expect(errors).toEqual([]);
  });
}

test("offline dashboard loads extended Cyrillic from the local font bundle", async ({
  page,
}) => {
  await page.goto("/");
  const loaded = await page.evaluate(async () => {
    const faces = await document.fonts.load(
      '14px "JetBrains Mono Variable"',
      "\u04ae",
    );
    return faces.map((font) => font.status);
  });
  expect(loaded).toContain("loaded");
});
