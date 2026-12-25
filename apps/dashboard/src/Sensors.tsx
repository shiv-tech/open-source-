import { useState } from "react";
import {
  Activity,
  Gauge,
  Thermometer,
  Zap,
  Waves,
  Wind,
  Radio,
  type LucideIcon,
} from "lucide-react";
import { format, clock } from "./format";
import { Empty, SensorSelect, Status } from "./components";
import type { Plant } from "./plant";
import type { Sensor, Reading } from "./types";

const icons = new Map<string, LucideIcon>([
  ["temperature", Thermometer],
  ["pressure", Gauge],
  ["vibration", Activity],
  ["rotational_speed", Gauge],
  ["current", Zap],
  ["power", Zap],
  ["voltage", Zap],
  ["flow_rate", Waves],
  ["humidity", Wind],
]);
export function signalIcon(type: string) {
  return icons.get(type) ?? Radio;
}

export function useSensor(plant: Plant, id?: string) {
  const [current, choose] = useState(id);
  const sensor =
    plant.sensorById.get(current ?? "") ?? plant.preferredSensors[0];
  return {
    sensor,
    select: sensor ? (
      <SensorSelect id={sensor.id} choose={choose} items={plant.sensors} />
    ) : null,
  };
}
export function NoSensor() {
  return (
    <Empty>
      Start a{" "}
      <a className="link" href="#simulator">
        simulation
      </a>{" "}
      or register a sensor first.
    </Empty>
  );
}

export function Measurements({
  plant,
  sensor,
  rows = plant.rows,
}: {
  plant: Plant;
  sensor?: Sensor;
  rows?: Reading[];
}) {
  const items = rows.slice(-8).reverse();
  if (!items.length) return <Empty>Waiting for a reading</Empty>;
  return (
    <div className="table-wrap">
      <table className="measurements">
        <thead>
          <tr>
            <th>Time (UTC)</th>
            <th>Sensor</th>
            <th>Device</th>
            <th>Value</th>
            <th>Quality</th>
            <th>Source</th>
          </tr>
        </thead>
        <tbody>
          {items.map(({ raw, value, unit }) => (
            <tr key={raw.event_id}>
              <td className="mono">{clock(raw.timestamp)}</td>
              <td>
                <a href={"#sensors/" + raw.sensor_id}>
                  {sensor?.name ??
                    plant.sensorById.get(raw.sensor_id)?.name ??
                    raw.sensor_id}
                </a>
              </td>
              <td>
                {plant.deviceById.get(raw.device_id)?.name ?? raw.device_id}
              </td>
              <td className="mono bright">
                {format(value)} {unit}
              </td>
              <td>
                <Status text={raw.quality} />
              </td>
              <td className="capitalize">
                {raw.source_protocol === "simulator"
                  ? "Simulated"
                  : raw.source_protocol}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
