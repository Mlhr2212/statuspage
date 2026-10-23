"use client";

import { Activity } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import AuthGate from "@/components/AuthGate";
import EmptyState from "@/components/EmptyState";
import { SkeletonRows } from "@/components/Skeleton";
import { api } from "@/lib/api";
import { absoluteTime, fmtDuration } from "@/lib/format";
import type { Incident, MonitorListItem } from "@/lib/types";

function Incidents() {
  const [incidents, setIncidents] = useState<Incident[] | null>(null);
  const [monitors, setMonitors] = useState<Record<string, string>>({});
  const [openOnly, setOpenOnly] = useState(false);

  useEffect(() => {
    api.get<MonitorListItem[]>("/monitors").then((ms) =>
      setMonitors(Object.fromEntries(ms.map((m) => [m.id, m.name]))),
    );
  }, []);

  useEffect(() => {
    setIncidents(null);
    api
      .get<Incident[]>(`/incidents?limit=50${openOnly ? "&open_only=true" : ""}`)
      .then(setIncidents)
      .catch(() => setIncidents([]));
  }, [openOnly]);

  return (
    <div>
      <div className="mb-6 flex flex-wrap items-center gap-3">
        <h1 className="text-xl font-semibold tracking-tight">Incidents</h1>
        <label className="ml-auto flex cursor-pointer items-center gap-2 text-sm text-zinc-600">
          <input
            type="checkbox"
            className="h-4 w-4 rounded border-zinc-300"
            checked={openOnly}
            onChange={(e) => setOpenOnly(e.target.checked)}
          />
          Open only
        </label>
      </div>

      {incidents === null ? (
        <SkeletonRows />
      ) : incidents.length === 0 ? (
        <EmptyState
          icon={Activity}
          title={openOnly ? "No open incidents" : "No incidents yet"}
          body="Incidents open after two consecutive failed checks and resolve after two consecutive successes."
        />
      ) : (
        <div className="card divide-y divide-zinc-100">
          {incidents.map((i) => (
            <div key={i.id} className="flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-3.5">
              <span
                className={`h-2.5 w-2.5 shrink-0 rounded-full ${i.resolved_at ? "bg-emerald-500" : "bg-red-500"}`}
                aria-label={i.resolved_at ? "resolved" : "open"}
              />
              <div className="min-w-0 flex-1">
                <Link href={`/monitors/${i.monitor_id}`} className="font-medium text-zinc-900 hover:underline">
                  {monitors[i.monitor_id] ?? "monitor"}
                </Link>
                <p className="mt-0.5 truncate text-sm text-zinc-500">{i.summary}</p>
              </div>
              <div className="text-right text-xs text-zinc-500">
                <div>{absoluteTime(i.opened_at)}</div>
                <div className="mt-0.5">
                  {i.resolved_at
                    ? `resolved · ${fmtDuration((new Date(i.resolved_at).getTime() - new Date(i.opened_at).getTime()) / 1000)}`
                    : "ongoing"}
                </div>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export default function IncidentsPage() {
  return (
    <AuthGate>
      <Incidents />
    </AuthGate>
  );
}
