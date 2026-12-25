export interface Device {
  id: string;
  name: string;
  location: string;
  simulated: boolean;
}
export interface Sensor {
  id: string;
  device_id: string;
  name: string;
  sensor_type: string;
  unit: string;
  interval: number;
}
export interface Reading {
  readonly raw: {
    event_id: string;
    device_id: string;
    sensor_id: string;
    readonly timestamp: string;
    value: number | null;
    unit: string;
    sequence_number: number;
    source_protocol: string;
    quality: string;
    location: string;
    received_at: string;
    metadata?: Record<string, unknown>;
  };
  value: number | null;
  unit: string;
  late: boolean;
  pipeline: string;
  lineage: string[];
  anomaly_score: number | null;
  explanation: string | null;
}
export interface Simulator {
  enabled: boolean;
  state: "paused" | "running" | "stopped";
  scenario: string;
  name: string;
  seed: number;
  seconds: number;
  scenarios: string[];
  sensor_ids: string[];
  last_error?: string | null;
}
export type Action = "start" | "stop" | "pause" | "resume" | "reset";
export interface User {
  id: string;
  username: string;
  org: string;
  role: "viewer" | "operator" | "engineer" | "administrator";
  demo: boolean;
}
export interface Metrics {
  events_per_second: number;
  stored: number;
  inserted: number;
  duplicates: number;
  rejected: number;
  dropped: number;
  recovered: number;
  reconnects: number;
  active_connections: number;
  online: number;
  total_sensors: number;
  buffered: number;
  failed_batches_events: number;
  undated_buffered_events: number;
  oldest_buffered_seconds: number | null;
  rules_due: number;
  rule_lateness_seconds: number | null;
  timer_faults: number;
  notifications_pending: number;
  oldest_notification_seconds: number | null;
  notifications_failed: number;
  batch_latency_ms: number | null;
  queue_depth: number;
  queue_limit: number;
  process_memory_mb: number;
  process_cpu_percent: number;
  database: string;
  tracing: boolean;
  features: { science: boolean; ml: boolean; parquet: boolean };
}
export interface Episode {
  id: string;
  rule_id: string;
  sensor_id: string;
  severity: "info" | "warning" | "critical";
  message: string;
  status: "open" | "acknowledged" | "resolved";
  occurrences: number;
  value: number | null;
  opened_at: string;
  updated_at: string;
  acknowledged_by: string | null;
  resolved_at: string | null;
  escalated_at: string | null;
}
export interface Rule {
  id: string;
  name: string;
  sensor_id: string;
  kind: string;
  threshold: number | null;
  severity: string;
  enabled: boolean;
  debounce: number;
  cooldown: number;
}
export interface Profile {
  id: string;
  username: string;
  role: User["role"];
  active: boolean;
  created_at: string;
}
export interface Key {
  id: string;
  label: string;
  revoked: boolean;
  expires_at: string;
  created_at: string;
}
export interface Audit {
  id: string;
  request_id: string;
  action: string;
  actor: string;
  resource: string;
  created_at: string;
}
export interface Pipeline {
  sensor_id: string;
  revision: number;
  target_unit: string | null;
  gain: number;
  offset: number;
  smoothing: string;
  window: number;
  alpha: number;
  missing: string;
  detector: {
    method: string;
    threshold: number;
    window: number;
    lower: number | null;
    upper: number | null;
  };
}
export interface Signal {
  unit: string;
  timestamps: string[];
  samples: number[];
  filtered: number[];
  amplitude: number[];
  frequency_hz: number[];
  sample_rate: number;
  rms: number;
  stddev: number;
  excluded: number;
}
export interface Projection {
  unit: string;
  latest: number;
  upper_limit: number;
  slope_per_second: number;
  seconds_to_limit: number | null;
  observations: number;
  simulated: boolean;
}
export interface Version {
  id: string;
  sensor_id: string;
  algorithm: string;
  synthetic: boolean;
  source: string;
  unit: string;
  metrics: Record<string, number>;
  created_at: string;
  test_size: number;
  train_size: number;
  calibration_size: number;
  confidence: number;
  threshold: number | null;
  features: string[];
}
export interface Prediction {
  version: string;
  forecast: number | null;
  score: number | null;
  anomaly: boolean | null;
  drift: number;
  explanation: string;
  synthetic: boolean;
}
export interface Summary {
  total: number;
  quality: Record<string, number>;
  late: number;
  buckets: {
    timestamp: string;
    sensor_id: string;
    unit: string;
    minimum: number;
    maximum: number;
    mean: number;
    count: number;
    stddev: number;
  }[];
}
