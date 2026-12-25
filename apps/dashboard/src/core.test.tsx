import { afterEach, expect, test, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { bySensor, mergeReadings } from "./readings";
import { type Reading } from "./types";
import { Select, Failure } from "./components";
import { Sparkline } from "./Charts";

afterEach(cleanup);
const row = (i: number) =>
  ({
    raw: {
      event_id: String(i),
      sensor_id: i % 2 ? "odd" : "even",
      timestamp: new Date(1000 * i).toISOString(),
    },
    value: i,
  }) as Reading;

test("late and duplicate updates keep the most recent event-time window", () => {
  const rows = mergeReadings([row(3), row(1)], [row(2), row(3), row(4)], 3);
  expect(rows.map((r) => r.value)).toEqual([2, 3, 4]);
  expect(
    bySensor(rows)
      .get("even")
      ?.map((r) => r.value),
  ).toEqual([2, 4]);
});
test("retry is available to keyboard users", () => {
  const retry = vi.fn();
  render(<Failure error={new Error("Unavailable")} retry={retry} />);
  expect(screen.getByRole("alert").textContent).toContain("Unavailable");
  fireEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(retry).toHaveBeenCalledOnce();
});
test("accessible scenario chooser returns the selected id", () => {
  const choose = vi.fn();
  render(
    <Select label="Scenario" value="a" onChange={choose}>
      <option value="a">A</option>
      <option value="b">B</option>
    </Select>,
  );
  fireEvent.change(screen.getByRole("combobox", { name: "Scenario" }), {
    target: { value: "b" },
  });
  expect(choose).toHaveBeenCalledWith("b");
});
test("constant series render without invalid coordinates", () => {
  const { container } = render(
    <Sparkline rows={[row(1), row(1)]} color="#03a" id="test" />,
  );
  expect(container.querySelector("path")?.getAttribute("d")).toMatch(
    /^M0 25 L260 25/,
  );
});

test("same-origin request forwards CSRF only on changes and expires stale sessions", async () => {
  const { request, ApiError } = await import("./api");
  const csrf = crypto.randomUUID();
  document.cookie = "sf_csrf=" + csrf;
  const fetch = vi
    .fn()
    .mockResolvedValueOnce(Response.json([]))
    .mockResolvedValueOnce(Response.json({ ok: true }))
    .mockResolvedValueOnce(
      Response.json({ error: { message: "expired" } }, { status: 401 }),
    );
  vi.stubGlobal("fetch", fetch);
  const expired = vi.fn();
  window.addEventListener("sessionexpired", expired);
  try {
    await request("alerts");
    expect(fetch.mock.calls[0][1]).toEqual({});
    await request("simulator/pause", {});
    expect(fetch.mock.calls[1][1].headers["X-CSRF-Token"]).toBe(csrf);
    await expect(request("sensors")).rejects.toBeInstanceOf(ApiError);
    expect(expired).toHaveBeenCalledOnce();
  } finally {
    vi.unstubAllGlobals();
    window.removeEventListener("sessionexpired", expired);
    document.cookie = "sf_csrf=; Max-Age=0";
  }
});
test("UTC date boundaries are independent of browser timezone", async () => {
  const { timeRange } = await import("./Analysis");
  const form = new FormData();
  form.set("start", "2025-01-15T13:30");
  expect(timeRange(form).get("start")).toBe("2025-01-15T13:30:00.000Z");
  expect(timeRange(form).has("end")).toBeFalsy();
});

test("a missing measurement breaks the sparkline without compressing time", () => {
  const values = [row(1), row(2), { ...row(3), value: null }, row(4), row(5)];
  const { container } = render(
    <Sparkline rows={values} color="#03a" id="test" />,
  );
  const paths = container.querySelectorAll("path");
  expect(paths[0].getAttribute("d")?.match(/Z/g)).toHaveLength(2);
  expect(paths[1].getAttribute("d")).toBe("M0 42 L65 33 M195 15 L260 6");
});
