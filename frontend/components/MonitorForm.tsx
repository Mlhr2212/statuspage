"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { api, ApiError } from "@/lib/api";
import type { Monitor, PreviewCheckResult } from "@/lib/types";
import { fmtMs } from "@/lib/format";
import { CheckCircle2, PlugZap, XCircle } from "lucide-react";

export default function MonitorForm({ existing }: { existing?: Monitor }) {
  const router = useRouter();
  const [name, setName] = useState(existing?.name ?? "");
  const [url, setUrl] = useState(existing?.url ?? "https://");
  const [expectedStatus, setExpectedStatus] = useState(existing?.expected_status ?? 200);
  const [intervalSeconds, setIntervalSeconds] = useState(existing?.interval_seconds ?? 60);
  const [timeoutSeconds, setTimeoutSeconds] = useState(existing?.timeout_seconds ?? 10);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState<PreviewCheckResult | null>(null);

  const timeoutInvalid = timeoutSeconds >= intervalSeconds;

  async function runTest() {
    setTesting(true);
    setTestResult(null);
    try {
      setTestResult(
        await api.post<PreviewCheckResult>("/monitors/preview-check", {
          url,
          expected_status: expectedStatus,
          timeout_seconds: timeoutSeconds,
        }),
      );
    } catch (e) {
      setTestResult({
        success: false,
        http_status: null,
        latency_ms: null,
        error_category: null,
        message: e instanceof ApiError ? e.message : "Test failed",
      });
    } finally {
      setTesting(false);
    }
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    setBusy(true);
    const body = {
      name,
      url,
      expected_status: expectedStatus,
      interval_seconds: intervalSeconds,
      timeout_seconds: timeoutSeconds,
    };
    try {
      if (existing) {
        await api.patch<Monitor>(`/monitors/${existing.id}`, body);
        router.push(`/monitors/${existing.id}`);
      } else {
        const m = await api.post<Monitor>("/monitors", body);
        router.push(`/monitors/${m.id}`);
      }
      router.refresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Save failed");
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="card max-w-2xl p-6" noValidate={false}>
      <div className="space-y-5">
        <div>
          <label htmlFor="name" className="label">
            Display name
          </label>
          <input
            id="name"
            className="input"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Billing API"
            required
            maxLength={120}
          />
        </div>

        <div>
          <label htmlFor="url" className="label">
            Target URL
          </label>
          <input
            id="url"
            className="input font-mono"
            type="url"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            placeholder="https://api.example.com/health"
            required
          />
          <p className="mt-1 text-xs text-zinc-500">
            http/https only. Private, loopback, link-local, and cloud-metadata destinations are rejected.
          </p>
        </div>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
          <div>
            <label htmlFor="expected" className="label">
              Expected status
            </label>
            <input
              id="expected"
              className="input font-mono"
              type="number"
              min={100}
              max={599}
              value={expectedStatus}
              onChange={(e) => setExpectedStatus(Number(e.target.value))}
            />
          </div>
          <fieldset>
            <legend className="label">Check every</legend>
            <div className="flex gap-2" role="radiogroup">
              {[30, 60].map((s) => (
                <label
                  key={s}
                  className={`flex flex-1 cursor-pointer items-center justify-center rounded-md border px-3 py-1.5 text-sm ${
                    intervalSeconds === s
                      ? "border-zinc-900 bg-zinc-900 text-white"
                      : "border-zinc-300 bg-white text-zinc-700 hover:bg-zinc-100"
                  }`}
                >
                  <input
                    type="radio"
                    name="interval"
                    className="sr-only"
                    checked={intervalSeconds === s}
                    onChange={() => setIntervalSeconds(s)}
                  />
                  {s}s
                </label>
              ))}
            </div>
          </fieldset>
          <div>
            <label htmlFor="timeout" className="label">
              Timeout (s)
            </label>
            <input
              id="timeout"
              className="input font-mono"
              type="number"
              min={1}
              max={30}
              value={timeoutSeconds}
              onChange={(e) => setTimeoutSeconds(Number(e.target.value))}
            />
          </div>
        </div>
        {timeoutInvalid && (
          <p className="text-sm text-red-600" role="alert">
            Timeout must be less than the check interval.
          </p>
        )}

        <div className="flex items-center gap-3 border-t border-zinc-100 pt-4">
          <button
            type="button"
            className="btn-secondary"
            onClick={runTest}
            disabled={testing || !url.startsWith("http")}
          >
            <PlugZap className="h-3.5 w-3.5" aria-hidden />
            {testing ? "Testing…" : "Test connection"}
          </button>
          {testResult && (
            <span
              className={`flex items-center gap-1.5 text-sm ${testResult.success ? "text-emerald-700" : "text-red-600"}`}
              role="status"
            >
              {testResult.success ? (
                <CheckCircle2 className="h-4 w-4" aria-hidden />
              ) : (
                <XCircle className="h-4 w-4" aria-hidden />
              )}
              {testResult.success
                ? `HTTP ${testResult.http_status} in ${fmtMs(testResult.latency_ms)}`
                : testResult.message}
            </span>
          )}
        </div>

        {error && (
          <p className="rounded-md bg-red-50 px-3 py-2 text-sm text-red-700" role="alert">
            {error}
          </p>
        )}

        <div className="flex justify-end gap-2">
          <button type="button" className="btn-secondary" onClick={() => router.back()}>
            Cancel
          </button>
          <button type="submit" className="btn-primary" disabled={busy || timeoutInvalid}>
            {busy ? "Saving…" : existing ? "Save changes" : "Create monitor"}
          </button>
        </div>
      </div>
    </form>
  );
}
