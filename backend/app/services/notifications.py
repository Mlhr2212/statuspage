"""Notification senders: Slack webhooks and SMTP email.

Delivery records (status/attempts/last_error) live in
notification_deliveries; the worker handles bounded retries. Slack
targets are constrained to https://hooks.slack.com/ at channel creation
and re-checked here — webhook URLs are effectively credentials, so they
are also never logged.
"""

import logging
from email.message import EmailMessage

import aiohttp
import aiosmtplib

from app.config import get_settings
from app.models import Incident, Monitor, NotificationChannel

logger = logging.getLogger(__name__)

SLACK_PREFIX = "https://hooks.slack.com/"


def _incident_url(monitor: Monitor) -> str:
    base = get_settings().public_base_url.rstrip("/")
    return f"{base}/dashboard/monitors/{monitor.id}"


def _text(monitor: Monitor, incident: Incident, event: str) -> str:
    when = incident.resolved_at or incident.opened_at
    if event == "resolved":
        return (
            f"RESOLVED: {monitor.name} recovered "
            f"(opened {incident.opened_at:%Y-%m-%d %H:%M UTC}, resolved {when:%H:%M UTC})"
        )
    return f"DOWN: {monitor.name} — {incident.summary} (since {incident.opened_at:%Y-%m-%d %H:%M UTC})"


async def send_verification(
    http: aiohttp.ClientSession | None,
    channel: NotificationChannel,
) -> None:
    """Deliver the channel's verify_token to the target itself.

    Email channels get the token by mail; Slack channels get a test
    webhook post containing it. Verification is proven by echoing the
    token back to POST /notification-channels/{id}/verify.
    """
    if not channel.verify_token:
        return
    if channel.type == "slack":
        if not channel.target.startswith(SLACK_PREFIX):
            raise ValueError("invalid slack webhook target")
        owns = http is None
        session = http or aiohttp.ClientSession(trust_env=False)
        payload = {
            "text": (
                "*StatusPage* — verify this alert channel by posting the "
                f"token below in your dashboard settings.\nToken: `{channel.verify_token}`"
            )
        }
        try:
            async with session.post(channel.target, json=payload, timeout=aiohttp.ClientTimeout(total=10)) as resp:
                if resp.status >= 400:
                    raise RuntimeError(f"slack webhook returned {resp.status}")
        finally:
            if owns:
                await session.close()
    elif channel.type == "email":
        settings = get_settings()
        if not settings.smtp_host:
            raise RuntimeError("SMTP is not configured")
        msg = EmailMessage()
        msg["From"] = settings.smtp_from
        msg["To"] = channel.target
        msg["Subject"] = "[StatusPage] Verify your alert channel"
        msg.set_content(
            "A StatusPage alert channel was created for this address.\n\n"
            f"Verification token: {channel.verify_token}\n\n"
            "Enter it in the notification settings page to start receiving alerts.\n"
            "If you did not request this, ignore this email.\n"
        )
        await aiosmtplib.send(
            msg,
            hostname=settings.smtp_host,
            port=settings.smtp_port,
            username=settings.smtp_user or None,
            password=settings.smtp_password or None,
            start_tls=True,
            timeout=15,
        )
    else:
        raise ValueError(f"unknown channel type {channel.type}")


async def send_delivery(
    http: aiohttp.ClientSession | None,
    channel: NotificationChannel,
    monitor: Monitor,
    incident: Incident,
    event: str,
) -> None:
    if channel.type == "slack":
        await _send_slack(http, channel, monitor, incident, event)
    elif channel.type == "email":
        await _send_email(channel, monitor, incident, event)
    else:
        raise ValueError(f"unknown channel type {channel.type}")


async def _send_slack(
    http: aiohttp.ClientSession | None,
    channel: NotificationChannel,
    monitor: Monitor,
    incident: Incident,
    event: str,
) -> None:
    if not channel.target.startswith(SLACK_PREFIX):
        raise ValueError("invalid slack webhook target")
    payload = {"text": f"*StatusPage* — {_text(monitor, incident, event)}\n<{_incident_url(monitor)}|View monitor>"}
    owns = http is None
    session = http or aiohttp.ClientSession(trust_env=False)
    try:
        async with session.post(channel.target, json=payload, timeout=aiohttp.ClientTimeout(total=10)) as resp:
            if resp.status >= 400:
                raise RuntimeError(f"slack webhook returned {resp.status}")
    finally:
        if owns:
            await session.close()


async def _send_email(channel: NotificationChannel, monitor: Monitor, incident: Incident, event: str) -> None:
    settings = get_settings()
    if not settings.smtp_host:
        raise RuntimeError("SMTP is not configured")
    msg = EmailMessage()
    msg["From"] = settings.smtp_from
    msg["To"] = channel.target
    msg["Subject"] = f"[StatusPage] {_text(monitor, incident, event)}"
    msg.set_content(f"{_text(monitor, incident, event)}\n\n{_incident_url(monitor)}\n")
    await aiosmtplib.send(
        msg,
        hostname=settings.smtp_host,
        port=settings.smtp_port,
        username=settings.smtp_user or None,
        password=settings.smtp_password or None,
        start_tls=True,
        timeout=15,
    )
