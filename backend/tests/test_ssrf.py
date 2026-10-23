import ipaddress
import socket

import pytest

from app.services import ssrf
from app.services.ssrf import (
    InvalidURLError,
    SSRFError,
    ValidatingResolver,
    is_public_ip,
    parse_and_validate_url,
)


def _infos(*ips: str, port: int = 80):
    return [(socket.AF_INET if "." in ip else socket.AF_INET6, socket.SOCK_STREAM, 6, "", (ip, port)) for ip in ips]


def _patch_resolve(monkeypatch, *ips: str):
    async def fake(*a, **k):
        return _infos(*ips)

    monkeypatch.setattr(ssrf, "resolve_addresses", fake)


# ---------- URL shape ----------


@pytest.mark.parametrize(
    "url",
    [
        "ftp://example.com",
        "file:///etc/passwd",
        "gopher://x.internal/",
        "javascript:alert(1)",
        "http://",
        "notaurl",
    ],
)
def test_rejects_bad_schemes_and_shapes(url):
    with pytest.raises(InvalidURLError):
        parse_and_validate_url(url)


@pytest.mark.parametrize("port_url", ["http://example.com:22/", "http://example.com:6379/", "https://example.com:25/"])
def test_rejects_privileged_ports(port_url):
    with pytest.raises(InvalidURLError):
        parse_and_validate_url(port_url)


@pytest.mark.parametrize(
    "url,port",
    [
        ("https://example.com/health", 443),
        ("http://example.com", 80),
        ("http://example.com:8080/api", 8080),
        ("https://example.com:8443", 8443),
    ],
)
def test_accepts_normal_targets(url, port):
    p = parse_and_validate_url(url)
    assert p.port == port
    assert p.host == "example.com"


# ---------- IP classification ----------


@pytest.mark.parametrize(
    "ip",
    [
        "127.0.0.1",
        "10.0.0.1",
        "172.16.5.4",
        "192.168.1.1",
        "169.254.169.254",  # cloud metadata
        "0.0.0.0",
        "224.0.0.1",
        "100.64.1.1",
        "192.0.2.1",
        "198.51.100.7",
        "203.0.113.9",
        "::1",
        "fe80::1",
        "fc00::1",
        "ff02::1",
        "::ffff:127.0.0.1",  # v4-mapped loopback
        "::ffff:10.0.0.1",
        "2001:db8::1",  # documentation range
        "2001:0:4136:e378:8000:63bf:3fff:fdd2",  # Teredo
        "2002:7f00:1::1",  # 6to4 of 127.0.0.1
        "64:ff9b::7f00:1",  # NAT64 of 127.0.0.1
    ],
)
def test_non_public_ips_blocked(ip):
    assert not is_public_ip(ipaddress.ip_address(ip))


@pytest.mark.parametrize("ip", ["8.8.8.8", "1.1.1.1", "93.184.216.34", "2606:4700:4700::1111"])
def test_public_ips_allowed(ip):
    assert is_public_ip(ipaddress.ip_address(ip))


# ---------- Resolver ----------


async def test_resolver_blocks_private(monkeypatch):
    _patch_resolve(monkeypatch, "10.1.2.3")
    with pytest.raises(SSRFError):
        await ValidatingResolver().resolve("internal.evil", 443)


async def test_resolver_blocks_mixed_answers(monkeypatch):
    """If ANY answer is non-public the whole resolution is rejected —
    prevents allowlist-filter bypasses."""
    _patch_resolve(monkeypatch, "8.8.8.8", "192.168.0.5")
    with pytest.raises(SSRFError):
        await ValidatingResolver().resolve("evil.test", 443)


async def test_resolver_allows_public(monkeypatch):
    _patch_resolve(monkeypatch, "93.184.216.34")
    out = await ValidatingResolver().resolve("example.com", 443)
    assert out[0]["host"] == "93.184.216.34"


async def test_resolver_allow_private_flag(monkeypatch):
    _patch_resolve(monkeypatch, "127.0.0.1")
    out = await ValidatingResolver(allow_private=True).resolve("localhost", 80)
    assert out[0]["host"] == "127.0.0.1"


# ---------- Checker-level ----------


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/",
        "http://[::1]/",
        "http://169.254.169.254/latest/meta-data",
        "http://10.0.0.4:8080/",
        "http://2130706433/",  # decimal encoding of 127.0.0.1
        "http://0x7f000001/",  # hex encoding
    ],
)
async def test_perform_check_blocks_private_targets(url):
    from app.services.checker import perform_check

    outcome = await perform_check(url, allow_private_networks=False)
    assert not outcome.success
    assert outcome.error_category in {"ssrf_blocked", "dns"}
