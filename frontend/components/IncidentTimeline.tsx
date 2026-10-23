"use client";

import { absoluteTime, fmtDuration } from "@/lib/format";
import type { Incident } from "@/lib/types";
import { AlertTriangle, CheckCircle2 } from "lucide-react";

export default function IncidentTimeline({ incidents }: { incidents: Incident[] }) {
  if (incidents.length === 0) {
    return (
      <div className="rounded-lg border border-dashed border-zinc-300 px-6 py-10 text-center text-sm text-zinc-500">
        No incidents recorded.
      </div>
    );
  }
  return (
    <ol className="relative space-y-4 border-l border-zinc-200 pl-6">
      {incidents.map((inc) => (
        <li key={inc.id} className="relative">
          <span
            className={`absolute -left-[29px] top-0.5 flex h-4 w-4 items-center justify-center rounded-full ring-4 ring-zinc-50 ${
              inc.resolved_at ? "bg-emerald-500" : "bg-red-500"
            }`}
            aria-hidden
          />
          <div className="card p-4">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <span className={`text-sm font-semibold ${inc.resolved_at ? "text-zinc-800" : "text-red-700"}`}>
                {inc.resolved_at ? "Resolved incident" : "Ongoing incident"}
              </span>
              <span className="text-xs text-zinc-500" title={absoluteTime(inc.opened_at)}>
                opened {absoluteTime(inc.opened_at)}
              </span>
              <span className="ml-auto text-xs font-medium text-zinc-500">
                {inc.resolved_at
                  ? `lasted ${fmtDuration((new Date(inc.resolved_at).getTime() - new Date(inc.opened_at).getTime()) / 1000)}`
                  : "ongoing"}
              </span>
            </div>
            {inc.summary && <p className="mt-1 text-sm text-zinc-600">{inc.summary}</p>}
            {inc.events.length > 0 && (
              <ul className="mt-3 space-y-1.5 border-t border-zinc-100 pt-3">
                {inc.events.map((e) => (
                  <li key={e.id} className="flex items-start gap-2 text-xs text-zinc-600">
                    {e.event_type === "resolved" ? (
                      <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-600" aria-hidden />
                    ) : (
                      <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-red-500" aria-hidden />
                    )}
                    <span className="flex-1">{e.message}</span>
                    <span className="shrink-0 text-zinc-400">{absoluteTime(e.created_at)}</span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </li>
      ))}
    </ol>
  );
}
