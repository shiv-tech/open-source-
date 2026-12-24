import { afterEach, expect, test, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { bySensor, mergeReadings, type Reading } from "./api";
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
