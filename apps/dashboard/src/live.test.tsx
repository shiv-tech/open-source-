import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, expect, test, vi } from "vitest";
import { usePlant } from "./plant";
import { ReadingBuffer, windowLimit, mergeReadings } from "./readings";
import type { Reading, User } from "./types";

const user: User = {
  id: "id",
  username: "demo",
  org: "lab",
  role: "viewer",
  demo: true,
};
const path = "measurements?limit=1200";
const row = (id: number, value = id) =>
  ({
    raw: {
      event_id: String(id),
      sensor_id: "demo",
      timestamp: new Date(1000 * id).toISOString(),
    },
    value,
  }) as Reading;

class Socket {
  static connections: Socket[] = [];
  onopen?: () => void;
  onclose?: () => void;
  onmessage?: (event: { data: string }) => void;
  close = vi.fn(() => this.onclose?.());
  constructor() {
    Socket.connections.push(this);
  }
  sendRow(reading: Reading) {
    this.onmessage?.({ data: JSON.stringify(reading) });
  }
}

async function mountFeed() {
  vi.useFakeTimers();
  Socket.connections = [];
  vi.stubGlobal("WebSocket", Socket);
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity } },
  });
  client.setQueryData([path], [row(1), row(2)]);
  let complete!: (response: Response) => void;
  const pending = new Promise<Response>((resolve) => {
    complete = resolve;
  });
  const signals: (AbortSignal | undefined)[] = [];
  vi.stubGlobal("fetch", (url: string, options?: RequestInit) => {
    signals.push(options?.signal ?? undefined);
    return url.endsWith(path) ? pending : Promise.resolve(Response.json([]));
  });
  const hook = renderHook((refresh) => usePlant(refresh, user), {
    initialProps: 500,
    wrapper: ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    ),
  });
  await act(() => vi.advanceTimersByTimeAsync(0));
  const socket = Socket.connections[0];
  await act(async () => socket.onopen?.());
  const data = () => client.getQueryData<Reading[]>([path]);
  return {
    ...hook,
    data,
    socket,
    signals,
    respond: (rows: Reading[]) =>
      act(async () => {
        complete(Response.json(rows));
        await vi.advanceTimersByTimeAsync(1);
      }),
  };
}

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

test("slow history cannot replace frames flushed during the request or revive old cache entries", async () => {
  const feed = await mountFeed();
  feed.socket.sendRow(row(2, 200));
  feed.socket.sendRow(row(4));
  await act(() => vi.advanceTimersByTimeAsync(500));
  expect(feed.data()?.map((r) => r.value)).toEqual([1, 200, 4]);
  await feed.respond([row(3), row(2)]);
  expect(feed.data()?.map((r) => r.value)).toEqual([200, 3, 4]);
});

test("changing the refresh interval retains the connection and pending batch", async () => {
  const feed = await mountFeed();
  await feed.respond([row(1)]);
  feed.socket.sendRow(row(2));
  feed.rerender(250);
  await act(() => vi.advanceTimersByTimeAsync(250));
  expect(Socket.connections).toHaveLength(1);
  expect(feed.data()?.map((r) => r.value)).toEqual([1, 2]);
  feed.unmount();
  expect(feed.socket.close).toHaveBeenCalledOnce();
  await act(() => vi.advanceTimersByTimeAsync(5000));
  expect(Socket.connections).toHaveLength(1);
});

test("leaving the workspace cancels in-flight reads and any reconnect", async () => {
  const feed = await mountFeed();
  act(() => feed.socket.onclose?.());
  feed.unmount();
  expect(feed.signals.length).toBeGreaterThan(0);
  expect(feed.signals.at(-1)?.aborted).toBe(true);
  await act(() => vi.advanceTimersByTimeAsync(5000));
  expect(Socket.connections).toHaveLength(1);
});

test("damaged frames trigger a fresh connection without entering the display", async () => {
  const feed = await mountFeed();
  await feed.respond([row(1)]);
  act(() => feed.socket.onmessage?.({ data: "{" }));
  expect(feed.socket.close).toHaveBeenCalledOnce();
  await act(() => vi.advanceTimersByTimeAsync(3000));
  expect(Socket.connections).toHaveLength(2);
  expect(feed.data()).toEqual([row(1)]);
});

test("a burst retains the last arrivals across multiple wraps and the next drain starts fresh", () => {
  const pending = new ReadingBuffer();
  const total = 3 * windowLimit + 87;
  for (let i = 0; i < total; i++) pending.push(row(i));
  const last = pending.drain();
  expect(last.map((r) => r.value)).toEqual(
    Array.from({ length: windowLimit }, (_, i) => i + total - windowLimit),
  );
  pending.push(row(17));
  expect(pending.drain()).toEqual([row(17)]);
  expect(pending.drain()).toEqual([]);
  expect(last).toHaveLength(windowLimit);
});

test("event time windows preserve replacements and stable timestamp ties", () => {
  let actual: Reading[] = [];
  let expected: Reading[] = [];
  for (let i = 0; i < 100; i++) {
    const batch = Array.from({ length: 13 }, (_, j) => {
      const n = (i * 23 + j * 7) % 101;
      const sample = row(n, i * 13 + j);
      const timestamp = new Date(Math.floor(n / 3))
        .toISOString()
        .replace("Z", String(n).padStart(3, "0") + "Z");
      return { ...sample, raw: { ...sample.raw, timestamp } };
    });
    const previous = [...actual];
    actual = mergeReadings(Object.freeze(previous), Object.freeze(batch), 35);
    const unique = new Map(
      [...expected, ...batch].map((r) => [r.raw.event_id, r]),
    );
    expected = [...unique.values()]
      .sort((a, b) => Date.parse(a.raw.timestamp) - Date.parse(b.raw.timestamp))
      .slice(-35);
    expect(actual).toEqual(expected);
  }
  expect(() => mergeReadings([], [], 0)).toThrow(RangeError);
});
