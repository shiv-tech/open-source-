// Check a local installed wheel with a real browser and no external origins.
import { chromium, expect } from "@playwright/test";
import { existsSync } from "node:fs";
import process from "node:process";
import console from "node:console";
import { URL } from "node:url";

const origin = new URL(process.argv[2]);
if (origin.protocol !== "http:" || origin.hostname !== "127.0.0.1")
  throw new Error("Only the disposable loopback demo is allowed");
const browser = await chromium.launch({
  executablePath:
    process.env.CHROMIUM_PATH ??
    (existsSync("/usr/bin/chromium") ? "/usr/bin/chromium" : undefined),
});
try {
  const page = await browser.newPage({
    viewport: { width: 1440, height: 960 },
  });
  const failures = [];
  page.on("pageerror", (error) => failures.push(error.message));
  await page.route("**/*", (route) => {
    if (new URL(route.request().url()).origin === origin.origin)
      return route.continue();
    failures.push("unexpected external request");
    return route.abort();
  });
  await page.goto(origin.href);
  await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();
  await expect(
    page.getByText("Simulated", { exact: true }).first(),
  ).toBeVisible();
  await expect(page.locator("canvas").first()).toBeVisible();
  const stamp = page.locator("tbody tr:first-child td").first();
  await expect(stamp).toBeVisible();
  await expect(stamp).not.toHaveText(await stamp.textContent(), {
    timeout: 10000,
  });
  await page.goto(origin.href + "#alerts");
  await expect(
    page.getByText("Package check", { exact: false }).first(),
  ).toBeVisible();
  expect(failures).toEqual([]);
  console.log(
    "Installed dashboard rendered live values and the configured alert in Chromium.",
  );
} finally {
  await browser.close();
}
