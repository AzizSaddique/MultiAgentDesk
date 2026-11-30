"""
Phase A.2.8 Hygiene & Security Remediation Regression Tests.
Verifies:
1. Production storage/dispatches.db is strictly blocked from write access during automated tests.
2. _persist_draft() and API draft creation write exclusively to the configured isolated database.
3. Importing backend.main does NOT mutate Windows global asyncio event loop policy away from Proactor.
4. SecureEgressProxy resources (listening sockets, active client connections, tasks) are ALWAYS closed
   when failures occur during async_playwright() startup, browser launch, navigation, or shutdown.
5. Playwright Chromium launches without --no-sandbox while preserving all proxy/WebRTC hardening flags.
6. FastAPI applies OWASP security headers across public, authenticated, and 401 responses.
"""
import asyncio
import hashlib
import pathlib
import socket
import sqlite3
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from backend.dispatch_tracker import DispatchTracker, get_production_db_path
from backend.main import app, _persist_draft, _resolve_draft_db_path, DRAFT_REGISTRY
from backend.models import LeadRecord, OutreachDraft, ResearchRequest
from backend.providers.playwright_scraper import PlaywrightResearchProvider
from backend.security.egress_proxy import SecureEgressProxy


# ============================================================================
# 1. Production Database Test Isolation Regression Tests
# ============================================================================

def test_production_db_direct_write_blocked_during_tests():
    """Automated tests must be blocked from opening production storage/dispatches.db for writing."""
    prod_db = get_production_db_path()

    with pytest.raises(PermissionError, match="production storage/dispatches.db"):
        sqlite3.connect(prod_db)

    with pytest.raises(RuntimeError, match="production storage/dispatches.db"):
        DispatchTracker(db_path=prod_db)


def test_persist_draft_writes_only_to_isolated_db_not_production(tmp_path, monkeypatch):
    """
    Draft persistence via _persist_draft() and /api/outreach/draft must write exclusively
    to the configured isolated SQLite database and leave production storage/dispatches.db untouched.
    """
    prod_db_path = pathlib.Path(get_production_db_path())
    assert prod_db_path.is_file(), "Expected production dispatches.db to exist for hash comparison."
    hash_before = hashlib.sha256(prod_db_path.read_bytes()).hexdigest()

    isolated_db = tmp_path / "isolated_drafts.db"
    tracker = DispatchTracker(db_path=str(isolated_db))
    monkeypatch.setattr("backend.dispatch_tracker.global_dispatch_tracker", tracker)
    monkeypatch.setattr("backend.main.global_dispatch_tracker", tracker)
    DRAFT_REGISTRY.clear()

    assert _resolve_draft_db_path() == str(isolated_db)

    draft = OutreachDraft(
        id="draft-isolation-regression-001",
        lead_id="lead-iso-001",
        company_name="Isolation Test Corp",
        recipient_name="QA Bot",
        recipient_role="Engineer",
        recipient_email="qa@isolation.test",
        has_verified_email=True,
        subject="Isolation Verification",
        body="Testing strict isolated SQLite persistence.",
        status="drafted",
        created_at="2026-11-30T00:00:00Z",
        source_url="https://isolation.test/contact",
    )
    _persist_draft(draft)

    # Also exercise full FastAPI /api/outreach/draft route
    client = TestClient(app)
    resp = client.post(
        "/api/outreach/draft",
        json={
            "leads": [
                {
                    "id": "lead-iso-api-002",
                    "company_name": "Isolated API Solar",
                    "contact_name": "Test Contact",
                    "contact_role": "CTO",
                    "email": "contact@isolatedapi.test",
                    "website": "https://isolatedapi.test",
                    "industry": "Solar Energy",
                    "location": "Lahore",
                    "source_note": "Fixture",
                    "created_at": "2026-11-30T00:00:00Z",
                    "source_url": "https://isolatedapi.test/about",
                    "description": "Isolated test solar provider.",
                    "verified_fields": ["company_name", "email"],
                    "is_live": True,
                }
            ],
            "service_offering": "Automation Engineering",
        },
    )
    assert resp.status_code == 200

    # Confirm drafts landed in isolated temp DB
    with sqlite3.connect(str(isolated_db)) as conn:
        ids = [r[0] for r in conn.execute("SELECT id FROM draft_records").fetchall()]
    assert "draft-isolation-regression-001" in ids
    assert any("lead-iso-api-002" in i for i in ids)

    # Confirm production database is byte-for-byte identical
    hash_after = hashlib.sha256(prod_db_path.read_bytes()).hexdigest()
    assert hash_after == hash_before


# ============================================================================
# 2. Windows Event Loop Hygiene Test
# ============================================================================

def test_importing_backend_main_preserves_windows_proactor_policy():
    """Importing backend.main must not switch Windows global policy to SelectorEventLoop."""
    if sys.platform == "win32":
        policy = asyncio.get_event_loop_policy()
        assert isinstance(policy, asyncio.WindowsProactorEventLoopPolicy)


# ============================================================================
# 3. SecureEgressProxy Lifecycle Leak & Cleanup Tests
# ============================================================================

def _assert_port_closed(port: int) -> None:
    """Verifies a loopback TCP port is no longer accepting connections."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(0.5)
    try:
        err = s.connect_ex(("127.0.0.1", port))
        assert err != 0, f"Expected proxy port {port} to be closed, but connect_ex returned 0"
    finally:
        s.close()


@pytest.mark.anyio
async def test_proxy_closed_when_async_playwright_entry_fails():
    """If async_playwright().__aenter__() fails, SecureEgressProxy must still stop cleanly."""
    created_proxies = []
    real_proxy_cls = SecureEgressProxy

    def _capture_proxy(*args, **kwargs):
        p = real_proxy_cls(*args, **kwargs)
        created_proxies.append(p)
        return p

    broken_cm = MagicMock()
    broken_cm.__aenter__ = AsyncMock(side_effect=RuntimeError("Simulated Playwright driver init failure"))
    broken_cm.__aexit__ = AsyncMock(return_value=False)

    provider = PlaywrightResearchProvider()
    req = ResearchRequest(
        topic="Solar",
        industry="Solar Energy",
        location="Lahore",
        urls=["https://example.com"],
        max_results=1,
    )

    with patch("backend.providers.playwright_scraper.SecureEgressProxy", side_effect=_capture_proxy), \
         patch("playwright.async_api.async_playwright", return_value=broken_cm):
        leads = await provider._execute_search(req)

    assert leads == []
    assert len(created_proxies) == 1
    proxy = created_proxies[0]
    assert proxy.is_running is False
    assert proxy.server is None
    assert any(d.status == "browser_init_failed" for d in provider.last_diagnostics)


@pytest.mark.anyio
async def test_proxy_closed_when_chromium_launch_fails():
    """If p.chromium.launch() raises, SecureEgressProxy must stop and close its socket."""
    started_ports = []
    created_proxies = []
    real_proxy_cls = SecureEgressProxy

    class TrackingProxy(real_proxy_cls):
        async def start(self):
            port = await super().start()
            started_ports.append(port)
            return port

    def _capture_proxy(*args, **kwargs):
        p = TrackingProxy(*args, **kwargs)
        created_proxies.append(p)
        return p

    mock_pw = MagicMock()
    mock_pw.chromium.launch = AsyncMock(side_effect=RuntimeError("Simulated Chromium launch failure"))
    pw_cm = MagicMock()
    pw_cm.__aenter__ = AsyncMock(return_value=mock_pw)
    pw_cm.__aexit__ = AsyncMock(return_value=False)

    provider = PlaywrightResearchProvider()
    req = ResearchRequest(
        topic="Solar",
        industry="Solar Energy",
        location="Lahore",
        urls=["https://example.com"],
        max_results=1,
    )

    with patch("backend.providers.playwright_scraper.SecureEgressProxy", side_effect=_capture_proxy), \
         patch("playwright.async_api.async_playwright", return_value=pw_cm):
        leads = await provider._execute_search(req)

    assert leads == []
    assert len(started_ports) == 1
    assert created_proxies[0].is_running is False
    assert created_proxies[0].server is None
    _assert_port_closed(started_ports[0])


@pytest.mark.anyio
async def test_proxy_closed_when_page_navigation_and_shutdown_fail():
    """If page.goto() AND browser.close() fail, SecureEgressProxy must still stop and close its socket."""
    started_ports = []
    created_proxies = []
    captured_launch_kwargs = {}
    real_proxy_cls = SecureEgressProxy

    class TrackingProxy(real_proxy_cls):
        async def start(self):
            port = await super().start()
            started_ports.append(port)
            return port

    def _capture_proxy(*args, **kwargs):
        p = TrackingProxy(*args, **kwargs)
        created_proxies.append(p)
        return p

    mock_page = MagicMock()
    mock_page.route = AsyncMock()
    mock_page.goto = AsyncMock(side_effect=RuntimeError("Simulated navigation crash"))
    mock_page.close = AsyncMock()

    mock_context = MagicMock()
    mock_context.new_page = AsyncMock(return_value=mock_page)
    mock_context.close = AsyncMock(side_effect=RuntimeError("Simulated context close failure"))

    mock_browser = MagicMock()
    mock_browser.new_context = AsyncMock(return_value=mock_context)
    mock_browser.close = AsyncMock(side_effect=RuntimeError("Simulated browser close failure"))

    async def _fake_launch(**kwargs):
        captured_launch_kwargs.update(kwargs)
        return mock_browser

    mock_pw = MagicMock()
    mock_pw.chromium.launch = AsyncMock(side_effect=_fake_launch)
    pw_cm = MagicMock()
    pw_cm.__aenter__ = AsyncMock(return_value=mock_pw)
    pw_cm.__aexit__ = AsyncMock(return_value=False)

    provider = PlaywrightResearchProvider()
    req = ResearchRequest(
        topic="Solar",
        industry="Solar Energy",
        location="Lahore",
        urls=["https://example.com"],
        max_results=1,
    )

    with patch("backend.providers.playwright_scraper.SecureEgressProxy", side_effect=_capture_proxy), \
         patch("backend.providers.playwright_scraper.is_allowed_by_robots", return_value=(True, "Permitted")), \
         patch("backend.providers.playwright_scraper.validate_outbound_url", return_value=(True, "https://example.com", "")), \
         patch("playwright.async_api.async_playwright", return_value=pw_cm):
        leads = await provider._execute_search(req)

    assert leads == []
    assert len(started_ports) == 1
    assert created_proxies[0].is_running is False
    assert created_proxies[0].server is None
    _assert_port_closed(started_ports[0])

    # Also verify Chromium launch args do NOT disable sandbox and preserve proxy/WebRTC hardening
    launch_args = captured_launch_kwargs.get("args", [])
    assert "--no-sandbox" not in launch_args
    assert "--disable-webrtc" in launch_args
    assert "--proxy-bypass-list=<-loopback>" in launch_args
    assert any(a.startswith("--proxy-server=http://127.0.0.1:") for a in launch_args)


@pytest.mark.anyio
async def test_proxy_stop_closes_active_hung_client_connections():
    """Stopping SecureEgressProxy with an open idle client socket must not hang and must clear tasks."""
    proxy = SecureEgressProxy()
    port = await proxy.start()

    # Open a raw TCP client connection and hold it idle
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    await asyncio.sleep(0.05)

    try:
        await asyncio.wait_for(proxy.stop(), timeout=3.0)
        assert proxy.is_running is False
        assert proxy.server is None
        assert len(proxy._active_connections) == 0
        assert len(proxy._active_tasks) == 0
        _assert_port_closed(port)
    finally:
        try:
            writer.close()
            await writer.wait_closed()
        except Exception:
            pass


# ============================================================================
# 4. FastAPI OWASP Security Headers Verification
# ============================================================================

def test_fastapi_owasp_security_headers_present():
    """FastAPI responses must include hardened OWASP security headers across all status codes."""
    client = TestClient(app)

    # 1. Public /health
    r_health = client.get("/health")
    assert r_health.status_code == 200
    assert r_health.headers.get("X-Content-Type-Options") == "nosniff"
    assert r_health.headers.get("X-Frame-Options") == "DENY"
    assert r_health.headers.get("Referrer-Policy") == "no-referrer"
    assert r_health.headers.get("Content-Security-Policy") == "default-src 'none'; frame-ancestors 'none'"

    # 2. Authenticated /api/ endpoint
    r_api = client.get("/api/outreach/providers")
    assert r_api.status_code == 200
    assert r_api.headers.get("X-Content-Type-Options") == "nosniff"
    assert r_api.headers.get("X-Frame-Options") == "DENY"
    assert r_api.headers.get("Cache-Control") == "no-store"
    assert r_api.headers.get("Content-Security-Policy") == "default-src 'none'; frame-ancestors 'none'"

    # 3. Unauthenticated 401 response
    unauth_client = TestClient(app, headers={"X-Skip-Auth-Injection": "1"})
    r_unauth = unauth_client.get("/api/outreach/providers")
    assert r_unauth.status_code == 401
    assert r_unauth.headers.get("X-Content-Type-Options") == "nosniff"
    assert r_unauth.headers.get("X-Frame-Options") == "DENY"
    assert r_unauth.headers.get("Cache-Control") == "no-store"
