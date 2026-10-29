"use client";

import { Pencil, Pause, Play, Trash2 } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import AuthGate from "@/components/AuthGate";
import ConfirmDialog from "@/components/ConfirmDialog";
import IncidentTimeline from "@/components/IncidentTimeline";
import LatencyChart from "@/components/LatencyChart";
import { SkeletonRows } from "@/components/Skeleton";
import StatusBadge from "@/components/StatusBadge";
import { api, ApiError } from "@/lib/api";
import { absoluteTime, clockTime, fmtMs, fmtPct, relativeTime } from "@/lib/format";
import type { CheckResult, DisplayState, Incident, LatencySeries, Monitor, MonitorStats } from "@/lib/types";

type Range = "24h" | "7d" | "30d";

function uptimeTone(pct: number | null): string {
  if (pct === null) return "border-l-zinc-300";
  if (pct >= 99.9) return "border-l-emerald-500";
  if (pct >= 98) return "border-l-amber-400";
  return "border-l-red-500";
}

function StatCard({ label, value, sub, tone }: { label: string; value: string; sub?: string; tone?: string }) {
  return (
    <div className={`card border-l-4 p-4 ${tone ?? "border-l-transparent"}`}>
      <div className="text-xs font-medium uppercase tracking-wide text-zinc-400">{label}</div>
      <div className="mt-1 font-mono text-lg font-semibold text-zinc-900">{value}</div>
      {sub && <div className="mt-0.5 text-xs text-zinc-400">{sub}</div>}
    </div>
  );
}

function Detail() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const [monitor, setMonitor] = useState<Monitor | null>(null);
  const [stats, setStats] = useState<MonitorStats | null>(null);
  const [incidents, setIncidents] = useState<Incident[]>([]);
  const [checks, setChecks] = useState<CheckResult[]>([]);
  const [series, setSeries] = useState<LatencySeries | null>(null);
  const [range, setRange] = useState<Range>("24h");
  const [notFound, setNotFound] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [busy, setBusy] = useState(false);
  const [checksCursor, setChecksCursor] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [m, s, inc, c] = await Promise.all([
        api.get<Monitor>(`/monitors/${id}`),
        api.get<MonitorStats>(`/monitors/${id}/stats`),
        api.get<Incident[]>(`/incidents?monitor_id=${id}&limit=20`),
        api.get<CheckResult[]>(`/monitors/${id}/checks?limit=25`),
      ]);
      setMonitor(m);
      setStats(s);
      setIncidents(inc);
      setChecks(c);
      setChecksCursor(c.length === 25 ? c[c.length - 1].checked_at : null);
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) setNotFound(true);
    }
  }, [id]);

  useEffect(() => {
    load();
    const t = setInterval(load, 15_000);
    return () => clearInterval(t);
  }, [load]);

  useEffect(() => {
    api.get<LatencySeries>(`/monitors/${id}/latency?range=${range}`).then(setSeries).catch(() => {});
  }, [id, range]);

  async function togglePause() {
    if (!monitor) return;
    setBusy(true);
    await api.post<Monitor>(`/monitors/${monitor.id}/${monitor.is_paused ? "resume" : "pause"}`).catch(() => {});
    setBusy(false);
    load();
  }

  async function doDelete() {
    if (!monitor) return;
    setBusy(true);
    await api.delete(`/monitors/${monitor.id}`).catch(() => {});
    router.push("/dashboard");
  }

  async function loadMoreChecks() {
    if (!checksCursor) return;
    const more = await api.get<CheckResult[]>(
      `/monitors/${id}/checks?limit=25&before=${encodeURIComponent(checksCursor)}`,
    );
    setChecks((prev) => [...prev, ...more]);
    setChecksCursor(more.length === 25 ? more[more.length - 1].checked_at : null);
  }

  if (notFound) {
    return (
      <div className="py-20 text-center">
        <h1 className="text-lg font-semibold">Monitor not found</h1>
        <Link href="/dashboard" className="mt-2 inline-block text-sm text-zinc-600 underline">
          Back to monitors
        </Link>
      </div>
    );
  }
  if (!monitor || !stats) return <SkeletonRows rows={5} />;

  const displayState: DisplayState = monitor.is_paused ? "paused" : stats.stale ? "unknown" : monitor.state;
  const w = stats.windows;

  return (
    <div>
      <div className="mb-6 flex flex-wrap items-start gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="truncate text-xl font-semibold tracking-tight">{monitor.name}</h1>
            <StatusBadge state={displayState} />
          </div>
          <p className="mt-1 truncate font-mono text-sm text-zinc-500">{monitor.url}</p>
          <p className="mt-1 text-xs text-zinc-400">
            Every {monitor.interval_seconds}s · expects HTTP {monitor.expected_status} · timeout{" "}
            {monitor.timeout_seconds}s · last check {relativeTime(monitor.last_checked_at)}
          </p>
        </div>
        <div className="flex gap-2">
          <button className="btn-secondary" onClick={togglePause} disabled={busy}>
            {monitor.is_paused ? (
              <Play className="h-3.5 w-3.5" aria-hidden />
            ) : (
              <Pause className="h-3.5 w-3.5" aria-hidden />
            )}
            {monitor.is_paused ? "Resume" : "Pause"}
          </button>
          <Link href={`/monitors/${monitor.id}/edit`} className="btn-secondary">
            <Pencil className="h-3.5 w-3.5" aria-hidden />
            Edit
          </Link>
          <button className="btn-danger" onClick={() => setConfirmDelete(true)}>
            <Trash2 className="h-3.5 w-3.5" aria-hidden />
            Delete
          </button>
        </div>
      </div>

      {stats.stale && (
        <div className="anim-in mb-4 rounded-md border border-amber-200 bg-amber-50 px-4 py-2.5 text-sm text-amber-800" role="alert">
          No check has completed recently — the scheduler or worker may be lagging. Last state below is stale,
          not a confirmed outage.
        </div>
      )}

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        {(["24h", "7d", "30d"] as Range[]).map((k) => (
          <StatCard
            key={k}
            label={`Uptime · ${k}`}
            tone={uptimeTone(w[k].uptime_pct)}
            value={w[k].uptime_pct === null ? "no data" : fmtPct(w[k].uptime_pct)}
            sub={
              w[k].samples === 0
                ? "No checks in this window"
                : `${w[k].successes}/${w[k].samples} checks ok · p50 ${fmtMs(w[k].p50_ms)} · p95 ${fmtMs(w[k].p95_ms)}`
            }
          />
        ))}
      </div>

      <div className="card mt-6 p-4">
        <div className="mb-3 flex items-center justify-between">
          <h2 className="text-sm font-semibold">Latency</h2>
          <div className="flex gap-1" role="tablist" aria-label="Time range">
            {(["24h", "7d", "30d"] as Range[]).map((r) => (
              <button
                key={r}
                role="tab"
                aria-selected={range === r}
                onClick={() => setRange(r)}
                className={`rounded-md px-2.5 py-1 text-xs font-medium ${
                  range === r ? "bg-zinc-900 text-white" : "text-zinc-600 hover:bg-zinc-100"
                }`}
              >
                {r}
              </button>
            ))}
          </div>
        </div>
        <LatencyChart points={series?.points ?? []} range={range} />
      </div>

      <div className="mt-8">
        <h2 className="mb-3 text-sm font-semibold">Incidents</h2>
        <IncidentTimeline incidents={incidents} />
      </div>

      <div className="mt-8">
        <h2 className="mb-3 text-sm font-semibold">Recent checks</h2>
        <div className="card overflow-x-auto">
          <table className="w-full min-w-[560px]">
            <thead>
              <tr className="border-b border-zinc-100">
                <th className="th">Result</th>
                <th className="th">HTTP</th>
                <th className="th">Latency</th>
                <th className="th">Checked at</th>
                <th className="th">Scheduled for</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-50">
              {checks.map((c) => (
                <tr key={c.id}>
                  <td className="td">
                    {c.success ? (
                      <span className="text-emerald-700">Success</span>
                    ) : (
                      <span className="text-red-600">Failed · {c.error_category ?? "error"}</span>
                    )}
                  </td>
                  <td className="td font-mono">{c.http_status ?? "—"}</td>
                  <td className="td font-mono">{fmtMs(c.latency_ms)}</td>
                  <td className="td text-zinc-500" title={absoluteTime(c.checked_at)}>
                    {clockTime(c.checked_at)}
                  </td>
                  <td className="td text-zinc-400">{clockTime(c.scheduled_at)}</td>
                </tr>
              ))}
              {checks.length === 0 && (
                <tr>
                  <td className="td py-8 text-center text-zinc-400" colSpan={5}>
                    No checks yet — the first runs within a few seconds of the next tick.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
        {checksCursor && (
          <div className="mt-3 text-center">
            <button className="btn-secondary" onClick={loadMoreChecks}>
              Load older checks
            </button>
          </div>
        )}
      </div>

      <ConfirmDialog
        open={confirmDelete}
        title={`Delete “${monitor.name}”?`}
        body={
          <>
            The monitor stops being checked immediately. Check history and incident records are retained
            internally for timelines but the monitor disappears from dashboards and your public status page.
          </>
        }
        onCancel={() => setConfirmDelete(false)}
        onConfirm={doDelete}
        busy={busy}
      />
    </div>
  );
}

export default function MonitorDetailPage() {
  return (
    <AuthGate>
      <Detail />
    </AuthGate>
  );
}
