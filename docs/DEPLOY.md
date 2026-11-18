# Deployment

Target split: **Vercel** (frontend), **Render** (API + scheduler + worker),
managed **PostgreSQL** and **Redis** (Render or any provider).

Keep staging access-controlled until launch is explicitly authorized —
Vercel deployment protection for the frontend, and Render private services
(or a basic-auth gateway) for everything else.

## 1. Provision datastores

- Managed Postgres 16 → note the asyncpg-formatted DSN:
  `postgresql+asyncpg://user:pass@host:5432/dbname`
  (append `?ssl=require` if the provider mandates TLS)
- Managed Redis 7 → `rediss://...` URL (prefer TLS in production)

## 2. Render services — three processes, one image

Build once from `backend/Dockerfile`; run three services:

| Service | Type | Start command |
|---|---|---|
| `statuspage-api` | Web Service | `uvicorn app.main:app --host 0.0.0.0 --port $PORT` |
| `statuspage-scheduler` | Background Worker | `python -m app.scheduler` |
| `statuspage-worker` | Background Worker | `arq app.worker.WorkerSettings` |

Shared environment on all three:

```
DATABASE_URL=postgresql+asyncpg://...
REDIS_URL=rediss://...
SECRET_KEY=<long random string — generate once, share nowhere>
APP_ENV=production
```

API-only extras:

```
ALLOWED_ORIGINS=https://<your-vercel-domain>
PUBLIC_BASE_URL=https://<your-vercel-domain>
```

Migrations: run `alembic upgrade head` as a deploy step on the API service
(Render release command) — never from the scheduler/worker.

Health: set the API health-check path to `/readyz` — it verifies both
Postgres and Redis, so a half-broken deploy never routes traffic.
Scheduler and worker have no HTTP surface; watch their process status and
logs (`scheduler enqueued N due checks`, arq job lines in the worker).

SMTP (optional, for alert email):

```
SMTP_HOST=... SMTP_PORT=587 SMTP_USER=... SMTP_PASSWORD=...
SMTP_FROM=alerts@yourdomain
```

## 3. Vercel frontend

- Import the repo, root directory `frontend`
- Env: `API_INTERNAL_URL=https://<render-api-domain>`
- The `/backend/*` rewrite in `next.config` proxies API calls server-side —
  the browser stays same-origin, cookies stay first-party.
- `ALLOWED_ORIGINS` on the API must list the Vercel origin for any direct
  calls, but the proxy path means it isn't strictly required.

## 4. Smoke the deploy

1. `GET /readyz` → 200.
2. Sign up, create a monitor against a public URL, confirm `pending → up`
   within ~2 intervals.
3. Create `https://httpbin.org/status/500` at 30s — confirm `down` and an
   open incident after ~60s (two failed checks), and a resolved incident
   after deletion or the target recovering.
4. Configure a status page, visit `/s/<slug>` logged out.
5. Confirm worker/scheduler still run while the API scales: `docker` /
   Render dashboard — they are separate services by design.

## 5. Go-live checklist

- [ ] `SECRET_KEY` is a fresh random value, not committed anywhere
- [ ] `APP_ENV=production` (Secure cookies)
- [ ] `CHECK_ALLOW_PRIVATE_NETWORKS` unset/false
- [ ] Postgres + Redis require TLS; credentials rotated from dev defaults
- [ ] Vercel deployment protection OFF only when ready for public launch
- [ ] `PUBLIC_BASE_URL` matches the public frontend origin
