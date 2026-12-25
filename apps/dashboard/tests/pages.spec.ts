import { test, expect } from "@playwright/test";
import { readFile } from "node:fs/promises";
import { randomUUID } from "node:crypto";

import { headings, visit } from "./routes";
for (const [width, height] of [
  [1440, 960],
  [820, 1060],
  [390, 844],
]) {
  test("dashboard pages " + width, async ({ page }, testInfo) => {
    test.setTimeout(60000);
    const errors: string[] = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.setViewportSize({ width, height });
    for (const route of Object.keys(headings) as (keyof typeof headings)[]) {
      await visit(page, route);
      await expect(page.getByText("Loading readings…")).toHaveCount(0);
      if (route === "signals")
        await expect(page.locator("canvas")).toHaveCount(2, { timeout: 12000 });
      if (route === "health")
        await expect(page.locator("canvas")).toHaveCount(3);
      if (route === "history")
        await expect(page.locator(".heatmap")).toBeVisible();
      await expect(page.getByRole("alert")).toHaveCount(0);
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth),
        route,
      ).toBeLessThanOrEqual(width);
      if (
        ["history", "signals", "health", "alerts", "maintenance"].includes(
          route,
        )
      ) {
        await page.evaluate(() => document.fonts.ready);
        await page.screenshot({
          path: testInfo.outputPath(route + ".png"),
          fullPage: true,
        });
      }
    }
    expect(errors).toEqual([]);
  });
}
test("open a rule, acknowledge, resolve and disable it", async ({ page }) => {
  const name = "Test threshold " + randomUUID().slice(0, 6);
  await visit(page, "alerts");
  await page.getByRole("button", { name: "New rule" }).click();
  const form = page.getByRole("dialog");
  await form.getByLabel("Rule name").fill(name);
  await form.getByLabel("Sensor").selectOption("motor-temp");
  await form.getByLabel("Threshold").fill("1");
  await form.getByRole("button", { name: "Create rule" }).click();
  const item = page.getByRole("listitem").filter({ hasText: name });
  await expect(item).toBeVisible({ timeout: 12000 });
  await item.getByRole("button", { name: "Acknowledge" }).click();
  await expect(item.getByText("Acknowledged by Demo operator")).toBeVisible();
  await item.getByRole("button", { name: "Resolve" }).click();
  await expect(item.getByText("resolved", { exact: true })).toBeVisible();
  const row = page.getByRole("row").filter({ hasText: name });
  await row.getByRole("button", { name: "Disable" }).click();
  await form.getByRole("button", { name: "Disable rule" }).click();
  await expect(row.getByText("Disabled")).toBeVisible();
  await row.getByRole("button", { name: "Enable" }).click();
  await expect(row.getByText("Enabled")).toBeVisible();
});
test("download event archives and replay them idempotently", async ({
  page,
}, testInfo) => {
  await visit(page, "reports");
  for (const fmt of ["csv", "json"]) {
    await page.getByLabel("Format").selectOption(fmt);
    await page.getByLabel("Maximum rows").fill("10");
    const pending = page.waitForEvent("download");
    await page.getByRole("button", { name: "Download archive" }).click();
    const file = await pending;
    const path = testInfo.outputPath(file.suggestedFilename());
    await file.saveAs(path);
    const data = await readFile(path, "utf8");
    expect(data).toContain("event_id");
    if (fmt === "json") expect(JSON.parse(data)).toHaveLength(10);
    await page.getByLabel("CSV, JSON or JSONL").setInputFiles(path);
    const receipt = page.waitForResponse((r) =>
      r.url().includes("replay?format=" + fmt),
    );
    await page.getByRole("button", { name: "Replay events" }).click();
    expect((await receipt).ok()).toBeTruthy();
    await expect(page.getByText(/Stored 0 · Duplicates 10/)).toBeVisible();
  }
});

test("register a sensor, revise a pipeline and observe a simulated crossing", async ({
  page,
}) => {
  await visit(page, "devices");
  await page.getByRole("button", { name: "Add device" }).click();
  const modal = page.getByRole("dialog");
  await modal.getByLabel("Identifier").fill("lab-test");
  await modal.getByLabel("Display name").fill("Test box");
  await modal.getByRole("button", { name: "Add device" }).click();
  await expect(page.locator("h1")).toHaveText("Test box");
  await page.getByRole("button", { name: "Register sensor" }).click();
  await modal.getByLabel("Identifier").fill("lab-temp");
  await modal.getByLabel("Display name").fill("Temperature probe");
  await modal.getByRole("button", { name: "Register sensor" }).click();
  await expect(page.locator("h1")).toHaveText("Temperature probe");
  await visit(page, "pipelines");
  await page.getByLabel("Sensor", { exact: true }).selectOption("motor-temp");
  await page
    .getByRole("combobox", { name: "Smoothing", exact: true })
    .selectOption("mean");
  await page
    .getByRole("combobox", { name: "Detection method" })
    .selectOption("static");
  await expect(page.getByLabel("Lower limit")).toHaveValue("");
  await expect(page.getByLabel("Upper limit")).toHaveValue("");
  await page.getByLabel("Upper limit").fill("1");
  await page.getByRole("button", { name: "Save revision" }).click();
  await expect(page.getByText("Revision 1")).toBeVisible();
  await visit(page, "anomalies");
  await page.getByLabel("Filter anomalies").selectOption("motor-temp");
  await expect(page.getByText(/above upper bound 1/).first()).toBeVisible({
    timeout: 12000,
  });
  await expect(page.getByText("v1", { exact: true }).first()).toBeVisible();
});
test("inspect raw data, compare, filter, project and run a model", async ({
  page,
}) => {
  test.setTimeout(60000);
  await visit(page, "live");
  await page.getByRole("button", { name: "Freeze view" }).click();
  await expect(page.getByText(/Frozen at /)).toBeVisible();
  await page.getByRole("button", { name: "Resume view" }).click();
  await page.getByLabel("Compare with").selectOption("motor-amp");
  await expect(page.locator(".series-key")).toContainText("Motor current");
  await visit(page, "history");
  await page.getByLabel("Group by").selectOption("60");
  await page.getByRole("button", { name: "Apply" }).click();
  await expect(page.locator(".heatmap")).toBeVisible();
  await page.getByLabel("From (UTC)").fill("2099-01-01T00:00");
  await page.getByRole("button", { name: "Apply" }).click();
  await expect(page.getByText("No readings for this range")).toBeVisible();
  await visit(page, "signals");
  await page.getByLabel("Filter", { exact: true }).selectOption("ema");
  await page.getByLabel("Alpha", { exact: true }).selectOption("0.75");
  await expect(page.locator("canvas")).toHaveCount(2);
  await visit(page, "maintenance");
  await page.getByLabel("Upper limit").fill("75");
  await page.getByRole("button", { name: "Project trend" }).click();
  await expect(page.getByText(/Time to 75/)).toBeVisible();
  const response = await page.request.get("/api/v1/system/metrics");
  if ((await response.json()).features.ml) {
    await page.getByRole("button", { name: "Train version" }).click();
    await expect(page.getByText("Synthetic data", { exact: true })).toBeVisible(
      { timeout: 20000 },
    );
    await page.getByRole("button", { name: "Run on latest readings" }).click();
    await expect(page.getByText(/One sample ahead/)).toBeVisible({
      timeout: 20000,
    });
  } else {
    await expect(page.getByText(/Install the optional ml extra/)).toBeVisible();
  }
});

test("offline API documentation, stalled stream and retry", async ({
  page,
}) => {
  const requests: string[] = [];
  page.on("request", (r) => requests.push(r.url()));
  await page.goto("/docs");
  await page.getByRole("searchbox").fill("measurements/batch");
  const entry = page
    .locator("details:visible")
    .filter({ hasText: "/api/v1/measurements/batch" });
  await expect(entry).toHaveCount(1);
  await entry.locator("summary").click();
  await expect(entry.locator("pre")).toContainText("BearerKey");
  expect(
    requests.every((url) => new URL(url).hostname === "127.0.0.1"),
  ).toBeTruthy();
  await page.routeWebSocket("**/ws/measurements", (socket) => socket.close());
  const path = "**/api/v1/measurements?limit=1200";
  await page.route(path, (r) =>
    r.fulfill({
      status: 503,
      json: { error: { message: "History unavailable" } },
    }),
  );
  await page.goto("/");
  await expect(page.getByRole("alert")).toContainText("History unavailable");
  await page.unroute(path);
  await page.getByRole("button", { name: "Retry" }).click();
  await expect(page.locator(".measurements tr").last()).toBeVisible();
  await expect(page.getByRole("alert")).toHaveCount(0);
  await expect(page.locator("header").getByText("Offline")).toBeVisible();
});

test("switching filters sends only the active parameter and remembers earlier choices", async ({
  page,
}) => {
  await visit(page, "signals");
  const filter = page.getByLabel("Filter", { exact: true });
  await page.getByLabel("Window", { exact: true }).selectOption("9");
  for (const [method, keys] of [
    ["low_pass", ["method", "cutoff"]],
    ["ema", ["method", "alpha"]],
    ["normalize", ["method"]],
    ["mean", ["method", "window"]],
  ] as const) {
    const [response] = await Promise.all([
      page.waitForResponse((res) => {
        const url = new URL(res.url());
        return (
          url.pathname.startsWith("/api/v1/signals/") &&
          url.searchParams.get("method") === method
        );
      }),
      filter.selectOption(method),
    ]);
    expect(response.ok()).toBeTruthy();
    expect([...new URL(response.url()).searchParams.keys()]).toEqual(keys);
  }
  await expect(page.getByLabel("Window", { exact: true })).toHaveValue("9");
});
