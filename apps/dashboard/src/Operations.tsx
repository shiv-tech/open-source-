import { usePalette } from "./palette";
import { useState, type ReactNode } from "react";
import { useMutation } from "@tanstack/react-query";
import {
  Activity,
  Database,
  HardDrive,
  Check,
  KeyRound,
  LogOut,
  Plus,
  Radio,
  RefreshCw,
  Server,
  UsersRound,
} from "lucide-react";
import { format } from "./format";
import { request, useResource } from "./api";
import { type Plant } from "./plant";
import type { Profile, Key, Audit } from "./types";
import { Heading, Failure, Empty, Loading, Select, Status } from "./components";
import { Modal, Form, field, roles, usePost } from "./Forms";
import { Chart } from "./Charts";
import { GaugeChart } from "echarts/charts";
import { use as register } from "echarts/core";
register([GaugeChart]);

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

export function Gauge({ percent, name }: { percent: number; name: string }) {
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
export function SystemPage({ plant }: { plant: Plant }) {
  const m = plant.metrics;
  const ready = useResource<{ status: string }>("readiness", 5000);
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
      {ready.error && <Failure error={ready.error} />}
      {!m && !plant.metricsError && <Loading />}
      {m && (
        <>
          <div className="cards">
            <Metric
              icon={<Server />}
              label="Database"
              value={m.database}
              note={
                <Status
                  text={ready.data?.status === "ready" ? "Healthy" : "Offline"}
                />
              }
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
                percent={
                  m.total_sensors ? (100 * m.online) / m.total_sensors : 0
                }
              />
              <Gauge
                name="Queue used"
                percent={(100 * m.queue_depth) / m.queue_limit}
              />
              <Gauge name="One core used" percent={m.process_cpu_percent} />
            </div>
          </section>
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
                <dt>Buffered on disk</dt>
                <dd>{m.buffered}</dd>
                <dt>Events in failed batches</dt>
                <dd>{m.failed_batches_events}</dd>
                <dt>Recovered</dt>
                <dd>{m.recovered}</dd>
                <dt>Retry attempts</dt>
                <dd>{m.reconnects}</dd>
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
                    <dt className="capitalize">{key}</dt>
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

export function UsersPage({ plant }: { plant: Plant }) {
  const users = useResource<Profile[]>("users");
  const log = useResource<Audit[]>("audit?limit=15", 15000);
  const [editor, setEditor] = useState<Profile | "create" | null>(null);
  const save = usePost<Profile>(() => setEditor(null));
  const creating = editor === "create";
  return (
    <>
      <Heading
        title="User management"
        subtitle={"Organization · " + plant.user.org}
      >
        <button
          className="primary"
          onClick={() => {
            save.reset();
            setEditor("create");
          }}
        >
          <Plus size={15} />
          Add user
        </button>
      </Heading>
      {plant.user.demo && (
        <div className="notice">
          <UsersRound size={18} />
          Demo accounts stay in the separate demo database. Sign-in is disabled
          here. Use test details only.
        </div>
      )}
      {users.error && <Failure error={users.error} retry={users.refetch} />}
      <section className="panel">
        <div className="panel-head">
          <h2>Workspace users</h2>
        </div>
        {users.isPending ? (
          <Loading />
        ) : users.data?.length ? (
          users.data.map((u) => (
            <div className="device" key={u.id}>
              <span className="device-icon">
                <UsersRound size={17} />
              </span>
              <span className="device-info">
                <b>{u.username}</b>
                <small className="capitalize">{u.role}</small>
              </span>
              <Status text={u.active ? "Enabled" : "Disabled"} />
              {plant.user.id !== u.id && (
                <button
                  onClick={() => {
                    save.reset();
                    setEditor(u);
                  }}
                >
                  Edit
                </button>
              )}
            </div>
          ))
        ) : (
          <Empty>No accounts created yet</Empty>
        )}
      </section>
      {editor && (
        <Modal
          title={creating ? "Add user" : "Edit user"}
          close={() => setEditor(null)}
        >
          <Form
            error={save.error}
            busy={save.isPending}
            label={creating ? "Create user" : "Save changes"}
            onSubmit={(f) => {
              save.mutate({
                path: creating ? "users" : "users/" + editor.id,
                body: {
                  role: field(f, "role"),
                  ...(creating
                    ? {
                        username: field(f, "username"),
                        password: f.get("password"),
                      }
                    : { active: f.has("active") }),
                },
              });
            }}
          >
            {creating ? (
              <>
                <label>
                  Username
                  <input required name="username" autoComplete="off" />
                </label>
                <label>
                  Password
                  <input
                    required
                    name="password"
                    type="password"
                    minLength={12}
                    maxLength={256}
                    placeholder="12 or more characters"
                    autoComplete="new-password"
                  />
                </label>
              </>
            ) : (
              <>
                <p className="full">
                  Editing {editor.username} revokes their current sessions and
                  keys.
                </p>
                <label className="check">
                  <input
                    type="checkbox"
                    name="active"
                    defaultChecked={editor.active}
                  />
                  Enabled
                </label>
              </>
            )}
            <label>
              Role
              <select
                name="role"
                defaultValue={creating ? "viewer" : editor.role}
              >
                {roles.map((role) => (
                  <option key={role}>{role}</option>
                ))}
              </select>
            </label>
          </Form>
        </Modal>
      )}
      <section className="panel">
        <div className="panel-head">
          <h2>Recent audit activity</h2>
          <button onClick={() => void log.refetch()}>Refresh</button>
        </div>
        {log.error ? (
          <Failure error={log.error} />
        ) : !log.data?.length ? (
          <Empty>No activity recorded</Empty>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Time (UTC)</th>
                  <th>Actor</th>
                  <th>Request</th>
                  <th>Resource</th>
                </tr>
              </thead>
              <tbody>
                {log.data.map((item) => (
                  <tr key={item.id}>
                    <td className="mono">
                      {item.created_at.slice(0, 19).replace("T", " ")}
                    </td>
                    <td>{item.actor}</td>
                    <td>{item.action}</td>
                    <td>{item.resource}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  );
}
function KeyManager() {
  const data = useResource<Key[]>("keys");
  const create = usePost<Key & { token: string }>();
  const revoke = usePost();
  return (
    <section className="panel padded">
      <h2>Personal API keys</h2>
      <p>
        Use a bearer key to submit measurements from a trusted integration. The
        key inherits your account permissions.
      </p>
      <Form
        error={create.error}
        busy={create.isPending}
        label="Issue key"
        onSubmit={(f) =>
          create.mutate({
            path: "keys",
            body: { label: field(f, "label"), days: Number(field(f, "days")) },
          })
        }
      >
        <label>
          Key name
          <input name="label" required maxLength={128} />
        </label>
        <label>
          Valid for (days)
          <input
            type="number"
            name="days"
            min={1}
            max={365}
            defaultValue={30}
            required
          />
        </label>
      </Form>
      {create.data && (
        <div className="notice mt-5">
          <KeyRound size={18} />
          <span>
            Save this key now. It is shown once.{" "}
            <code className="block select-all break-all">
              {create.data.token}
            </code>
          </span>
          <button onClick={create.reset}>Dismiss</button>
        </div>
      )}
      {revoke.error && <Failure error={revoke.error} />}
      {data.error && <Failure error={data.error} />}
      {data.data?.map((key) => (
        <div className="device" key={key.id}>
          <span className="device-info">
            <b>{key.label}</b>
            <small>Expires {key.expires_at.slice(0, 10)}</small>
          </span>
          {key.revoked ? (
            <span role="status">Revoked</span>
          ) : (
            <button
              disabled={revoke.isPending}
              onClick={() => {
                create.reset();
                revoke.mutate({ path: "keys/" + key.id + "/revoke" });
              }}
            >
              Revoke
            </button>
          )}
        </div>
      ))}
    </section>
  );
}

export function SettingsPage({
  plant,
  dark,
  setDark,
  refresh,
  setRefresh,
}: {
  plant: Plant;
  dark: boolean;
  setDark: (dark: boolean) => void;
  refresh: number;
  setRefresh: (n: number) => void;
}) {
  const logout = useMutation({
    mutationFn: () => request("auth/logout", {}),
    onSuccess: () => {
      location.hash = "overview";
      location.reload();
    },
  });
  return (
    <>
      <Heading
        title="Settings"
        subtitle="Display preferences apply to this browser."
      />
      <section className="panel padded">
        <h2>Display</h2>
        <div className="fields mt-5">
          <label>
            Theme
            <Select
              label="Theme"
              value={dark ? "dark" : "light"}
              onChange={(v) => setDark(v === "dark")}
            >
              <option value="dark">Dark</option>
              <option value="light">Light</option>
            </Select>
          </label>
          <label>
            Live refresh
            <Select
              label="Live refresh"
              value={String(refresh)}
              onChange={(v) => setRefresh(Number(v))}
            >
              {[250, 500, 1000, 2000, 5000].map((n) => (
                <option key={n} value={n}>
                  {n < 1000 ? n + " ms" : n / 1000 + " s"}
                </option>
              ))}
            </Select>
          </label>
        </div>
        <p className="flex gap-2 items-center">
          <Check size={15} />
          Saved on this device
        </p>
      </section>
      <section className="panel padded">
        <h2>Session</h2>
        <dl>
          <dt>Username</dt>
          <dd>{plant.user.username}</dd>
          <dt>Organization</dt>
          <dd>{plant.user.org}</dd>
          <dt>Role</dt>
          <dd className="capitalize">{plant.user.role}</dd>
        </dl>
        {plant.user.demo ? (
          <p>
            Loopback demo · Synthetic scenarios and local history. Use the
            authenticated service for personal API keys.
          </p>
        ) : (
          <button className="mt-5" onClick={() => logout.mutate()}>
            <LogOut size={16} />
            Sign out
          </button>
        )}
        {logout.error && <Failure error={logout.error} />}
      </section>
      {!plant.user.demo && plant.configure && <KeyManager />}
    </>
  );
}
