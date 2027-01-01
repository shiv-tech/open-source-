import { AxeBuilder } from "@axe-core/playwright";
import { test, expect, type Page } from "@playwright/test";
import { headings, visit } from "./routes";

async function check(page: Page, label: string) {
  const results = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
    .analyze();
  const failures = results.violations.flatMap((rule) =>
    rule.nodes.map((node) =>
      [label, rule.id, node.target.join(" "), node.failureSummary].join(" | "),
    ),
  );
  expect.soft(failures, label).toEqual([]);
}

for (const theme of ["dark", "light"]) {
  test(
    "accessible page structure and contrast in " + theme,
    async ({ page }) => {
      test.setTimeout(160000);
      await page.setViewportSize({ width: 1440, height: 960 });
      await page.addInitScript(
        (name) => localStorage.setItem("theme", name),
        theme,
      );
      for (const route of Object.keys(headings) as (keyof typeof headings)[]) {
        await visit(page, route);
        await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
        await expect(page.getByText("Loading readings…")).toHaveCount(0);
        await page.evaluate(() => document.fonts.ready);
        await check(page, route + " " + theme);
        if (route === "alerts") {
          await page.getByRole("button", { name: "New rule" }).click();
          await expect(page.getByRole("dialog")).toBeVisible();
          await check(page, "rule editor " + theme);
          await page.keyboard.press("Escape");
          await expect(page.getByRole("dialog")).toHaveCount(0);
        }
      }
    },
  );
}

test("accessible sign-in", async ({ page }) => {
  await page.goto("http://127.0.0.1:18766");
  await expect(page.getByLabel("Username")).toBeVisible();
  await check(page, "sign in");
});

test("mobile drawer handles keyboard focus, dismissal and resize", async ({
  page,
}) => {
  const phone = { width: 390, height: 844 };
  await page.setViewportSize(phone);
  await visit(page, "overview");
  const menu = page.getByRole("button", { name: "Open menu" });
  const close = page.getByRole("button", { name: "Close menu" });
  const nav = page.getByRole("navigation");
  const home = page.getByRole("link", { name: "SensorFlow home" });
  await menu.focus();
  await page.keyboard.press("Enter");
  await expect(close).toBeFocused();
  await page.keyboard.press("Shift+Tab");
  await expect(home).toBeFocused();
  await page.keyboard.press("Shift+Tab");
  await expect(page.getByRole("link", { name: "API reference" })).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(home).toBeFocused();
  await check(page, "phone navigation");
  await page.keyboard.press("Escape");
  await expect(menu).toBeFocused();
  await expect(nav).toBeHidden();
  await page.keyboard.press("Enter");
  await nav.getByRole("link", { name: "Signal processing" }).press("Enter");
  await expect(page.locator("h1")).toHaveText("Signal processing");
  await expect(page.getByRole("main")).toBeFocused();
  await menu.click();
  await page.setViewportSize({ width: 1440, height: 900 });
  await expect(page.getByRole("main")).toBeVisible();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(nav).toBeVisible();
  await page.setViewportSize(phone);
  await expect(nav).toBeHidden();
  await expect(menu).toHaveAttribute("aria-expanded", "false");
});

test("keyboard recovery after an empty replay archive on mobile", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await visit(page, "reports");
  const requests: string[] = [];
  page.on("request", (request) => {
    if (new URL(request.url()).pathname === "/api/v1/replay")
      requests.push(request.url());
  });

  const archive = page.getByLabel("CSV, JSON or JSONL");
  await archive.setInputFiles({
    name: "empty.csv",
    mimeType: "text/csv",
    buffer: Buffer.alloc(0),
  });
  await archive.focus();
  await page.keyboard.press("Tab");
  await expect(
    page.getByRole("button", { name: "Replay events" }),
  ).toBeFocused();
  await page.keyboard.press("Enter");
  const error = page.getByRole("alert").filter({
    hasText: "Select a nonempty archive up to 4 MiB",
  });
  await expect(error).toBeVisible();

  // Each segment of the two date-time inputs can be a separate tab stop.
  const format = page.getByLabel("Format");
  for (
    let i = 0;
    i < 24 && !(await format.and(page.locator(":focus")).count());
    i++
  )
    await page.keyboard.press("Shift+Tab");
  await expect(format).toBeFocused();
  await expect(format).toHaveCSS("outline-style", "solid");
  await expect(format).toHaveCSS("outline-width", "2px");
  expect(requests).toEqual([]);
});
