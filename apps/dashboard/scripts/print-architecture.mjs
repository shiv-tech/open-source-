/* global document */
import { chromium, expect } from "@playwright/test";
import console from "node:console";
import { existsSync } from "node:fs";
import { readFile } from "node:fs/promises";
import process from "node:process";
import { URL, fileURLToPath } from "node:url";

const report = new URL(
  "../../../reports/SensorFlow-architecture-review.html",
  import.meta.url,
);
const output = fileURLToPath(
  new URL("SensorFlow-architecture-review.pdf", report),
);
const source = await readFile(report);
const address = "http://127.0.0.1/SensorFlow-architecture-review.html";
const browser = await chromium.launch({
  executablePath:
    process.env.CHROMIUM_PATH ??
    (existsSync("/usr/bin/chromium") ? "/usr/bin/chromium" : undefined),
});
try {
  // A4 with 16 mm side margins. No file access, listener or external assets.
  const page = await browser.newPage({
    offline: true,
    viewport: { width: 672, height: 980 },
  });
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.route("**/*", (route) => {
    if (route.request().url() === address)
      return route.fulfill({ contentType: "text/html", body: source });
    errors.push("Unexpected resource " + route.request().url());
    return route.abort();
  });
  await page.emulateMedia({ media: "print" });
  await page.goto(address);
  const chapters = await page.locator(".chapters a").count();
  expect(chapters).toBeGreaterThan(0);
  await expect(page.locator("article:visible")).toHaveCount(chapters);
  await expect(page.locator(".print-cover")).toBeVisible();
  await expect(page.locator("article img:visible")).toHaveCount(6);
  const hidden = await page
    .locator("article > :is(h1,h2,h3,p,figure,pre,ol,ul,.scroll):not(:visible)")
    .allTextContents();
  expect(hidden.map((text) => text.trim().slice(0, 80))).toEqual([]);
  await page.evaluate(async () => {
    await document.fonts.ready;
    await Promise.all(
      [...document.images].filter((img) => img.src).map((img) => img.decode()),
    );
  });
  const overflow = await page.evaluate(() =>
    [...document.querySelectorAll("article .scroll, article pre, .print-cover")]
      .filter((node) => node.scrollWidth > node.clientWidth + 1)
      .map((node) => node.textContent.trim().slice(0, 90)),
  );
  expect(errors).toEqual([]);
  expect(overflow).toEqual([]);
  await page.pdf({
    path: output,
    preferCSSPageSize: true,
    format: "A4",
    outline: true,
    tagged: true,
    printBackground: true,
  });
  console.log(
    "Printed the cover, " + chapters + " chapters and 6 diagrams to " + output,
  );
} finally {
  await browser.close();
}
