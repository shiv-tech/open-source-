import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useMemo } from "react";
import type {
  Action,
  Device,
  Episode,
  Metrics,
  Sensor,
  Simulator,
  User,
} from "./types";
import { request, useResource } from "./api";
import { useLiveFeed } from "./live";
import { bySensor } from "./readings";

export const registryLimit = 5000;

export function usePlant(refresh: number, user: User) {
  const client = useQueryClient();
  const { connected, recent } = useLiveFeed(refresh);
  const devices = useResource<Device[]>(
    "devices?limit=" + registryLimit,
    30000,
  );
  const sensors = useResource<Sensor[]>(
    "sensors?limit=" + registryLimit,
    30000,
  );
  const metrics = useResource<Metrics>("system/metrics", 5000);
  const alerts = useResource<Episode[]>("alerts?status=open&limit=100", 5000);
  const simulator = useResource<Simulator>("simulator", 5000);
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
