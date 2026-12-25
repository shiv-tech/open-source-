import { memo, type ReactNode } from "react";
import {
  AlertCircle,
  ChevronDown,
  Database,
  LoaderCircle,
  Pause,
  Play,
} from "lucide-react";
import { type Plant } from "./plant";
import { type Sensor, type Reading } from "./types";

export function Heading({
  title,
  subtitle,
  children,
}: {
  title: string;
  subtitle?: ReactNode;
  children?: ReactNode;
}) {
  return (
    <div className="heading">
      <div>
        <h1>{title}</h1>
        {subtitle && <div className="subtitle">{subtitle}</div>}
      </div>
      <div className="actions">{children}</div>
    </div>
  );
}
export function Loading() {
  return (
    <div className="empty" role="status">
      <LoaderCircle className="animate-spin" />
      Loading readings…
    </div>
  );
}
export function Empty({ children }: { children: ReactNode }) {
  return (
    <div className="empty">
      <Database size={23} />
      {children}
    </div>
  );
}
export function Failure({
  error,
  retry,
}: {
  error: Error;
  retry?: () => void;
}) {
  return (
    <div className="failure" role="alert">
      <AlertCircle size={18} />
      {error.message}
      {retry && <button onClick={retry}>Retry</button>}
    </div>
  );
}
export function Select({
  label,
  value,
  onChange,
  children,
  disabled,
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  children: ReactNode;
  disabled?: boolean;
}) {
  return (
    <div className="select">
      <select
        aria-label={label}
        value={value}
        disabled={disabled}
        onChange={(e) => onChange(e.target.value)}
      >
        {children}
      </select>
      <ChevronDown size={15} />
    </div>
  );
}
// Registry lists change far less often than the live measurement feed.
export const RegistryOptions = memo(function RegistryOptions({
  items,
  exclude,
}: {
  items: readonly { id: string; name: string }[];
  exclude?: string;
}) {
  return items.map((item) =>
    item.id === exclude ? null : (
      <option value={item.id} key={item.id}>
        {item.name}
      </option>
    ),
  );
});

export function SensorSelect({
  items,
  id,
  choose,
  label = "Sensor",
}: {
  items: Sensor[];
  id: string;
  choose: (id: string) => void;
  label?: string;
}) {
  return (
    <Select label={label} value={id} onChange={choose}>
      <RegistryOptions items={items} />
    </Select>
  );
}
export function PauseButton({ plant }: { plant: Plant }) {
  const { sim, control } = plant;
  const running = sim?.state === "running";
  return (
    <button
      disabled={control.isPending}
      onClick={() =>
        control.mutate({
          action: running
            ? "pause"
            : sim?.state === "paused"
              ? "resume"
              : "start",
        })
      }
    >
      {running ? <Pause size={15} /> : <Play size={15} />}
      {running ? "Pause" : sim?.state === "paused" ? "Resume" : "Start"}
    </button>
  );
}
export function health(sensor: Sensor, row: Reading | undefined, plant: Plant) {
  if (!row) return "No data";
  if (
    row.raw.source_protocol === "simulator" &&
    plant.sim?.sensor_ids.includes(sensor.id) &&
    plant.sim.state === "paused"
  )
    return "Paused";
  if (
    Date.now() - Date.parse(row.raw.timestamp) >
    Math.max(10, 4 * sensor.interval) * 1000
  )
    return "Offline";
  if (row.raw.quality !== "good") return "Check";
  return "Online";
}
export function Status({ text }: { text: string }) {
  const kind = [
    "Online",
    "Running",
    "Healthy",
    "good",
    "Live",
    "Enabled",
    "resolved",
    "acknowledged",
    "info",
  ].includes(text)
    ? "ok"
    : ["Offline", "Stopped", "critical", "bad", "Disabled"].includes(text)
      ? "bad"
      : "warn";
  return (
    <span className={"status " + kind}>
      <i />
      {text}
    </span>
  );
}

export function Metric({
  label,
  value,
  note,
  icon,
}: {
  label: string;
  value: ReactNode;
  note?: ReactNode;
  icon?: ReactNode;
}) {
  return (
    <section className="panel metric">
      <span>
        {icon}
        {label}
      </span>
      <strong>{value}</strong>
      {note && <small>{note}</small>}
    </section>
  );
}
