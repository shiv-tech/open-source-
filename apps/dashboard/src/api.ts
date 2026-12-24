import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";

import type { Episode, Metrics, User } from "./types";

export interface Device {
  id: string;
  name: string;
  location: string;
  simulated: boolean;
}
export interface Sensor {
  id: string;
  device_id: string;
  name: string;
  sensor_type: string;
  unit: string;
  interval: number;
}
export interface Reading {
  raw: {
    event_id: string;
    device_id: string;
    sensor_id: string;
    timestamp: string;
    value: number | null;
    unit: string;
    sequence_number: number;
    source_protocol: string;
    quality: string;
    location: string;
    received_at: string;
    metadata?: Record<string, unknown>;
  };
  value: number | null;
  unit: string;
  late: boolean;
  pipeline: string;
  lineage: string[];
  anomaly_score: number | null;
  explanation: string | null;
}
export interface Simulator {
  enabled: boolean;
  state: "paused" | "running" | "stopped";
  scenario: string;
  name: string;
  seed: number;
  seconds: number;
  scenarios: string[];
  sensor_ids: string[];
  last_error?: string | null;
}
export type Action = "start" | "stop" | "pause" | "resume" | "reset";
export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}
export function csrf() {
  const cookie = document.cookie
    .split("; ")
    .find((val) => val.startsWith("sf_csrf="));
  return { "X-CSRF-Token": cookie?.slice("sf_csrf=".length) ?? "" };
}
export async function request<T>(path: string, body?: unknown): Promise<T> {
  const response = await fetch(
    "/api/v1/" + path,
    body === undefined
      ? {}
      : {
          method: "POST",
          headers: { "Content-Type": "application/json", ...csrf() },
          body: JSON.stringify(body),
        },
  );
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    if (
      response.status === 401 &&
      path !== "auth/login" &&
      path !== "auth/me"
    ) {
      window.dispatchEvent(new Event("sessionexpired"));
    }
    throw new ApiError(
      response.status,
      data?.error?.message ?? "Request failed (" + response.status + ")",
    );
  }
  return response.json();
}

export function useResource<T>(
  path: string,
  interval: number | false = false,
  enabled = true,
) {
  return useQuery({
    queryKey: [path],
    queryFn: () => request<T>(path),
    refetchInterval: interval,
    enabled,
  });
}

export function mergeReadings(
  previous: Reading[],
  batch: Reading[],
  max = 1200,
) {
  const map = new Map(previous.map((r) => [r.raw.event_id, r]));
  for (const r of batch) map.set(r.raw.event_id, r);
  return [...map.values()]
    .sort((a, b) => Date.parse(a.raw.timestamp) - Date.parse(b.raw.timestamp))
    .slice(-max);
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

const recentPath = "measurements?limit=1200";

export function usePlant(refresh: number, user: User) {
  const client = useQueryClient();
  const [connected, setConnected] = useState(false);
  const devices = useResource<Device[]>("devices?limit=5000", 30000);
  const sensors = useResource<Sensor[]>("sensors?limit=5000", 30000);
  const metrics = useResource<Metrics>("system/metrics", 5000);
  const alerts = useResource<Episode[]>("alerts?status=open&limit=100", 5000);
  const simulator = useResource<Simulator>("simulator", 5000);
  const recent = useQuery({
    queryKey: [recentPath],
    queryFn: async () =>
      mergeReadings([], await request<Reading[]>(recentPath)),
    refetchInterval: connected ? 60000 : 5000,
  });
  const control = useMutation({
    mutationFn: ({ action, scenario }: { action: Action; scenario?: string }) =>
      request<Simulator>(
        "simulator/" +
          action +
          (scenario ? "?scenario=" + encodeURIComponent(scenario) : ""),
        {},
      ),
    onSuccess: (data) => {
      client.setQueryData(["simulator"], data);
      void client.invalidateQueries();
    },
  });
  useEffect(() => {
    let ended = false;
    let socket: WebSocket | undefined;
    let timeout: number | undefined;
    const pending: Reading[] = [];
    const connect = () => {
      socket = new WebSocket(
        (location.protocol === "https:" ? "wss://" : "ws://") +
          location.host +
          "/ws/measurements",
      );
      socket.onopen = () => {
        if (ended) return;
        setConnected(true);
        void client.invalidateQueries({ queryKey: [recentPath] });
      };
      socket.onmessage = (message) => {
        pending.push(JSON.parse(message.data));
        if (pending.length > 1200) pending.shift();
      };
      socket.onclose = () => {
        if (ended) return;
        setConnected(false);
        timeout = window.setTimeout(connect, 3000);
      };
    };
    timeout = window.setTimeout(connect, 0);
    const timer = window.setInterval(() => {
      if (pending.length) {
        const batch = pending.splice(0);
        client.setQueryData<Reading[]>([recentPath], (old) =>
          mergeReadings(old ?? [], batch),
        );
      }
    }, refresh);
    return () => {
      ended = true;
      window.clearTimeout(timeout);
      window.clearInterval(timer);
      socket?.close();
    };
  }, [client, refresh]);
  const rows = recent.data;
  const series = useMemo(() => bySensor(rows ?? []), [rows]);
  const all = [devices, sensors, simulator, recent];
  return {
    user,
    configure: ["administrator", "engineer"].includes(user.role),
    operate: user.role !== "viewer",
    metrics: metrics.data,
    metricsError: metrics.error,
    openAlerts: alerts.data ?? [],
    refresh,
    devices: devices.data ?? [],
    sensors: sensors.data ?? [],
    sim: simulator.data,
    control,
    series,
    rows: rows ?? [],
    connected,
    loading: all.some((q) => q.isPending),
    error: all.find((q) => q.error)?.error,
    retry: () => void client.invalidateQueries(),
  };
}
export type Plant = ReturnType<typeof usePlant>;
export const clock = (date: string | number) =>
  new Date(date).toISOString().slice(11, 19);
export const format = (n: number | null | undefined, digits = 2) =>
  n == null
    ? "—"
    : n.toLocaleString("en-US", {
        minimumFractionDigits: digits,
        maximumFractionDigits: digits,
      });
export const colors = [
  "#21d4c4",
  "#a78bfa",
  "#58aaff",
  "#f6ad53",
  "#ef7184",
  "#70ce84",
];
export const color = (i: number) => colors[i % colors.length];
