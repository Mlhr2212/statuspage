"""End-to-end path: signup → create monitor → scheduled check runs →
incident opens → recovers → dashboard stats → public status page."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.models import Incident, Monitor
from app.scheduler import enqueue_due
from app.services.checker import CheckOutcome
from app.services.incidents import record_check_result
from app.worker import run_check


async def test_full_flow(client, client_factory, db, check_ctx, target):
    # signup (check_ctx fixture enables allow_private for the local target)
    r = await client.post("/auth/signup", json={"email": "e2e@example.com", "password": "password-long-enough"})
    assert r.status_code == 201

    # create monitor against local target
    url = str(target.make_url("/ok"))
    mid = (
        await client.post(
            "/monitors",
            json={"name": "E2E Service", "url": url, "interval_seconds": 30, "timeout_seconds": 5},
        )
    ).json()["id"]

    # scheduler enqueues due monitor
    monitor = (await db.execute(select(Monitor).where(Monitor.id == mid))).scalar_one()
    monitor.next_due_at = datetime.now(UTC) - timedelta(seconds=1)
    await db.commit()
    assert await enqueue_due() == 1

    # worker executes the slot
    slot = monitor.next_due_at
    assert await run_check(check_ctx, mid, slot.isoformat()) == "ok"

    # dashboard shows it up with 100% uptime
    stats = (await client.get(f"/monitors/{mid}/stats")).json()
    assert stats["windows"]["24h"]["uptime_pct"] == 100.0
    assert stats["windows"]["24h"]["samples"] == 1

    # two failed checks → incident
    fail = CheckOutcome(success=False, error_category="timeout", message="Request timed out", latency_ms=5000)
    await record_check_result(db, monitor, slot + timedelta(seconds=30), fail)
    await record_check_result(db, monitor, slot + timedelta(seconds=60), fail)
    incidents = (await client.get(f"/incidents?monitor_id={mid}")).json()
    assert len(incidents) == 1 and incidents[0]["resolved_at"] is None

    # public page reflects outage without leaking URL (anonymous client)
    await client.put(
        "/status-page",
        json={"slug": "e2e-status", "title": "E2E Status", "monitor_ids": [mid]},
    )
    anon = await client_factory()
    page = (await anon.get("/public/status-pages/e2e-status")).json()
    assert page["overall_state"] == "outage"
    assert page["monitors"][0]["state"] == "down"
    assert url not in str(page)

    # recovery: two successful checks → resolved
    ok = CheckOutcome(success=True, http_status=200, latency_ms=42)
    await record_check_result(db, monitor, slot + timedelta(seconds=90), ok)
    await record_check_result(db, monitor, slot + timedelta(seconds=120), ok)
    incidents = (await client.get("/incidents")).json()
    assert incidents[0]["resolved_at"] is not None
    assert (await db.execute(select(Incident))).scalar_one().resolved_at is not None

    page = (await anon.get("/public/status-pages/e2e-status")).json()
    assert page["overall_state"] == "operational"
