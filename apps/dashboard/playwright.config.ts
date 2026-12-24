import { defineConfig } from "@playwright/test";
import { existsSync } from "node:fs";
import { randomUUID } from "node:crypto";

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
  webServer: {
    command: "uv run --no-sync sensorflow demo --port 18765",
    cwd: "../..",
    env: { SENSORFLOW_HOME: ".sensorflow/browser-" + randomUUID() },
    url: "http://127.0.0.1:18765/api/v1/readiness",
    timeout: 30000,
  },
});
