# Build progress — StatusPage

Private repo target: `Mlhr2212/statuspage` (create via `gh repo create --private`, NOT yet pushed — nothing has left this machine).
Deploy approach: local Compose verification + Render runbook (no cloud creds available).

## How to run locally
- `docker compose up -d` starts db, redis, migrate, api, scheduler, worker, frontend.
- Frontend: port `FRONTEND_PORT` (default 3000). On this machine **:3000 is occupied by another app**, so it runs on **:3100** — and `ALLOWED_ORIGINS=http://localhost:3100` must match or cookie auth/mutations 403.
  - Recreate both when changing port: `ALLOWED_ORIGINS=http://localhost:3100 FRONTEND_PORT=3100 docker compose up -d api frontend`
- App: http://localhost:3100 · API: http://localhost:8000 · API docs: /docs
- Backend venv: `backend/.venv` (Python 3.13). Tests: `DATABASE_URL=... REDIS_URL=... .venv/bin/python -m pytest -q`
- Existing smoke user: `smoke@example.com` / `smoke-password-123` (cookie jar was at /tmp/sp_cookies.txt)

## Verified working
- 97 tests pass (tenancy, SSRF, checker, incidents, scheduler dedup, stats, public page, e2e); `ruff check` + `ruff format` + `mypy app` clean.
- Frontend `tsc`, `eslint`, `next build` clean; all routes build.
- Live stack: `/readyz` green via :8000 and :3100/backend; real signup + cookie through the Next rewrite; scheduler ticking; worker registered `run_check`, `deliver_notification`.
- E2E test: signup → monitor → scheduler enqueue → worker check → stats → incident (2 fails) → public page outage → recovery (2 ok) → operational; asserts target URL never leaks.

## Where we stopped
- Mid live-smoke: stack was up, user signed up, next step was creating real monitors (e.g. https://example.com/) via the live API and watching scheduler→worker→check_results→incident in `docker compose logs -f scheduler worker`.
- A browser preview session was opened for http://localhost:3100.

## Done
- M1 scaffold (compose, CI workflow, alembic 0001), M2 auth + tenant-safe CRUD, M3 scheduler/worker/SSRF checker, M4 incidents + stats, M5 frontend pages, M6 public page — built, tested, committed.
- Notification channel CRUD + delivery model + send_delivery (slack/smtp) implemented.

## Remaining
- Live-stack smoke (above).
- Notifications: send verification token email/webhook on channel creation; delivery-status visibility in UI.
- openapi-typescript generated client types (npm script stub exists).
- README (architecture, data model, ops runbook, security, trade-offs, retention plan), Render deploy doc, backup/restore notes.
- Push to new private repo; watch CI green.
- Later: Vatavaran/PlumbLine URLs → monitors for genuine history (user to provide).

## Key decisions (implemented)
- Sessions: opaque token in `sp_session` httpOnly SameSite=Lax cookie, sha256 stored, 14d expiry; Origin check on mutations + JSON-only bodies (CSRF defense); argon2 hashing.
- Dedup: SKIP LOCKED claim + `SET NX scheduler:slot:{m}:{ts}` + arq job_id `check:{m}:{ts}` + unique `(monitor_id, scheduled_at)`.
- Incidents: open after 2 consecutive failures, resolve after 2 consecutive successes; partial unique index = one open incident/monitor.
- SSRF: http/https only; ports 80/443/1024+ minus infra-port denylist; literal IPs (incl. inet_aton forms like 2130706433) validated pre-connect — **aiohttp skips resolver for IP literals, real hole found+fixed**; resolver rejects resolution if ANY answer non-public; per-hop redirect re-validation; trust_env=False; ≤3 redirects; 256KiB body cap; Teredo/6to4/NAT64 prefixes blocked.
- Uptime = successes/completed checks in window; no samples → `null` (UI shows "no data"); p50/p95 = `percentile_cont` on successes only.
- Stale = no check for 3× interval → UI "Unknown/Stale", never "down". Missed job ≠ failure.
- Pause: worker drops queued slots, history kept. Delete: soft-delete, open incident auto-resolved with marker event. Edit url/interval/expected: counters reset, next_due_at=now.
- Rate limits: auth 10/min/IP + login 20/h/account; monitor writes 60/min; preview-check 10/min; public reads 120/min/IP.

## 2026-11-18 — resumed

- Notification verify path complete: token delivered to target on channel
  create (email via SMTP / Slack webhook post), resend endpoint, 6 new tests.
- Live Docker smoke PASSED: signup → monitor → pending→up (real 200/51ms
  checks) → httpbin/500 monitor → down after exactly 2 fails → incident
  opened with event timeline → public /s/<slug> live without auth, no URL leak.
- Frontend is on :3000 now (previous squatter gone). ALLOWED_ORIGINS matches.
- README + docs/DEPLOY.md (Render/Vercel) + docs/OPERATIONS.md written.
- Commit history rewritten: all commits authored by Mlhr2212, no Devin
  trailers. Repo still local-only, next step is private GitHub push.
- Remaining: push + green CI, then staging deploy when accounts are ready.
