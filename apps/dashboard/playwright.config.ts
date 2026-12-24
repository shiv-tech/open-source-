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
      command: "uv run --no-sync sensorflow demo --port 18765",
      cwd: "../..",
      env: { SENSORFLOW_HOME: ".sensorflow/browser-" + randomUUID() },
      url: "http://127.0.0.1:18765/api/v1/readiness",
      timeout: 30000,
    },
    {
      command: "uv run --no-sync sensorflow serve --local-http --port 18766",
      cwd: "../..",
      env: {
        SENSORFLOW_HOME: ".sensorflow/auth-browser-" + randomUUID(),
        SENSORFLOW_BOOTSTRAP_USER: "root",
        SENSORFLOW_BOOTSTRAP_PASSWORD: password,
      },
      url: "http://127.0.0.1:18766/api/v1/readiness",
      timeout: 30000,
    },
  ],
});
