"""Outbound HTTP check execution.

Errors are categorized, never raw-propagated to the UI. Internal exception
detail stays in logs; CheckOutcome.message is a short, safe description.
"""

import asyncio
import logging
import time
from dataclasses import dataclass
from urllib.parse import urljoin

import aiohttp

from app.config import get_settings
from app.services.ssrf import (
    SSRFError,
    ValidatingResolver,
    parse_and_validate_url,
)

logger = logging.getLogger(__name__)

REDIRECT_STATUSES = {301, 302, 303, 307, 308}


@dataclass
class CheckOutcome:
    success: bool
    http_status: int | None = None
    latency_ms: int | None = None
    error_category: str | None = None
    message: str = ""

    def __str__(self) -> str:
        if self.success:
            return f"{self.http_status} in {self.latency_ms}ms"
        return f"{self.error_category}: {self.message}"


def _categorize(exc: BaseException) -> str:
    if isinstance(exc, asyncio.TimeoutError | TimeoutError):
        return "timeout"
    if isinstance(exc, SSRFError):
        return exc.category
    if isinstance(exc, aiohttp.ClientConnectorCertificateError):
        return "tls"
    if isinstance(exc, aiohttp.ClientConnectorDNSError):
        return "dns"
    if isinstance(exc, aiohttp.ClientConnectorError):
        return "connection"
    if isinstance(exc, aiohttp.ClientSSLError):
        return "tls"
    if isinstance(exc, aiohttp.ClientError):
        return "http_error"
    if isinstance(exc, OSError):
        msg = str(exc).lower()
        if "name" in msg or "dns" in msg or "resolve" in msg:
            return "dns"
        return "connection"
    return "unknown"


async def perform_check(
    url: str,
    expected_status: int = 200,
    timeout_seconds: int = 10,
    *,
    allow_private_networks: bool | None = None,
    session: aiohttp.ClientSession | None = None,
) -> CheckOutcome:
    """Execute a single HTTP GET check with SSRF protection.

    Follows redirects manually so every hop is re-validated. Latency is
    measured with a monotonic clock up to the first bytes of the body.
    """
    settings = get_settings()
    allow_private = settings.check_allow_private_networks if allow_private_networks is None else allow_private_networks

    try:
        parsed = parse_and_validate_url(url, allow_private=allow_private)
    except SSRFError as exc:
        return CheckOutcome(success=False, error_category=exc.category, message=str(exc))

    owns_session = session is None
    if owns_session:
        connector = aiohttp.TCPConnector(
            resolver=ValidatingResolver(allow_private=allow_private),
            use_dns_cache=False,  # resolve fresh every check
            limit=4,
        )
        session = aiohttp.ClientSession(
            connector=connector,
            timeout=aiohttp.ClientTimeout(total=timeout_seconds + 5),
            trust_env=False,  # never honor HTTP(S)_PROXY env
            headers={"User-Agent": settings.check_user_agent},
        )
    assert session is not None  # created above when not provided

    start = time.monotonic()
    try:
        current = parsed.raw
        for _hop in range(settings.check_max_redirects + 1):
            try:
                async with session.get(
                    current,
                    timeout=aiohttp.ClientTimeout(total=timeout_seconds),
                    allow_redirects=False,
                ) as resp:
                    latency_ms = int((time.monotonic() - start) * 1000)
                    # Bound memory: read at most cap bytes then drop the body.
                    await resp.content.read(settings.check_max_response_bytes + 1)

                    if resp.status in REDIRECT_STATUSES:
                        location = resp.headers.get("Location")
                        if not location:
                            break
                        current = urljoin(current, location)
                        # Validate hop scheme/host/port; DNS re-checked by
                        # the connector resolver on the next request.
                        parse_and_validate_url(current, allow_private=allow_private)
                        continue

                    if resp.status == expected_status:
                        return CheckOutcome(success=True, http_status=resp.status, latency_ms=latency_ms)
                    return CheckOutcome(
                        success=False,
                        http_status=resp.status,
                        latency_ms=latency_ms,
                        error_category="http_status",
                        message=f"Expected HTTP {expected_status}, got {resp.status}",
                    )
            except SSRFError as exc:
                return CheckOutcome(success=False, error_category=exc.category, message=str(exc))
            except Exception as exc:  # categorized below; raw detail stays in logs
                latency_ms = int((time.monotonic() - start) * 1000)
                category = _categorize(exc)
                logger.info(
                    "check_failed",
                    extra={"event": "check_failed"},
                    exc_info=exc,
                )
                return CheckOutcome(
                    success=False,
                    latency_ms=latency_ms,
                    error_category=category,
                    message=_safe_message(category),
                )
        return CheckOutcome(
            success=False,
            latency_ms=int((time.monotonic() - start) * 1000),
            error_category="too_many_redirects",
            message=f"More than {settings.check_max_redirects} redirects",
        )
    finally:
        if owns_session:
            await session.close()


def _safe_message(category: str) -> str:
    return {
        "timeout": "Request timed out",
        "dns": "Could not resolve host",
        "tls": "TLS/certificate error",
        "connection": "Could not connect",
        "http_error": "HTTP request failed",
        "ssrf_blocked": "Destination is not allowed",
        "invalid_url": "Invalid URL",
        "unknown": "Check failed",
    }.get(category, "Check failed")
