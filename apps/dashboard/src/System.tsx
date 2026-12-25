import { usePalette } from "./palette";
import {
  Activity,
  Database,
  HardDrive,
  Radio,
  RefreshCw,
  Server,
} from "lucide-react";
import { format } from "./format";
import { useResource } from "./api";
import type { Plant } from "./plant";
import type { Metrics, User } from "./types";
import { Heading, Failure, Loading, Status, Metric } from "./components";
import { Chart } from "./Charts";
import { GaugeChart } from "echarts/charts";
import { use as register } from "echarts/core";
register([GaugeChart]);

function Gauge({ percent, name }: { percent: number; name: string }) {
  const { color, label } = usePalette();
  const ratio = Math.min(100, Math.max(0, percent));
  return (
    <Chart
      label={name + " " + format(ratio, 1) + "%"}
      height={195}
      option={{
        animation: false,
        series: [
          {
            type: "gauge",
            radius: "92%",
            startAngle: 210,
            endAngle: -30,
            min: 0,
            max: 100,
            axisLine: {
              lineStyle: { width: 12, color: [[1, "rgba(137,162,186,.18)"]] },
            },
            progress: {
              show: true,
              roundCap: true,
              width: 12,
              itemStyle: { color: color(0) },
            },
            axisTick: { show: false },
            splitLine: { show: false },
            axisLabel: { show: false },
            pointer: { show: false },
            detail: {
              formatter: format(ratio, 1) + "%",
              fontSize: 25,
              fontWeight: 600,
              color: color(0),
              offsetCenter: [0, 0],
            },
            title: { color: label, fontSize: 12, offsetCenter: [0, "40%"] },
            data: [{ value: ratio, name }],
          },
        ],
      }}
    />
  );
}
function age(count: number, seconds: number | null, empty = "Empty") {
  if (!count) return empty;
  if (seconds == null) return "Unknown";
  if (seconds < 60) return format(seconds, 1) + " s";
  if (seconds < 3600) return format(seconds / 60, 1) + " min";
  return format(seconds / 3600, 1) + " h";
}

function Backlog({ m, user }: { m: Metrics; user: User }) {
  return (
    <div className="two-col">
      <section className="panel padded" aria-label="Local journal">
        <h2>Local journal</h2>
        <dl>
          <dt>Buffered on disk</dt>
          <dd>{format(m.buffered, 0)}</dd>
          <dt>Oldest batch</dt>
          <dd>{age(m.buffered, m.oldest_buffered_seconds)}</dd>
          <dt>Undated events</dt>
          <dd>{format(m.undated_buffered_events, 0)}</dd>
          <dt>Events in failed batches</dt>
          <dd>{format(m.failed_batches_events, 0)}</dd>
          <dt>Recovered</dt>
          <dd>{format(m.recovered, 0)}</dd>
          <dt>Retry attempts</dt>
          <dd>{format(m.reconnects, 0)}</dd>
        </dl>
        {m.undated_buffered_events > 0 && (
          <p className="mt-5">
            Some entries predate admission tracking. The oldest batch age is
            unknown.
          </p>
        )}
      </section>
      <section className="panel padded" aria-label="Rules and notifications">
        <h2>Rules and notifications</h2>
        <dl>
          <dt>Rule checks due</dt>
          <dd>{format(m.rules_due, 0)}</dd>
          <dt>Longest delay</dt>
          <dd>{age(m.rules_due, m.rule_lateness_seconds, "None due")}</dd>
          <dt>Rules awaiting repair</dt>
          <dd>{format(m.timer_faults, 0)}</dd>
          <dt>Pending notifications</dt>
          <dd>{format(m.notifications_pending, 0)}</dd>
          <dt>Oldest pending</dt>
          <dd>{age(m.notifications_pending, m.oldest_notification_seconds)}</dd>
          <dt>Failed notifications</dt>
          <dd>{format(m.notifications_failed, 0)}</dd>
        </dl>
        {m.timer_faults > 0 && (
          <p className="mt-5">
            Ask an operator to inspect deferred checks
            {user.org === "local" && (
              <>
                {" "}
                with{" "}
                <code>sensorflow alerts faults{user.demo && " --demo"}</code>
              </>
            )}
            .
          </p>
        )}
      </section>
    </div>
  );
}

function Summary({ m }: { m: Metrics }) {
  const ready = useResource<{ status: string }>("readiness", 5000);
  const status = ready.isPending
    ? "Checking"
    : ready.data?.status === "ready" && !ready.error
      ? "Healthy"
      : "Offline";
  return (
    <>
      {ready.error && <Failure error={ready.error} retry={ready.refetch} />}

      <div className="cards">
        <Metric
          icon={<Server />}
          label="Database"
          value={m.database}
          note={<Status text={status} />}
        />
        <Metric
          icon={<Activity />}
          label="Receive rate"
          value={format(m.events_per_second, 1) + " /s"}
          note="Rolling 10 seconds"
        />
        <Metric
          icon={<Database />}
          label="Retained events"
          value={format(m.stored, 0)}
          note={format(m.inserted, 0) + " committed by this process"}
        />
        <Metric
          icon={<Radio />}
          label="Connections"
          value={m.active_connections}
          note="WebSocket clients"
        />
      </div>
      <section className="panel">
        <div className="panel-head">
          <h2>Resource use</h2>
        </div>
        <div className="gauges">
          <Gauge
            name="Available sensors"
            percent={m.total_sensors ? (100 * m.online) / m.total_sensors : 0}
          />
          <Gauge
            name="Queue used"
            percent={(100 * m.queue_depth) / m.queue_limit}
          />
          <Gauge name="One core used" percent={m.process_cpu_percent} />
        </div>
      </section>
    </>
  );
}

export function SystemPage({ plant }: { plant: Plant }) {
  const m = plant.metrics;

  return (
    <>
      <Heading
        title="System health"
        subtitle="Process and ingestion measurements · refreshed every 5 seconds"
      >
        <button onClick={plant.retry}>
          <RefreshCw size={15} />
          Refresh
        </button>
      </Heading>
      {plant.metricsError && (
        <Failure error={plant.metricsError} retry={plant.retry} />
      )}

      {!m && !plant.metricsError && <Loading />}
      {m && (
        <>
          <Summary m={m} />
          <Backlog m={m} user={plant.user} />
          <div className="two-col">
            <section className="panel padded">
              <h2>Ingestion</h2>
              <dl>
                <dt>Mean batch latency</dt>
                <dd>{format(m.batch_latency_ms, 3)} ms</dd>
                <dt>Queue / limit</dt>
                <dd>
                  {m.queue_depth} / {m.queue_limit}
                </dd>
                <dt>Duplicates</dt>
                <dd>{m.duplicates}</dd>
                <dt>Dropped</dt>
                <dd>{m.dropped}</dd>
                <dt>Rejected</dt>
                <dd>{m.rejected}</dd>
              </dl>
            </section>
            <section className="panel padded">
              <h2>Runtime</h2>
              <dl>
                <dt>Resident memory</dt>
                <dd>{m.process_memory_mb} MiB</dd>
                <dt>CPU usage</dt>
                <dd>{m.process_cpu_percent}%</dd>
                <dt>Sensors online</dt>
                <dd>
                  {m.online} / {m.total_sensors}
                </dd>
                <dt>Tracing</dt>
                <dd>{m.tracing ? "Enabled" : "Disabled"}</dd>
                {Object.entries(m.features).map(([key, v]) => (
                  <div className="contents" key={key}>
                    <dt className="capitalize">{key === "ml" ? "ML" : key}</dt>
                    <dd>{v ? "Installed" : "Optional"}</dd>
                  </div>
                ))}
              </dl>
              {plant.user.role === "administrator" && (
                <a className="link mt-5" href="/metrics">
                  <HardDrive size={15} />
                  Prometheus metrics
                </a>
              )}
            </section>
          </div>
        </>
      )}
    </>
  );
}
