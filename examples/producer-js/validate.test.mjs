import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import test from "node:test";
import { fileURLToPath } from "node:url";
import cases from "./cases.json" with { type: "json" };
import { isSensorEvent } from "./validate.mjs";

for (const [group, expected] of [
  ["accept", true],
  ["reject", false],
]) {
  for (const [name, fields] of Object.entries(cases[group])) {
    test(group + " " + name, () => {
      const event = { ...cases.base, ...fields };
      const before = structuredClone(event);
      assert.equal(isSensorEvent(event), expected);
      assert.deepEqual(event, before);
    });
  }
}

test("IDs are supplied explicitly and inherited values cannot fill gaps", () => {
  const { event_id, ...withoutId } = cases.base;
  assert.equal(isSensorEvent(withoutId), false);
  assert.equal(
    isSensorEvent(Object.assign(Object.create({ event_id }), withoutId)),
    false,
  );
});

test("attribute and text limits include the upper endpoint", () => {
  const metadata = Object.fromEntries(
    Array.from({ length: 32 }, (_, i) => ["k" + i, i]),
  );
  metadata.k0 = "a".repeat(512);
  assert.equal(isSensorEvent({ ...cases.base, metadata }), true);
  assert.equal(
    isSensorEvent({ ...cases.base, metadata: { ...metadata, extra: 1 } }),
    false,
  );
  metadata.k0 += "a";
  assert.equal(isSensorEvent({ ...cases.base, metadata }), false);
});

test("numbers must survive JavaScript and JSON transport", () => {
  for (const value of [Infinity, -Infinity, NaN]) {
    assert.equal(isSensorEvent({ ...cases.base, value }), false);
  }
  const sequence_number = Number.MAX_SAFE_INTEGER;
  assert.equal(isSensorEvent({ ...cases.base, sequence_number }), true);
  assert.equal(
    isSensorEvent({ ...cases.base, sequence_number: sequence_number + 1 }),
    false,
  );
});

test("the pump can retry a missing observation without changing IDs", () => {
  const path = fileURLToPath(new URL("./example.mjs", import.meta.url));
  const run = () =>
    execFileSync(process.execPath, [path], { encoding: "utf8" });
  const first = run();
  assert.equal(run(), first);
  const events = first
    .trim()
    .split("\n")
    .map((line) => JSON.parse(line));
  assert.deepEqual(
    events.map((event) => event.value),
    [12.5, null, 0],
  );
  assert.deepEqual(
    events.map((event) => event.quality),
    ["good", "missing", "good"],
  );
  assert.equal(new Set(events.map((event) => event.event_id)).size, 3);
  assert.ok(events.every(isSensorEvent));
});
