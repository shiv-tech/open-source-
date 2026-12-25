import { useState } from "react";
import { Bell, Plus, Check, ClipboardCheck } from "lucide-react";
import { format } from "./format";
import { useResource } from "./api";
import { type Plant } from "./plant";
import type { Episode, Rule, Pipeline } from "./types";
import { Heading, Loading, Empty, Failure, Select, Status } from "./components";
import { field, Form, Modal, usePost } from "./Forms";
import { NoSensor } from "./Analysis";
import { activeSensors } from "./Overview";

function NewRule({ plant, close }: { plant: Plant; close: () => void }) {
  const [kind, setKind] = useState("high");
  const [sensorId, setSensor] = useState(activeSensors(plant)[0]?.id);
  const configs = useResource<Pipeline[]>("pipelines");
  const unit =
    configs.data?.find((p) => p.sensor_id === sensorId)?.target_unit ??
    plant.sensors.find((s) => s.id === sensorId)?.unit;
  const save = usePost<Rule>(close);
  const hasThreshold = ["high", "low", "rate", "offline"].includes(kind);
  return (
    <Modal title="New alert rule" close={close}>
      {!plant.sensors.length ? (
        <NoSensor />
      ) : (
        <Form
          busy={save.isPending}
          error={save.error}
          label="Create rule"
          onSubmit={(f) => {
            save.mutate({
              path: "alert-rules",
              body: {
                name: field(f, "name"),
                sensor_id: sensorId,
                kind,
                severity: field(f, "severity"),
                threshold: hasThreshold ? Number(field(f, "threshold")) : null,
                hysteresis: Number(field(f, "hysteresis")),
                debounce: Number(field(f, "debounce")),
                cooldown: Number(field(f, "cooldown")),
                escalate_after: field(f, "escalate")
                  ? Number(field(f, "escalate"))
                  : null,
              },
            });
          }}
        >
          <label className="full">
            Rule name
            <input name="name" maxLength={128} required />
          </label>
          <label>
            Sensor
            <select
              value={sensorId}
              onChange={(e) => setSensor(e.target.value)}
            >
              {plant.sensors.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            Condition
            <select value={kind} onChange={(e) => setKind(e.target.value)}>
              {Object.entries({
                high: "Above limit",
                low: "Below limit",
                rate: "Rate of change",
                offline: "Offline",
                missing: "Missing samples",
                quality: "Quality flag",
                anomaly: "Anomaly detected",
              }).map(([id, name]) => (
                <option value={id} key={id}>
                  {name}
                </option>
              ))}
            </select>
          </label>
          {hasThreshold && (
            <label>
              Threshold (
              {kind === "offline"
                ? "seconds"
                : kind === "rate"
                  ? unit + "/s"
                  : unit}
              )<input name="threshold" type="number" step="any" required />
            </label>
          )}
          {hasThreshold && kind !== "offline" && (
            <label>
              Hysteresis
              <input
                type="number"
                step="any"
                name="hysteresis"
                min={0}
                required
                defaultValue="0"
              />
            </label>
          )}
          <label>
            Severity
            <select name="severity" defaultValue="warning">
              <option>info</option>
              <option>warning</option>
              <option>critical</option>
            </select>
          </label>
          <label>
            Consecutive matches
            <input
              required
              name="debounce"
              type="number"
              min={1}
              max={1000}
              defaultValue={1}
            />
          </label>
          <label>
            Cooldown (s)
            <input
              required
              name="cooldown"
              type="number"
              step="any"
              min={0}
              max={86400}
              defaultValue={30}
            />
          </label>
          <label>
            Escalate after (s)
            <input
              type="number"
              name="escalate"
              min={1}
              max={604800}
              placeholder="Optional"
            />
          </label>
          <small className="full">
            Uses the mock provider. Thresholds apply to processed measurements.
            No external notifications will be sent.
          </small>
        </Form>
      )}
    </Modal>
  );
}
const stamp = (t: string) => t.slice(0, 19).replace("T", " ");
export function AlertsPage({ plant }: { plant: Plant }) {
  const [filter, choose] = useState("");
  const [sensor, pick] = useState("");
  const [open, show] = useState(false);
  const [disable, confirm] = useState<Rule | null>(null);
  const rules = useResource<Rule[]>("alert-rules", 15000);
  const history = useResource<Episode[]>(
    "alerts?limit=100" +
      (filter ? "&status=" + filter : "") +
      (sensor ? "&sensor_id=" + sensor : ""),
    5000,
  );
  const transition = usePost<Episode>();
  const toggle = usePost<Rule>(() => confirm(null));
  const visible = rules.data?.filter((r) => !sensor || r.sensor_id === sensor);
  return (
    <>
      <Heading
        title="Alert center"
        subtitle="Review episodes and configure advisory limits"
      >
        {plant.configure && (
          <button className="primary" onClick={() => show(true)}>
            <Plus size={15} />
            New rule
          </button>
        )}
      </Heading>
      {open && <NewRule plant={plant} close={() => show(false)} />}
      <div className="actions">
        <Select label="Alert sensor" value={sensor} onChange={pick}>
          <option value="">All sensors</option>
          {plant.sensors.map((s) => (
            <option key={s.id} value={s.id}>
              {s.name}
            </option>
          ))}
        </Select>
        <Select label="Alert status" value={filter} onChange={choose}>
          <option value="">All statuses</option>
          {["Open", "Acknowledged", "Resolved"].map((v) => (
            <option key={v} value={v.toLowerCase()}>
              {v}
            </option>
          ))}
        </Select>
      </div>
      {transition.error && <Failure error={transition.error} />}
      <section className="panel">
        <div className="panel-head">
          <h2>Alert timeline</h2>
          <small>Latest 100 episodes · UTC</small>
        </div>
        {history.error ? (
          <Failure error={history.error} retry={history.refetch} />
        ) : history.isPending ? (
          <Loading />
        ) : !history.data?.length ? (
          <Empty>No matching alerts</Empty>
        ) : (
          <ol className="timeline">
            {history.data.map((item) => (
              <li key={item.id}>
                <span className={"alert-icon " + item.severity}>
                  <Bell size={16} />
                </span>
                <div className="grow min-w-0">
                  <div className="actions">
                    <b>{item.message}</b>
                    <Status text={item.severity} />
                    <Status text={item.status} />
                  </div>
                  <p>
                    <a className="bright" href={"#sensors/" + item.sensor_id}>
                      {item.sensor_id}
                    </a>{" "}
                    · {stamp(item.opened_at)} · {item.occurrences} matches{" "}
                    {item.value !== null &&
                      " · Latest value " + format(item.value)}
                  </p>
                  {item.escalated_at && (
                    <small>Escalated at {stamp(item.escalated_at)}</small>
                  )}
                  {item.acknowledged_by && (
                    <small>Acknowledged by {item.acknowledged_by}</small>
                  )}
                  {item.resolved_at && (
                    <small>Resolved at {stamp(item.resolved_at)}</small>
                  )}
                </div>
                {plant.operate && item.status !== "resolved" && (
                  <div className="actions">
                    {item.status === "open" && (
                      <button
                        disabled={transition.isPending}
                        onClick={() =>
                          transition.mutate({
                            path: "alerts/" + item.id + "/acknowledge",
                          })
                        }
                      >
                        <Check size={15} />
                        Acknowledge
                      </button>
                    )}
                    <button
                      disabled={transition.isPending}
                      onClick={() =>
                        transition.mutate({
                          path: "alerts/" + item.id + "/resolve",
                        })
                      }
                    >
                      <ClipboardCheck size={15} />
                      Resolve
                    </button>
                  </div>
                )}
              </li>
            ))}
          </ol>
        )}
      </section>
      <section className="panel">
        <div className="panel-head">
          <h2>Alert rules</h2>
          <small>{visible?.length ?? 0} configured</small>
        </div>
        {toggle.error && !disable && <Failure error={toggle.error} />}
        {rules.error ? (
          <Failure error={rules.error} retry={rules.refetch} />
        ) : rules.isPending ? (
          <Loading />
        ) : !visible?.length ? (
          <Empty>No matching rules</Empty>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Rule</th>
                  <th>Sensor</th>
                  <th>Condition</th>
                  <th>Limit</th>
                  <th>Severity</th>
                  <th>Status</th>
                  <th>Cooldown</th>
                  {plant.configure && <th>Action</th>}
                </tr>
              </thead>
              <tbody>
                {visible.map((rule) => (
                  <tr key={rule.id}>
                    <td className="bright">{rule.name}</td>
                    <td>{rule.sensor_id}</td>
                    <td className="capitalize">{rule.kind}</td>
                    <td>{rule.threshold ?? "—"}</td>
                    <td>
                      <Status text={rule.severity} />
                    </td>
                    <td>
                      <Status text={rule.enabled ? "Enabled" : "Disabled"} />
                    </td>
                    <td>{rule.cooldown}s</td>
                    {plant.configure && (
                      <td>
                        <button
                          disabled={toggle.isPending}
                          onClick={() => {
                            toggle.reset();
                            if (rule.enabled) confirm(rule);
                            else
                              toggle.mutate({
                                path:
                                  "alert-rules/" +
                                  rule.id +
                                  "/enabled?enabled=true",
                              });
                          }}
                        >
                          {rule.enabled ? "Disable" : "Enable"}
                        </button>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
      {disable && (
        <Modal title="Disable rule" close={() => confirm(null)}>
          <p>Disabling “{disable.name}” also resolves its active episode.</p>
          <button
            disabled={toggle.isPending}
            onClick={() =>
              toggle.mutate({
                path: "alert-rules/" + disable.id + "/enabled?enabled=false",
              })
            }
          >
            Disable rule
          </button>
          {toggle.error && <Failure error={toggle.error} />}
        </Modal>
      )}
    </>
  );
}
