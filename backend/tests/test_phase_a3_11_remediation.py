"""
Phase A.3.11 — Targeted Regression Tests for A310-01 (DNS Rebinding TOCTOU) & A310-03 (Historical Signal Leakage).

Tests real production functions:
- `backend.security.url_validator.validate_and_resolve_outbound_url`
- `backend.security.url_validator.safe_fetch_get` & `safe_fetch_get_sync`
- `backend.security.url_validator.create_pinned_transport` & `create_pinned_sync_transport`
- `backend.intelligence.signal_detector.detect_pain_points_and_buying_signals`
- `backend.intelligence.service.LeadIntelligenceService.enrich_target`
"""
import ipaddress
from dataclasses import dataclass
from typing import Dict, List
from unittest.mock import patch

import httpx
import pytest

from backend.dispatch_tracker import DispatchTracker
from backend.intelligence.service import LeadIntelligenceService
from backend.main import DRAFT_REGISTRY
from backend.security.url_validator import (
    SSRFSecurityError,
    create_pinned_sync_transport,
    create_pinned_transport,
    safe_fetch_get,
    safe_fetch_get_sync,
    validate_and_resolve_outbound_url,
)


@dataclass
class _MockResponse:
    url: str
    status_code: int
    text: str
    headers: Dict[str, str]

    @property
    def content(self) -> bytes:
        return self.text.encode("utf-8")


def _make_mock_fetcher(page_map: Dict[str, _MockResponse]):
    async def _fetch(url: str, headers=None, timeout=6.0, max_redirects=5, max_bytes=None):
        return page_map.get(url.rstrip("/")) or page_map.get(url) or _MockResponse(url, 404, "Not Found", {})
    return _fetch


def _allow_all_robots(_url: str):
    return True, "Permitted"


@pytest.fixture
def isolated_a311_db(tmp_path, monkeypatch):
    db_file = tmp_path / "a311_test.db"
    tracker = DispatchTracker(db_path=str(db_file))
    DRAFT_REGISTRY.clear()
    monkeypatch.setattr("backend.dispatch_tracker.global_dispatch_tracker", tracker)
    monkeypatch.setattr("backend.main.global_dispatch_tracker", tracker)
    return str(db_file), tracker


# ============================================================================
# TASK 1 (A310-01) — Unified Single-Lookup DNS Validation & Pinning (Async + Sync)
# ============================================================================

class _CapturingAsyncTransport(httpx.AsyncBaseTransport):
    def __init__(self, pinned_ip: str, seen_hosts: List[str], seen_ips: List[str], responses=None):
        self.pinned_ip = pinned_ip
        self.seen_hosts = seen_hosts
        self.seen_ips = seen_ips
        self.responses = list(responses or [])

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.seen_hosts.append(request.url.host)
        self.seen_ips.append(self.pinned_ip)
        if self.responses:
            return self.responses.pop(0)(request)
        return httpx.Response(200, text="<html><body>Pinned OK</body></html>", request=request)


class _CapturingSyncTransport(httpx.BaseTransport):
    def __init__(self, pinned_ip: str, seen_hosts: List[str], seen_ips: List[str], responses=None):
        self.pinned_ip = pinned_ip
        self.seen_hosts = seen_hosts
        self.seen_ips = seen_ips
        self.responses = list(responses or [])

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        self.seen_hosts.append(request.url.host)
        self.seen_ips.append(self.pinned_ip)
        if self.responses:
            return self.responses.pop(0)(request)
        return httpx.Response(200, text="<html><body>Pinned Sync OK</body></html>", request=request)


@pytest.mark.anyio
@pytest.mark.parametrize("second_ip", ["127.0.0.1", "169.254.169.254"])
async def test_a310_01_async_single_lookup_prevents_second_dns_rebinding(second_ip):
    """
    Task 1.1 & 1.2 (Async):
    - Single hop with resolver returning public on call #1 and loopback/metadata on call #2:
      second lookup NEVER occurs (dns_calls == 1) and ONLY the validated public IP is pinned!
    - Redirect hop where hop #2 resolves to loopback/metadata: request FAILS with SSRFSecurityError
      and prohibited IP is NEVER pinned!
    """
    dns_calls = {"n": 0}
    seen_hosts: List[str] = []
    seen_ips: List[str] = []

    def rebinding_resolver(_host: str):
        dns_calls["n"] += 1
        if dns_calls["n"] == 1:
            return [ipaddress.ip_address("93.184.216.34")]
        return [ipaddress.ip_address(second_ip)]

    def fake_create_pinned(pinned_ip: str, verify: bool = True):
        assert verify is True
        return _CapturingAsyncTransport(pinned_ip, seen_hosts, seen_ips)

    with patch("backend.security.url_validator.create_pinned_transport", side_effect=fake_create_pinned):
        resp = await safe_fetch_get("https://public-rebind.example/page", custom_dns_resolver=rebinding_resolver)

    assert resp.status_code == 200
    assert dns_calls["n"] == 1  # Second DNS lookup NEVER occurred!
    assert seen_ips == ["93.184.216.34"]
    assert seen_hosts == ["public-rebind.example"]  # Original Host / TLS SNI hostname preserved!

    # Now verify 2-hop redirect where hop 2 rebinds to loopback/metadata FAILS closed!
    dns_calls_redir = {"n": 0}
    pinned_redir_ips: List[str] = []

    def redir_rebind_resolver(_host: str):
        dns_calls_redir["n"] += 1
        if dns_calls_redir["n"] == 1:
            return [ipaddress.ip_address("93.184.216.34")]
        return [ipaddress.ip_address(second_ip)]

    def redir_create_pinned(pinned_ip: str, verify: bool = True):
        pinned_redir_ips.append(pinned_ip)
        return _CapturingAsyncTransport(
            pinned_ip,
            [],
            [],
            responses=[lambda req: httpx.Response(302, headers={"Location": "https://hop2-rebind.example/secret"}, request=req)],
        )

    with patch("backend.security.url_validator.create_pinned_transport", side_effect=redir_create_pinned):
        with pytest.raises(SSRFSecurityError):
            await safe_fetch_get("https://hop1.example/start", custom_dns_resolver=redir_rebind_resolver)

    assert dns_calls_redir["n"] == 2  # Exactly 1 lookup per hop; hop 2 blocked before pinning!
    assert second_ip not in pinned_redir_ips


@pytest.mark.parametrize("second_ip", ["127.0.0.1", "169.254.169.254"])
def test_a310_01_sync_single_lookup_prevents_second_dns_rebinding(second_ip):
    """Task 1.1, 1.2 & 1.7 (Sync): Identical single-lookup invariant in safe_fetch_get_sync()."""
    dns_calls = {"n": 0}
    seen_hosts: List[str] = []
    seen_ips: List[str] = []

    def rebinding_resolver(_host: str):
        dns_calls["n"] += 1
        if dns_calls["n"] == 1:
            return [ipaddress.ip_address("93.184.216.34")]
        return [ipaddress.ip_address(second_ip)]

    def fake_create_sync(pinned_ip: str, verify: bool = True):
        assert verify is True
        return _CapturingSyncTransport(pinned_ip, seen_hosts, seen_ips)

    with patch("backend.security.url_validator.create_pinned_sync_transport", side_effect=fake_create_sync):
        resp = safe_fetch_get_sync("https://sync-rebind.example/page", custom_dns_resolver=rebinding_resolver)

    assert resp.status_code == 200
    assert dns_calls["n"] == 1  # Second DNS lookup NEVER occurred!
    assert seen_ips == ["93.184.216.34"]
    assert seen_hosts == ["sync-rebind.example"]

    # Redirect hop 2 resolving to prohibited IP fails closed
    dns_calls_redir = {"n": 0}
    pinned_redir_ips: List[str] = []

    def redir_rebind_resolver(_host: str):
        dns_calls_redir["n"] += 1
        if dns_calls_redir["n"] == 1:
            return [ipaddress.ip_address("93.184.216.34")]
        return [ipaddress.ip_address(second_ip)]

    def redir_create_sync(pinned_ip: str, verify: bool = True):
        pinned_redir_ips.append(pinned_ip)
        return _CapturingSyncTransport(
            pinned_ip,
            [],
            [],
            responses=[lambda req: httpx.Response(302, headers={"Location": "https://hop2-sync.example/secret"}, request=req)],
        )

    with patch("backend.security.url_validator.create_pinned_sync_transport", side_effect=redir_create_sync):
        with pytest.raises(SSRFSecurityError):
            safe_fetch_get_sync("https://hop1-sync.example/start", custom_dns_resolver=redir_rebind_resolver)

    assert dns_calls_redir["n"] == 2
    assert second_ip not in pinned_redir_ips


@pytest.mark.anyio
async def test_a310_01_prohibited_ipv4_ipv6_empty_dns_errors_and_direct_pin_guards():
    """Task 1.3, 1.4, 1.5, 1.6, 1.7: IPv4/IPv6 prohibited, empty/error DNS fail closed, direct transport guard."""
    # Direct transport creation refuses prohibited IPs
    for bad_ip in ("127.0.0.1", "169.254.169.254", "10.0.0.1", "::1", "fe80::1", "::ffff:127.0.0.1"):
        with pytest.raises(SSRFSecurityError):
            create_pinned_transport(bad_ip)
        with pytest.raises(SSRFSecurityError):
            create_pinned_sync_transport(bad_ip)

    # Empty DNS answer fails closed (both async & sync)
    empty_dns = lambda _h: []
    with pytest.raises(SSRFSecurityError):
        await safe_fetch_get("https://empty-dns.example", custom_dns_resolver=empty_dns)
    with pytest.raises(SSRFSecurityError):
        safe_fetch_get_sync("https://empty-dns.example", custom_dns_resolver=empty_dns)

    # DNS exception fails closed (both async & sync)
    def broken_dns(_h):
        raise OSError("DNS lookup timed out")

    with pytest.raises(SSRFSecurityError):
        await safe_fetch_get("https://broken-dns.example", custom_dns_resolver=broken_dns)
    with pytest.raises(SSRFSecurityError):
        safe_fetch_get_sync("https://broken-dns.example", custom_dns_resolver=broken_dns)

    # Mixed public + IPv6 link-local rejected on single lookup
    mixed_calls = {"n": 0}

    def mixed_v6(_h):
        mixed_calls["n"] += 1
        return [ipaddress.ip_address("2606:4700:4700::1111"), ipaddress.ip_address("fe80::1")]

    ok, _u, ips, _err = validate_and_resolve_outbound_url("https://mixed-v6.example", custom_dns_resolver=mixed_v6)
    assert ok is False and ips == [] and mixed_calls["n"] == 1

    # Valid public IPv6 returns validated IP in a single lookup
    ok_pub, _u2, pub_ips, _e2 = validate_and_resolve_outbound_url(
        "https://pub-v6.example",
        custom_dns_resolver=lambda _h: [ipaddress.ip_address("2606:4700:4700::1111")],
    )
    assert ok_pub is True and [str(x) for x in pub_ips] == ["2606:4700:4700::1111"]

    # Transport preserves verify=True and pins backend IP
    t_async = create_pinned_transport("93.184.216.34", verify=True)
    assert t_async._pool._network_backend.pinned_ip == "93.184.216.34"
    t_sync = create_pinned_sync_transport("93.184.216.34", verify=True)
    assert t_sync._pool._network_backend.pinned_ip == "93.184.216.34"


# ============================================================================
# TASK 3 (A310-03) — Historical Funding/Hiring Signal Isolation & Footer Exclusion
# ============================================================================

@pytest.mark.anyio
async def test_a310_03_all_six_historical_and_footer_signal_scenarios(isolated_a311_db):
    db_path, _ = isolated_a311_db
    svc = LeadIntelligenceService()

    # 1. Historical funding sentence + 2026 footer -> strictly historical (0 current pts)
    u1 = "https://hist-funding-2026-footer.com"
    # 2. Current funding sentence + 2026 footer -> current
    u2 = "https://curr-funding-2026-footer.com"
    # 3. Historical hiring statement + 2026 footer -> strictly historical (0 current pts)
    u3 = "https://hist-hiring-2026-footer.com"
    # 4. Undated signal -> remains undated (0 current pts)
    u4 = "https://undated-only.com"
    # 5. Footer-only funding language -> creates ZERO buying signals
    u5 = "https://footer-only-funding.com"
    # 6. Historical funding + separate current expansion & hiring on same page -> both cleanly separated!
    u6 = "https://mixed-hist-and-curr.com"

    fetcher = _make_mock_fetcher({
        u1: _MockResponse(
            u1, 200,
            "<html><head><title>CompactCo Inc.</title></head><body>"
            "<p>In 2019 we raised $5M Series A.</p>"
            "<footer>© 2026 CompactCo Inc.</footer></body></html>",
            {},
        ),
        u2: _MockResponse(
            u2, 200,
            "<html><head><title>FreshFund Inc.</title></head><body>"
            "<time datetime='2026-09-10'>Sept 10, 2026</time>"
            "<p>In 2026 we raised $14M Series A to expand engineering.</p>"
            "<footer>© 2026 FreshFund Inc.</footer></body></html>",
            {},
        ),
        u3: _MockResponse(
            u3, 200,
            "<html><head><title>OldHire Inc.</title></head><body>"
            "<p>In 2020 we had open positions for Senior AI Engineer.</p>"
            "<footer>© 2026 OldHire Inc.</footer></body></html>",
            {},
        ),
        u4: _MockResponse(
            u4, 200,
            "<html><head><title>UndatedCo Inc.</title></head><body>"
            "<p>We raised $8M Series A and we are hiring Senior AI Engineer.</p>"
            "</body></html>",
            {},
        ),
        u5: _MockResponse(
            u5, 200,
            "<html><head><title>FooterOnly Inc.</title></head><body>"
            "<h1>FooterOnly Industrial Components</h1><p>Precision valves in Austin TX 78701.</p>"
            "<footer>© 2026 FooterOnly Inc. · Raised $20M Series B in 2026 · We are hiring Senior AI Engineer</footer>"
            "</body></html>",
            {},
        ),
        u6: _MockResponse(
            u6, 200,
            "<html><head><title>MixedTimeline Inc.</title></head><body>"
            "<p>In 2019 we raised $5M Series A.</p>"
            "<p>In 2026 we opened a new office in Berlin and we are hiring Senior AI Engineer.</p>"
            "<footer>© 2026 MixedTimeline Inc.</footer></body></html>",
            {},
        ),
    })

    with patch("backend.intelligence.page_collector.validate_outbound_url", side_effect=lambda u: (True, u, "")):
        r1 = await svc.enrich_target(website_url=u1, db_path=db_path, fetch_fn=fetcher, robots_fn=_allow_all_robots, pacing_seconds=0.0)
        r2 = await svc.enrich_target(website_url=u2, db_path=db_path, fetch_fn=fetcher, robots_fn=_allow_all_robots, pacing_seconds=0.0)
        r3 = await svc.enrich_target(website_url=u3, db_path=db_path, fetch_fn=fetcher, robots_fn=_allow_all_robots, pacing_seconds=0.0)
        r4 = await svc.enrich_target(website_url=u4, db_path=db_path, fetch_fn=fetcher, robots_fn=_allow_all_robots, pacing_seconds=0.0)
        r5 = await svc.enrich_target(website_url=u5, db_path=db_path, fetch_fn=fetcher, robots_fn=_allow_all_robots, pacing_seconds=0.0)
        r6 = await svc.enrich_target(website_url=u6, db_path=db_path, fetch_fn=fetcher, robots_fn=_allow_all_robots, pacing_seconds=0.0)

    def _d4_pts(rep) -> int:
        return next(d.points_awarded for d in rep.score.breakdown if d.dimension == "Buying Signals & Momentum")

    # 1. Historical funding + 2026 footer = historical
    assert r1.verified_buying_signals == []
    assert _d4_pts(r1) == 0
    assert "[HISTORICAL]" in r1.markdown_report

    # 2. Current funding + 2026 footer = current
    assert any(s.category == "expansion" and s.freshness_status == "current" for s in r2.verified_buying_signals)
    assert _d4_pts(r2) >= 5

    # 3. Historical hiring + 2026 footer = historical
    assert r3.verified_buying_signals == []
    assert _d4_pts(r3) == 0
    assert "[HISTORICAL]" in r3.markdown_report

    # 4. Undated signal remains undated
    assert r4.verified_buying_signals == []
    assert _d4_pts(r4) == 0
    assert "[UNDATED]" in r4.markdown_report

    # 5. Footer-only funding/hiring language creates ZERO buying signals (neither current nor historical!)
    assert r5.verified_buying_signals == []
    assert _d4_pts(r5) == 0
    assert "Historical / Stale / Undated Buying References" not in r5.markdown_report

    # 6. Separate current evidence on the same page remains detectable alongside historical 2019 Series A!
    curr_cats = {s.category for s in r6.verified_buying_signals}
    assert "expansion" in curr_cats and "hiring" in curr_cats
    assert all(s.freshness_status == "current" for s in r6.verified_buying_signals)
    assert _d4_pts(r6) == 12
    assert "[HISTORICAL]" in r6.markdown_report
    assert "Series A" in r6.markdown_report

