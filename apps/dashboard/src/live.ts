import {
  useQuery,
  useQueryClient,
  type QueryClient,
} from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { request } from "./api";
import {
  eventTime,
  mergeReadings,
  ReadingBuffer,
  windowLimit,
} from "./readings";
import type { Reading } from "./types";

const recentPath = "measurements?limit=" + windowLimit;
const queryKey = [recentPath];

async function fetchRecent(client: QueryClient, signal: AbortSignal) {
  // Overlay only frames received during this read. Older cached entries
  // can legitimately disappear from the server's window.
  const prior = new Set(client.getQueryData<Reading[]>(queryKey));
  const history = await request<Reading[]>(recentPath, undefined, signal);
  const current = client.getQueryData<Reading[]>(queryKey) ?? [];
  return mergeReadings(
    history,
    current.filter((row) => !prior.has(row)),
  );
}

function decodeFrame(text: string): Reading | undefined {
  try {
    const row: Reading = JSON.parse(text);
    if (
      row?.raw?.event_id &&
      row.raw.sensor_id &&
      Number.isFinite(eventTime(row))
    )
      return row;
  } catch (error) {
    if (!(error instanceof SyntaxError)) throw error;
  }
}

function subscribe(
  pending: ReadingBuffer,
  onConnection: (open: boolean) => void,
) {
  let ended = false;
  let socket: WebSocket | undefined;
  const connect = () => {
    const protocol = location.protocol === "https:" ? "wss://" : "ws://";
    const stream = new WebSocket(protocol + location.host + "/ws/measurements");
    socket = stream;
    stream.onopen = () => {
      if (!ended) onConnection(true);
    };
    stream.onmessage = (message) => {
      const row = decodeFrame(message.data);
      if (row) pending.push(row);
      else stream.close(4002, "Invalid reading");
    };
    stream.onclose = () => {
      if (ended) return;
      onConnection(false);
      timeout = window.setTimeout(connect, 3000);
    };
  };
  let timeout = window.setTimeout(connect, 0);
  return () => {
    ended = true;
    window.clearTimeout(timeout);
    socket?.close();
  };
}

export function useLiveFeed(refresh: number) {
  const client = useQueryClient();
  const [connected, setConnected] = useState(false);
  const [pending] = useState(() => new ReadingBuffer());
  const recent = useQuery({
    queryKey,
    queryFn: ({ signal }) => fetchRecent(client, signal),
    // fetchRecent tracks immutable snapshots by reference, even for rows
    // whose index in the ordered window changes.
    structuralSharing: false,
    refetchInterval: connected ? 60000 : 5000,
  });

  useEffect(
    () =>
      subscribe(pending, (open) => {
        setConnected(open);
        if (open) void client.invalidateQueries({ queryKey });
      }),
    [client, pending],
  );

  useEffect(() => {
    const timer = window.setInterval(() => {
      const batch = pending.drain();
      if (batch.length) {
        client.setQueryData<Reading[]>(queryKey, (old) =>
          mergeReadings(old ?? [], batch),
        );
      }
    }, refresh);
    return () => window.clearInterval(timer);
  }, [client, pending, refresh]);
  return { connected, recent };
}
