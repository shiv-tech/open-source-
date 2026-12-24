import { expect, type Page } from "@playwright/test";
export const headings = {
  overview: "Overview",
  devices: "Devices",
  sensors: "Sensor explorer",
  live: "Live monitoring",
  alerts: "Alert center",
  history: "Historical analytics",
  signals: "Signal processing",
  anomalies: "Anomaly detection",
  maintenance: "Predictive maintenance",
  pipelines: "Data pipelines",
  simulator: "Virtual simulator",
  reports: "Reports & exports",
  health: "System health",
  users: "User management",
  settings: "Settings",
};
export const visit = async (page: Page, route: keyof typeof headings) => {
  await page.goto("/#" + route);
  await expect(page.locator("h1")).toHaveText(headings[route]);
};
