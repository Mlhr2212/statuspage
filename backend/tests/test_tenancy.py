"""Cross-tenant isolation: every read/write must be owner-scoped."""

from httpx import AsyncClient


async def _signup(client: AsyncClient, email: str):
    r = await client.post("/auth/signup", json={"email": email, "password": "password-long-enough"})
    assert r.status_code == 201


async def _make_monitor(client: AsyncClient) -> str:
    r = await client.post(
        "/monitors",
        json={
            "name": "svc",
            "url": "https://example.com/health",
            "interval_seconds": 60,
            "timeout_seconds": 10,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def test_cannot_read_foreign_monitor(client, client_factory):
    await _signup(client, "a@example.com")
    mid = await _make_monitor(client)

    other = await client_factory()
    await _signup(other, "b@example.com")

    for method, url in [
        ("GET", f"/monitors/{mid}"),
        ("GET", f"/monitors/{mid}/stats"),
        ("GET", f"/monitors/{mid}/checks"),
        ("GET", f"/monitors/{mid}/latency"),
    ]:
        r = await other.request(method, url)
        assert r.status_code == 404, f"{method} {url} → {r.status_code}"

    # writes against foreign monitor
    assert (await other.patch(f"/monitors/{mid}", json={"name": "hijack"})).status_code == 404
    assert (await other.post(f"/monitors/{mid}/pause")).status_code == 404
    assert (await other.delete(f"/monitors/{mid}")).status_code == 404


async def test_monitor_list_scoped(client, client_factory):
    await _signup(client, "a@example.com")
    await _make_monitor(client)

    other = await client_factory()
    await _signup(other, "b@example.com")
    r = await other.get("/monitors")
    assert r.status_code == 200
    assert r.json() == []


async def test_status_page_monitor_selection_rejects_foreign(client, client_factory):
    await _signup(client, "a@example.com")
    foreign_id = await _make_monitor(client)

    other = await client_factory()
    await _signup(other, "b@example.com")
    r = await other.put(
        "/status-page",
        json={
            "slug": "b-status",
            "title": "B Status",
            "monitor_ids": [foreign_id],
        },
    )
    assert r.status_code == 422


async def test_incidents_scoped(client, client_factory):
    await _signup(client, "a@example.com")
    other = await client_factory()
    await _signup(other, "b@example.com")
    r = await other.get("/incidents")
    assert r.status_code == 200
    assert r.json() == []
