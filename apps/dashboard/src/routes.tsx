import type { ComponentType } from "react";
import {
  LayoutDashboard,
  Boxes,
  Radio,
  FlaskConical,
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
  type LucideIcon,
} from "lucide-react";
import type { Plant } from "./plant";
import type { Preferences } from "./preferences";
import { SettingsPage } from "./Settings";
import { UsersPage } from "./Users";
import { SystemPage } from "./System";
import { LivePage } from "./Live";
import { HistoryPage } from "./History";
import { SignalsPage } from "./Signals";
import { AnomaliesPage, MaintenancePage } from "./Intelligence";
import { PipelinesPage } from "./Pipelines";
import { ReportsPage } from "./Reports";
import { AlertsPage } from "./Alerts";
import type { User } from "./types";
import Overview from "./Overview";
import { Directory, SimulatorPage } from "./Directory";

export interface Route {
  id: string;
  label: string;
  group: string;
  icon: LucideIcon;
  component: ComponentType<Preferences & { plant: Plant; id?: string }>;
  adminOnly?: boolean;
}

const routes: Route[] = [
  {
    id: "overview",
    component: Overview,
    label: "Overview",
    icon: LayoutDashboard,
    group: "Workspace",
  },
  {
    id: "devices",
    component: ({ plant, id }) => (
      <Directory plant={plant} id={id} mode="devices" />
    ),
    label: "Devices",
    icon: Boxes,
    group: "Workspace",
  },
  {
    id: "sensors",
    component: ({ plant, id }) => (
      <Directory plant={plant} id={id} mode="sensors" />
    ),
    label: "Sensor explorer",
    icon: Radio,
    group: "Workspace",
  },
  {
    id: "live",
    component: LivePage,
    label: "Live monitoring",
    icon: Activity,
    group: "Workspace",
  },
  {
    id: "alerts",
    component: AlertsPage,
    label: "Alert center",
    icon: Bell,
    group: "Workspace",
  },
  {
    id: "history",
    component: HistoryPage,
    label: "History",
    icon: ChartNoAxesCombined,
    group: "Analysis",
  },
  {
    id: "signals",
    component: SignalsPage,
    label: "Signal processing",
    icon: AudioLines,
    group: "Analysis",
  },
  {
    id: "anomalies",
    component: AnomaliesPage,
    label: "Anomalies",
    icon: ScanLine,
    group: "Analysis",
  },
  {
    id: "maintenance",
    component: MaintenancePage,
    label: "Maintenance",
    icon: Wrench,
    group: "Analysis",
  },
  {
    id: "pipelines",
    component: PipelinesPage,
    label: "Pipelines",
    icon: Workflow,
    group: "Tools",
  },
  {
    id: "simulator",
    component: SimulatorPage,
    label: "Simulator",
    icon: FlaskConical,
    group: "Tools",
  },
  {
    id: "reports",
    component: ReportsPage,
    label: "Reports & exports",
    icon: FileDown,
    group: "Tools",
  },
  {
    id: "health",
    component: SystemPage,
    label: "System health",
    icon: HeartPulse,
    group: "System",
  },
  {
    id: "users",
    component: UsersPage,
    adminOnly: true,
    label: "User management",
    icon: Users,
    group: "System",
  },
  {
    id: "settings",
    component: SettingsPage,
    label: "Settings",
    icon: Settings,
    group: "System",
  },
];

export function pagesFor(role: User["role"]) {
  return routes.filter((page) => !page.adminOnly || role === "administrator");
}
