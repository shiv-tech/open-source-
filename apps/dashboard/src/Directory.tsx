import { usePalette } from "./palette";
import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { RegistryForm } from "./Forms";
import {
  ArrowLeft,
  ChevronRight,
  Search,
  RotateCcw,
  Square,
} from "lucide-react";
import { clock, format } from "./format";
import { mergeReadings } from "./readings";
import { useResource, request } from "./api";
import { registryLimit, type Plant } from "./plant";
import { type Sensor, type Device, type Reading } from "./types";
import {
  Failure,
  Loading,
  Heading,
  Select,
  Empty,
  PauseButton,
  Status,
  health,
} from "./components";
import { signalIcon, Measurements } from "./Sensors";
import { Trend } from "./Charts";

export function Directory({
  plant,
  mode,
  id,
}: {
  plant: Plant;
  mode: "sensors" | "devices";
  id?: string;
}) {
  if (mode === "sensors" && id) return <SensorPage plant={plant} id={id} />;
  if (mode === "devices" && id) return <DevicePage plant={plant} id={id} />;
  return <Registry key={mode} plant={plant} mode={mode} />;
}

function SensorPage({ plant, id }: { plant: Plant; id: string }) {
  const current = plant.sensorById.get(id);
  const detail = useResource<Sensor>(
    "sensors/" + encodeURIComponent(id),
    false,
    !current,
  );
  const sensor = current ?? detail.data;
  const history = useResource<Reading[]>(
    "measurements?sensor_id=" + encodeURIComponent(id) + "&limit=100",
    10000,
    !!sensor,
  );
  if (!sensor)
    return detail.error ? (
      <Failure error={detail.error} retry={() => void detail.refetch()} />
    ) : (
      <Loading />
    );
  return <SensorDetail plant={plant} sensor={sensor} history={history} />;
}

function SensorDetail({
  plant,
  sensor,
  history,
}: {
  plant: Plant;
  sensor: Sensor;
  history: ReturnType<typeof useResource<Reading[]>>;
}) {
  const { color } = usePalette();
  const { id } = sensor;
  const rows = mergeReadings(history.data ?? [], plant.series.get(id) ?? []);
  const last = rows.at(-1);
  const unit = last?.unit ?? sensor.unit;
  return (
    <>
      <a className="link" href="#sensors">
        <ArrowLeft size={15} /> All sensors
      </a>
      <Heading
        title={sensor.name}
        subtitle={
          sensor.id +
          " · " +
          sensor.device_id +
          " · " +
          sensor.interval +
          " s interval"
        }
      >
        <Status text={health(sensor, last, plant)} />
      </Heading>
      {history.error && (
        <Failure error={history.error} retry={() => void history.refetch()} />
      )}
      <section className="panel plot">
        <div className="panel-head">
          <h2>
            {format(last?.value)} {unit}
          </h2>
          <span>{last ? clock(last.raw.timestamp) + " UTC" : ""}</span>
        </div>
        {rows.length ? (
          <Trend
            traces={[
              {
                name: sensor.name,
                unit,
                rows,
                color: color(0),
              },
            ]}
          />
        ) : history.isPending ? (
          <Loading />
        ) : (
          <Empty>Waiting for sensor data</Empty>
        )}
      </section>
      <section className="panel">
        <div className="panel-head">
          <h2>Recent measurements</h2>
        </div>
        <Measurements plant={plant} rows={rows} sensor={sensor} />
      </section>
    </>
  );
}

function DevicePage({ plant, id }: { plant: Plant; id: string }) {
  const current = plant.deviceById.get(id);
  const detail = useResource<Device[]>(
    "devices?device_id=" + encodeURIComponent(id) + "&limit=1",
    false,
    !current,
  );
  const device = current ?? detail.data?.[0];
  return (
    <>
      <a className="link" href="#devices">
        <ArrowLeft size={15} /> All devices
      </a>
      {device ? (
        <Registry key={id} plant={plant} mode="sensors" device={device} />
      ) : detail.error ? (
        <Failure error={detail.error} retry={() => void detail.refetch()} />
      ) : detail.isPending ? (
        <Loading />
      ) : (
        <Empty>Device not found</Empty>
      )}
    </>
  );
}

type RegistryProps = {
  plant: Plant;
  mode: "devices" | "sensors";
  device?: Device;
};
const PAGE_SIZE = 50;

function useRegistrySearch() {
  const [input, setInput] = useState("");
  const [search, setSearch] = useState("");
  const text = input.trim();
  useEffect(() => {
    if (text === search) return;
    const timer = window.setTimeout(() => setSearch(text), 250);
    return () => window.clearTimeout(timer);
  }, [search, text]);

  return { input, setInput, search, pending: search !== text };
}

function registrySubtitle({ mode, plant, device }: RegistryProps) {
  if (device) return device.location;
  if (mode === "devices") return "Search the full device registry";
  if (!plant.metrics) return "Search the full sensor registry";
  return format(plant.metrics.total_sensors, 0) + " registered sensors";
}

function Registry(props: RegistryProps) {
  const { plant, mode, device } = props;
  const { input, setInput, search, pending } = useRegistrySearch();
  const sensors = mode === "sensors";
  return (
    <>
      <Heading
        title={device?.name ?? (sensors ? "Sensor explorer" : "Devices")}
        subtitle={registrySubtitle(props)}
      >
        <label className="search">
          <Search size={16} />
          <input
            aria-label="Search registry"
            placeholder="Search name or ID"
            maxLength={128}
            value={input}
            onChange={(e) => setInput(e.target.value)}
          />
        </label>
        <RegistryForm plant={plant} sensor={sensors} device={device?.id} />
      </Heading>
      {!pending ? (
        <RegistryRows key={search} {...props} search={search} />
      ) : (
        <Loading />
      )}
    </>
  );
}

function usePage({
  mode,
  device,
  search,
}: Omit<RegistryProps, "plant"> & { search: string }) {
  // Fetch one look-ahead row. Previous pages retain only a cursor, never a fleet-sized list.
  const [cursors, setCursors] = useState<string[]>([]);
  const params = new URLSearchParams({ limit: String(PAGE_SIZE + 1) });
  const after = cursors.at(-1);
  if (after) params.set("after", after);
  if (device) params.set("device_id", device.id);
  if (search) params.set("search", search);
  const path = mode + "?" + params;
  const page = useQuery({
    queryKey: ["registry", path],
    queryFn: ({ signal }) =>
      request<(Device | Sensor)[]>(path, undefined, signal),
    refetchInterval: 30000,
    gcTime: 0,
  });
  const entries = page.data?.slice(0, PAGE_SIZE) ?? [];
  const last = entries.at(-1);
  const more = (page.data?.length ?? 0) > PAGE_SIZE;

  return { page, entries, last, more, after, cursors, setCursors };
}

function SensorValue({ plant, sensor }: { plant: Plant; sensor: Sensor }) {
  const row = plant.series.get(sensor.id)?.at(-1);
  return (
    <>
      <span className="mono">
        {format(row?.value)} {row?.unit ?? sensor.unit}
      </span>
      <Status text={row ? health(sensor, row, plant) : "No recent sample"} />
    </>
  );
}

function DeviceCount({ plant, device }: { plant: Plant; device: Device }) {
  const count = plant.inputsByDevice.get(device.id)?.length ?? 0;
  return (
    <span>
      {plant.sensors.length >= registryLimit
        ? "View sensors"
        : count + " sensors"}
    </span>
  );
}

function RegistryEntry({
  plant,
  mode,
  device,
  item,
}: RegistryProps & { item: Device | Sensor }) {
  const Icon = signalIcon("sensor_type" in item ? item.sensor_type : "");
  const virtual =
    "simulated" in item
      ? item.simulated
      : (device ?? plant.deviceById.get(item.device_id))?.simulated;
  return (
    <a className="device" href={"#" + mode + "/" + item.id}>
      <span className="device-icon">
        <Icon size={19} />
      </span>
      <span className="device-info">
        <b>{item.name}</b>
        <small>
          {item.id} · {"location" in item ? item.location : item.device_id}
          {virtual ? " · Simulated" : ""}
        </small>
      </span>

      {"device_id" in item ? (
        <SensorValue plant={plant} sensor={item} />
      ) : (
        <DeviceCount plant={plant} device={item} />
      )}
      <ChevronRight size={16} />
    </a>
  );
}

function RegistryRows({
  plant,
  device,
  mode,
  search,
}: RegistryProps & { search: string }) {
  const { page, entries, last, more, after, cursors, setCursors } = usePage({
    mode,
    device,
    search,
  });
  return (
    <section className="panel registry">
      {(after || more) && (
        <div className="panel-head">
          <span role="status">
            Page {cursors.length + 1} · {entries.length} shown
          </span>
          <div className="actions">
            <button
              disabled={!after}
              onClick={() => setCursors(cursors.slice(0, -1))}
            >
              Previous
            </button>
            <button
              disabled={!more}
              onClick={() => last && setCursors([...cursors, last.id])}
            >
              Next
            </button>
          </div>
        </div>
      )}
      {page.error && (
        <Failure error={page.error} retry={() => void page.refetch()} />
      )}
      {page.isPending && <Loading />}

      {entries.map((item) => (
        <RegistryEntry
          key={item.id}
          item={item}
          plant={plant}
          device={device}
          mode={mode}
        />
      ))}
      {!entries.length && page.isSuccess && (
        <Empty>
          {search || after ? "No matching entries" : "No registrations yet"}
        </Empty>
      )}
    </section>
  );
}

const scenarioNames: Record<string, string> = {
  motor: "Motor test bench",
  water: "Water treatment",
  manufacturing: "Production line",
  pump: "Pump station",
  hvac: "HVAC system",
  energy: "Energy monitoring",
};
export function SimulatorPage({ plant }: { plant: Plant }) {
  const sim = plant.sim!;
  const [choice, choose] = useState(sim.scenario);
  const busy = plant.control.isPending;
  if (!sim.enabled)
    return (
      <>
        <Heading title="Virtual simulator" />
        <Empty>Simulation is disabled in this deployment.</Empty>
      </>
    );
  return (
    <>
      <Heading
        title="Virtual simulator"
        subtitle="Simulated measurements only. Controls affect local generators."
      >
        <Status text={sim.state[0].toUpperCase() + sim.state.slice(1)} />
      </Heading>
      <section className="panel padded">
        <h2>{sim.name}</h2>
        {sim.last_error && (
          <p role="alert">
            {sim.last_error} ·{" "}
            {sim.state === "stopped"
              ? "Review system health before restarting."
              : "Waiting for ingestion capacity."}
          </p>
        )}
        <p>
          {sim.sensor_ids.length} virtual sensors · Seed {sim.seed} ·{" "}
          {Math.floor(sim.seconds)} seconds of signal time
        </p>
        {plant.operate && (
          <>
            {" "}
            <div className="actions">
              <PauseButton plant={plant} />
              <button
                disabled={busy}
                onClick={() => plant.control.mutate({ action: "reset" })}
              >
                <RotateCcw size={15} />
                Reset
              </button>
              <button
                disabled={busy || sim.state === "stopped"}
                onClick={() => plant.control.mutate({ action: "stop" })}
              >
                <Square size={14} />
                Stop
              </button>
            </div>
            <hr />
            <h2>Scenario</h2>
            <p>
              Starting a scenario resets the signal clock and preserves stored
              history.
            </p>
            <div className="actions">
              <Select label="Scenario" value={choice} onChange={choose}>
                {sim.scenarios.map((name) => (
                  <option key={name} value={name}>
                    {scenarioNames[name] ?? name}
                  </option>
                ))}
              </Select>
              <button
                className="primary"
                disabled={busy}
                onClick={() =>
                  plant.control.mutate({ action: "start", scenario: choice })
                }
              >
                Start scenario
              </button>
            </div>
          </>
        )}
        {choice === "motor" && (
          <p>
            Bearing vibration begins to rise at 65 seconds. Motor temperature
            follows at 68 seconds.
          </p>
        )}
      </section>
      <section className="panel">
        <div className="panel-head">
          <h2>Live samples</h2>
        </div>
        <Measurements plant={plant} />
      </section>
    </>
  );
}
