import { useState } from "react";
import { usePalette } from "./palette";
import { useSensor, NoSensor } from "./Sensors";
import { Chart, chartDefaults } from "./Charts";
import { RefreshCw } from "lucide-react";
import { useResource } from "./api";
import type { Plant } from "./plant";
import type { Summary, Sensor } from "./types";
import { Heading, Failure, Empty, Loading, Select, Metric } from "./components";
import { format, stamp } from "./format";
import { field, timeRange, TimeFields } from "./Forms";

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

function HistoryMetrics({ report }: { report: Summary }) {
  const good = report.quality.good ?? 0;
  return (
    <div className="cards">
      <Metric
        label="Measurements"
        value={format(report.total, 0)}
        note={report.total === 10000 ? "At query limit" : "Raw event count"}
      />
      <Metric
        label="Good quality"
        value={format((100 * good) / report.total, 1) + "%"}
        note={format(good, 0) + " samples"}
      />
      <Metric
        label="Late events"
        value={format(report.late, 0)}
        note="Kept out of rolling state"
      />
      <Metric
        label="Quality flags"
        value={format(report.total - good, 0)}
        note={
          Object.entries(report.quality)
            .filter(([k]) => k !== "good")
            .map(([k, n]) => k + " " + n)
            .join(" · ") || "No flagged readings"
        }
      />
    </div>
  );
}

function HistorySeries({
  sensor,
  report,
  query,
  picked,
  pick,
}: {
  sensor: Sensor;
  report: Summary;
  query: string;
  picked: string;
  pick: (unit: string) => void;
}) {
  const { color, axis } = usePalette();
  const units = [...new Set(report.buckets.map((bucket) => bucket.unit))];
  const unit = units.includes(picked) ? picked : units.at(-1);
  const buckets = report.buckets.filter((bucket) => bucket.unit === unit);
  if (!buckets.length) return <Empty>No usable measurements</Empty>;
  return (
    <>
      <section className="panel">
        <div className="panel-head">
          <h2>
            {sensor.name} · {unit}
          </h2>
          {units.length > 1 && (
            <Select label="Processed unit" value={unit ?? ""} onChange={pick}>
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
            ...chartDefaults,
            xAxis: { ...axis, type: "time" },
            yAxis: { ...axis, type: "value", scale: true },
            series: (["mean", "minimum", "maximum"] as const).map((key, i) => ({
              type: "line",
              name: key,
              color: color(i),
              showSymbol: buckets.length < 30,
              data: buckets.map((b) => [Date.parse(b.timestamp), b[key]]),
            })),
          }}
        />
        <div className="footnote">
          {buckets.length} windows · {stamp(buckets[0].timestamp)} –{" "}
          {stamp(buckets.at(-1)!.timestamp)} UTC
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
                    <td>{stamp(b.timestamp)}</td>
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
  );
}

export function HistoryPage({ plant, id }: { plant: Plant; id?: string }) {
  const { sensor, select } = useSensor(plant, id);
  const [query, change] = useState("seconds=5");
  const data = useResource<Summary>(
    "analytics?limit=10000&sensor_id=" + (sensor?.id ?? "") + "&" + query,
    false,
    !!sensor,
  );
  const report = data.data;
  const [picked, pick] = useState("");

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
              <HistoryMetrics report={report} />
              <HistorySeries
                sensor={sensor}
                report={report}
                query={query}
                picked={picked}
                pick={pick}
              />
            </>
          )}
        </>
      )}
    </>
  );
}
