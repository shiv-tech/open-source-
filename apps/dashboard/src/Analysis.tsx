import { usePalette } from "./palette";
import { useState } from "react";
import { Pause, Play, RefreshCw, ArrowRight } from "lucide-react";
import { Chart, Trend } from "./Charts";
import { clock, format } from "./format";
import { useResource } from "./api";
import { type Plant } from "./plant";
import { type Sensor } from "./types";
import {
  Heading,
  Failure,
  Empty,
  Loading,
  Select,
  SensorSelect,
  health,
  Status,
} from "./components";
import { activeSensors, Measurements } from "./Overview";
import { Metric } from "./Operations";
import { field } from "./Forms";
import type { Signal, Summary } from "./types";

export function useSensor(plant: Plant, id?: string) {
  const [current, choose] = useState(id);
  const sensor =
    plant.sensors.find((s) => s.id === current) ?? activeSensors(plant)[0];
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
export function LivePage({ plant }: { plant: Plant }) {
  const { sensor, select } = useSensor(plant);
  const { color } = usePalette();
  const [second, compare] = useState(activeSensors(plant)[1]?.id ?? "");
  const [frozen, freeze] = useState<Plant | null>(null);
  const feed = frozen ?? plant;
  const [seconds, range] = useState("60");
  if (!sensor)
    return (
      <>
        <Heading title="Live monitoring" />
        <NoSensor />
      </>
    );
  const comparison = plant.sensors.find(
    (s) => s.id === second && s.id !== sensor.id,
  );
  const items = comparison ? [sensor, comparison] : [sensor];
  const end = Math.max(
    ...items.map(
      (s) =>
        Date.parse(feed.series.get(s.id)?.at(-1)?.raw.timestamp ?? "") || 0,
    ),
  );
  const traces = items.map((s, i) => {
    const rows = feed.series.get(s.id) ?? [];
    const unit = rows.at(-1)?.unit ?? s.unit;
    return {
      name: s.name,
      unit,
      color: color(i),
      rows: rows.filter(
        (r) =>
          Date.parse(r.raw.timestamp) >= end - Number(seconds) * 1000 &&
          r.unit === unit,
      ),
    };
  });
  return (
    <>
      <Heading
        title="Live monitoring"
        subtitle="Compare two streams · each has its own scale"
      >
        <button onClick={() => freeze(frozen ? null : plant)}>
          {frozen ? <Play size={15} /> : <Pause size={15} />}
          {frozen ? "Resume view" : "Freeze view"}
        </button>
      </Heading>
      <section className="panel">
        <div className="panel-head">
          <div className="actions">
            {select}
            <Select
              label="Compare with"
              value={comparison?.id ?? ""}
              onChange={compare}
            >
              <option value="">No comparison</option>
              {plant.sensors
                .filter((s) => s.id !== sensor.id)
                .map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name}
                  </option>
                ))}
            </Select>
          </div>
          <Select label="Time window" value={seconds} onChange={range}>
            {[15, 30, 60, 120].map((n) => (
              <option key={n} value={n}>
                Last {n}s
              </option>
            ))}
          </Select>
        </div>
        <div className="series-key">
          {traces.map(({ name, color, unit, rows }, i) => (
            <span key={i}>
              <i style={{ background: color }} />
              {name}{" "}
              <b className="mono">
                {format(rows.at(-1)?.value)} {unit}
              </b>
            </span>
          ))}
        </div>
        {traces.some((t) => t.rows.length) ? (
          <div className="plot">
            <Trend traces={traces} height={340} />
          </div>
        ) : (
          <Empty>No samples in this interval</Empty>
        )}
        <div className="footnote">
          {frozen ? "Frozen at " : "Latest reading at "}
          {end ? clock(end) + " UTC" : "—"} · Ctrl + scroll to zoom and drag to
          pan · up to 1,200 recent events across all sensors
        </div>
      </section>
      <div className="two-col">
        {items.map((s, i) => {
          const trace = traces[i];
          const vals = trace.rows
            .filter((r) => r.value !== null && r.raw.quality === "good")
            .map((r) => r.value!);
          return (
            <section className="panel padded" key={s.id}>
              <div className="flex justify-between gap-3">
                <h2>{s.name}</h2>
                <Status text={health(s, trace.rows.at(-1), feed)} />
              </div>
              <dl>
                <dt>Minimum</dt>
                <dd>
                  {vals.length ? format(Math.min(...vals)) : "—"} {trace.unit}
                </dd>
                <dt>Mean</dt>
                <dd>
                  {vals.length
                    ? format(vals.reduce((a, b) => a + b, 0) / vals.length)
                    : "—"}{" "}
                  {trace.unit}
                </dd>
                <dt>Maximum</dt>
                <dd>
                  {vals.length ? format(Math.max(...vals)) : "—"} {trace.unit}
                </dd>
                <dt>Good samples</dt>
                <dd>
                  {vals.length} / {trace.rows.length}
                </dd>
              </dl>
              <a href={"#history/" + s.id} className="link mt-4">
                View history <ArrowRight size={14} />
              </a>
            </section>
          );
        })}
      </div>
      <section className="panel">
        <div className="panel-head">
          <h2>{sensor.name} · Recent readings</h2>
        </div>
        <Measurements plant={feed} sensorId={sensor.id} />
      </section>
    </>
  );
}
export function timeRange(f: FormData) {
  const params = new URLSearchParams();
  for (const k of ["start", "end"]) {
    const date = field(f, k);
    if (date) params.set(k, new Date(date + "Z").toISOString());
  }
  return params;
}
export function TimeFields() {
  return (
    <>
      <label>
        From (UTC)
        <input type="datetime-local" step="1" name="start" />
      </label>
      <label>
        Until, exclusive (UTC)
        <input type="datetime-local" step="1" name="end" />
      </label>
    </>
  );
}
const common = {
  animation: false,
  useUTC: true,
  aria: { enabled: true },
  grid: { left: 15, right: 15, top: 12, bottom: 10, containLabel: true },
  tooltip: {
    trigger: "axis",
    renderMode: "richText",
    confine: true,
    backgroundColor: "#132232",
    borderColor: "#304559",
    textStyle: { color: "#e7ecf1", fontSize: 12 },
  },
  dataZoom: [
    {
      type: "inside",
      filterMode: "none",
      zoomOnMouseWheel: "ctrl",
      moveOnMouseMove: true,
    },
  ],
};
function Heatmap({ buckets }: { buckets: Summary["buckets"] }) {
  const byHour = new Map<string, number[]>();
  for (const b of buckets) {
    const day = b.timestamp.slice(0, 10);
    const hours = byHour.get(day) ?? Array<number>(24).fill(0);
    hours[Number(b.timestamp.slice(11, 13))] += b.count;
    byHour.set(day, hours);
  }
  const days = [...byHour].slice(-14);
  const peak = Math.max(...days.flatMap(([, hours]) => hours), 1);
  return (
    <section className="panel">
      <div className="panel-head">
        <h2>Activity heatmap</h2>
        <small>Good measurements by UTC hour · last 14 dates with data</small>
      </div>
      <div className="table-wrap">
        <table className="heatmap">
          <thead>
            <tr>
              <th>Date</th>
              {Array.from({ length: 24 }, (_, h) => (
                <th key={h}>{String(h).padStart(2, "0")}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {days.map(([day, hours]) => (
              <tr key={day}>
                <th scope="row">{day}</th>
                {hours.map((count, h) => (
                  <td key={h}>
                    <div
                      style={{
                        background: count
                          ? "color-mix(in srgb, var(--teal) " +
                            (15 + (count / peak) * 85) +
                            "%, var(--raised))"
                          : "var(--raised)",
                      }}
                      title={day + " " + h + ":00 UTC · " + count + " samples"}
                    >
                      <span className="sr-only">{count}</span>
                    </div>
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="footnote scale">
        0 <i />
        {format(peak, 0)} readings
      </div>
    </section>
  );
}
export function HistoryPage({ plant, id }: { plant: Plant; id?: string }) {
  const { color, axis } = usePalette();
  const { sensor, select } = useSensor(plant, id);
  const [query, change] = useState("seconds=5");
  const data = useResource<Summary>(
    "analytics?limit=10000&sensor_id=" + (sensor?.id ?? "") + "&" + query,
    false,
    !!sensor,
  );
  const report = data.data;
  const [picked, pick] = useState("");
  const units = [...new Set(report?.buckets.map((b) => b.unit))];
  const unit = units.includes(picked) ? picked : units.at(-1);
  const buckets = report?.buckets.filter((b) => b.unit === unit) ?? [];
  return (
    <>
      <Heading
        title="Historical analytics"
        subtitle="Processed measurements · first 10,000 matching events, oldest first"
      >
        {select}
      </Heading>
      {!sensor ? (
        <NoSensor />
      ) : (
        <>
          <form
            className="panel padded filters"
            onSubmit={(e) => {
              e.preventDefault();
              const f = new FormData(e.currentTarget);
              const q = timeRange(f);
              q.set("seconds", field(f, "seconds"));
              if (q.toString() === query) void data.refetch();
              else change(q.toString());
            }}
          >
            <TimeFields />
            <label>
              Group by
              <select name="seconds" defaultValue="5">
                {[
                  [1, "1 second"],
                  [5, "5 seconds"],
                  [60, "1 minute"],
                  [900, "15 minutes"],
                  [3600, "1 hour"],
                ].map(([num, name]) => (
                  <option key={num} value={num}>
                    {name}
                  </option>
                ))}
              </select>
            </label>
            <button
              className="primary"
              type="submit"
              disabled={data.isFetching}
            >
              <RefreshCw size={15} />
              Apply
            </button>
          </form>
          {data.isPending ? (
            <Loading />
          ) : data.error ? (
            <Failure error={data.error} retry={data.refetch} />
          ) : !report?.total ? (
            <Empty>No readings for this range</Empty>
          ) : (
            <>
              <div className="cards">
                <Metric
                  label="Measurements"
                  value={format(report.total, 0)}
                  note={
                    report.total === 10000
                      ? "At query limit"
                      : "Raw event count"
                  }
                />
                <Metric
                  label="Good quality"
                  value={
                    format(
                      (100 * (report.quality.good ?? 0)) / report.total,
                      1,
                    ) + "%"
                  }
                  note={format(report.quality.good ?? 0, 0) + " samples"}
                />
                <Metric
                  label="Late events"
                  value={format(report.late, 0)}
                  note="Kept out of rolling state"
                />
                <Metric
                  label="Quality flags"
                  value={format(report.total - (report.quality.good ?? 0), 0)}
                  note={
                    Object.entries(report.quality)
                      .filter(([k]) => k !== "good")
                      .map(([k, n]) => k + " " + n)
                      .join(" · ") || "No flagged readings"
                  }
                />
              </div>
              {!buckets.length ? (
                <Empty>No usable measurements</Empty>
              ) : (
                <>
                  <section className="panel">
                    <div className="panel-head">
                      <h2>
                        {sensor.name} · {unit}
                      </h2>
                      {units.length > 1 && (
                        <Select
                          label="Processed unit"
                          value={unit ?? ""}
                          onChange={pick}
                        >
                          {units.map((u) => (
                            <option key={u}>{u}</option>
                          ))}
                        </Select>
                      )}
                    </div>
                    <div className="series-key">
                      {["Mean", "Minimum", "Maximum"].map((l, i) => (
                        <span key={l}>
                          <i style={{ background: color(i) }} />
                          {l}
                        </span>
                      ))}
                    </div>
                    <Chart
                      key={query + sensor.id + unit}
                      label="Minimum, maximum and mean by time window"
                      option={{
                        ...common,
                        xAxis: { ...axis, type: "time" },
                        yAxis: { ...axis, type: "value", scale: true },
                        series: (["mean", "minimum", "maximum"] as const).map(
                          (key, i) => ({
                            type: "line",
                            name: key,
                            color: color(i),
                            showSymbol: buckets.length < 30,
                            data: buckets.map((b) => [
                              Date.parse(b.timestamp),
                              b[key],
                            ]),
                          }),
                        ),
                      }}
                    />
                    <div className="footnote">
                      {buckets.length} windows ·{" "}
                      {buckets[0].timestamp.slice(0, 19).replace("T", " ")} –{" "}
                      {buckets.at(-1)!.timestamp.slice(0, 19).replace("T", " ")}{" "}
                      UTC
                    </div>
                  </section>
                  <Heatmap buckets={buckets} />
                  <section className="panel">
                    <div className="panel-head">
                      <h2>Latest 20 windows · {unit}</h2>
                    </div>
                    <div className="table-wrap">
                      <table>
                        <thead>
                          <tr>
                            <th>Start (UTC)</th>
                            <th>Count</th>
                            <th>Minimum</th>
                            <th>Mean</th>
                            <th>Maximum</th>
                            <th>Std. deviation</th>
                          </tr>
                        </thead>
                        <tbody>
                          {buckets
                            .slice(-20)
                            .reverse()
                            .map((b) => (
                              <tr className="mono" key={b.timestamp}>
                                <td>
                                  {b.timestamp.slice(0, 19).replace("T", " ")}
                                </td>
                                <td>{b.count}</td>
                                <td>{format(b.minimum)}</td>
                                <td>{format(b.mean)}</td>
                                <td>{format(b.maximum)}</td>
                                <td>{format(b.stddev)}</td>
                              </tr>
                            ))}
                        </tbody>
                      </table>
                    </div>
                  </section>
                </>
              )}
            </>
          )}
        </>
      )}
    </>
  );
}
function SignalView({ sensor, science }: { sensor: Sensor; science: boolean }) {
  const { color, axis } = usePalette();
  const [method, setMethod] = useState("mean");
  const [window, setWindow] = useState("5");
  const [alpha, setAlpha] = useState("0.3");
  const [cutoff, setCutoff] = useState(
    String(Number((1 / sensor.interval / 5).toPrecision(5))),
  );
  const methods = {
    mean: "Moving average",
    median: "Median",
    ema: "Exponential average",
    kalman: "Kalman",
    low_pass: "Low-pass",
    high_pass: "High-pass",
    normalize: "Normalize",
    ...(science ? { butterworth: "Butterworth" } : {}),
  };
  const rolling = ["mean", "median"].includes(method);
  const frequency = ["low_pass", "high_pass", "butterworth"].includes(method);
  const param = rolling
    ? "&window=" + window
    : frequency
      ? "&cutoff=" + cutoff
      : method === "ema"
        ? "&alpha=" + alpha
        : "";
  const path = "signals/" + sensor.id + "?method=" + method + param;
  const data = useResource<Signal>(path, 5000);
  const report = data.data;
  return (
    <>
      <section className="panel padded filters">
        <label>
          Filter
          <Select label="Filter" value={method} onChange={setMethod}>
            {Object.entries(methods).map(([id, name]) => (
              <option value={id} key={id}>
                {name}
              </option>
            ))}
          </Select>
        </label>
        {rolling && (
          <label>
            Window
            <Select label="Window" value={window} onChange={setWindow}>
              {[3, 5, 7, 9, 11, 15, 31].map((n) => (
                <option key={n} value={n}>
                  {n} samples
                </option>
              ))}
            </Select>
          </label>
        )}
        {method === "ema" && (
          <label>
            Alpha
            <Select label="Alpha" value={alpha} onChange={setAlpha}>
              {[0.1, 0.2, 0.3, 0.5, 0.75, 1].map((n) => (
                <option key={n}>{n}</option>
              ))}
            </Select>
          </label>
        )}
        {frequency && (
          <label>
            Cutoff (Hz)
            <Select label="Cutoff" value={cutoff} onChange={setCutoff}>
              {[0.02, 0.05, 0.1, 0.2, 0.3, 0.4].map((n) => (
                <option key={n}>
                  {Number(((1 / sensor.interval) * n).toPrecision(5))}
                </option>
              ))}
            </Select>
          </label>
        )}
        <button disabled={data.isFetching} onClick={() => void data.refetch()}>
          <RefreshCw size={15} />
          Refresh
        </button>
      </section>
      {data.isPending ? (
        <Loading />
      ) : data.error ? (
        <Failure error={data.error} retry={data.refetch} />
      ) : (
        report && (
          <>
            <div className="cards">
              <Metric
                label="Raw RMS"
                value={format(report.rms, 3)}
                note={report.unit}
              />
              <Metric
                label="Std. deviation"
                value={format(report.stddev, 3)}
                note={report.unit}
              />
              <Metric
                label="Sample rate"
                value={format(report.sample_rate, 3)}
                note="Hz"
              />
              <Metric
                label="Good samples"
                value={report.samples.length}
                note={report.excluded + " older samples excluded"}
              />
            </div>
            <section className="panel">
              <div className="panel-head">
                <h2>Time domain</h2>
                <small>Last contiguous readings · UTC</small>
              </div>
              <div className="series-key">
                <span>
                  <i style={{ background: color(1) }} />
                  Raw · {report.unit}
                </span>
                <span>
                  <i style={{ background: color(0) }} />
                  Filtered · {method === "normalize" ? "0–1" : report.unit}
                </span>
              </div>
              <Chart
                label="Raw and filtered samples"
                key={path}
                option={{
                  ...common,
                  xAxis: {
                    ...axis,
                    type: "time",
                    axisLabel: { ...axis.axisLabel, formatter: clock },
                  },
                  yAxis: Array.from(
                    { length: method === "normalize" ? 2 : 1 },
                    () => ({ ...axis, type: "value", scale: true }),
                  ),
                  series: [report.samples, report.filtered].map(
                    (values, i) => ({
                      name: i ? "Filtered" : "Raw",
                      type: "line",
                      symbol: "none",
                      color: color(1 - i),
                      yAxisIndex: method === "normalize" ? i : 0,
                      data: values.map((v, j) => [
                        Date.parse(report.timestamps[j]),
                        v,
                      ]),
                    }),
                  ),
                }}
              />
            </section>
            <section className="panel">
              <div className="panel-head">
                <h2>Frequency spectrum</h2>
                <small>
                  Raw · single-sided peak amplitude ({report.unit}) · frequency
                  (Hz)
                </small>
              </div>
              <Chart
                label="Frequency spectrum in Hz"
                height={200}
                option={{
                  ...common,
                  xAxis: {
                    ...axis,
                    type: "value",
                    max: report.sample_rate / 2,
                  },
                  yAxis: { ...axis, type: "value" },
                  series: [
                    {
                      type: "line",
                      name: "Amplitude",
                      color: color(2),
                      areaStyle: { opacity: 0.15 },
                      symbolSize: 4,
                      data: report.frequency_hz.map((freq, i) => [
                        freq,
                        report.amplitude[i],
                      ]),
                    },
                  ],
                }}
              />
              <div className="footnote">
                Mean removed · Bin width{" "}
                {format(report.sample_rate / report.samples.length, 5)} Hz ·
                Ctrl + scroll to zoom
              </div>
            </section>
          </>
        )
      )}
      {!science && (
        <small>
          The optional science extra enables Butterworth filtering and
          accelerated FFT.
        </small>
      )}
    </>
  );
}
export function SignalsPage({ plant, id }: { plant: Plant; id?: string }) {
  const { sensor, select } = useSensor(plant, id);
  return (
    <>
      <Heading
        title="Signal processing"
        subtitle="Preview filters on raw readings · archive unchanged"
      >
        {select}
      </Heading>
      {sensor ? (
        <SignalView
          key={sensor.id}
          sensor={sensor}
          science={!!plant.metrics?.features.science}
        />
      ) : (
        <NoSensor />
      )}
    </>
  );
}
