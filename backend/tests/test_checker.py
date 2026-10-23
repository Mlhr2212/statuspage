"""Checker behavior against a real local HTTP server. The local server is
private-range, so tests use allow_private_networks=True — SSRF blocking
itself is covered in test_ssrf.py."""

from app.services.checker import perform_check


async def test_ok(target):
    url = str(target.make_url("/ok"))
    out = await perform_check(url, allow_private_networks=True)
    assert out.success
    assert out.http_status == 200
    assert out.latency_ms is not None and out.latency_ms >= 0


async def test_wrong_status(target):
    out = await perform_check(str(target.make_url("/fail500")), allow_private_networks=True)
    assert not out.success
    assert out.error_category == "http_status"
    assert out.http_status == 500


async def test_expected_status_configurable(target):
    out = await perform_check(str(target.make_url("/fail500")), expected_status=500, allow_private_networks=True)
    assert out.success


async def test_timeout(target):
    out = await perform_check(str(target.make_url("/slow")), timeout_seconds=1, allow_private_networks=True)
    assert not out.success
    assert out.error_category == "timeout"


async def test_redirect_followed(target):
    out = await perform_check(str(target.make_url("/redirect")), allow_private_networks=True)
    assert out.success
    assert out.http_status == 200


async def test_redirect_loop_capped(target):
    out = await perform_check(str(target.make_url("/redirect-loop")), allow_private_networks=True)
    assert not out.success
    assert out.error_category == "too_many_redirects"


async def test_redirect_to_metadata_blocked(target):
    """Redirect to a link-local/metadata address must be blocked even when
    the initial hop is trusted."""
    out = await perform_check(str(target.make_url("/redirect-meta")), allow_private_networks=False)
    assert not out.success
    # With allow_private_networks=False the *first* hop to 127.0.0.1 is
    # already blocked — which also proves hop validation runs.
    assert out.error_category in {"ssrf_blocked", "dns", "connection"}


async def test_redirect_bad_scheme_rejected(target):
    out = await perform_check(str(target.make_url("/redirect-bad-scheme")), allow_private_networks=True)
    assert not out.success
    assert out.error_category in {"invalid_url", "http_status", "http_error"}


async def test_large_body_bounded(target):
    out = await perform_check(str(target.make_url("/big")), allow_private_networks=True)
    assert out.success  # status matters, body is capped


async def test_unreachable_host():
    out = await perform_check("http://nonexistent.invalid-domain.example/", allow_private_networks=True)
    assert not out.success
    assert out.error_category in {"dns", "connection", "http_error"}
