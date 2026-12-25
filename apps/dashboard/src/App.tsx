import { Palette, daylight, graphite } from "./palette";
import { useEffect, useLayoutEffect, useState, useRef } from "react";
import {
  LayoutDashboard,
  Boxes,
  Radio,
  FlaskConical,
  Sun,
  Moon,
  Menu,
  X,
  ChevronRight,
  BookOpen,
  Clock3,
  PanelLeftClose,
  PanelLeftOpen,
  Activity,
  ChartNoAxesCombined,
  AudioLines,
  ScanLine,
  Wrench,
  Bell,
  Workflow,
  FileDown,
  HeartPulse,
  Users,
  Settings,
} from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { clock } from "./format";
import { request, ApiError } from "./api";
import { registryLimit, usePlant, type Plant } from "./plant";
import { Login } from "./Forms";
import { SystemPage, UsersPage, SettingsPage } from "./Operations";
import { LivePage, HistoryPage, SignalsPage } from "./Analysis";
import { AnomaliesPage, MaintenancePage } from "./Intelligence";
import { PipelinesPage, ReportsPage } from "./Data";
import { AlertsPage } from "./Alerts";
import type { User } from "./types";
import { Failure, Loading, Status } from "./components";
import Overview from "./Overview";
import { Directory, SimulatorPage } from "./Directory";

const routes = [
  {
    id: "overview",
    label: "Overview",
    icon: LayoutDashboard,
    group: "Workspace",
  },
  { id: "devices", label: "Devices", icon: Boxes, group: "Workspace" },
  { id: "sensors", label: "Sensor explorer", icon: Radio, group: "Workspace" },
  { id: "live", label: "Live monitoring", icon: Activity, group: "Workspace" },
  { id: "alerts", label: "Alert center", icon: Bell, group: "Workspace" },
  {
    id: "history",
    label: "History",
    icon: ChartNoAxesCombined,
    group: "Analysis",
  },
  {
    id: "signals",
    label: "Signal processing",
    icon: AudioLines,
    group: "Analysis",
  },
  { id: "anomalies", label: "Anomalies", icon: ScanLine, group: "Analysis" },
  { id: "maintenance", label: "Maintenance", icon: Wrench, group: "Analysis" },
  { id: "pipelines", label: "Pipelines", icon: Workflow, group: "Tools" },
  { id: "simulator", label: "Simulator", icon: FlaskConical, group: "Tools" },
  { id: "reports", label: "Reports & exports", icon: FileDown, group: "Tools" },
  { id: "health", label: "System health", icon: HeartPulse, group: "System" },
  { id: "users", label: "User management", icon: Users, group: "System" },
  { id: "settings", label: "Settings", icon: Settings, group: "System" },
];
function Clock() {
  const [now, tick] = useState(Date.now());
  useEffect(() => {
    const timer = setInterval(() => tick(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);
  return (
    <span className="top-clock mono">
      <Clock3 size={14} />
      {clock(now)} UTC
    </span>
  );
}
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
  return <Workspace user={me.data} key={me.data.org + "/" + me.data.id} />;
}
function Page({
  page,
  plant,
  id,
}: {
  page: string;
  plant: Plant;
  id?: string;
}) {
  switch (page) {
    case "devices":
    case "sensors":
      return <Directory mode={page} id={id} plant={plant} />;
    case "simulator":
      return <SimulatorPage plant={plant} />;
    case "live":
      return <LivePage plant={plant} />;
    case "alerts":
      return <AlertsPage plant={plant} />;
    case "history":
      return <HistoryPage plant={plant} id={id} />;
    case "signals":
      return <SignalsPage plant={plant} id={id} />;
    case "anomalies":
      return <AnomaliesPage plant={plant} />;
    case "maintenance":
      return <MaintenancePage plant={plant} />;
    case "pipelines":
      return <PipelinesPage plant={plant} id={id} />;
    case "reports":
      return <ReportsPage plant={plant} />;
    case "health":
      return <SystemPage plant={plant} />;
    case "users":
      if (plant.user.role === "administrator")
        return <UsersPage plant={plant} />;
  }
  return <Overview plant={plant} />;
}
function Workspace({ user }: { user: User }) {
  const pages = routes.filter(
    (p) => p.id !== "users" || user.role === "administrator",
  );
  const [refresh, setRefresh] = useState(() => {
    const value = Number(localStorage.getItem("refresh"));
    return [250, 500, 1000, 2000, 5000].includes(value) ? value : 500;
  });
  useEffect(() => {
    localStorage.setItem("refresh", String(refresh));
  }, [refresh]);
  const [route, navigate] = useState(location.hash.slice(1));
  const [page, id] = route.split("/");
  const current = pages.find((p) => p.id === page) ?? pages[0];
  const [dark, theme] = useState(localStorage.getItem("theme") !== "light");
  const [menu, toggle] = useState(false);
  const [small, collapse] = useState(false);
  const opener = useRef<HTMLButtonElement>(null);
  const closer = useRef<HTMLButtonElement>(null);
  const focusAfterClose = useRef<"opener" | "content" | null>(null);
  const dismiss = (focus: "opener" | "content") => {
    focusAfterClose.current = focus;
    toggle(false);
  };
  useLayoutEffect(() => {
    if (!menu) {
      if (focusAfterClose.current === "opener") opener.current?.focus();
      if (focusAfterClose.current === "content")
        document.getElementById("content")?.focus({ preventScroll: true });
      focusAfterClose.current = null;
      return;
    }
    closer.current?.focus();
    const previous = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const desktop = window.matchMedia("(min-width: 1001px)");
    const resize = () => {
      if (desktop.matches) {
        focusAfterClose.current = "content";
        toggle(false);
      }
    };
    desktop.addEventListener("change", resize);
    return () => {
      desktop.removeEventListener("change", resize);
      document.body.style.overflow = previous;
    };
  }, [menu]);
  const plant = usePlant(refresh, user);
  const simulated = plant.devices.filter((d) => d.simulated).length;
  const capped =
    plant.devices.length >= registryLimit ||
    plant.sensors.length >= registryLimit;
  const source = user.demo
    ? "Simulated"
    : plant.devices.length >= registryLimit
      ? "Partial inventory"
      : plant.devices.length > 0 && simulated === plant.devices.length
        ? "Simulated"
        : "Mixed sources";
  useEffect(() => {
    const change = () => {
      navigate(location.hash.slice(1));
      toggle(false);
      window.scrollTo(0, 0);
    };
    window.addEventListener("hashchange", change);
    return () => window.removeEventListener("hashchange", change);
  }, []);
  useEffect(() => {
    document.documentElement.dataset.theme = dark ? "dark" : "light";
    localStorage.setItem("theme", dark ? "dark" : "light");
    document.title = "SensorFlow · " + current.label;
  }, [dark, current.label]);
  return (
    <div
      className={
        "shell" + (menu ? " menu-open" : "") + (small ? " collapsed" : "")
      }
      onKeyDown={(e) => {
        if (menu && e.key === "Escape") dismiss("opener");
      }}
    >
      <a
        className="skip"
        inert={menu}
        href="#content"
        onClick={(e) => {
          e.preventDefault();
          document.getElementById("content")?.focus();
        }}
      >
        Skip to content
      </a>
      {menu && (
        <button
          className="backdrop"
          tabIndex={-1}
          aria-hidden="true"
          onClick={() => dismiss("opener")}
          aria-label="Dismiss menu"
        />
      )}
      <div
        id="sidebar"
        className="sidebar"
        aria-label="Workspace navigation"
        role={menu ? "dialog" : "complementary"}
        aria-modal={menu || undefined}
        onKeyDown={(event) => {
          if (!menu || event.key !== "Tab") return;
          const controls =
            event.currentTarget.querySelectorAll<HTMLElement>(
              "a[href], button",
            );
          const first = controls[0],
            last = controls[controls.length - 1];
          if (event.shiftKey && document.activeElement === first) {
            event.preventDefault();
            last.focus();
          } else if (!event.shiftKey && document.activeElement === last) {
            event.preventDefault();
            first.focus();
          }
        }}
      >
        <div className="brand">
          <a
            href="#overview"
            aria-label="SensorFlow home"
            onClick={() => menu && dismiss("content")}
          >
            <img src="/signal.svg" width="33" height="33" alt="" />
            <strong>
              Sensor<span>Flow</span>
            </strong>
          </a>
          <button
            className="mobile icon"
            aria-label="Close menu"
            ref={closer}
            onClick={() => dismiss("opener")}
          >
            <X />
          </button>
        </div>
        <nav aria-label="Main">
          {[...new Set(pages.map((p) => p.group))].map((group) => (
            <div key={group} className="nav-group">
              <h2>{group}</h2>
              {pages
                .filter((p) => p.group === group)
                .map((p) => (
                  <a
                    onClick={() => menu && dismiss("content")}
                    href={"#" + p.id}
                    title={p.label}
                    key={p.id}
                    aria-current={current.id === p.id ? "page" : undefined}
                  >
                    <p.icon size={18} />
                    <span>{p.label}</span>
                  </a>
                ))}
            </div>
          ))}
        </nav>
        <div className="side-foot">
          <a href="/docs" title="API reference">
            <BookOpen size={18} />
            <span>API reference</span>
          </a>
          <div className="identity">
            <b>{user.demo ? "DO" : user.username.slice(0, 2).toUpperCase()}</b>
            <div>
              {user.username}
              <small className="capitalize">{user.role}</small>
            </div>
          </div>
        </div>
      </div>
      <div className="workspace" inert={menu}>
        <header className="topbar">
          <button
            className="mobile icon"
            aria-label="Open menu"
            aria-expanded={menu}
            aria-controls="sidebar"
            ref={opener}
            onClick={() => toggle(true)}
          >
            <Menu size={20} />
          </button>
          <button
            className="desktop icon"
            aria-label={small ? "Expand navigation" : "Collapse navigation"}
            onClick={() => collapse(!small)}
          >
            {small ? <PanelLeftOpen size={18} /> : <PanelLeftClose size={18} />}
          </button>
          <div className="breadcrumbs">
            <span>{current.group}</span>
            <ChevronRight size={14} />
            {current.label}
          </div>
          <div className="right">
            {(simulated > 0 || user.demo) && (
              <span className="sim-label source">
                <FlaskConical size={14} />
                {source}
              </span>
            )}
            <Status text={plant.connected ? "Live" : "Offline"} />
            <Clock />
            <a
              className="bell"
              aria-label={plant.openAlerts.length + " open alerts"}
              href="#alerts"
              title="Open alerts"
            >
              <Bell size={18} />
              {plant.openAlerts.length > 0 && (
                <span>
                  {plant.openAlerts.length >= 100
                    ? "99+"
                    : plant.openAlerts.length}
                </span>
              )}
            </a>
            <button
              className="icon"
              aria-label={"Switch to " + (dark ? "light" : "dark") + " theme"}
              onClick={() => theme(!dark)}
            >
              {dark ? <Sun size={18} /> : <Moon size={18} />}
            </button>
          </div>
        </header>
        <Palette value={dark ? graphite : daylight}>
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
              <Failure
                error={plant.control.error}
                retry={plant.control.reset}
              />
            )}
            {plant.loading ? (
              <Loading />
            ) : (
              plant.sim &&
              (current.id === "settings" ? (
                <SettingsPage
                  plant={plant}
                  dark={dark}
                  setDark={theme}
                  refresh={refresh}
                  setRefresh={setRefresh}
                />
              ) : (
                <Page page={current.id} key={route} id={id} plant={plant} />
              ))
            )}
          </main>
        </Palette>
      </div>
    </div>
  );
}
