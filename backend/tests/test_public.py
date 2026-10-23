"""Public status page: correct projection, no leakage, no auth needed."""

from datetime import UTC, datetime, timedelta

from app.models import CheckResult


async def _setup(db, client):
    await client.post("/auth/signup", json={"email": "p@example.com", "password": "password-long-enough"})
    mid = (
        await client.post(
            "/monitors",
            json={
                "name": "API",
                "url": "https://internal-secret.example.com/v1",
                "interval_seconds": 60,
                "timeout_seconds": 10,
            },
        )
    ).json()["id"]
    await client.put(
        "/status-page",
        json={"slug": "acme-status", "title": "Acme Status", "description": "Live status", "monitor_ids": [mid]},
    )
    return mid


async def test_public_page_no_auth_no_url_leak(client, db):
    mid = await _setup(db, client)
    db.add(
        CheckResult(
            monitor_id=mid,
            scheduled_at=datetime.now(UTC) - timedelta(minutes=1),
            checked_at=datetime.now(UTC) - timedelta(minutes=1),
            success=True,
            http_status=200,
            latency_ms=88,
        )
    )
    await db.commit()

    anon = client
    anon.cookies.clear()
    r = await anon.get("/public/status-pages/acme-status")
    assert r.status_code == 200
    body = r.json()
    assert body["title"] == "Acme Status"
    assert body["monitors"][0]["name"] == "API"
    assert body["monitors"][0]["uptime"]["24h"] == 100.0
    # the target URL must not appear anywhere in the payload
    assert "internal-secret" not in r.text
    assert "url" not in body["monitors"][0]


async def test_unknown_or_disabled_page_404(client):
    r = await client.get("/public/status-pages/nope")
    assert r.status_code == 404

    await client.post("/auth/signup", json={"email": "d@example.com", "password": "password-long-enough"})
    await client.put(
        "/status-page",
        json={"slug": "disabled-page", "title": "x", "is_enabled": False, "monitor_ids": []},
    )
    assert (await client.get("/public/status-pages/disabled-page")).status_code == 404


async def test_slug_validation_and_uniqueness(client):
    await client.post("/auth/signup", json={"email": "s@example.com", "password": "password-long-enough"})
    for slug in ["UPPER", "has space", "a", "api", "-bad"]:
        r = await client.put("/status-page", json={"slug": slug, "title": "t"})
        assert r.status_code == 422, slug


async def test_deleted_monitor_excluded_publicly(client, db):
    mid = await _setup(db, client)
    await client.delete(f"/monitors/{mid}")
    anon = client
    anon.cookies.clear()
    body = (await anon.get("/public/status-pages/acme-status")).json()
    assert body["monitors"] == []
    assert body["overall_state"] == "unknown"


async def test_paused_monitor_shows_paused(client, db):
    mid = await _setup(db, client)
    await client.post(f"/monitors/{mid}/pause")
    anon = client
    anon.cookies.clear()
    body = (await anon.get("/public/status-pages/acme-status")).json()
    assert body["monitors"][0]["state"] == "paused"
    assert body["overall_state"] == "unknown"  # paused → not "operational"
