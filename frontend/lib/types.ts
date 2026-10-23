// Hand-maintained contract types mirroring backend/app/schemas.py.
// Generated types via `npm run gen:types` are the long-term source of truth;
// these are kept deliberately small and stable.

export type MonitorState = "pending" | "up" | "down" | "paused";
export type DisplayState = MonitorState | "unknown";

export interface User {
  id: string;
  email: string;
  name: string;
  created_at: string;
}

export interface Monitor {
  id: string;
  name: string;
  url: string;
  expected_status: number;
  interval_seconds: number;
  timeout_seconds: number;
  is_paused: boolean;
  state: MonitorState;
  next_due_at: string;
  last_checked_at: string | null;
  created_at: string;
}

export interface MonitorListItem extends Monitor {
  uptime_24h: number | null;
  open_incident: boolean;
  stale: boolean;
}

export interface WindowStat {
  samples: number;
  successes: number;
  uptime_pct: number | null;
  p50_ms: number | null;
  p95_ms: number | null;
}

export interface MonitorStats {
  monitor_id: string;
  state: string;
  stale: boolean;
  last_checked_at: string | null;
  windows: Record<"24h" | "7d" | "30d", WindowStat>;
}

export interface LatencyPoint {
  ts: string;
  latency_ms: number | null;
  success_rate: number | null;
}

export interface LatencySeries {
  range: string;
  bucket_seconds: number;
  points: LatencyPoint[];
}

export interface CheckResult {
  id: string;
  scheduled_at: string;
  checked_at: string;
  success: boolean;
  http_status: number | null;
  error_category: string | null;
  latency_ms: number | null;
}

export interface IncidentEvent {
  id: string;
  event_type: string;
  message: string;
  created_at: string;
}

export interface Incident {
  id: string;
  monitor_id: string;
  opened_at: string;
  resolved_at: string | null;
  summary: string;
  events: IncidentEvent[];
}

export interface PreviewCheckResult {
  success: boolean;
  http_status: number | null;
  latency_ms: number | null;
  error_category: string | null;
  message: string;
}

export interface StatusPageConfig {
  id: string;
  slug: string;
  title: string;
  description: string;
  is_enabled: boolean;
  monitor_ids: string[];
}

export interface PublicMonitor {
  id: string;
  name: string;
  state: DisplayState;
  uptime: Record<"24h" | "7d" | "30d", number | null>;
  ongoing_incident_since: string | null;
}

export interface PublicIncident {
  opened_at: string;
  resolved_at: string | null;
  summary: string;
  duration_seconds: number | null;
}

export interface PublicStatusPage {
  slug: string;
  title: string;
  description: string;
  overall_state: "operational" | "degraded" | "outage" | "unknown";
  monitors: PublicMonitor[];
  incidents: Record<string, PublicIncident[]>;
}

export interface NotificationChannel {
  id: string;
  type: "email" | "slack";
  target: string;
  verified: boolean;
  created_at: string;
}
