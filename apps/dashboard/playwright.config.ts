import { defineConfig } from "@playwright/test";
import { existsSync } from "node:fs";
import { randomUUID } from "node:crypto";

const password = (process.env.SENSORFLOW_TEST_PASSWORD ??= randomUUID());
export default defineConfig({
  testDir: "./tests",
  timeout: 30000,
  workers: 1,
  use: {
    baseURL: "http://127.0.0.1:18765",
    trace: "retain-on-failure",
    launchOptions: {
      executablePath:
        process.env.CHROMIUM_PATH ??
        (existsSync("/usr/bin/chromium") ? "/usr/bin/chromium" : undefined),
    },
  },
  webServer: [
    {
      command:
        "uv run --no-sync python scripts/browser_server.py demo --port 18765",
      cwd: "../..",
      url: "http://127.0.0.1:18765/api/v1/readiness",
      timeout: 30000,
    },
    {
      command:
        "uv run --no-sync python scripts/browser_server.py serve --local-http --port 18766",
      cwd: "../..",
      env: { SENSORFLOW_TEST_PASSWORD: password },
      url: "http://127.0.0.1:18766/api/v1/readiness",
      timeout: 30000,
    },
    {
      command:
        "uv run --no-sync python scripts/browser_server.py demo --port 18767",
      cwd: "../..",
      url: "http://127.0.0.1:18767/api/v1/readiness",
      timeout: 60000,
    },
  ],
});
