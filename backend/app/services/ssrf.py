"""SSRF defense for outbound monitor checks.

Layers, in order:
1. URL shape: http/https only, bounded length, valid host.
2. Port policy: 80, 443, or unprivileged ports (>=1024).
3. DNS: every resolved address must be globally routable. If ANY answer is
   non-public the whole resolution is rejected (no partial filtering).
   IPv4-mapped IPv6 and transition/translation prefixes (Teredo, 6to4,
   NAT64, IPv4-compatible) are rejected outright.
4. Pinning: aiohttp connects to the *resolved+validated* IP — the resolver
   runs at connection time so a DNS answer cannot be swapped between
   validation and connect (rebinding).
5. Redirects: the checker re-validates scheme/host/port/DNS for every hop.
6. No ambient proxying: the client is created with trust_env=False.

This is a best-effort boundary, not a proof. Gaps are listed in README.
"""

import asyncio
import ipaddress
import socket
from dataclasses import dataclass
from urllib.parse import urlsplit

from aiohttp.abc import AbstractResolver

ALLOWED_SCHEMES = {"http", "https"}
MAX_URL_LENGTH = 2048
# Privileged ports are off-limits except 80/443. Within the unprivileged
# range, well-known non-HTTP infrastructure ports are denied as well —
# GET-ing them is pointless for an uptime check and they are the usual
# SSRF payoff ports.
_ALLOWED_PORTS = {80, 443}
_UNPRIVILEGED_MIN = 1024
_DENIED_PORTS = {
    11211,  # memcached
    15672,  # rabbitmq mgmt
    2049,  # nfs
    2375,
    2376,  # docker
    2379,
    2380,  # etcd
    3306,  # mysql
    4222,  # nats
    5432,  # postgres
    5672,  # rabbitmq
    6379,
    6380,  # redis
    8500,  # consul
    9042,  # cassandra
    9200,
    9300,  # elasticsearch
    27017,
    27018,
    27019,  # mongo
}

# IPv6 transition/translation prefixes whose embedded IPv4 could smuggle a
# non-public destination past a naive is_global check.
_BLOCKED_IPV6_PREFIXES = (
    ipaddress.ip_network("::/96"),  # IPv4-compatible (deprecated)
    ipaddress.ip_network("64:ff9b::/96"),  # NAT64 well-known
    ipaddress.ip_network("64:ff9b:1::/48"),  # NAT64 local-use
    ipaddress.ip_network("2001::/32"),  # Teredo
    ipaddress.ip_network("2002::/16"),  # 6to4
)


class SSRFError(Exception):
    category = "ssrf_blocked"


class InvalidURLError(SSRFError):
    category = "invalid_url"


class BlockedDestinationError(SSRFError):
    category = "ssrf_blocked"


def _ip_literal(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    """Detect an IP-literal host, including single-int / hex / octal IPv4
    spellings (inet_aton forms like 2130706433 or 0x7f000001) that
    ipaddress.ip_address does not recognize but libc resolvers do."""
    try:
        return ipaddress.ip_address(host)
    except ValueError:
        pass
    try:
        packed = socket.inet_aton(host)  # accepts decimal/hex/shorthand
        return ipaddress.ip_address(packed)
    except OSError:
        return None


@dataclass(frozen=True)
class ParsedURL:
    scheme: str
    host: str
    port: int
    raw: str


def parse_and_validate_url(url: str, *, allow_private: bool = False) -> ParsedURL:
    if len(url) > MAX_URL_LENGTH:
        raise InvalidURLError("URL too long")
    try:
        parts = urlsplit(url.strip())
    except ValueError as exc:
        raise InvalidURLError(f"Malformed URL: {exc}") from exc

    scheme = parts.scheme.lower()
    if scheme not in ALLOWED_SCHEMES:
        raise InvalidURLError("Only http:// and https:// URLs are allowed")

    try:
        host = parts.hostname
        port = parts.port
    except ValueError as exc:
        raise InvalidURLError("Invalid host or port") from exc

    if not host:
        raise InvalidURLError("URL must include a host")

    if port is None:
        port = 443 if scheme == "https" else 80
    if port in _DENIED_PORTS or (port not in _ALLOWED_PORTS and port < _UNPRIVILEGED_MIN):
        raise InvalidURLError(f"Port {port} is not allowed")

    # aiohttp bypasses the resolver for IP-literal hosts — literal targets
    # must be validated HERE, before any connection is attempted.
    ip = _ip_literal(host)
    if ip is not None and not allow_private and not is_public_ip(ip):
        raise BlockedDestinationError(f"{host} is not a public address")

    return ParsedURL(scheme=scheme, host=host, port=port, raw=url)


def is_public_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return is_public_ip(ip.ipv4_mapped)
        for net in _BLOCKED_IPV6_PREFIXES:
            if ip in net:
                return False
    return ip.is_global and not ip.is_unspecified and not ip.is_multicast


async def resolve_addresses(host: str, port: int, family: int = socket.AF_INET):
    """Module-level DNS seam (tests patch this). Returns getaddrinfo infos."""
    loop = asyncio.get_running_loop()
    return await loop.getaddrinfo(host, port, family=family, type=socket.SOCK_STREAM)


class ValidatingResolver(AbstractResolver):
    """aiohttp resolver that rejects any resolution containing a non-public
    address. aiohttp connects to the IPs returned here, so validation and
    connection are bound together (anti-rebinding).

    `allow_private` exists only for tests; production code must use False.
    """

    def __init__(self, allow_private: bool = False) -> None:
        self._allow_private = allow_private

    async def resolve(self, host: str, port: int = 0, family: int = socket.AF_INET):
        infos = await resolve_addresses(host, port, family)
        if not infos:
            raise OSError(f"DNS resolution returned no addresses for {host}")

        results = []
        seen: set[str] = set()
        for info in infos:
            sockaddr = info[4]
            try:
                ip = ipaddress.ip_address(sockaddr[0])
            except ValueError:
                continue
            if not self._allow_private and not is_public_ip(ip):
                # Any non-public answer poisons the whole resolution.
                raise SSRFError(f"DNS for {host} resolved to non-public address {ip}")
            if str(ip) in seen:
                continue
            seen.add(str(ip))
            results.append(
                {
                    "hostname": host,
                    "host": str(ip),
                    "port": port,
                    "family": info[0],
                    "proto": info[1],
                    "flags": info[2],
                }
            )
        if not results:
            raise OSError(f"DNS resolution returned no addresses for {host}")
        return results

    async def close(self) -> None:
        return None
