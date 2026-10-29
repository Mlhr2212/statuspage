import { Activity, AlertTriangle, CheckCircle2, HelpCircle, PauseCircle } from "lucide-react";
import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { absoluteTime, fmtDuration, fmtPct } from "@/lib/format";
import type { DisplayState, PublicStatusPage } from "@/lib/types";

const API = process.env.API_INTERNAL_URL || "http://localhost:8000";

async function loadPage(slug: string): Promise<PublicStatusPage | null> {
  const res = await fetch(`${API}/public/status-pages/${slug}`, {
    // Fresh status on every load; cache revalidated at most every 15s.
    next: { revalidate: 15 },
  });
  if (res.status === 404) return null;
  if (!res.ok) throw new Error("status page fetch failed");
  return res.json();
}

export async function generateMetadata({ params }: { params: { slug: string } }): Promise<Metadata> {
  const page = await loadPage(params.slug);
  return { title: page ? page.title : "Status" };
}

const OVERALL = {
  operational: { label: "All systems operational", icon: CheckCircle2, cls: "bg-emerald-500" },
  degraded: { label: "Partial outage", icon: AlertTriangle, cls: "bg-amber-500" },
  outage: { label: "Major outage", icon: AlertTriangle, cls: "bg-red-500" },
  unknown: { label: "Status unknown", icon: HelpCircle, cls: "bg-zinc-400" },
} as const;

function tileCls(pct: number | null): string {
  if (pct === null) return "bg-zinc-50 text-zinc-500";
  if (pct >= 99.9) return "bg-emerald-50 text-emerald-800";
  if (pct >= 98) return "bg-amber-50 text-amber-800";
  return "bg-red-50 text-red-800";
}

const MONITOR_STATE: Record<string, { label: string; cls: string }> = {
  up: { label: "Operational", cls: "text-emerald-600" },
  down: { label: "Down", cls: "text-red-600" },
  paused: { label: "Paused", cls: "text-amber-600" },
  pending: { label: "Pending", cls: "text-zinc-400" },
  unknown: { label: "Unknown", cls: "text-zinc-400" },
};

export default async function PublicStatusPage({ params }: { params: { slug: string } }) {
  const page = await loadPage(params.slug);
  if (!page) notFound();

  const overall = OVERALL[page.overall_state];
  const OverallIcon = overall.icon;

  return (
    <div className="anim-in-slow mx-auto max-w-2xl px-4 py-12 sm:px-6">
      <header className="text-center">
        <h1 className="text-2xl font-semibold tracking-tight">{page.title}</h1>
        {page.description && <p className="mt-2 text-sm text-zinc-500">{page.description}</p>}
      </header>

      <div className={`mt-8 flex items-center justify-center gap-3 rounded-lg px-6 py-4 text-white ${overall.cls}`}>
        <OverallIcon className="h-5 w-5" aria-hidden />
        <span className="text-lg font-semibold">{overall.label}</span>
      </div>
      {page.overall_state === "outage" && (
        <div className="anim-in mt-3 rounded-md border border-red-200 bg-red-50 px-4 py-2.5 text-center text-sm text-red-800">
          An incident is currently affecting one or more components. Updates appear below as checks recover.
        </div>
      )}

      <section aria-label="Monitors" className="mt-8">
        <ul className="card divide-y divide-zinc-100">
          {page.monitors.length === 0 && (
            <li className="px-5 py-8 text-center text-sm text-zinc-400">No components published yet.</li>
          )}
          {page.monitors.map((m) => {
            const st = MONITOR_STATE[m.state as DisplayState] ?? MONITOR_STATE.unknown;
            return (
              <li key={m.id} className="px-5 py-4">
                <div className="flex items-center justify-between gap-4">
                  <div>
                    <div className="font-medium text-zinc-900">{m.name}</div>
                    {m.ongoing_incident_since && (
                      <div className="mt-0.5 text-xs text-red-600">
                        incident since {absoluteTime(m.ongoing_incident_since)}
                      </div>
                    )}
                  </div>
                  <span className={`flex items-center gap-1.5 text-sm font-medium ${st.cls}`}>
                    {m.state === "up" && <CheckCircle2 className="h-4 w-4" aria-hidden />}
                    {m.state === "down" && <AlertTriangle className="h-4 w-4" aria-hidden />}
                    {m.state === "paused" && <PauseCircle className="h-4 w-4" aria-hidden />}
                    {st.label}
                  </span>
                </div>
                <div className="mt-3 grid grid-cols-3 gap-2 text-center">
                  {(["24h", "7d", "30d"] as const).map((k) => (
                    <div key={k} className={`rounded-md py-1.5 ${tileCls(m.uptime[k])}`}>
                      <div className="text-[10px] font-medium uppercase tracking-wide opacity-60">{k}</div>
                      <div className="font-mono text-sm">
                        {m.uptime[k] === null ? "no data" : fmtPct(m.uptime[k])}
                      </div>
                    </div>
                  ))}
                </div>
              </li>
            );
          })}
        </ul>
      </section>

      <section aria-label="Recent incidents" className="mt-10">
        <h2 className="mb-3 text-sm font-semibold text-zinc-900">Recent incidents</h2>
        {page.monitors.every((m) => (page.incidents[m.id] ?? []).length === 0) && (
          <p className="rounded-lg border border-dashed border-zinc-300 px-5 py-8 text-center text-sm text-zinc-400">
            No incidents in the last 30 days.
          </p>
        )}
        <div className="space-y-6">
          {page.monitors.map((m) => {
            const list = page.incidents[m.id] ?? [];
            if (list.length === 0) return null;
            return (
              <div key={m.id}>
                <h3 className="mb-2 text-xs font-medium uppercase tracking-wide text-zinc-400">{m.name}</h3>
                <ul className="card divide-y divide-zinc-100">
                  {list.map((inc, idx) => (
                    <li key={idx} className="flex flex-wrap items-baseline gap-x-4 gap-y-1 px-5 py-3.5">
                      <span className="flex items-center gap-1.5 text-sm font-medium text-zinc-800">
                        <Activity className={`h-3.5 w-3.5 ${inc.resolved_at ? "text-zinc-400" : "text-red-500"}`} aria-hidden />
                        {inc.resolved_at ? "Resolved" : "Ongoing"}
                      </span>
                      <span className="flex-1 text-sm text-zinc-500">{inc.summary}</span>
                      <span className="text-xs text-zinc-400">
                        {absoluteTime(inc.opened_at)} · {fmtDuration(inc.duration_seconds)}
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
            );
          })}
        </div>
      </section>

      <footer className="mt-12 text-center text-xs text-zinc-400">
        Powered by StatusPage · single-region checks, reported as measured
      </footer>
    </div>
  );
}
