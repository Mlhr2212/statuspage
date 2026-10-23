"""Monitor CRUD validation + lifecycle semantics over the API."""

from datetime import UTC

from sqlalchemy import select

from app.models import Incident, Monitor


async def _signup(client, email="o@example.com"):
    r = await client.post("/auth/signup", json={"email": email, "password": "password-long-enough"})
    assert r.status_code == 201


async def test_create_validation(client):
    await _signup(client)
    base = {"name": "x", "url": "https://example.com/", "interval_seconds": 60, "timeout_seconds": 10}

    bad_interval = {**base, "interval_seconds": 45}
    assert (await client.post("/monitors", json=bad_interval)).status_code == 422

    bad_timeout = {**base, "timeout_seconds": 60}
    assert (await client.post("/monitors", json=bad_timeout)).status_code == 422

    timeout_eq_interval = {**base, "interval_seconds": 30, "timeout_seconds": 30}
    assert (await client.post("/monitors", json=timeout_eq_interval)).status_code == 422

    bad_scheme = {**base, "url": "ftp://example.com"}
    assert (await client.post("/monitors", json=bad_scheme)).status_code == 422

    private_port = {**base, "url": "http://example.com:22/"}
    assert (await client.post("/monitors", json=private_port)).status_code == 422

    ok = await client.post("/monitors", json=base)
    assert ok.status_code == 201, ok.text
    assert ok.json()["state"] == "pending"


async def test_update_pause_resume_delete(client, db):
    await _signup(client)
    mid = (
        await client.post(
            "/monitors",
            json={"name": "m", "url": "https://example.com/", "interval_seconds": 30, "timeout_seconds": 5},
        )
    ).json()["id"]

    r = await client.patch(f"/monitors/{mid}", json={"timeout_seconds": 29})
    assert r.status_code == 200
    r = await client.patch(f"/monitors/{mid}", json={"timeout_seconds": 30})  # == interval
    assert r.status_code == 422

    paused = await client.post(f"/monitors/{mid}/pause")
    assert paused.json()["is_paused"] is True and paused.json()["state"] == "paused"

    resumed = await client.post(f"/monitors/{mid}/resume")
    assert resumed.json()["is_paused"] is False and resumed.json()["state"] == "pending"

    assert (await client.delete(f"/monitors/{mid}")).status_code == 204
    # soft-deleted: gone from list, row remains with deleted_at
    assert all(m["id"] != mid for m in (await client.get("/monitors")).json())
    row = (await db.execute(select(Monitor).where(Monitor.id == mid))).scalar_one()
    assert row.deleted_at is not None
    assert (await client.get(f"/monitors/{mid}")).status_code == 404


async def test_delete_resolves_open_incident(client, db):
    from datetime import datetime, timedelta

    from app.services.checker import CheckOutcome
    from app.services.incidents import record_check_result

    await _signup(client)
    mid = (
        await client.post(
            "/monitors",
            json={"name": "m", "url": "https://example.com/", "interval_seconds": 30, "timeout_seconds": 5},
        )
    ).json()["id"]
    monitor = (await db.execute(select(Monitor).where(Monitor.id == mid))).scalar_one()
    fail = CheckOutcome(success=False, http_status=500, latency_ms=1, error_category="http_status", message="500")
    base = datetime.now(UTC)
    await record_check_result(db, monitor, base, fail)
    await record_check_result(db, monitor, base + timedelta(seconds=30), fail)
    assert (await db.execute(select(Incident))).scalar_one().resolved_at is None

    assert (await client.delete(f"/monitors/{mid}")).status_code == 204
    assert (await db.execute(select(Incident))).scalar_one().resolved_at is not None
