import { Palette, daylight, graphite } from "./palette";
import { useEffect, useState } from "react";
import {
  QueryClient,
  QueryClientProvider,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { request, ApiError } from "./api";
import { registryLimit, usePlant } from "./plant";
import { Login } from "./Forms";
import { pagesFor } from "./routes";
import { usePreferences } from "./preferences";
import { Shell } from "./Navigation";
import type { User } from "./types";
import { Failure, Loading } from "./components";

export default function App() {
  const me = useQuery({
    queryKey: ["auth/me"],
    queryFn: ({ signal }) => request<User>("auth/me", undefined, signal),
    retry: false,
  });
  useEffect(() => {
    const expired = () => location.reload();
    window.addEventListener("sessionexpired", expired);
    return () => window.removeEventListener("sessionexpired", expired);
  }, []);
  if (me.isPending) return <Loading />;
  if (me.error instanceof ApiError && me.error.status === 401) return <Login />;
  if (me.error) return <Failure error={me.error} retry={me.refetch} />;
  const { org, id, role } = me.data;
  return <Session user={me.data} key={JSON.stringify([org, id, role])} />;
}

// The identity query is shared. Workspace data must never be reused by
// another principal, including after a change of role in a second tab.
function Session({ user }: { user: User }) {
  const root = useQueryClient();
  const [client] = useState(
    () => new QueryClient({ defaultOptions: root.getDefaultOptions() }),
  );
  useEffect(() => () => client.clear(), [client]);
  return (
    <QueryClientProvider client={client}>
      <Workspace user={user} />
    </QueryClientProvider>
  );
}

function useRoute(role: User["role"]) {
  const [route, navigate] = useState(() => location.hash.slice(1));
  const [page, id] = route.split("/");
  const pages = pagesFor(role);
  const current = pages.find((p) => p.id === page) ?? pages[0];
  useEffect(() => {
    const change = () => {
      navigate(location.hash.slice(1));
      window.scrollTo(0, 0);
    };
    window.addEventListener("hashchange", change);
    return () => window.removeEventListener("hashchange", change);
  }, []);
  useEffect(() => {
    document.title = "SensorFlow · " + current.label;
  }, [current.label]);
  return { pages, route, id, current };
}

function Workspace({ user }: { user: User }) {
  const preferences = usePreferences();
  const { pages, route, id, current } = useRoute(user.role);
  const plant = usePlant(preferences.refresh, user);
  const capped =
    plant.devices.length >= registryLimit ||
    plant.sensors.length >= registryLimit;

  return (
    <Shell
      pages={pages}
      current={current}
      plant={plant}
      preferences={preferences}
    >
      <Palette value={preferences.dark ? graphite : daylight}>
        <main id="content" tabIndex={-1}>
          {capped && (
            <p className="inventory-note">
              Overview and selectors show up to 5,000 entries per list. Search
              the full registry in{" "}
              <a className="link" href="#devices">
                Devices
              </a>{" "}
              or{" "}
              <a className="link" href="#sensors">
                Sensor explorer
              </a>
              .
            </p>
          )}
          {plant.error && <Failure error={plant.error} retry={plant.retry} />}
          {plant.control.error && (
            <Failure error={plant.control.error} retry={plant.control.reset} />
          )}

          {plant.loading ? (
            <Loading />
          ) : (
            plant.sim && (
              <current.component
                key={route}
                id={id}
                plant={plant}
                {...preferences}
              />
            )
          )}
        </main>
      </Palette>
    </Shell>
  );
}
