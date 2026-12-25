import type { Reading } from "./types";

export const windowLimit = 1200;

// The timestamp is immutable. Let cached times expire with their raw events.
const times = new WeakMap<Reading["raw"], number>();
export function eventTime({ raw }: Reading) {
  const known = times.get(raw);
  if (known !== undefined) return known;
  const time = Date.parse(raw.timestamp);
  times.set(raw, time);
  return time;
}

export function mergeReadings(
  previous: readonly Reading[],
  batch: readonly Reading[],
  max = windowLimit,
) {
  if (!Number.isSafeInteger(max) || max < 1)
    throw new RangeError("Expected a positive window size");
  const unique = new Map<string, Reading>();
  for (const row of previous) unique.set(row.raw.event_id, row);
  for (const row of batch) unique.set(row.raw.event_id, row);
  // Like Map, stable sort preserves the insertion order of timestamp ties.
  const rows = [...unique.values()].sort((a, b) => eventTime(a) - eventTime(b));
  return rows.length > max ? rows.slice(-max) : rows;
}

export function bySensor(rows: Reading[]) {
  const result = new Map<string, Reading[]>();
  for (const row of rows) {
    const key = row.raw.sensor_id;
    const series = result.get(key) ?? [];
    series.push(row);
    result.set(key, series);
  }
  return result;
}

// During a burst retain the last windowLimit arrivals with O(1) insertions.
export class ReadingBuffer {
  private rows: Reading[] = [];
  private first = 0;
  push(row: Reading) {
    if (this.rows.length < windowLimit) this.rows.push(row);
    else {
      this.rows[this.first] = row;
      this.first = (this.first + 1) % windowLimit;
    }
  }
  drain() {
    const { rows, first } = this;
    if (!rows.length) return rows;
    this.rows = [];
    this.first = 0;
    return first === 0 ? rows : rows.slice(first).concat(rows.slice(0, first));
  }
}
