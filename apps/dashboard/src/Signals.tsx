import { useState } from "react";
import { usePalette } from "./palette";
import { useSensor, NoSensor } from "./Sensors";
import { Chart, chartDefaults } from "./Charts";
import { RefreshCw } from "lucide-react";
import { useResource } from "./api";
import type { Plant } from "./plant";
import type { Sensor, Signal } from "./types";
import { Heading, Failure, Loading, Select, Metric } from "./components";
import { clock, format } from "./format";

function SignalReport({
  report,
  method,
  path,
}: {
  report: Signal;
  method: string;
  path: string;
}) {
  const { color, axis } = usePalette();
  return (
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
            ...chartDefaults,
            xAxis: {
              ...axis,
              type: "time",
              axisLabel: { ...axis.axisLabel, formatter: clock },
            },
            yAxis: Array.from(
              { length: method === "normalize" ? 2 : 1 },
              () => ({ ...axis, type: "value", scale: true }),
            ),
            series: [report.samples, report.filtered].map((values, i) => ({
              name: i ? "Filtered" : "Raw",
              type: "line",
              symbol: "none",
              color: color(1 - i),
              yAxisIndex: method === "normalize" ? i : 0,
              data: values.map((v, j) => [Date.parse(report.timestamps[j]), v]),
            })),
          }}
        />
      </section>
      <section className="panel">
        <div className="panel-head">
          <h2>Frequency spectrum</h2>
          <small>
            Raw · single-sided peak amplitude ({report.unit}) · frequency (Hz)
          </small>
        </div>
        <Chart
          label="Frequency spectrum in Hz"
          height={200}
          option={{
            ...chartDefaults,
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
          {format(report.sample_rate / report.samples.length, 5)} Hz · Ctrl +
          scroll to zoom
        </div>
      </section>
    </>
  );
}

function useFilter(sensor: Sensor, science: boolean) {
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

  return {
    method,
    setMethod,
    window,
    setWindow,
    alpha,
    setAlpha,
    cutoff,
    setCutoff,
    methods,
    rolling,
    frequency,
    path,
  };
}

function SignalView({ sensor, science }: { sensor: Sensor; science: boolean }) {
  const {
    method,
    setMethod,
    window,
    setWindow,
    alpha,
    setAlpha,
    cutoff,
    setCutoff,
    methods,
    rolling,
    frequency,
    path,
  } = useFilter(sensor, science);
  const data = useResource<Signal>(path, 5000);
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
        <SignalReport report={data.data} method={method} path={path} />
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
