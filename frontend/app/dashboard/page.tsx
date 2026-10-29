"use client";

import { ChevronRight, Gauge, Plus } from "lucide-react";
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import AuthGate from "@/components/AuthGate";
import EmptyState from "@/components/EmptyState";
import { SkeletonRows } from "@/components/Skeleton";
import StatusBadge from "@/components/StatusBadge";
import { api } from "@/lib/api";
import { fmtPct, relativeTime } from "@/lib/format";
import type { DisplayState, MonitorListItem } from "@/lib/types";

type SortKey = "name" | "state" | "uptime";
type Filter = "all" | "down" | "up" | "paused" | "unknown";

function displayState(m: MonitorListItem): DisplayState {
  if (m.is_paused) return "paused";
  if (m.stale) return "unknown";
  return m.state;
}

const STATE_ORDER: Record<string, number> = { down: 0, unknown: 1, paused: 2, pending: 3, up: 4 };

function Dashboard() {
  const [monitors, setMonitors] = useState<MonitorListItem[] | null>(null);
  const [error, setError] = useState("");
  const [sort, setSort] = useState<SortKey>("state");
  const [filter, setFilter] = useState<Filter>("all");

  useEffect(() => {
    let live = true;
    async function load() {
      try {
        const data = await api.get<MonitorListItem[]>("/monitors");
        if (live) setMonitors(data);
      } catch {
        if (live) setError("Could not load monitors");
      }
    }
    load();
    const t = setInterval(load, 15_000);
    return () => {
      live = false;
      clearInterval(t);
    };
  }, []);

  const visible = useMemo(() => {
    if (!monitors) return [];
    const filtered = monitors.filter((m) => filter === "all" || displayState(m) === filter);
    const sorted = [...filtered].sort((a, b) => {
      if (sort === "name") return a.name.localeCompare(b.name);
      if (sort === "uptime") return (a.uptime_24h ?? -1) - (b.uptime_24h ?? -1);
      return STATE_ORDER[displayState(a)] - STATE_ORDER[displayState(b)];
    });
    return sorted;
  }, [monitors, sort, filter]);

  const downCount = monitors?.filter((m) => displayState(m) === "down").length ?? 0;

  return (
    <div>
      <div className="mb-6 flex flex-wrap items-center gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Monitors</h1>
          <p className="mt-0.5 text-sm text-zinc-500">
            {monitors === null
              ? "Loading…"
              : downCount > 0
                ? `${downCount} monitor${downCount > 1 ? "s" : ""} down`
                : "All monitors operational"}
          </p>
        </div>
        <Link href="/monitors/new" className="btn-primary ml-auto">
          <Plus className="h-4 w-4" aria-hidden />
          New monitor
        </Link>
      </div>

      {monitors !== null && monitors.length > 0 && (
        <div className="mb-4 flex flex-wrap items-center gap-2" role="group" aria-label="Filter monitors">
          {(["all", "down", "up", "paused", "unknown"] as Filter[]).map((f) => (
            <button
              key={f}
              onClick={() => setFilter(f)}
              className={`rounded-full px-3 py-1 text-xs font-medium capitalize ${
                filter === f ? "bg-zinc-900 text-white" : "bg-white text-zinc-600 ring-1 ring-inset ring-zinc-200 hover:bg-zinc-100"
              }`}
              aria-pressed={filter === f}
            >
              {f}
            </button>
          ))}
          <label className="ml-auto flex items-center gap-2 text-xs text-zinc-500">
            Sort by
            <select
              className="rounded-md border border-zinc-300 bg-white px-2 py-1 text-xs text-zinc-700"
              value={sort}
              onChange={(e) => setSort(e.target.value as SortKey)}
            >
              <option value="state">State</option>
              <option value="name">Name</option>
              <option value="uptime">24h uptime</option>
            </select>
          </label>
        </div>
      )}

      {error && <p className="rounded-md bg-red-50 px-3 py-2 text-sm text-red-700">{error}</p>}

      {monitors === null ? (
        <SkeletonRows />
      ) : monitors.length === 0 ? (
        <EmptyState
          icon={Gauge}
          title="No monitors yet"
          body="Add an HTTP endpoint to start collecting uptime and latency data."
          action={
            <Link href="/monitors/new" className="btn-primary">
              <Plus className="h-4 w-4" aria-hidden />
              Create your first monitor
            </Link>
          }
        />
      ) : visible.length === 0 ? (
        <div className="rounded-lg border border-dashed border-zinc-300 px-6 py-10 text-center text-sm text-zinc-500">
          No monitors match this filter.
        </div>
      ) : (
        <div className="card divide-y divide-zinc-100">
          {visible.map((m, i) => (
            <Link
              key={m.id}
              href={`/monitors/${m.id}`}
              className="group anim-fade flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-3.5 transition-colors duration-150 hover:bg-zinc-50"
              style={{ animationDelay: `${Math.min(i, 10) * 25}ms` }}
            >
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <span className="truncate font-medium text-zinc-900">{m.name}</span>
                  {m.open_incident && (
                    <span className="rounded bg-red-50 px-1.5 py-0.5 text-[11px] font-medium text-red-700">
                      incident
                    </span>
                  )}
                </div>
                <div className="mt-0.5 truncate font-mono text-xs text-zinc-400">{m.url}</div>
              </div>
              <div className="ml-auto flex items-center gap-4 sm:gap-6">
                <div className="text-right">
                  <div className="text-xs text-zinc-400">24h uptime</div>
                  <div className="font-mono text-sm text-zinc-800" title="Share of completed checks that succeeded">
                    {m.uptime_24h === null ? "no data" : fmtPct(m.uptime_24h)}
                  </div>
                </div>
                <div className="hidden text-right sm:block">
                  <div className="text-xs text-zinc-400">Last check</div>
                  <div className="text-sm text-zinc-800">{relativeTime(m.last_checked_at)}</div>
                </div>
                <StatusBadge state={displayState(m)} />
                <ChevronRight
                  className="h-4 w-4 -translate-x-1 text-zinc-300 opacity-0 transition-all duration-150 group-hover:translate-x-0 group-hover:text-zinc-400 group-hover:opacity-100"
                  aria-hidden
                />
              </div>
            </Link>
          ))}
        </div>
      )}
    </div>
  );
}

export default function DashboardPage() {
  return (
    <AuthGate>
      <Dashboard />
    </AuthGate>
  );
}
