# StatusPage

A multi-tenant uptime monitoring service. Users register HTTP(S) endpoints,
watch live health and historical performance, follow incident timelines, and
publish shareable public status pages — no login required for visitors.

It complements infrastructure-drift tooling: drift detection watches *config*;
StatusPage watches *running services*.

## Stack

| Layer | Tech |
|---|---|
| Frontend | Next.js 14 (App Router), TypeScript, Tailwind CSS, Recharts |
| API | FastAPI, Python 3.12, SQLAlchemy async, Alembic |
| Data | PostgreSQL 16 |
| Queue | Redis 7 + arq — separate `scheduler` and `worker` processes |
| Local env | Docker Compose (7 services) |
| Deploy target | Vercel (frontend) + Render (API/scheduler/worker) + managed PG/Redis |

## Architecture

```
Browser ──► Next.js ──/backend/* proxy──► FastAPI ──► PostgreSQL
                  (same-origin)              │
                                             ▼
                              scheduler ──► Redis (arq queue)
                                             │
                                             ▼
                                        worker ──► HTTP(S) checks
                                             │        (SSRF-guarded)
                                             ▼
                                 check_results → incidents → alerts
```

Three backend processes with separate roles and separate health signals:

- **api** — request handling only. Never performs checks inline.
- **scheduler** — every `SCHEDULER_TICK_SECONDS` (2s), finds monitors whose
  `next_due_at <= now` and enqueues `run_check` jobs keyed by
  `monitor_id:scheduled_slot`.
- **worker** — executes checks through an SSRF-validating HTTP client and
  records results + incident transitions. Independent of API traffic.

## Data model

```
users ──┬── monitors ──┬── check_results (append-only history)
        │              └── incidents ── incident_events (timeline)
        ├── status_pages ── status_page_monitors (public projection)
        ├── notification_channels ── notification_deliveries
        └── sessions (opaque cookie sessions)
```

## Quick start

```bash
cp .env.example .env          # defaults work locally as-is
docker compose up -d          # db, redis, migrate, api, scheduler, worker, frontend
open http://localhost:3000    # FRONTEND_PORT env var if :3000 is taken
```

Sign up → create a monitor → checks run every 30/60s → watch the dashboard.
Your public page lives at `/s/<slug>` once configured in Status Page settings.

API docs: `http://localhost:8000/docs`. Readiness: `/readyz` (checks DB+Redis).

## Testing

```bash
cd backend
DATABASE_URL=postgresql+asyncpg://statuspage:statuspage_dev_password@localhost:5432/statuspage \
REDIS_URL=redis://localhost:6379/0 \
  python -m pytest tests -q        # 103 tests, requires local pg+redis
ruff check . && ruff format --check . && mypy app

cd ../frontend && npm run typecheck && npm run lint && npm run build
```

Coverage: auth + tenancy isolation (cross-tenant 404s), SSRF (IP literals,
encoded IPs, DNS rebinding, redirect chains, bad ports), checker semantics,
incident open/resolve/flapping, scheduler idempotency + restart recovery,
uptime/p50/p95 window math, public-page projection, notification
verification, and a full e2e path (signup → monitor → check → incident →
recovery → public page, asserting no target-URL leakage).

CI (`.github/workflows/ci.yml`) runs the same gates on every push.

## Check & incident semantics

- A monitor is checked at `interval_seconds` (30 or 60) with a timeout that
  must be below the interval. Each result stores `scheduled_at`,
  `checked_at`, success, HTTP status *or* error category, and monotonic-clock
  latency (ms).
- **Deduplication is four layers deep**: scheduler slot-claim keys in Redis
  (`SET NX EX`, TTL 120s), arq job IDs (`monitor:slot`), worker-side result
  uniqueness on `(monitor_id, scheduled_at)`, and a job-level Redis claim.
  Retries, restarts, and overlapping scheduler ticks cannot produce
  duplicate results or duplicate incident events.
- **Incidents** open after **2 consecutive failed checks** and resolve after
  **2 consecutive successes** — one transient blip never pages anyone, and
  flap-prone endpoints produce one incident, not N. Alternating results
  never open one.
- **States**: `pending` (created, no check yet), `up`, `down` (open
  incident), `paused`. A missed check is *never* treated as proof of
  downtime — gaps show as missing data, not invented failures.
- **Uptime** = successful checks ÷ total checks in window (24h/7d/30d).
  Windows with zero checks render as "no data", never a fake 100%.
  p50/p95 computed over successful-check latencies only.

## Security

- **Auth**: opaque session tokens (DB-backed, 14-day TTL, revoked on
  logout), `HttpOnly`+`SameSite=Lax` cookies (`Secure` when
  `APP_ENV=production`), Argon2 password hashing, rate-limited auth and
  write endpoints, Origin checks on state-changing requests. No bearer
  tokens, nothing in `localStorage`.
- **Tenancy**: every query is scoped by `user_id` from the session — never
  from request input. Cross-tenant access returns 404.
- **SSRF**: URL validation rejects non-public hosts; a validating DNS
  resolver checks *every* resolved address at connect time (rebinding
  safe); IP literals in any encoding are checked before connect; every
  redirect hop is revalidated; scheme is http/https only; dangerous ports
  are blocked; redirects capped (3), body capped (256 KiB); no env proxies;
  raw network errors never reach the client. `CHECK_ALLOW_PRIVATE_NETWORKS`
  exists **only** for tests.
- **Public pages**: the `/s/<slug>` projection contains name, state, uptime,
  and incident history — never target URLs, account data, or config.

## Notifications (V2)

Email (SMTP) and Slack-webhook channels with token verification: the token
is *delivered to the target itself* (email body / Slack post) and echoed
back via `POST /notification-channels/{id}/verify`. Incident open/resolve
fan-out creates `notification_deliveries` rows; the worker sends them with
bounded retries and surfaces per-delivery status/last_error. Deliveries are
deduplicated per (incident, channel, event).

## Trade-offs & limitations

- **Queue over cron-per-monitor**: a Redis queue + worker pool decouples
  scheduling from execution, survives process restarts, gives job-level
  dedup/retries for free, and lets workers scale independently of monitor
  count. Per-monitor cron can't express any of that cleanly.
- **Polling floor**: 30s intervals mean up-to-60s detection latency. True
  push (synthetic agents) would be faster but is a different product.
- **Single region**: checks originate from one location. A "down" result can
  reflect a regional network blip — mitigated by the 2-failure rule, but not
  eliminated. Multi-region checks are the obvious next step before claiming
  global availability.
- **Retention**: `check_results` is append-only and grows linearly
  (~2.9M rows/monitor/year at 30s). Indexed queries handle current scale;
  the plan is rollups (per-minute aggregates past 30d, per-hour past 1y) in
  a partitioned table once volume demands it.
- **No WebSockets**: the dashboard polls for state. Fine at this scope;
  SSE is the cheap upgrade when live-fresh matters.
- **SQLite-incompatible by design**: JSON columns, `ON CONFLICT`, and
  advisory-lock semantics target Postgres deliberately.

## Deployment

See [`docs/DEPLOY.md`](docs/DEPLOY.md) for the Vercel + Render + managed
Postgres/Redis procedure and [`docs/OPERATIONS.md`](docs/OPERATIONS.md) for
the incident runbook (stuck queue, dead worker, DB/Redis outages,
backup/restore).

## Repo layout

```
backend/          FastAPI app, alembic migrations, pytest suite
  app/routers/    HTTP surface (auth, monitors, incidents, status-page,
                  notifications, public, health)
  app/services/   checker, ssrf, incidents, stats, notifications, ratelimit
  app/scheduler.py  enqueue due checks   app/worker.py  arq worker
frontend/         Next.js 14 app (dashboard, monitor detail, incidents,
                  status-page editor, public /s/[slug], settings)
docs/             deployment + operations runbooks
docker-compose.yml  full local stack
.github/workflows/ci.yml
```
