import { useState } from "react";
import { Activity, ArrowRight, Info, Play, RefreshCw } from "lucide-react";
import { useMutation } from "@tanstack/react-query";
import { format } from "./format";
import { request, useResource } from "./api";
import { type Plant } from "./plant";
import { type Sensor, type Reading } from "./types";
import type { Projection, Version, Prediction } from "./types";
import { NoSensor, useSensor } from "./Analysis";
import { Heading, Loading, Empty, Failure, Select, Status } from "./components";
import { Metric } from "./Operations";
import { field, Form, usePost } from "./Forms";

export function AnomaliesPage({ plant }: { plant: Plant }) {
  const [id, choose] = useState("");
  const events = useResource<Reading[]>(
    "anomalies?limit=100" + (id ? "&sensor_id=" + id : ""),
    5000,
  );
  const items = events.data ?? [];
  return (
    <>
      <Heading
        title="Anomaly detection"
        subtitle="Flagged readings · most recent 100"
      >
        <Select label="Filter anomalies" value={id} onChange={choose}>
          <option value="">All sensors</option>
          {plant.sensors.map((s) => (
            <option value={s.id} key={s.id}>
              {s.name}
            </option>
          ))}
        </Select>
        <button onClick={() => void events.refetch()}>
          <RefreshCw size={15} />
          Refresh
        </button>
      </Heading>
      <div className="notice">
        <Info size={18} />
        <span>
          Scores depend on the detector. A static limit returns 1 for a
          crossing. Inspect the explanation before acting.
        </span>
        <a className="link" href={"#pipelines" + (id ? "/" + id : "")}>
          Detector settings <ArrowRight size={15} />
        </a>
      </div>
      {events.error ? (
        <Failure error={events.error} retry={events.refetch} />
      ) : events.isPending ? (
        <Loading />
      ) : !items.length ? (
        <Empty>No flagged readings in this selection</Empty>
      ) : (
        <>
          <div className="cards">
            <Metric
              label="Flagged readings"
              value={items.length}
              note="Within selection"
            />
            <Metric
              label="Affected sensors"
              value={new Set(items.map((r) => r.raw.sensor_id)).size}
            />
            <Metric
              label="Latest flag (UTC)"
              value={items[0].raw.timestamp.slice(11, 19)}
              note={items[0].raw.timestamp.slice(0, 10)}
            />
            <Metric
              label="Latest score"
              value={format(items[0].anomaly_score)}
              note={items[0].raw.sensor_id}
            />
          </div>
          <section className="panel">
            <div className="panel-head">
              <h2>Detection history</h2>
            </div>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Time (UTC)</th>
                    <th>Sensor</th>
                    <th>Processed</th>
                    <th>Score</th>
                    <th>Explanation</th>
                    <th>Pipeline</th>
                    <th>Source</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((r) => (
                    <tr key={r.raw.event_id}>
                      <td className="mono">
                        {r.raw.timestamp.slice(0, 19).replace("T", " ")}
                      </td>
                      <td>
                        <a href={"#sensors/" + r.raw.sensor_id}>
                          {r.raw.sensor_id}
                        </a>
                      </td>
                      <td className="mono">
                        {format(r.value)} {r.unit}
                      </td>
                      <td className="mono amber">
                        {format(r.anomaly_score, 3)}
                      </td>
                      <td className="wrap">{r.explanation}</td>
                      <td>
                        <a href={"#pipelines/" + r.raw.sensor_id}>
                          {r.pipeline}
                        </a>
                      </td>
                      <td className="capitalize">
                        {r.raw.source_protocol === "simulator"
                          ? "Simulated"
                          : r.raw.source_protocol}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </>
      )}
    </>
  );
}
function Estimate({ sensor, example }: { sensor: Sensor; example?: number }) {
  const [query, project] = useState("");
  const estimate = useResource<Projection>(
    "maintenance/" + sensor.id + "?" + query,
    false,
    !!query,
  );
  const result = estimate.data;
  return (
    <section className="panel padded">
      <h2>Trend projection</h2>
      <p>
        Estimate when a straight line fitted to recent raw measurements would
        reach an upper limit. This assumes a constant slope and can change with
        every new reading.
      </p>
      <form
        className="filters"
        onSubmit={(e) => {
          e.preventDefault();
          const f = new FormData(e.currentTarget);
          const values = new URLSearchParams({
            upper_limit: field(f, "limit"),
            window: field(f, "window"),
          }).toString();
          if (values === query) void estimate.refetch();
          else project(values);
        }}
      >
        <label>
          Upper limit ({sensor.unit})
          <input
            type="number"
            required
            name="limit"
            step="any"
            defaultValue={example}
          />
        </label>
        <label>
          Lookback (samples)
          <input
            type="number"
            name="window"
            required
            defaultValue={30}
            min={8}
            max={512}
          />
        </label>
        <button className="primary" disabled={estimate.isFetching}>
          Project trend
        </button>
      </form>
      {estimate.error && <Failure error={estimate.error} />}
      {estimate.isFetching && <Loading />}
      {result && !estimate.error && (
        <div role="status" className="mt-6">
          <h2>
            Time to {result.upper_limit} {result.unit} ·{" "}
            {result.seconds_to_limit === null
              ? "No upward trend"
              : result.seconds_to_limit === 0
                ? "Already at or above limit"
                : format(result.seconds_to_limit, 1) + " s"}
          </h2>
          <dl>
            <dt>Latest raw value</dt>
            <dd>
              {format(result.latest)} {result.unit}
            </dd>
            <dt>Slope</dt>
            <dd>
              {format(result.slope_per_second, 5)} {result.unit}/s
            </dd>
            <dt>Sample count</dt>
            <dd>{result.observations}</dd>
            <dt>Source</dt>
            <dd>{result.simulated ? "Simulated" : "Sensor history"}</dd>
          </dl>
        </div>
      )}
    </section>
  );
}

function Inference({ version, sensor }: { version: Version; sensor: Sensor }) {
  const output = useMutation({
    mutationFn: async () => {
      const rows = await request<Reading[]>(
        "measurements?limit=32&sensor_id=" + version.sensor_id,
      );
      const values: number[] = [];
      let prior: number | undefined;
      for (const { raw } of rows) {
        if (raw.quality !== "good" || raw.value === null) break;
        const timestamp = Date.parse(raw.timestamp);
        if (
          prior &&
          Math.abs((prior - timestamp) / 1000 - sensor.interval) >
            sensor.interval * 0.05
        )
          break;
        values.unshift(raw.value);
        prior = timestamp;
      }
      if (values.length < 9)
        throw new Error("At least nine consecutive good samples are needed");
      return request<Prediction>("models/" + version.id + "/predict", {
        values,
      });
    },
  });
  const prediction = output.data;
  return (
    <section className="panel padded">
      <div className="flex flex-wrap gap-3 justify-between">
        <h2 className="capitalize">{version.algorithm.replaceAll("_", " ")}</h2>
        <span className="sim-label">
          {version.synthetic ? "Synthetic data" : "Historical data"}
        </span>
      </div>
      <p>
        {version.created_at.slice(0, 19).replace("T", " ")} UTC · Version{" "}
        {version.id.slice(0, 8)}
      </p>
      <dl>
        <dt>Train / calibration / test</dt>
        <dd>
          {version.train_size} / {version.calibration_size} /{" "}
          {version.test_size}
        </dd>
        {version.threshold !== null && (
          <>
            <dt>Threshold</dt>
            <dd>{format(version.threshold, 4)}</dd>
          </>
        )}
        {Object.entries(version.metrics).map(([k, v]) => (
          <div className="contents" key={k}>
            <dt className="uppercase">{k.replaceAll("_", " ")}</dt>
            <dd>{format(v, 4)}</dd>
          </div>
        ))}
      </dl>
      {!Object.keys(version.metrics).length && (
        <p>Unlabeled observations. Detection accuracy is unknown.</p>
      )}
      <p>Features include {version.features.join(", ")}.</p>
      <button disabled={output.isPending} onClick={() => output.mutate()}>
        <Play size={14} />
        {output.isPending ? "Evaluating…" : "Run on latest readings"}
      </button>
      {output.error && <Failure error={output.error} />}
      {prediction && (
        <div role="status" className="mt-5">
          <Status
            text={
              prediction.anomaly === null
                ? "Forecast"
                : prediction.anomaly
                  ? "Flagged"
                  : "Within baseline"
            }
          />
          <p>{prediction.explanation}</p>
          <dl>
            {prediction.forecast !== null ? (
              <>
                <dt>Forecast</dt>
                <dd>
                  {format(prediction.forecast, 4)} {version.unit}
                </dd>
              </>
            ) : (
              <>
                <dt>Score</dt>
                <dd>{format(prediction.score, 4)}</dd>
              </>
            )}
            <dt>Mean shift (training σ)</dt>
            <dd>{format(prediction.drift, 3)}</dd>
          </dl>
        </div>
      )}
    </section>
  );
}
function Experiments({ plant, sensor }: { plant: Plant; sensor: Sensor }) {
  const models = useResource<Version[]>("models?limit=100");
  const [source, choose] = useState("synthetic");
  const [algorithm, setAlgorithm] = useState("linear_regression");
  const [modelId, pick] = useState("");
  const available = models.data?.filter((m) => m.sensor_id === sensor.id) ?? [];
  const selected = available.find((m) => m.id === modelId) ?? available[0];
  const train = usePost<Version>((data) => pick(data.id));
  const recent = plant.series.get(sensor.id)?.at(-1)?.raw.value;
  return (
    <>
      {plant.configure && (
        <section className="panel padded">
          <h2>Model experiment</h2>
          <p>
            Compare one-step forecasts or outlier scores on a chronological
            holdout. Synthetic results cannot establish industrial reliability.
          </p>
          <Form
            label="Train version"
            busy={train.isPending}
            error={train.error}
            onSubmit={(f) =>
              train.mutate({
                path: "models/train",
                body: {
                  sensor_id: sensor.id,
                  source,
                  algorithm,
                  seed: Number(field(f, "seed")),
                  samples: Number(field(f, "samples")),
                  ...(f.has("confidence")
                    ? { confidence: Number(field(f, "confidence")) }
                    : {}),
                  ...(source === "synthetic"
                    ? {
                        center: Number(field(f, "center")),
                        spread: Number(field(f, "spread")),
                      }
                    : {}),
                },
              })
            }
          >
            <label>
              Source
              <Select value={source} onChange={choose} label="Training source">
                <option value="synthetic">Seeded synthetic series</option>
                <option value="history">Recent raw history</option>
              </Select>
            </label>
            <label>
              Algorithm
              <Select
                value={algorithm}
                onChange={setAlgorithm}
                label="Algorithm"
              >
                {[
                  "linear_regression",
                  "random_forest",
                  "persistence",
                  "isolation_forest",
                  "local_outlier_factor",
                ].map((a) => (
                  <option key={a} value={a}>
                    {a.replaceAll("_", " ")}
                  </option>
                ))}
              </Select>
            </label>
            <label>
              Samples
              <input
                type="number"
                required
                name="samples"
                defaultValue={source === "synthetic" ? 600 : 100}
                key={source}
                min={100}
                max={5000}
              />
            </label>
            <label>
              Seed
              <input
                type="number"
                required
                name="seed"
                min={0}
                max={4294967295}
                defaultValue={42}
              />
            </label>
            {source === "synthetic" && (
              <>
                <label>
                  Center ({sensor.unit})
                  <input
                    type="number"
                    step="any"
                    name="center"
                    defaultValue={Number((recent ?? 25).toFixed(2))}
                    required
                  />
                </label>
                <label>
                  Spread ({sensor.unit})
                  <input
                    type="number"
                    step="any"
                    name="spread"
                    min={0.000001}
                    defaultValue={1}
                    required
                  />
                </label>
              </>
            )}
            {["local_outlier_factor", "isolation_forest"].includes(
              algorithm,
            ) && (
              <label>
                Confidence
                <input
                  type="number"
                  name="confidence"
                  step="any"
                  min=".8"
                  max=".9999"
                  defaultValue=".975"
                  required
                />
              </label>
            )}
          </Form>
        </section>
      )}
      <section className="panel padded">
        <h2>Model registry</h2>
        <p>Versions for this sensor among the last 100 models.</p>
        {models.error ? (
          <Failure error={models.error} retry={models.refetch} />
        ) : models.isPending ? (
          <Loading />
        ) : !selected ? (
          <Empty>No versions for {sensor.name}</Empty>
        ) : (
          <Select label="Model version" value={selected.id} onChange={pick}>
            {available.map((m) => (
              <option key={m.id} value={m.id}>
                {m.algorithm.replaceAll("_", " ")} · {m.id.slice(0, 8)}
              </option>
            ))}
          </Select>
        )}
      </section>
      {selected && (
        <Inference key={selected.id} version={selected} sensor={sensor} />
      )}
    </>
  );
}
export function MaintenancePage({ plant }: { plant: Plant }) {
  const { sensor, select } = useSensor(plant);
  const limit =
    sensor && plant.series.get(sensor.id)?.at(-1)?.raw.metadata?.advisory_limit;
  return (
    <>
      <Heading
        title="Predictive maintenance"
        subtitle="Experimental trend and model estimates"
      >
        {select}
      </Heading>
      <div className="notice">
        <Activity size={18} />
        Advisory use only. These estimates carry no guarantee of remaining life.
        Follow site procedures and engineering review.
      </div>
      {sensor ? (
        <>
          <Estimate
            key={sensor.id}
            sensor={sensor}
            example={typeof limit === "number" ? limit : undefined}
          />
          {plant.metrics?.features.ml ? (
            <Experiments
              sensor={sensor}
              key={"models-" + sensor.id}
              plant={plant}
            />
          ) : (
            <small>
              Install the optional ml extra to train and evaluate models.
            </small>
          )}
        </>
      ) : (
        <NoSensor />
      )}
    </>
  );
}
