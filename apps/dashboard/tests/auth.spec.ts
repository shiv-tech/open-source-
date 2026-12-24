import { test, expect, type Page } from "@playwright/test";
import { randomUUID } from "node:crypto";

test.use({ baseURL: "http://127.0.0.1:18766", trace: "off" });
async function signIn(page: Page, user: string, password: string) {
  await page.getByLabel("Username").fill(user);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();
}
test("administrator creates a viewer, revokes a key and signs out", async ({
  page,
}) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const viewer = randomUUID();
  await page.goto("/");
  await signIn(page, "root", process.env.SENSORFLOW_TEST_PASSWORD!);
  await page.goto("/#users");
  await page.getByRole("button", { name: "Add user" }).click();
  const modal = page.getByRole("dialog");
  await modal.getByLabel("Username").fill("observer");
  await modal.getByLabel("Password").fill(viewer);
  await modal.getByRole("button", { name: "Create user" }).click();
  await expect(page.getByText("observer", { exact: true })).toBeVisible();
  await page.goto("/#settings");
  await page.getByLabel("Key name").fill("Local integration");
  await page.getByRole("button", { name: "Issue key" }).click();
  await expect(
    page.getByText("Save this key now.", { exact: false }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Revoke" }).click();
  await expect(page.getByText("Revoked", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Sign out" }).click();
  await signIn(page, "observer", viewer);
  await expect(page.getByRole("link", { name: "User management" })).toHaveCount(
    0,
  );
  for (const [route, action] of [
    ["devices", "Add device"],
    ["sensors", "Register sensor"],
    ["alerts", "New rule"],
    ["simulator", "Start scenario"],
    ["settings", "Issue key"],
  ]) {
    await page.goto("/#" + route);
    await expect(
      page.getByRole("navigation").locator("a[aria-current]"),
    ).toHaveAttribute("href", "#" + route);
    await expect(page.getByRole("button", { name: action })).toHaveCount(0);
  }
  await page.goto("/#users");
  await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();
  expect(errors).toEqual([]);
});
