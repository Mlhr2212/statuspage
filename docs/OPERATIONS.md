# Operations runbook

## Symptom: checks stop flowing (stuck queue)

All monitors stuck `pending`/`up` with `last_checked_at` aging out.

1. **Scheduler alive?** Logs should show `scheduler enqueued N due checks`
   every ~2s. If silent, restart the scheduler process.
2. **Queue depth.** `redis-cli LLEN arq:queue` (default queue name from
   arq). Growing = workers can't keep up or are dead; zero = scheduler
   isn't enqueueing.
3. **Worker alive?** arq logs job lines per check. If the worker crashed,
   queued jobs persist in Redis — restarting drains the backlog; dedup keys
   prevent double-recording.
4. **Backlog drain.** Workers process FIFO; a large backlog delays checks
   but loses nothing. `next_due_at` is always the *scheduled* slot, so
   results remain correctly attributed even when late.

## Symptom: worker running but all checks erroring

- `dns`/`connect` error categories on every monitor → worker egress
  problem (DNS, firewall, proxy env). `trust_env=False` means the worker
  ignores `HTTP_PROXY` — that's intentional.
- `ssl` errors fleet-wide → system CA bundle or clock skew.
- Single-monitor errors are usually the target's problem — the product's
  job is to report them, not suppress them.

## Symptom: API down, everything else fine

Scheduler and worker are separate processes — checks continue; dashboards
stale until the API returns. `/readyz` returning 503 means DB or Redis is
unreachable from the API (see below), not that the process is dead.

## Postgres outage

- API returns 503 on `/readyz`; requests that touch the DB 500.
- Scheduler keeps ticking but enqueues fail (DB read for due monitors) —
  it logs and retries each tick; nothing is lost because `next_due_at`
  persists in Postgres itself.
- Worker can still execute queued checks but can't record results —
  deliveries pile up in Redis. On recovery, backlog drains and results are
  recorded against their *scheduled* slots. Slightly stale attribution is
  deliberate — gaps never fabricate "down" incidents.
- Restore: Postgres PITR / latest snapshot + replay WAL. After restore,
  run `alembic upgrade head` before starting services (schema-first).

## Redis outage

- Scheduler can't enqueue (logs errors, retries per tick).
- Workers idle — no jobs exist. Nothing is computed or lost durably:
  `next_due_at` in Postgres is the source of truth, and due slots
  re-enqueue on the first tick after Redis returns.
- Missed slots are skipped forward — the system does not backfill a wall
  of stale checks; gaps render as "no data", which is the honest answer.

## Session/auth issues

- Mass logout: sessions are DB rows — check the `sessions` table and
  `SESSION_TTL_DAYS`. Expired rows are pruned on access.
- 403 on writes with valid session → Origin header mismatch;
  `ALLOWED_ORIGINS` must match the browser-facing origin exactly.

## Backup / restore

- **Backup**: `pg_dump` the database nightly (or managed snapshots). Redis
  is *not* authoritative — its loss costs in-flight jobs only, which the
  scheduler re-derives from `next_due_at`.
- **Restore**: restore Postgres → `alembic upgrade head` → start API →
  start scheduler → start workers → flush Redis if it holds stale queue
  state (`FLUSHDB` is safe; dedup keys rebuild).

## Verifying health

```
GET /readyz                     → 200 when DB+Redis reachable
GET /healthz                    → liveness only
scheduler logs                  → enqueue lines every tick
worker logs                     → arq job lines per check
monitors.last_checked_at        → freshest truth in the product itself
```
