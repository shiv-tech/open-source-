import { useState } from "react";
import { ArrowRight } from "lucide-react";
import { useResource } from "./api";
import type { Plant } from "./plant";
import type { Pipeline, Sensor } from "./types";
import { Heading, Failure, Loading } from "./components";
import { field, Form, usePost } from "./Forms";
import { NoSensor, useSensor } from "./Sensors";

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

function PipelineDetail({
  sensor,
  plant,
  list,
}: {
  sensor: Sensor;
  plant: Plant;
  list: Pipeline[];
}) {
  const config = list.find((c) => c.sensor_id === sensor.id) ?? {
    revision: 0,
    sensor_id: sensor.id,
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
          {plant.series.get(sensor.id)?.at(-1)?.lineage?.join(" → ") ??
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
  );
}

export function PipelinesPage({ plant, id }: { plant: Plant; id?: string }) {
  const { sensor, select } = useSensor(plant, id);
  const list = useResource<Pipeline[]>("pipelines");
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
        <PipelineDetail sensor={sensor} plant={plant} list={list.data} />
      )}
    </>
  );
}
