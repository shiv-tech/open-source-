import { expect, test } from "@playwright/test";
import { visit } from "./routes";

test("health distinguishes an undated journal, overdue rules, and an empty backlog", async ({
  page,
}, testInfo) => {
  let occupied = true;
  await page.route("**/api/v1/system/metrics", async (route) => {
    const response = await route.fetch();
    const current = await response.json();
    await route.fulfill({
      response,
      json: {
        ...current,
        buffered: occupied ? 3 : 0,
        undated_buffered_events: occupied ? 1 : 0,
        oldest_buffered_seconds: null,
        rules_due: occupied ? 7 : 0,
        rule_lateness_seconds: occupied ? 125 : null,
        timer_faults: occupied ? 2 : 0,
        notifications_pending: occupied ? 4 : 0,
        oldest_notification_seconds: occupied ? 0 : null,
        notifications_failed: occupied ? 1 : 0,
      },
    });
  });
  await page.setViewportSize({ width: 390, height: 844 });
  await visit(page, "health");
  const journal = page.getByRole("region", { name: "Local journal" });
  const rules = page.getByRole("region", { name: "Rules and notifications" });
  await expect(journal.getByText("Unknown", { exact: true })).toBeVisible();
  await expect(journal.getByText(/predate admission/)).toBeVisible();
  await expect(rules.getByText("2.1 min", { exact: true })).toBeVisible();
  await expect(rules.getByText("0.0 s", { exact: true })).toBeVisible();
  await expect(
    rules.getByText("sensorflow alerts faults --demo"),
  ).toBeVisible();
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(390);
  await page.screenshot({
    path: testInfo.outputPath("repair.png"),
    fullPage: true,
  });
  occupied = false;
  await page.getByRole("button", { name: "Refresh", exact: true }).click();
  await expect(journal.getByText("Empty")).toBeVisible();
  await expect(rules.getByText("None due")).toBeVisible();
  await expect(rules.getByText("Empty")).toBeVisible();
  await expect(rules.getByText(/deferred checks/)).toHaveCount(0);
});
