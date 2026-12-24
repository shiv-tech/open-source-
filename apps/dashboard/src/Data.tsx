import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ArrowRight, FileCheck2, Info } from "lucide-react";
import { csrf, useResource, type Plant, type Sensor } from "./api";
import { Heading, Failure, Loading } from "./components";
import { field, Form, usePost } from "./Forms";
import { NoSensor, useSensor, TimeFields, timeRange } from "./Analysis";
import type { Pipeline } from "./types";

function Editor({ sensor, config }: { sensor: Sensor; config: Pipeline }) {
  const [method, detect] = useState(config.detector.method);
  const [smoothing, setSmoothing] = useState(config.smoothing);
  const save = usePost<Pipeline>();
  const optional = (v: string) => (v ? Number(v) : null);
  return (
    <section className="panel padded">
      <h2>Edit processing steps</h2>
      <p>
        Changes apply to new readings and reset rolling windows. Check threshold
        rules if you change the output unit.
      </p>
      <Form
        busy={save.isPending}
        error={save.error}
        label="Save revision"
        onSubmit={(f) =>
          save.mutate({
            path: "pipelines",
            body: {
              sensor_id: sensor.id,
              revision: config.revision,
              gain: Number(field(f, "gain")),
              offset: Number(field(f, "offset")),
              target_unit: field(f, "unit") || null,
              smoothing,
              window: Number(field(f, "window") || config.window),
              alpha: Number(field(f, "alpha") || config.alpha),
              missing: field(f, "missing"),
              detector: {
                method,
                threshold: Number(
                  field(f, "threshold") || config.detector.threshold,
                ),
                window: Number(field(f, "baseline") || config.detector.window),
                lower: optional(field(f, "lower")),
                upper: optional(field(f, "upper")),
              },
            },
          })
        }
      >
        <h3 className="full">01 · Calibrate and convert</h3>
        <label>
          Gain
          <input
            required
            type="number"
            step="any"
            name="gain"
            defaultValue={config.gain}
          />
        </label>
        <label>
          Offset ({sensor.unit})
          <input
            required
            type="number"
            step="any"
            name="offset"
            defaultValue={config.offset}
          />
        </label>
        <label>
          Target unit
          <input
            name="unit"
            placeholder={"Unchanged (" + sensor.unit + ")"}
            defaultValue={config.target_unit ?? ""}
            maxLength={24}
          />
        </label>
        <label>
          Missing values
          <select name="missing" defaultValue={config.missing}>
            <option value="preserve">Preserve gaps</option>
            <option value="forward_fill">
              Forward fill and keep quality flag
            </option>
          </select>
        </label>
        <h3 className="full">02 · Smooth</h3>
        <label>
          Smoothing
          <select
            value={smoothing}
            onChange={(e) => setSmoothing(e.target.value)}
          >
            <option value="none">None</option>
            <option value="mean">Moving average</option>
            <option value="median">Median</option>
            <option value="ema">Exponential average</option>
          </select>
        </label>
        {["mean", "median"].includes(smoothing) && (
          <label>
            Window (samples)
            <input
              required
              type="number"
              min={1}
              max={256}
              name="window"
              defaultValue={config.window}
            />
          </label>
        )}
        {smoothing === "ema" && (
          <label>
            Alpha
            <input
              required
              type="number"
              step="any"
              max={1}
              name="alpha"
              defaultValue={config.alpha}
            />
          </label>
        )}
        <h3 className="full">03 · Detect anomalies</h3>
        <label>
          Detection method
          <select value={method} onChange={(e) => detect(e.target.value)}>
            {Object.entries({
              auto: "Automatic",
              static: "Static limits",
              dynamic: "Dynamic thresholds",
              zscore: "Z-score",
              modified_zscore: "Modified z-score",
              iqr: "Interquartile range",
              trend: "Trend",
            }).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        </label>
        {method === "static" ? (
          <>
            <label>
              Lower limit
              <input
                type="number"
                step="any"
                key="lower"
                name="lower"
                defaultValue={config.detector.lower ?? ""}
              />
            </label>
            <label>
              Upper limit
              <input
                type="number"
                step="any"
                key="upper"
                name="upper"
                defaultValue={config.detector.upper ?? ""}
              />
            </label>
          </>
        ) : (
          <>
            <label>
              Score threshold
              <input
                required
                type="number"
                step="any"
                key="threshold"
                name="threshold"
                defaultValue={config.detector.threshold}
              />
            </label>
            <label>
              Baseline (samples)
              <input
                required
                type="number"
                key="baseline"
                name="baseline"
                min={8}
                max={256}
                defaultValue={config.detector.window}
              />
            </label>
          </>
        )}
        {method === "auto" && (
          <small className="full">
            Uses the scenario’s raw advisory limit when supplied by the
            simulator. Other streams use a modified z-score.
          </small>
        )}
      </Form>
    </section>
  );
}
export function PipelinesPage({ plant, id }: { plant: Plant; id?: string }) {
  const { sensor, select } = useSensor(plant, id);
  const list = useResource<Pipeline[]>("pipelines");
  const config = list.data?.find((c) => c.sensor_id === sensor?.id) ?? {
    revision: 0,
    sensor_id: sensor?.id ?? "",
    gain: 1,
    offset: 0,
    target_unit: null,
    missing: "preserve",
    smoothing: "none",
    window: 5,
    alpha: 0.3,
    detector: {
      method: "auto",
      threshold: 3.5,
      window: 60,
      lower: null,
      upper: null,
    },
  };
  return (
    <>
      <Heading
        title="Data pipelines"
        subtitle="Versioned sensor configuration · raw data retained"
      >
        {select}
      </Heading>
      {!sensor ? (
        <NoSensor />
      ) : list.error ? (
        <Failure error={list.error} retry={list.refetch} />
      ) : list.isPending ? (
        <Loading />
      ) : (
        <>
          <section className="panel padded">
            <div className="flex flex-wrap gap-3 justify-between">
              <h2>{sensor.name}</h2>
              <span className="sim-label" role="status">
                {config.revision
                  ? "Revision " + config.revision
                  : "Default pipeline"}
              </span>
            </div>
            <div className="steps">
              {[
                sensor.unit,
                "× " + config.gain + " + " + config.offset,
                config.target_unit ?? sensor.unit,
                config.missing,
                config.smoothing,
                config.detector.method,
              ].map((v, i) => (
                <div key={i}>
                  {i > 0 && <ArrowRight size={14} />}
                  <span>{v.replaceAll("_", " ")}</span>
                </div>
              ))}
            </div>
            <small>
              Latest lineage ·{" "}
              {plant.series.get(sensor.id)?.at(-1)?.lineage.join(" → ") ??
                "No sample"}
            </small>
          </section>
          {plant.configure && (
            <Editor
              key={sensor.id + "-" + config.revision}
              config={config}
              sensor={sensor}
            />
          )}
        </>
      )}
    </>
  );
}

type Receipt = {
  stored: number;
  duplicates: number;
  quarantined: number;
  dropped: number;
  buffered: number;
};
async function check(response: Response) {
  if (response.ok) return;
  const info = await response.json().catch(() => null);
  if (response.status === 401)
    window.dispatchEvent(new Event("sessionexpired"));
  throw new Error(
    info?.error?.message ?? "Request failed (" + response.status + ")",
  );
}
async function download(f: FormData) {
  const query = timeRange(f);
  const fmt = field(f, "format");
  if (field(f, "sensor")) query.set("sensor_id", field(f, "sensor"));
  query.set("format", fmt);
  query.set("limit", field(f, "limit"));
  query.set("compress", String(f.has("gzip")));
  const response = await fetch("/api/v1/export?" + query.toString());
  await check(response);
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "measurements." + fmt + (f.has("gzip") ? ".gz" : "");
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 30000);
  return { records: response.headers.get("X-Row-Count"), bytes: blob.size };
}
async function replay(f: FormData): Promise<Receipt> {
  const file = f.get("archive");
  if (!(file instanceof File) || !file.size || file.size > 4 * 1024 ** 2)
    throw new Error("Select a nonempty archive up to 4 MiB");
  const fmt = file.name.split(".").at(-1)?.toLowerCase();
  if (!fmt || !["csv", "json", "jsonl"].includes(fmt))
    throw new Error("Select an uncompressed CSV, JSON or JSONL file");
  const response = await fetch("/api/v1/replay?format=" + fmt, {
    method: "POST",
    headers: { ...csrf(), "Content-Type": "application/octet-stream" },
    body: file,
  });
  await check(response);
  return response.json();
}
export function ReportsPage({ plant }: { plant: Plant }) {
  const client = useQueryClient();
  const exportData = useMutation({ mutationFn: download });
  const upload = useMutation({
    mutationFn: replay,
    onSuccess: () => void client.invalidateQueries(),
  });
  const result = upload.data;
  return (
    <>
      <Heading
        title="Reports & exports"
        subtitle="Save a time range or replay an event archive"
      />
      <section className="panel padded">
        <h2>Export measurements</h2>
        <p>
          Oldest first, including raw measurements and processed values. Leave
          the time fields blank to use the available history.
        </p>
        <Form
          label="Download archive"
          error={exportData.error}
          busy={exportData.isPending}
          onSubmit={exportData.mutate}
        >
          <label>
            Sensor
            <select name="sensor">
              <option value="">All sensors</option>
              {plant.sensors.map((s) => (
                <option value={s.id} key={s.id}>
                  {s.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            Format
            <select name="format">
              <option value="csv">CSV</option>
              <option value="json">JSON</option>
              {plant.metrics?.features.parquet && (
                <option value="parquet">Parquet · Zstandard</option>
              )}
            </select>
          </label>
          <TimeFields />
          <label>
            Maximum rows
            <input
              required
              type="number"
              name="limit"
              min={1}
              max={100000}
              defaultValue={10000}
            />
          </label>
          <label className="check">
            <input type="checkbox" name="gzip" />
            Compress with gzip
          </label>
        </Form>
        {exportData.data && (
          <div className="notice" role="status">
            <FileCheck2 size={17} />
            Exported {exportData.data.records} rows ·{" "}
            {exportData.data.bytes.toLocaleString()} bytes
          </div>
        )}
        {!plant.metrics?.features.parquet && (
          <small>
            Install the optional parquet extra for columnar exports.
          </small>
        )}
      </section>
      {plant.configure && (
        <section className="panel padded">
          <h2>Replay archive</h2>
          <p>
            Replay raw events for registered sensors through the current
            pipelines. Use an uncompressed UTF-8 file with at most 5,000 events
            and 4 MiB.
          </p>
          <div className="notice mb-4">
            <Info size={16} />
            Existing event IDs are skipped. New events can open alerts and
            affect rolling state.
          </div>
          <Form
            label="Replay events"
            error={upload.error}
            busy={upload.isPending}
            onSubmit={upload.mutate}
          >
            <label className="full">
              CSV, JSON or JSONL
              <input
                type="file"
                name="archive"
                required
                accept=".csv,.json,.jsonl"
              />
            </label>
          </Form>
          {result && (
            <div className="notice" role="status">
              Stored {result.stored} · Duplicates {result.duplicates} ·
              Quarantined {result.quarantined} · Dropped {result.dropped} ·
              Buffered {result.buffered}
            </div>
          )}
        </section>
      )}
    </>
  );
}
