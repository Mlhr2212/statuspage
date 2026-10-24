# Build progress — StatusPage

Private repo target: `Mlhr2212/statuspage` (create via `gh repo create --private`, not yet pushed).
Deploy approach: local Compose verification + Render runbook (no cloud creds). Frontend port configurable via `FRONTEND_PORT` (local run used 3100 because :3000 was occupied; matching `ALLOWED_ORIGINS=http://localhost:3100` was set when starting api+frontend).

## Verified working
- `backend/.venv` (Python 3.13) — `pytest`: **97 tests pass**, `ruff check` + `ruff format` clean, `mypy app` clean.
- Full Compose stack running: db, redis, api, scheduler, worker, frontend.
- Verified live: `/readyz` (db+redis) via direct :8000 and proxy :3100/backend; signup + `/auth/me` with real cookie through the Next.js rewrite; worker registered `run_check`, `deliver_notification`; scheduler ticking.
- E2E test covers: signup → monitor → scheduler enqueue → worker check → stats → incident (2 fails) → public page outage → recovery (2 ok) → operational, incl. no-URL-leak assertion.

## Where we stopped
- Was about to create two real monitors (e.g. https://example.com/) through the live API and observe scheduler → worker → check_results → incident flow in Docker. Cookie jar at `/tmp/sp_cookies.txt` (user `smoke@example.com`).

## Done
- M1 scaffold (compose, CI, alembic 0001), M2 auth+tenant-safe CRUD, M3 scheduler/worker/SSRF checker, M4 incidents+stats, M5 frontend pages, M6 public page — all backend + UI built and tested.
- Notification channel CRUD + delivery model + send_delivery (slack/smtp) exist; verify-token send path on channel creation still TODO.

## Remaining
- Live-stack smoke: create real monitors, observe first checks/incident in Docker logs.
- V2 polish on notifications: verification email/webhook send at channel creation; delivery visibility.
- openapi-typescript generated client types (npm script stubbed).
- README (architecture, ops runbook, trade-offs), backup/restore notes, Render deploy doc.
- Push to new private repo; watch CI.

## Key decisions (already implemented)
- Sessions: opaque token in `sp_session` httpOnly SameSite=Lax cookie, sha256 stored, 14d expiry; Origin check on mutations + JSON-only bodies (CSRF).
- Dedup: SKIP LOCKED claim + `SET NX scheduler:slot:{m}:{ts}` + arq job_id `check:{m}:{ts}` + unique `(monitor_id, scheduled_at)`.
- Incidents: open after 2 consecutive failures, resolve after 2 consecutive successes; partial unique index = one open incident/monitor.
- SSRF: http/https; ports 80/443/1024+ minus infra-port denylist; literal IPs (incl. inet_aton forms) validated pre-connect; resolver validates ALL DNS answers at connect (anti-rebind); per-hop redirect re-validation; trust_env=False; ≤3 redirects; 256KiB body cap.
- Uptime = successes/completed checks in window; no samples → `null` (UI "no data"); p50/p95 = `percentile_cont` on successful checks.
- Stale = no check for 3× interval → UI "Unknown/Stale", never "down".
