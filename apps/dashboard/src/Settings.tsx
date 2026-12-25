import { refreshOptions, type Preferences } from "./preferences";
import { useMutation } from "@tanstack/react-query";
import { Check, KeyRound, LogOut } from "lucide-react";
import { request, useResource } from "./api";
import type { Plant } from "./plant";
import type { Key } from "./types";
import { Heading, Failure, Select } from "./components";
import { Form, field, usePost } from "./Forms";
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
}: Preferences & { plant: Plant }) {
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
              {refreshOptions.map((n) => (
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
