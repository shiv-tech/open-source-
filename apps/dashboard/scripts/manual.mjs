/* global document */
// Check the compiled manual on a disposable, loopback-only static server.
import { chromium, expect } from "@playwright/test";
import { existsSync } from "node:fs";
import { readdir, readFile } from "node:fs/promises";
import { createServer } from "node:http";
import { once } from "node:events";
import { URL } from "node:url";
import { join, extname, sep } from "node:path";
import console from "node:console";
import process from "node:process";

const site = new URL("../../../site/", import.meta.url);
const files = new Map();
const mime = {
  ".css": "text/css",
  ".svg": "image/svg+xml",
  ".js": "text/javascript",
  ".html": "text/html",
  ".png": "image/png",
  ".json": "application/json",
  ".woff2": "font/woff2",
  ".ico": "image/x-icon",
};
for (const file of await readdir(site, {
  recursive: true,
  withFileTypes: true,
})) {
  if (!file.isFile()) continue;
  const name = join(file.parentPath, file.name).split(sep).join("/");
  const relative = name.slice(site.pathname.length);
  files.set("/" + relative, await readFile(name));
}
const server = createServer((req, res) => {
  const path = req.url.split("?")[0];
  const file = files.get(path);
  if (!file) {
    res.writeHead(404).end();
    return;
  }
  res
    .writeHead(200, {
      "Content-Type": mime[extname(path)] ?? "application/octet-stream",
    })
    .end(file);
});
server.listen(0, "127.0.0.1");
await once(server, "listening");
const origin = "http://127.0.0.1:" + server.address().port;
let browser;
try {
  browser = await chromium.launch({
    executablePath:
      process.env.CHROMIUM_PATH ??
      (existsSync("/usr/bin/chromium") ? "/usr/bin/chromium" : undefined),
  });
  const errors = new Set();
  const page = await browser.newPage();
  page.on("pageerror", (e) => errors.add(e.message));
  page.on("response", (r) => {
    if (!r.ok()) errors.add(r.status() + " " + r.url());
  });
  await page.route("**/*", (route) => {
    const url = new URL(route.request().url());
    if (url.origin === origin) return route.continue();
    errors.add("Request outside the manual: " + url.origin);
    return route.abort();
  });
  const documents = [...files.keys()].filter(
    (f) => f.endsWith(".html") && !f.endsWith("/404.html"),
  );
  expect(documents).toContain("/index.html");
  const ids = new Map();
  const anchors = [];
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    for (const path of documents) {
      await page.goto(origin + path);
      await expect(page.locator("[role=main] h1")).toBeVisible();
      const data = await page.evaluate(async () => {
        await document.fonts.ready;
        return {
          badImages: [...document.images]
            .filter((i) => i.naturalWidth === 0 || !i.alt)
            .map((i) => i.src),
          width: document.documentElement.scrollWidth,
          ids: [...document.querySelectorAll("[id]")].map((o) => o.id),
          links: [...document.links].map((a) => a.href),
        };
      });
      if (data.width > width)
        errors.add(path + " overflows " + width + " at " + data.width);
      if (data.badImages.length)
        errors.add(path + " images: " + data.badImages.join(", "));
      ids.set(path, new Set(data.ids));
      if (width === 1440) {
        for (const link of data.links) {
          const url = new URL(link);
          if (url.origin === origin) anchors.push([path, url]);
        }
      }
      if (
        process.env.MANUAL_SCREENSHOTS &&
        ["/index.html", "/architecture/data-flow.html"].includes(path)
      ) {
        await page.screenshot({
          path: join(
            process.env.MANUAL_SCREENSHOTS,
            "manual-" + width + "-" + path.split("/").pop() + ".png",
          ),
        });
      }
    }
    await page.goto(origin + "/index.html");
    const menu = page.getByRole("button", { name: "Toggle navigation" });
    if (await menu.isVisible()) await menu.click();
    const theme = width === 1440 ? "dark" : "light";
    await page.getByRole("button", { name: "Toggle theme" }).click();
    await page.locator('[data-bs-theme-value="' + theme + '"]').click();
    await expect(page.locator("html")).toHaveAttribute("data-bs-theme", theme);
    await page.getByRole("link", { name: "Search", exact: true }).click();
    await page
      .locator("#mkdocs-search-query")
      .pressSequentially("calibration", { delay: 40 });
    await expect(
      page.locator("#mkdocs-search-results a").first(),
    ).toBeVisible();
    await page.locator("#mkdocs-search-results a").first().click();
    await expect(page.locator("[role=main]")).toContainText(/calibration/i);
  }
  for (const [from, url] of anchors) {
    if (
      !files.has(url.pathname) ||
      (url.hash &&
        !ids.get(url.pathname)?.has(decodeURIComponent(url.hash.slice(1))))
    )
      errors.add(from + " has broken link " + url.pathname + url.hash);
  }
  expect([...errors]).toEqual([]);
  console.log(
    "Verified",
    documents.length,
    "pages at two widths, local resources, links and search.",
  );
} finally {
  await browser?.close();
  server.close();
  server.closeAllConnections();
}
