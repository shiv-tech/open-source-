import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, render, screen } from "@testing-library/react";
import { StrictMode } from "react";
import { afterEach, expect, test, vi } from "vitest";
import App from "./App";
import type { Plant } from "./plant";
import type { User } from "./types";

// Surface only the data the workspace would hand to a page. A new session
// must load its own registry even if the earlier query is fresh.
vi.mock("./routes", () => ({
  pagesFor: () => [
    {
      id: "overview",
      label: "Overview",
      group: "Workspace",
      icon: () => null,
      component: ({ plant }: { plant: Plant }) => (
        <p>{plant.sensors[0]?.name}</p>
      ),
    },
  ],
}));

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test("role and organization changes start with a clean workspace cache", async () => {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity } },
  });
  const user: User = {
    id: "1",
    org: "north",
    username: "test",
    role: "administrator",
    demo: false,
  };
  client.setQueryData(["auth/me"], user);
  let registry = "North admin sensor";
  vi.stubGlobal(
    "WebSocket",
    class {
      close() {}
    },
  );
  vi.stubGlobal("fetch", (path: string) =>
    Promise.resolve(
      Response.json(
        path.startsWith("/api/v1/sensors?")
          ? [{ id: "one", name: registry }]
          : [],
      ),
    ),
  );
  render(
    <StrictMode>
      <QueryClientProvider client={client}>
        <App />
      </QueryClientProvider>
    </StrictMode>,
  );
  await screen.findByText(registry);
  registry = "North viewer sensor";
  act(() => {
    client.setQueryData(["auth/me"], { ...user, role: "viewer" });
  });
  await screen.findByText(registry);
  expect(screen.queryByText("North admin sensor")).toBeNull();
  registry = "South viewer sensor";
  act(() => {
    client.setQueryData(["auth/me"], { ...user, org: "south", role: "viewer" });
  });
  await screen.findByText(registry);
  expect(screen.queryByText("North viewer sensor")).toBeNull();
  expect(client.getQueryData(["sensors?limit=5000"])).toBeUndefined();
});
