from unittest.mock import AsyncMock, patch

from conftest import signup_and_login
from sqlalchemy import select

from app.models import NotificationChannel


async def test_create_channel_triggers_verification_send(client, db):
    await signup_and_login(client, "n@example.com")
    with patch("app.routers.notifications.send_verification", new=AsyncMock()) as send:
        r = await client.post("/notification-channels", json={"type": "email", "target": "me@example.com"})
    assert r.status_code == 201, r.text
    assert r.json()["verified"] is False
    send.assert_awaited_once()


async def test_create_channel_survives_send_failure(client):
    """A failed verification delivery must not fail channel creation."""
    await signup_and_login(client, "n2@example.com")
    with patch(
        "app.routers.notifications.send_verification",
        new=AsyncMock(side_effect=RuntimeError("SMTP down")),
    ):
        r = await client.post("/notification-channels", json={"type": "email", "target": "me@example.com"})
    assert r.status_code == 201
    assert r.json()["verified"] is False


async def test_verify_with_token_and_wrong_token_rejected(client, db):
    await signup_and_login(client, "n3@example.com")
    with patch("app.routers.notifications.send_verification", new=AsyncMock()):
        r = await client.post("/notification-channels", json={"type": "email", "target": "me@example.com"})
    cid = r.json()["id"]
    ch = (await db.execute(select(NotificationChannel).where(NotificationChannel.id == cid))).scalar_one()

    bad = await client.post(f"/notification-channels/{cid}/verify?token=wrong")
    assert bad.status_code == 403

    ok = await client.post(f"/notification-channels/{cid}/verify?token={ch.verify_token}")
    assert ok.status_code == 200
    assert ok.json()["verified"] is True


async def test_resend_verification_endpoint(client, db):
    await signup_and_login(client, "n4@example.com")
    with patch("app.routers.notifications.send_verification", new=AsyncMock()) as send:
        r = await client.post("/notification-channels", json={"type": "email", "target": "me@example.com"})
        cid = r.json()["id"]
        r2 = await client.post(f"/notification-channels/{cid}/resend-verification")
        assert r2.status_code == 200
        assert send.await_count == 2


async def test_resend_verification_502_when_delivery_fails(client):
    await signup_and_login(client, "n5@example.com")
    with patch(
        "app.routers.notifications.send_verification",
        new=AsyncMock(side_effect=RuntimeError("SMTP down")),
    ):
        r = await client.post("/notification-channels", json={"type": "email", "target": "me@example.com"})
        cid = r.json()["id"]
        r2 = await client.post(f"/notification-channels/{cid}/resend-verification")
    assert r2.status_code == 502


async def test_send_verification_email_contains_token(db):
    """Email delivery actually puts the token in the message."""
    from app.models import User
    from app.security import hash_password
    from app.services.notifications import send_verification

    user = User(email="v@example.com", name="v", password_hash=hash_password("password-long-enough"))
    db.add(user)
    await db.commit()
    ch = NotificationChannel(user_id=user.id, type="email", target="dest@example.com", verify_token="tok123")
    db.add(ch)
    await db.commit()

    from app.config import get_settings

    get_settings().smtp_host = "smtp.test"
    captured = {}

    async def fake_send(msg, **kwargs):
        captured["msg"] = msg

    with patch("app.services.notifications.aiosmtplib.send", new=fake_send):
        await send_verification(None, ch)

    assert captured["msg"]["To"] == "dest@example.com"
    assert "tok123" in captured["msg"].get_content()
