import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
  type KeyboardEvent,
} from "react";
import {
  Bell,
  BookOpen,
  ChevronRight,
  Clock3,
  FlaskConical,
  Menu,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  Sun,
  X,
} from "lucide-react";
import { clock } from "./format";
import { Status } from "./components";
import { registryLimit, type Plant } from "./plant";
import type { Preferences } from "./preferences";
import type { Route } from "./routes";
import type { User } from "./types";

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

function useNavigation() {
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

  return { menu, toggle, small, collapse, opener, closer, dismiss };
}
type Navigation = ReturnType<typeof useNavigation>;

function trapFocus(event: KeyboardEvent<HTMLDivElement>) {
  if (event.key !== "Tab") return;
  const controls =
    event.currentTarget.querySelectorAll<HTMLElement>("a[href], button");
  const first = controls[0],
    last = controls[controls.length - 1];
  if (event.shiftKey && document.activeElement === first) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault();
    first.focus();
  }
}

function Sidebar({
  nav,
  user,
  pages,
  current,
}: {
  nav: Navigation;
  user: User;
  pages: Route[];
  current: Route;
}) {
  const { menu, closer, dismiss } = nav;
  const choose = () => {
    if (menu) dismiss("content");
  };
  return (
    <div
      id="sidebar"
      className="sidebar"
      aria-label="Workspace navigation"
      role={menu ? "dialog" : "complementary"}
      aria-modal={menu || undefined}
      onKeyDown={menu ? trapFocus : undefined}
    >
      <div className="brand">
        <a href="#overview" aria-label="SensorFlow home" onClick={choose}>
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
                  onClick={choose}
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
  );
}

function sourceLabel({ user, devices }: Plant) {
  if (user.demo) return "Simulated";
  const simulated = devices.filter((d) => d.simulated).length;
  if (!simulated) return null;
  if (devices.length >= registryLimit) return "Partial inventory";
  return simulated === devices.length ? "Simulated" : "Mixed sources";
}

function Topbar({
  nav,
  plant,
  current,
  preferences,
}: {
  nav: Navigation;
  plant: Plant;
  current: Route;
  preferences: Preferences;
}) {
  const { menu, opener, toggle, small, collapse } = nav;
  const { dark, setDark } = preferences;
  const source = sourceLabel(plant);
  return (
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
        {source && (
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
              {plant.openAlerts.length >= 100 ? "99+" : plant.openAlerts.length}
            </span>
          )}
        </a>
        <button
          className="icon"
          aria-label={"Switch to " + (dark ? "light" : "dark") + " theme"}
          onClick={() => setDark(!dark)}
        >
          {dark ? <Sun size={18} /> : <Moon size={18} />}
        </button>
      </div>
    </header>
  );
}

export function Shell({
  pages,
  current,
  plant,
  preferences,
  children,
}: {
  pages: Route[];
  current: Route;
  plant: Plant;
  preferences: Preferences;
  children: ReactNode;
}) {
  const nav = useNavigation();
  const { menu, small, dismiss, toggle } = nav;
  useEffect(() => {
    const close = () => toggle(false);
    window.addEventListener("hashchange", close);
    return () => window.removeEventListener("hashchange", close);
  }, [toggle]);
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

      <Sidebar nav={nav} user={plant.user} pages={pages} current={current} />
      <div className="workspace" inert={menu}>
        <Topbar
          nav={nav}
          plant={plant}
          current={current}
          preferences={preferences}
        />
        {children}
      </div>
    </div>
  );
}
