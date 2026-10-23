"use client";

import { Bell, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import AuthGate from "@/components/AuthGate";
import ConfirmDialog from "@/components/ConfirmDialog";
import EmptyState from "@/components/EmptyState";
import { api, ApiError } from "@/lib/api";
import type { NotificationChannel } from "@/lib/types";

function Channels() {
  const [channels, setChannels] = useState<NotificationChannel[] | null>(null);
  const [type, setType] = useState<"email" | "slack">("email");
  const [target, setTarget] = useState("");
  const [token, setToken] = useState<Record<string, string>>({});
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [deleting, setDeleting] = useState<NotificationChannel | null>(null);
  const [busy, setBusy] = useState(false);

  async function load() {
    setChannels(await api.get<NotificationChannel[]>("/notification-channels").catch(() => []));
  }
  useEffect(() => {
    load();
  }, []);

  async function add(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    setNotice("");
    try {
      await api.post("/notification-channels", { type, target });
      setTarget("");
      setNotice(
        type === "email"
          ? "Channel added. In production it receives a verification token by email; enter it below."
          : "Channel added. Ask your admin for the verification token, then verify below.",
      );
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to add channel");
    }
  }

  async function verify(id: string) {
    setError("");
    try {
      await api.post(`/notification-channels/${id}/verify?token=${encodeURIComponent(token[id] ?? "")}`);
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Verification failed");
    }
  }

  async function doDelete() {
    if (!deleting) return;
    setBusy(true);
    await api.delete(`/notification-channels/${deleting.id}`).catch(() => {});
    setBusy(false);
    setDeleting(null);
    await load();
  }

  return (
    <div className="max-w-2xl">
      <div className="mb-6">
        <h1 className="text-xl font-semibold tracking-tight">Alert channels</h1>
        <p className="mt-1 text-sm text-zinc-500">
          Get notified when an incident opens and when it resolves. Deliveries retry up to 3 times and are
          deduplicated per incident.
        </p>
      </div>

      <form onSubmit={add} className="card mb-6 p-4">
        <div className="flex flex-col gap-3 sm:flex-row">
          <select
            className="input sm:w-32"
            value={type}
            onChange={(e) => setType(e.target.value as "email" | "slack")}
            aria-label="Channel type"
          >
            <option value="email">Email</option>
            <option value="slack">Slack</option>
          </select>
          <input
            className="input flex-1 font-mono"
            placeholder={type === "email" ? "you@example.com" : "https://hooks.slack.com/services/…"}
            value={target}
            onChange={(e) => setTarget(e.target.value)}
            required
          />
          <button className="btn-primary" type="submit">
            Add channel
          </button>
        </div>
        {error && <p className="mt-2 text-sm text-red-600" role="alert">{error}</p>}
        {notice && <p className="mt-2 text-sm text-emerald-700" role="status">{notice}</p>}
      </form>

      {channels === null ? (
        <div className="h-24 animate-pulse rounded-lg bg-zinc-100" />
      ) : channels.length === 0 ? (
        <EmptyState
          icon={Bell}
          title="No alert channels"
          body="Add an email address or Slack webhook to get notified on incident open and resolution."
        />
      ) : (
        <ul className="card divide-y divide-zinc-100">
          {channels.map((c) => (
            <li key={c.id} className="flex flex-wrap items-center gap-3 px-4 py-3">
              <span className="rounded bg-zinc-100 px-1.5 py-0.5 text-[11px] font-medium uppercase text-zinc-500">
                {c.type}
              </span>
              <span className="min-w-0 flex-1 truncate font-mono text-sm text-zinc-800">
                {c.type === "slack" ? c.target.replace(/\/services\/.*/, "/services/…") : c.target}
              </span>
              {c.verified ? (
                <span className="text-xs font-medium text-emerald-700">verified</span>
              ) : (
                <span className="flex items-center gap-2">
                  <input
                    className="input w-40 font-mono text-xs"
                    placeholder="verification token"
                    aria-label="Verification token"
                    value={token[c.id] ?? ""}
                    onChange={(e) => setToken({ ...token, [c.id]: e.target.value })}
                  />
                  <button className="btn-secondary py-1 text-xs" onClick={() => verify(c.id)}>
                    Verify
                  </button>
                </span>
              )}
              <button
                className="rounded p-1.5 text-zinc-400 hover:bg-red-50 hover:text-red-600"
                onClick={() => setDeleting(c)}
                aria-label={`Delete ${c.type} channel`}
              >
                <Trash2 className="h-4 w-4" />
              </button>
            </li>
          ))}
        </ul>
      )}

      <ConfirmDialog
        open={deleting !== null}
        title="Delete alert channel?"
        body="Pending notifications for this channel are discarded; past delivery records are kept."
        onCancel={() => setDeleting(null)}
        onConfirm={doDelete}
        busy={busy}
      />
    </div>
  );
}

export default function SettingsPage() {
  return (
    <AuthGate>
      <Channels />
    </AuthGate>
  );
}
