"use client";

import { ExternalLink } from "lucide-react";
import { useEffect, useState } from "react";
import AuthGate from "@/components/AuthGate";
import { SkeletonRows } from "@/components/Skeleton";
import { api, ApiError } from "@/lib/api";
import type { MonitorListItem, StatusPageConfig } from "@/lib/types";

function Editor() {
  const [page, setPage] = useState<StatusPageConfig | null | undefined>(undefined);
  const [monitors, setMonitors] = useState<MonitorListItem[]>([]);
  const [slug, setSlug] = useState("");
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [enabled, setEnabled] = useState(true);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    Promise.all([api.get<StatusPageConfig | null>("/status-page"), api.get<MonitorListItem[]>("/monitors")]).then(
      ([p, ms]) => {
        setMonitors(ms);
        if (p) {
          setPage(p);
          setSlug(p.slug);
          setTitle(p.title);
          setDescription(p.description);
          setEnabled(p.is_enabled);
          setSelected(new Set(p.monitor_ids));
        } else {
          setPage(null);
          setTitle("Status");
        }
      },
    );
  }, []);

  const slugValid = /^[a-z0-9][a-z0-9-]{2,62}$/.test(slug);

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    setSaved(false);
    setBusy(true);
    try {
      const p = await api.put<StatusPageConfig>("/status-page", {
        slug,
        title,
        description,
        is_enabled: enabled,
        monitor_ids: [...selected],
      });
      setPage(p);
      setSaved(true);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Save failed");
    } finally {
      setBusy(false);
    }
  }

  if (page === undefined) return <SkeletonRows />;

  return (
    <div className="max-w-2xl">
      <div className="mb-6">
        <h1 className="text-xl font-semibold tracking-tight">Public status page</h1>
        <p className="mt-1 text-sm text-zinc-500">
          Share live status without a login. Only monitor names, states, uptime, and incident times are
          exposed — never target URLs or account data.
        </p>
      </div>

      {page && enabled && (
        <div className="mb-4 flex items-center justify-between rounded-md border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-sm text-emerald-800">
          <span>
            Live at <span className="font-mono">/s/{page.slug}</span>
          </span>
          <a
            href={`/s/${page.slug}`}
            target="_blank"
            rel="noreferrer"
            className="flex items-center gap-1 font-medium hover:underline"
          >
            Open <ExternalLink className="h-3.5 w-3.5" aria-hidden />
          </a>
        </div>
      )}

      <form onSubmit={save} className="card p-6">
        <div className="space-y-5">
          <div>
            <label htmlFor="slug" className="label">
              Slug
            </label>
            <div className="flex items-center gap-0">
              <span className="rounded-l-md border border-r-0 border-zinc-300 bg-zinc-100 px-3 py-1.5 font-mono text-sm text-zinc-500">
                /s/
              </span>
              <input
                id="slug"
                className="input rounded-l-none font-mono"
                value={slug}
                onChange={(e) => setSlug(e.target.value.toLowerCase())}
                placeholder="acme-status"
                required
              />
            </div>
            {!slugValid && slug.length > 0 && (
              <p className="mt-1 text-xs text-red-600">3–63 chars: lowercase letters, digits, hyphens.</p>
            )}
          </div>
          <div>
            <label htmlFor="title" className="label">
              Title
            </label>
            <input id="title" className="input" value={title} onChange={(e) => setTitle(e.target.value)} required maxLength={160} />
          </div>
          <div>
            <label htmlFor="desc" className="label">
              Description <span className="font-normal text-zinc-400">(optional)</span>
            </label>
            <textarea
              id="desc"
              className="input"
              rows={2}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              maxLength={2000}
            />
          </div>

          <fieldset>
            <legend className="label">Visible monitors</legend>
            {monitors.length === 0 ? (
              <p className="text-sm text-zinc-500">No monitors yet — create one first.</p>
            ) : (
              <ul className="divide-y divide-zinc-100 rounded-md border border-zinc-200">
                {monitors.map((m) => (
                  <li key={m.id}>
                    <label className="flex cursor-pointer items-center gap-3 px-3 py-2.5 text-sm hover:bg-zinc-50">
                      <input
                        type="checkbox"
                        className="h-4 w-4 rounded border-zinc-300"
                        checked={selected.has(m.id)}
                        onChange={(e) => {
                          const next = new Set(selected);
                          if (e.target.checked) next.add(m.id);
                          else next.delete(m.id);
                          setSelected(next);
                        }}
                      />
                      <span className="flex-1 font-medium text-zinc-800">{m.name}</span>
                      <span className="text-xs text-zinc-400">{m.is_paused ? "paused" : m.state}</span>
                    </label>
                  </li>
                ))}
              </ul>
            )}
            <p className="mt-1 text-xs text-zinc-500">
              Deleted monitors are removed automatically; paused monitors show as paused.
            </p>
          </fieldset>

          <label className="flex cursor-pointer items-center gap-2 text-sm text-zinc-700">
            <input
              type="checkbox"
              className="h-4 w-4 rounded border-zinc-300"
              checked={enabled}
              onChange={(e) => setEnabled(e.target.checked)}
            />
            Publicly reachable at /s/{slug || "…"}
          </label>

          {error && (
            <p className="rounded-md bg-red-50 px-3 py-2 text-sm text-red-700" role="alert">
              {error}
            </p>
          )}
          {saved && (
            <p className="rounded-md bg-emerald-50 px-3 py-2 text-sm text-emerald-700" role="status">
              Status page saved.
            </p>
          )}

          <div className="flex justify-end">
            <button type="submit" className="btn-primary" disabled={busy || !slugValid}>
              {busy ? "Saving…" : "Save status page"}
            </button>
          </div>
        </div>
      </form>
    </div>
  );
}

export default function StatusPageEditorPage() {
  return (
    <AuthGate>
      <Editor />
    </AuthGate>
  );
}
