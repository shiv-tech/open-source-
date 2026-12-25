/* global document */
import AxeBuilder from "@axe-core/playwright";
import { chromium, expect } from "@playwright/test";
import console from "node:console";
import { existsSync } from "node:fs";
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import process from "node:process";
import { URL } from "node:url";

// Load the same single file a reviewer gets, with all network connections offline.
const root = new URL("../../../", import.meta.url);
const html = await readFile(
  new URL("reports/SensorFlow-architecture-review.html", root),
);
const file = new URL("http://127.0.0.1/SensorFlow-architecture-review.html");
const matrix = JSON.parse(
  await readFile(
    new URL("benchmarks/results/architecture/capacity.json", root),
    "utf8",
  ),
);
const series = await Promise.all(
  [1, 2, 3].map(async (n) => {
    const raw = await readFile(
      new URL(
        "benchmarks/results/architecture/sampling/sampling-" + n + ".json",
        root,
      ),
      "utf8",
    );
    return JSON.parse(raw).results;
  }),
);
const cursorLateness = await Promise.all(
  [1, 2, 3].map(async (n) => {
    const raw = await readFile(
      new URL(
        "benchmarks/results/architecture/mixed/registry/cursor-" + n + ".json",
        root,
      ),
      "utf8",
    );
    return JSON.parse(raw).result.late_ticks;
  }),
);
const profiles = new Map();
for (const limit of [128, 256, 512]) {
  const trials = await Promise.all(
    [1, 2, 3].map(async (n) => {
      const raw = await readFile(
        new URL(
          "benchmarks/results/architecture/groups/group-" +
            limit +
            "-" +
            n +
            ".json",
          root,
        ),
        "utf8",
      );
      return JSON.parse(raw);
    }),
  );
  profiles.set(limit, trials);
}
const format = (value) =>
  Number(value.toFixed(3)).toLocaleString("en-US", {
    maximumFractionDigits: 3,
  });
const browser = await chromium.launch({
  executablePath:
    process.env.CHROMIUM_PATH ??
    (existsSync("/usr/bin/chromium") ? "/usr/bin/chromium" : undefined),
});
try {
  const context = await browser.newContext({ offline: true });
  const errors = new Set();
  const page = await context.newPage();
  page.on("pageerror", (error) => errors.add(error.message));
  page.on("console", (entry) => {
    if (entry.type() === "error") errors.add(entry.text());
  });
  await page.route("**/*", (route) => {
    const url = route.request().url();
    if (url === file.href)
      return route.fulfill({ contentType: "text/html", body: html });
    errors.add("Unexpected resource request " + url);
    return route.abort();
  });
  await page.goto(file.href);
  const structure = await page.evaluate(() => ({
    broken: [...document.links]
      .filter(
        (link) =>
          link.getAttribute("href").startsWith("#") &&
          !document.getElementById(decodeURIComponent(link.hash.slice(1))),
      )
      .map((link) => link.hash),
    ids: [...document.querySelectorAll("[id]")].map((item) => item.id),
    plots: JSON.parse(document.getElementById("metrics-data").textContent)
      .plots,
    images: [...document.querySelectorAll("article img")].map(
      (item) =>
        item.naturalWidth > 0 &&
        item.src.startsWith("data:image/svg+xml") &&
        !!item.alt,
    ),
  }));
  expect(structure.broken).toEqual([]);
  expect(new Set(structure.ids).size).toBe(structure.ids.length);
  expect(structure.images.length).toBeGreaterThanOrEqual(7);
  expect(structure.images.every(Boolean)).toBeTruthy();
  expect(structure.plots.length).toBe(6);
  expect(matrix.scenarios.length).toBe(9);
  const nav = page.locator("nav a");
  const chapterIds = await page
    .locator("article")
    .evaluateAll((items) => items.map((item) => "#" + item.id));
  expect(chapterIds).toHaveLength(17);
  expect(chapterIds).toContain("#lab");
  expect(chapterIds).toContain("#upgrades");
  expect(chapterIds).toContain("#maintenance");
  expect(chapterIds).toContain("#dispatch");
  const contents = await page
    .locator(".chapters a")
    .evaluateAll((items) => items.map((item) => item.hash));
  expect(contents).toEqual(chapterIds);
  expect(await nav.count()).toBe(chapterIds.length + 1);
  const screenshots = process.env.REVIEW_SCREENSHOTS;
  const snapshot = async (width, name) => {
    if (screenshots)
      await page.screenshot({
        path: join(screenshots, name + "-" + width + ".png"),
      });
  };
  for (const width of [1440, 390, 320]) {
    await page.setViewportSize({ width, height: width === 1440 ? 960 : 844 });
    await page.goto(file.href + "#top");
    await page.reload();
    await expect(page.locator("article:visible")).toHaveCount(1);
    for (const link of await nav.all()) {
      await link.click();
      await expect(link).toHaveAttribute("aria-current", "page");
      await expect(page.locator("article:visible")).toHaveCount(1);
      const id = (await link.getAttribute("href")).slice(1);
      await expect(page.locator("#" + id)).toBeInViewport();
      if (
        (await page.evaluate(() => document.documentElement.scrollWidth)) >
        width
      )
        errors.add(id + " overflow at " + width);
      if (width === 1440 && !id.includes("--")) {
        const results = await new AxeBuilder({ page })
          .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
          .analyze();
        for (const violation of results.violations)
          errors.add(
            id +
              " " +
              violation.id +
              " " +
              violation.nodes[0].target.join(", "),
          );
      }
      if (id === "review") {
        await snapshot(width, "review");
        for (const [index, plot] of structure.plots.entries()) {
          await page.locator("#benchmark").selectOption({ index });
          const [before, after] = plot.runs.map(
            (values) => [...values].sort((a, b) => a - b)[1],
          );
          await expect(page.locator("#oldval")).toHaveText(
            format(before) + " " + plot.unit,
          );
          await expect(page.locator("#newval")).toHaveText(
            format(after) + " " + plot.unit,
          );
          const worse = plot.unit === "ms" ? after > before : after < before;
          expect(
            await page
              .locator("#change")
              .evaluate((node) => node.classList.contains("caution")),
          ).toBe(worse);
        }
        await page.locator("summary").click();
        await expect(page.locator("#runs")).toContainText("120");
        await expect(page.locator("#newval")).toHaveText("140 ms");
      }
      if (id === "tests") {
        const sizes = page.locator("#groupSize");
        for (const [batch, trials] of profiles) {
          await sizes.selectOption(String(batch));
          const middle = (fn) => trials.map(fn).sort((a, b) => a - b)[1];
          const late = trials.reduce(
            (total, trial) => total + trial.result.late_ticks,
            0,
          );
          await expect(page.locator("#groupSchedule")).toHaveText(
            late + " of 180 ticks finished late",
          );
          await expect(page.locator("#postTime")).toHaveText(
            format(middle((t) => t.result.endpoints.post.p95_ms)) + " ms",
          );
          await expect(page.locator("#tickTime")).toHaveText(
            format(middle((t) => t.result.work.p95_ms)) + " ms",
          );
          const row = page
            .locator("#tests--postgresql-commit-groups ~ .scroll")
            .first()
            .locator("tbody tr")
            .filter({
              has: page.getByRole("cell", { name: String(batch), exact: true }),
            });
          const cells = await row.getByRole("cell").allTextContents();
          await expect(page.locator("#postTime")).toHaveText(cells[4] + " ms");
          await expect(page.locator("#tickTime")).toHaveText(cells[7] + " ms");
          const detail = page.locator("#phaseDetail");
          await expect(detail).toContainText(
            Math.ceil(1000 / batch) + " commits",
          );
          await expect(detail).toContainText(
            format(middle((t) => t.stages.commit.total_ms / 60)) + " ms",
          );
          await expect(detail).toContainText(
            format(
              middle(
                (t) => (t.stages.write.total_ms + t.stages.ack.total_ms) / 60,
              ),
            ) + " ms",
          );
          for (const stage of ["post", "tick"]) {
            const time = middle((t) =>
              stage === "post"
                ? t.result.endpoints.post.p95_ms
                : t.result.work.p95_ms,
            );
            const bar = page.locator("#" + stage + "bar");
            expect(
              await bar.evaluate((node) => node.classList.contains("caution")),
            ).toBe(time > 1000);
          }
        }
        await page
          .locator("#tests--postgresql-commit-groups")
          .evaluate((node) => node.scrollIntoView());
        await snapshot(width, "groups");
      }
      if (id === "sizing") {
        for (const row of matrix.scenarios) {
          await page.locator("#fleet").selectOption(String(row.Sensors));
          await page.locator("#hz").selectOption(String(row.Hz));
          await expect(page.locator(".numbers dd")).toHaveText(
            [
              "Events/s",
              "Peak events/s",
              "Mbit/s",
              "GB/day",
              "Journal s",
              "Beyond journal",
            ].map((k) => format(row[k])),
          );
          const scheduled = 20 * row["Events/s"];
          const middle = series
            .map(
              (cases) =>
                cases.find((c) => c.hz === row.Hz && c.sensors === row.Sensors)
                  .verified_ids,
            )
            .sort((a, b) => a - b)[1];
          await expect(page.locator("#submitted")).toHaveText(
            format(middle) +
              " of " +
              format(scheduled) +
              " scheduled readings stored",
          );
          await expect(page.locator("#observedDetail")).toContainText(
            ((middle * 100) / scheduled).toFixed(2) + "%",
          );
          if (row.Sensors === 10000 && row.Hz === 0.1) {
            await expect(page.locator("#mixed")).toBeVisible();
            await expect(page.locator("#mixedDetail")).toContainText(
              new Intl.ListFormat("en-US").format(cursorLateness.map(String)),
            );
            await expect(page.locator("#mixedDetail")).toContainText(
              "60,000 timed events",
            );
          } else {
            await expect(page.locator("#mixed")).toBeHidden();
          }
          await expect(page.locator("#backlog")).toContainText(
            row["Drain s"] === null
              ? "cannot catch up"
              : format(row["Drain s"]) + " seconds",
          );
        }
        await snapshot(width, "sizing");
      }
      if (id === "flow") {
        await page.locator("#flow .expand").first().click();
        await expect(page.locator("dialog")).toBeVisible();
        await page.keyboard.press("Escape");
        await expect(page.locator("dialog")).not.toBeVisible();
      }
    }
    await page.locator("footer a").click();
    await expect(page.locator(chapterIds.at(-1))).toBeVisible();
    await expect(page.locator("header")).toBeInViewport();
  }
  expect([...errors]).toEqual([]);
  console.log(
    "Verified " +
      chapterIds.length +
      " chapters, 6 comparisons, 3 PostgreSQL batch sizes, 9 workload estimates and measured schedules, and",
    structure.images.length,
    "diagrams offline at three widths. Automated WCAG A/AA checks passed on desktop.",
  );
} finally {
  await browser.close();
}
