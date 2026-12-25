import { stamp } from "./format";
import { useState } from "react";
import { Plus, UsersRound } from "lucide-react";
import { useResource } from "./api";
import type { Plant } from "./plant";
import type { Profile, Audit } from "./types";
import { Heading, Failure, Empty, Loading, Status } from "./components";
import { Modal, Form, field, roles, usePost } from "./Forms";

type Editor = Profile | "create";

function UserEditor({ editor, close }: { editor: Editor; close: () => void }) {
  const save = usePost<Profile>(close);
  const creating = editor === "create";
  return (
    <Modal title={creating ? "Add user" : "Edit user"} close={close}>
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
              Editing {editor.username} revokes their current sessions and keys.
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
          <select name="role" defaultValue={creating ? "viewer" : editor.role}>
            {roles.map((role) => (
              <option key={role}>{role}</option>
            ))}
          </select>
        </label>
      </Form>
    </Modal>
  );
}

function RecentActivity() {
  const log = useResource<Audit[]>("audit?limit=15", 15000);
  return (
    <section className="panel">
      <div className="panel-head">
        <h2>Recent audit activity</h2>
        <button onClick={() => void log.refetch()}>Refresh</button>
      </div>
      {log.isPending ? (
        <Loading />
      ) : log.error ? (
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
                  <td className="mono">{stamp(item.created_at)}</td>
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
  );
}

export function UsersPage({ plant }: { plant: Plant }) {
  const users = useResource<Profile[]>("users");

  const [editor, setEditor] = useState<Editor | null>(null);
  return (
    <>
      <Heading
        title="User management"
        subtitle={"Organization · " + plant.user.org}
      >
        <button
          className="primary"
          onClick={() => {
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

      <section className="panel">
        <div className="panel-head">
          <h2>Workspace users</h2>
        </div>
        {users.error ? (
          <Failure error={users.error} retry={users.refetch} />
        ) : users.isPending ? (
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

      {editor && <UserEditor editor={editor} close={() => setEditor(null)} />}
      <RecentActivity />
    </>
  );
}
