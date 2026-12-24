import { useEffect, useState } from "react";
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
} from "lucide-react";
import { clock, usePlant } from "./api";
import { Failure, Loading, Status } from "./components";
import Overview from "./Overview";
import { Directory, SimulatorPage } from "./Directory";

const pages = [
  {
    id: "overview",
    label: "Overview",
    icon: LayoutDashboard,
    group: "Workspace",
  },
  { id: "devices", label: "Devices", icon: Boxes, group: "Workspace" },
  { id: "sensors", label: "Sensor explorer", icon: Radio, group: "Workspace" },
  { id: "simulator", label: "Simulator", icon: FlaskConical, group: "Tools" },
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
  const [route, navigate] = useState(location.hash.slice(1));
  const [page, id] = route.split("/");
  const current = pages.find((p) => p.id === page) ?? pages[0];
  const [dark, theme] = useState(localStorage.getItem("theme") !== "light");
  const [menu, toggle] = useState(false);
  const [small, collapse] = useState(false);
  const plant = usePlant(500);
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
        if (e.key === "Escape") toggle(false);
      }}
    >
      <a
        className="skip"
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
          onClick={() => toggle(false)}
          aria-label="Dismiss menu"
        />
      )}
      <aside>
        <div className="brand">
          <a href="#overview" aria-label="SensorFlow home">
            <img src="/signal.svg" width="33" height="33" alt="" />
            <strong>
              Sensor<span>Flow</span>
            </strong>
          </a>
          <button
            className="mobile icon"
            aria-label="Close menu"
            onClick={() => toggle(false)}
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
                    onClick={() => toggle(false)}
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
            <b>DO</b>
            <div>
              Demo operator<small>Administrator</small>
            </div>
          </div>
        </div>
      </aside>
      <div className="workspace">
        <header className="topbar">
          <button
            className="mobile icon"
            aria-label="Open menu"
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
            <Status text={plant.connected ? "Live" : "Offline"} />
            <Clock />
            <button
              className="icon"
              aria-label={"Switch to " + (dark ? "light" : "dark") + " theme"}
              onClick={() => theme(!dark)}
            >
              {dark ? <Sun size={18} /> : <Moon size={18} />}
            </button>
          </div>
        </header>
        <main id="content" tabIndex={-1}>
          {plant.error && <Failure error={plant.error} retry={plant.retry} />}
          {plant.control.error && (
            <Failure error={plant.control.error} retry={plant.control.reset} />
          )}
          {plant.loading ? (
            <Loading />
          ) : (
            plant.sim &&
            (page === "devices" || page === "sensors" ? (
              <Directory key={route} mode={page} id={id} plant={plant} />
            ) : page === "simulator" ? (
              <SimulatorPage plant={plant} />
            ) : (
              <Overview plant={plant} />
            ))
          )}
        </main>
      </div>
    </div>
  );
}
