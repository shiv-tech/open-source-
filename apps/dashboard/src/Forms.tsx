import {
  useState,
  useRef,
  useEffect,
  type FormEvent,
  type ReactNode,
} from "react";
import { Plus, X } from "lucide-react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { request } from "./api";
import { type Plant } from "./plant";
import { RegistryOptions, Failure, Empty } from "./components";

export function usePost<T>(done?: (response: T) => void) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ path, body }: { path: string; body?: unknown }) =>
      request<T>(path, body ?? {}),
    onSuccess: (data) => {
      void client.invalidateQueries();
      done?.(data);
    },
  });
}
export function field(form: FormData, name: string) {
  return String(form.get(name) ?? "").trim();
}
export function Form({
  onSubmit,
  children,
  busy,
  label,
  error,
}: {
  onSubmit: (data: FormData) => void;
  children: ReactNode;
  busy: boolean;
  label: string;
  error: Error | null;
}) {
  function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    onSubmit(new FormData(e.currentTarget));
  }
  return (
    <form onSubmit={submit} className="fields">
      {children}
      {error && <Failure error={error} />}
      <div className="actions full">
        <button className="primary" type="submit" disabled={busy}>
          {busy ? "Working…" : label}
        </button>
      </div>
    </form>
  );
}
export function Modal({
  title,
  children,
  close,
}: {
  title: string;
  children: ReactNode;
  close: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current!;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  return (
    <dialog
      ref={ref}
      className="panel modal"
      aria-label={title}
      onCancel={close}
    >
      <div className="panel-head">
        <h2>{title}</h2>
        <button className="icon" aria-label="Close dialog" onClick={close}>
          <X size={19} />
        </button>
      </div>
      <div className="modal-body">{children}</div>
    </dialog>
  );
}
export const roles = ["viewer", "operator", "engineer", "administrator"];
export function RegistryForm({
  plant,
  sensor,
  device,
}: {
  plant: Plant;
  sensor: boolean;
  device?: string;
}) {
  const [open, toggle] = useState(false);
  const save = usePost<{ id: string }>((data) => {
    toggle(false);
    location.hash = (sensor ? "sensors/" : "devices/") + data.id;
  });
  const action = sensor ? "Register sensor" : "Add device";
  if (!plant.configure) return null;
  return (
    <>
      <button
        className="primary"
        onClick={() => {
          save.reset();
          toggle(true);
        }}
      >
        <Plus size={16} />
        {action}
      </button>
      {open && (
        <Modal title={action} close={() => toggle(false)}>
          {sensor && plant.devices.length === 0 ? (
            <Empty>
              <a href="#devices" className="link">
                Add a device first
              </a>
            </Empty>
          ) : (
            <Form
              error={save.error}
              busy={save.isPending}
              label={action}
              onSubmit={(form) => {
                const body = {
                  name: field(form, "name"),
                  id: field(form, "id"),
                  ...(sensor
                    ? {
                        device_id: field(form, "device"),
                        sensor_type: field(form, "kind"),
                        unit: field(form, "unit"),
                        interval: Number(field(form, "interval")),
                      }
                    : {
                        location: field(form, "location"),
                        simulated: plant.user.demo || form.has("simulated"),
                      }),
                };
                save.mutate({ path: sensor ? "sensors" : "devices", body });
              }}
            >
              <label>
                Identifier
                <input
                  required
                  name="id"
                  maxLength={64}
                  pattern="[a-zA-Z0-9][a-zA-Z0-9_.\-]*"
                  placeholder={sensor ? "room-temp" : "room-01"}
                />
              </label>
              <label>
                Display name
                <input required name="name" maxLength={128} />
              </label>
              {sensor ? (
                <>
                  <label>
                    Device
                    <select name="device" defaultValue={device}>
                      {device && !plant.deviceById.has(device) && (
                        <option value={device}>{device}</option>
                      )}
                      <RegistryOptions items={plant.devices} />
                    </select>
                  </label>
                  <label>
                    Sensor type
                    <input
                      required
                      name="kind"
                      list="kinds"
                      defaultValue="temperature"
                    />
                  </label>
                  <datalist id="kinds">
                    {[
                      "temperature",
                      "pressure",
                      "humidity",
                      "vibration",
                      "flow_rate",
                      "liquid_level",
                      "voltage",
                      "current",
                      "power",
                      "energy_consumption",
                      "rotational_speed",
                      "proximity",
                      "position",
                      "gas_concentration",
                      "custom",
                    ].map((k) => (
                      <option key={k}>{k}</option>
                    ))}
                  </datalist>
                  <label>
                    Unit
                    <input
                      required
                      name="unit"
                      maxLength={24}
                      defaultValue="°C"
                    />
                  </label>
                  <label>
                    Interval (s)
                    <input
                      required
                      name="interval"
                      type="number"
                      step="any"
                      min=".001"
                      max="86400"
                      defaultValue="1"
                    />
                  </label>
                </>
              ) : (
                <>
                  <label>
                    Location
                    <input
                      required
                      name="location"
                      maxLength={128}
                      defaultValue="Local lab"
                    />
                  </label>
                  <label className="check">
                    <input
                      type="checkbox"
                      name="simulated"
                      defaultChecked={plant.user.demo}
                      disabled={plant.user.demo}
                    />
                    Simulated device
                  </label>
                </>
              )}
            </Form>
          )}
        </Modal>
      )}
    </>
  );
}
export function Login() {
  const [org, setOrg] = useState("local");
  const action = useMutation({
    mutationFn: (form: FormData) =>
      request("auth/login", {
        organization: org,
        username: field(form, "username"),
        password: form.get("password"),
      }),
    onSuccess: () => location.reload(),
  });
  return (
    <div className="signin">
      <section className="panel padded">
        <div className="brand">
          <img src="/signal.svg" width="35" height="35" alt="" />
          <strong>
            Sensor<span>Flow</span>
          </strong>
        </div>
        <h1>Sign in</h1>
        <p>Open your organization's monitoring workspace.</p>
        <Form
          onSubmit={action.mutate}
          busy={action.isPending}
          error={action.error}
          label="Sign in"
        >
          <label>
            Organization
            <input
              value={org}
              required
              onChange={(e) => setOrg(e.target.value)}
            />
          </label>
          <label>
            Username
            <input
              name="username"
              required
              autoComplete="username"
              maxLength={64}
            />
          </label>
          <label>
            Password
            <input
              name="password"
              required
              type="password"
              autoComplete="current-password"
              maxLength={256}
            />
          </label>
        </Form>
      </section>
    </div>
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
