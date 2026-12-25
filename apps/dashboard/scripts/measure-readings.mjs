// Run the same driver against two trusted checkouts. No DOM or API is involved.
import { createHash } from "node:crypto";
import { existsSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { performance } from "node:perf_hooks";
import process from "node:process";
import { fileURLToPath, pathToFileURL } from "node:url";

const src = resolve(process.argv[2] ?? ".", "apps/dashboard/src");
const modulePath = resolve(
  src,
  existsSync(resolve(src, "readings.ts")) ? "readings.ts" : "api.ts",
);
const { mergeReadings } = await import(pathToFileURL(modulePath));
const sha256 = (file) =>
  createHash("sha256").update(readFileSync(file)).digest("hex");
const size = 1200;
const updates = 160;
const repetitions = 5;

function reading(i, value = i) {
  // Include sub-millisecond ties and genuinely late samples.
  const offset = i % 23 === 0 ? 35 : 0;
  const timestamp = new Date(Date.UTC(2025, 0, 1) + Math.floor(i / 3) - offset)
    .toISOString()
    .replace("Z", String(i % 1000).padStart(3, "0") + "Z");
  return {
    raw: { event_id: String(i), sensor_id: String(i % 80), timestamp },
    value,
  };
}

function input(batchSize) {
  const initial = Array.from({ length: size }, (_, i) => reading(i));
  const batches = Array.from({ length: updates }, (_, update) =>
    Array.from({ length: batchSize }, (_, j) => {
      const i = size + update * batchSize + j;
      return i % 11 ? reading(i) : reading(i - 8, -i);
    }),
  );
  return { initial, batches };
}

function measure(batchSize) {
  function exercise({ initial, batches }, digest) {
    let window = initial;
    for (const batch of batches) {
      window = mergeReadings(window, batch, size);
      if (window.length !== size) throw new Error("Unexpected window size");
      if (digest)
        digest.update(
          JSON.stringify(window.map((row) => [row.raw.event_id, row.value])),
        );
    }
  }
  const digest = createHash("sha256");
  exercise(input(batchSize), digest); // Warm up and hash every output outside the timed trials.
  const duration = [];
  for (let i = 0; i < repetitions; i++) {
    // Fresh event objects per trial, with no time cache from earlier runs.
    const fixture = input(batchSize);
    const start = performance.now();
    exercise(fixture);
    duration.push(+(performance.now() - start).toFixed(3));
  }
  return {
    batch_size: batchSize,
    windows_sha256: digest.digest("hex"),
    elapsed_ms: duration,
  };
}

process.stdout.write(
  JSON.stringify(
    {
      node: process.version,
      driver_sha256: sha256(fileURLToPath(import.meta.url)),
      module_sha256: sha256(modulePath),
      window_limit: size,
      updates,
      trials: [12, 256].map(measure),
    },
    null,
    2,
  ) + "\n",
);
