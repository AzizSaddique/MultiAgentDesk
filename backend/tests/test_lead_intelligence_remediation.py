"""
Phase A.3.9 — Deterministic Adversarial & Regression Test Suite for Lead Intelligence Remediation.

Covers every P0 High-severity, P1 High-severity, and Medium-severity remediation from Phase A.3.8:
- Phase 2A: SSRF-blocked URLs (127.0.0.1, 169.254.169.254, RFC1918, IPv6, alternate IP,
            DNS rebinding, redirect to private IP, file://) -> rejected result -> ZERO DB writes.
- Phase 2B: Streaming response caps (oversized uncompressed, gzip bomb, compressed limit,
            misleading/missing/oversized Content-Length, stream closure on error & cancellation).
- Phase 2C: Legitimacy separation (website_accessible, business_presence_observed,
            legal_identity_extracted, registry_verified, legitimacy_status; hobby blog != verified).
- Phase 2D: Legal registration ID claims (extracted_unverified, explicit non-verification notice,
            0 registry verification points from regex alone).
- Phase 2E: Buying signal freshness (current vs stale vs historical vs undated; 2019 dormant site
            emits 0 current buying signals).
- Phase 3F: SQLite concurrency (6 simultaneous enrichments + 4 simultaneous same-domain enrichments,
            zero lock crashes, zero duplicate companies, bounded lock retry).
- Phase 3G: Contact extraction (ABN/ACN not parsed as phone, German umlaut executives extracted,
            San Francisco rejected as Founder, executive/employee/functional classification,
            domain MX vs syntax vs mailbox_verified=False, missing dnspython handled explicitly).
- Phase 3H: Business & competitor classification (historical agency mention != competitor;
            buyer / agency / technology_vendor / consultancy / unknown separation).
- Phase 3I: Technology detection (no prose Tailwind, no 3rd-party /developers or Authy false positives;
            first_party vs third_party_integration + confirmed vs fingerprint).
- Phase 3J: Duplicate resolution (all-pairs in 3-company group, country/legal-ID constraints,
            no silent auto-merge on unverified cross-domain registration IDs).
- Phase 4:  evidence_ids referential validation, re-enrichment evidence deduplication,
            dead schema parameter removal, contradiction detection, unreachable Tier 1 cap,
            CSV formula-injection regression, and full 9-endpoint auth + E2E API tests.
"""
import asyncio
import gzip
import ipaddress
import sqlite3
from dataclasses import dataclass
from typing import Dict, List
from unittest.mock import patch

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.dispatch_tracker import DispatchTracker
from backend.intelligence.identity_resolver import (
    extract_registrable_domain,
    find_probable_duplicates,
    resolve_or_create_company,
)
from backend.intelligence.migrations import apply_intelligence_migrations
from backend.intelligence.models import (
    CompanyEntity,
    EvidenceItem,
    ExplainableLeadScore,
    IntelligenceEnrichRequest,
    LeadSignal,
    WebsiteSnapshot,
)
from backend.intelligence.report_builder import build_lead_intelligence_report
from backend.intelligence.scoring_engine import compute_explainable_lead_score
from backend.intelligence.service import LeadIntelligenceService
from backend.intelligence.storage import persist_intelligence_bundle, run_with_sqlite_lock_retry
from backend.main import DRAFT_REGISTRY, app
from backend.models import DiscoveryPlan
from backend.security.url_validator import (
    ResponseSizeLimitError,
    SSRFSecurityError,
    safe_fetch_get,
    safe_fetch_get_sync,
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
        key = url.rstrip("/")
        if key in page_map:
            return page_map[key]
        if url in page_map:
            return page_map[url]
        return _MockResponse(url=url, status_code=404, text="Not Found", headers={})
    return _fetch


def _allow_all_robots(_url: str):
    return True, "Permitted"


@pytest.fixture
def isolated_remediation_db(tmp_path, monkeypatch):
    db_file = tmp_path / "remediation_test.db"
    tracker = DispatchTracker(db_path=str(db_file))
    DRAFT_REGISTRY.clear()
    monkeypatch.setattr("backend.dispatch_tracker.global_dispatch_tracker", tracker)
    monkeypatch.setattr("backend.main.global_dispatch_tracker", tracker)
    return str(db_file), tracker


def _assert_zero_intelligence_rows(db_path: str) -> None:
    conn = sqlite3.connect(db_path)
    apply_intelligence_migrations(conn)
    for tbl in (
        "companies",
        "company_aliases",
        "lead_evidence",
        "website_snapshots",
        "tech_stack_detections",
        "company_contacts",
        "lead_signals",
        "lead_intelligence_scores",
        "lead_intelligence_reports",
    ):
        cnt = conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
        assert cnt == 0, f"Expected 0 rows in '{tbl}' after blocked URL, found {cnt}"
    conn.close()


# ============================================================================
# Phase 2A — SSRF-Blocked URLs -> Rejected Result -> ZERO Database Writes
# ============================================================================

@pytest.mark.anyio
@pytest.mark.parametrize(
    "blocked_url",
    [
        "http://127.0.0.1/admin",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.1/internal",
        "http://172.16.0.5/secret",
        "http://192.168.1.1/router",
        "http://[::1]/loopback",
        "http://[fe80::1]/link-local",
        "http://2130706433/dword-loopback",
        "http://0x7f000001/hex-loopback",
        "http://127.1/short-loopback",
        "file:///C:/Windows/win.ini",
    ],
)
async def test_ssrf_blocked_urls_never_write_to_database(isolated_remediation_db, blocked_url):
    db_path, _ = isolated_remediation_db
    svc = LeadIntelligenceService()

    with pytest.raises(SSRFSecurityError):
        await svc.enrich_target(website_url=blocked_url, db_path=db_path, pacing_seconds=0.0)

    _assert_zero_intelligence_rows(db_path)


@pytest.mark.anyio
async def test_ssrf_redirect_to_private_destination_and_dns_rebinding_zero_db_writes(isolated_remediation_db):
    db_path, _ = isolated_remediation_db
    svc = LeadIntelligenceService()

    # 1. Redirect from public domain to AWS metadata private IP
    def resolver_redirect(host: str):
        if host == "public-redirector.example":
            return [ipaddress.ip_address("93.184.216.34")]
        return []

    def handler_redirect(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status_code=302,
            headers={"Location": "http://169.254.169.254/latest/meta-data/"},
            request=request,
        )

    transport = httpx.MockTransport(handler_redirect)

    async def pinned_fetch_with_mock_transport(url: str, **kwargs):
        return await safe_fetch_get(
            url,
            headers=kwargs.get("headers"),
            timeout=kwargs.get("timeout", 6.0),
            max_redirects=kwargs.get("max_redirects", 5),
            custom_dns_resolver=resolver_redirect,
            transport=transport,
            max_bytes=kwargs.get("max_bytes", 2 * 1024 * 1024),
        )

    with patch("backend.intelligence.page_collector.validate_outbound_url", side_effect=lambda u: (True, u, "")):
        with pytest.raises(SSRFSecurityError):
            await svc.enrich_target(
                website_url="https://public-redirector.example",
                db_path=db_path,
                fetch_fn=pinned_fetch_with_mock_transport,
                robots_fn=_allow_all_robots,
                pacing_seconds=0.0,
            )

    _assert_zero_intelligence_rows(db_path)

    # 2. DNS rebinding simulation: domain resolves to private IP on lookup -> blocked with zero DB writes
    def rebinding_resolver(host: str):
        return [ipaddress.ip_address("93.184.216.34"), ipaddress.ip_address("10.0.0.1")]

    with pytest.raises(SSRFSecurityError):
        await safe_fetch_get("https://rebind.example", custom_dns_resolver=rebinding_resolver)

    # Batch API also rejects without persisting and returns sanitized error
    res = await svc.enrich_batch(
        IntelligenceEnrichRequest(urls=["http://169.254.169.254/latest/meta-data/", "file:///C:/Windows/win.ini"]),
        db_path=db_path,
    )
    assert res.processed_count == 0
    assert res.failed_count == 2
    assert all("SSRF" in e["error"] for e in res.errors)
    _assert_zero_intelligence_rows(db_path)


# ============================================================================
# Phase 2B — Streaming Response Limits & Stream Closure Guarantees
# ============================================================================

class _TrackingAsyncStream(httpx.AsyncByteStream):
    def __init__(self, chunks: List[bytes], *, delay_per_chunk: float = 0.0):
        self._chunks = chunks
        self._delay = delay_per_chunk
        self.chunks_yielded = 0
        self.closed = False

    async def __aiter__(self):
        for chunk in self._chunks:
            if self._delay > 0:
                await asyncio.sleep(self._delay)
            self.chunks_yielded += 1
            yield chunk

    async def aclose(self) -> None:
        self.closed = True


class _TrackingSyncStream(httpx.SyncByteStream):
    def __init__(self, chunks: List[bytes]):
        self._chunks = chunks
        self.chunks_yielded = 0
        self.closed = False

    def __iter__(self):
        for chunk in self._chunks:
            self.chunks_yielded += 1
            yield chunk

    def close(self) -> None:
        self.closed = True


def _public_dns(_host: str):
    return [ipaddress.ip_address("93.184.216.34")]


@pytest.mark.anyio
async def test_streaming_uncompressed_oversized_aborts_early_and_closes_stream():
    # 50 chunks of 1024 bytes = 50 KB total; limit = 4 KB -> must abort well before 50 chunks!
    stream = _TrackingAsyncStream([b"A" * 1024 for _ in range(50)])

    def handler(req: httpx.Request) -> httpx.Response:
        # Missing Content-Length (chunked streaming)
        return httpx.Response(status_code=200, stream=stream, request=req)

    with pytest.raises(ResponseSizeLimitError):
        await safe_fetch_get(
            "https://stream-large.example",
            transport=httpx.MockTransport(handler),
            custom_dns_resolver=_public_dns,
            max_bytes=4096,
        )

    assert stream.closed is True
    assert stream.chunks_yielded <= 6  # Stopped immediately upon exceeding 4096 bytes!


@pytest.mark.anyio
async def test_streaming_misleading_small_content_length_still_enforces_limit():
    stream = _TrackingAsyncStream([b"B" * 2048 for _ in range(20)])

    def handler(req: httpx.Request) -> httpx.Response:
        # Lies with Content-Length: 50 while actually streaming 40 KB
        return httpx.Response(status_code=200, headers={"Content-Length": "50"}, stream=stream, request=req)

    with pytest.raises(ResponseSizeLimitError):
        await safe_fetch_get(
            "https://lying-cl.example",
            transport=httpx.MockTransport(handler),
            custom_dns_resolver=_public_dns,
            max_bytes=4096,
        )

    assert stream.closed is True
    assert stream.chunks_yielded <= 4


@pytest.mark.anyio
async def test_streaming_oversized_content_length_aborts_before_reading_body():
    stream = _TrackingAsyncStream([b"X" * 1024 for _ in range(10)])

    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code=200, headers={"Content-Length": "99999999"}, stream=stream, request=req)

    with pytest.raises(ResponseSizeLimitError):
        await safe_fetch_get(
            "https://huge-cl.example",
            transport=httpx.MockTransport(handler),
            custom_dns_resolver=_public_dns,
            max_bytes=4096,
        )

    assert stream.closed is True
    assert stream.chunks_yielded == 0  # Zero body bytes downloaded!


@pytest.mark.anyio
async def test_streaming_gzip_bomb_enforces_decompressed_limit_and_closes_stream():
    # 200 KB of repetitive data compresses to < 1 KB gzip, but exceeds 8 KB decompressed cap!
    raw_plain = b"Z" * (200 * 1024)
    compressed = gzip.compress(raw_plain)
    assert len(compressed) < 2048  # Fits easily inside compressed cap, must trip decompressed cap!

    stream = _TrackingAsyncStream([compressed])

    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status_code=200,
            headers={"Content-Encoding": "gzip"},
            stream=stream,
            request=req,
        )

    with pytest.raises(ResponseSizeLimitError):
        await safe_fetch_get(
            "https://gzip-bomb.example",
            transport=httpx.MockTransport(handler),
            custom_dns_resolver=_public_dns,
            max_bytes=8192,
            max_compressed_bytes=16384,
        )

    assert stream.closed is True


@pytest.mark.anyio
async def test_streaming_valid_gzip_within_limit_decompresses_cleanly():
    plain = b"<html><body>Hello compressed world</body></html>"
    compressed = gzip.compress(plain)
    stream = _TrackingAsyncStream([compressed])

    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status_code=200,
            headers={"Content-Encoding": "gzip", "Content-Type": "text/html"},
            stream=stream,
            request=req,
        )

    resp = await safe_fetch_get(
        "https://valid-gzip.example",
        transport=httpx.MockTransport(handler),
        custom_dns_resolver=_public_dns,
        max_bytes=8192,
    )
    assert resp.status_code == 200
    assert resp.content == plain
    assert stream.closed is True


@pytest.mark.anyio
async def test_streaming_cancellation_closes_response_stream():
    stream = _TrackingAsyncStream([b"C" * 512 for _ in range(100)], delay_per_chunk=0.05)

    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code=200, stream=stream, request=req)

    task = asyncio.create_task(
        safe_fetch_get(
            "https://slow-stream.example",
            transport=httpx.MockTransport(handler),
            custom_dns_resolver=_public_dns,
            max_bytes=1024 * 1024,
        )
    )
    await asyncio.sleep(0.08)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert stream.closed is True


def test_sync_streaming_gzip_bomb_and_limit_close_stream():
    compressed = gzip.compress(b"Q" * (100 * 1024))
    stream = _TrackingSyncStream([compressed])

    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status_code=200,
            headers={"Content-Encoding": "gzip"},
            stream=stream,
            request=req,
        )

    with pytest.raises(ResponseSizeLimitError):
        safe_fetch_get_sync(
            "https://sync-gzip-bomb.example",
            transport=httpx.MockTransport(handler),
            custom_dns_resolver=_public_dns,
            max_bytes=4096,
        )
    assert stream.closed is True


# ============================================================================
# Phase 2C & 2D — Legitimacy Separation & Unverified Registration ID Honesty
# ============================================================================

@pytest.mark.anyio
async def test_hobby_blog_two_pages_never_marked_verified(isolated_remediation_db):
    db_path, _ = isolated_remediation_db
    home = "https://random-blog.org"
    about = "https://random-blog.org/about"
    fetcher = _make_mock_fetcher({
        home: _MockResponse(home, 200, "<html><head><title>Random Blog</title></head><body><h1>Random Blog</h1><a href='/about'>About</a></body></html>", {}),
        about: _MockResponse(about, 200, "<html><body><p>Just a personal hobby page.</p></body></html>", {}),
    })
    svc = LeadIntelligenceService()
    with patch("backend.intelligence.page_collector.validate_outbound_url", side_effect=lambda u: (True, u, "")):
        rep = await svc.enrich_target(
            website_url=home,
            db_path=db_path,
            fetch_fn=fetcher,
            robots_fn=_allow_all_robots,
            pacing_seconds=0.0,
        )

    assert rep.company.website_accessible is True
    assert rep.company.business_presence_observed is False
    assert rep.company.legal_identity_extracted is False
    assert rep.company.registry_verified is False
    assert rep.company.legitimacy_status == "unknown"


@pytest.mark.anyio
async def test_registration_id_extracted_unverified_earns_zero_registry_points(isolated_remediation_db):
    db_path, _ = isolated_remediation_db
    url_with_reg = "https://with-reg.de"
    url_no_reg = "https://without-reg.de"
    base_body = """
    <html><head><title>Kestrel Robotics GmbH</title></head><body>
      <h1>Kestrel Robotics GmbH</h1>
      <p>Munich, Germany. Industrial robotics.</p>
      <a href="/impressum">Impressum</a>
      <footer>© 2026 Kestrel Robotics GmbH</footer>
    </body></html>
    """
    imp_with = "<html><body><h1>Impressum</h1><p>Kestrel Robotics GmbH, HRB 248910, Munich, Germany</p></body></html>"
    imp_without = "<html><body><h1>Impressum</h1><p>Kestrel Robotics GmbH, Munich, Germany</p></body></html>"

    fetcher = _make_mock_fetcher({
        url_with_reg: _MockResponse(url_with_reg, 200, base_body, {}),
        f"{url_with_reg}/impressum": _MockResponse(f"{url_with_reg}/impressum", 200, imp_with, {}),
        url_no_reg: _MockResponse(url_no_reg, 200, base_body, {}),
        f"{url_no_reg}/impressum": _MockResponse(f"{url_no_reg}/impressum", 200, imp_without, {}),
    })
    svc = LeadIntelligenceService()
    with patch("backend.intelligence.page_collector.validate_outbound_url", side_effect=lambda u: (True, u, "")):
        rep_with = await svc.enrich_target(website_url=url_with_reg, db_path=db_path, fetch_fn=fetcher, robots_fn=_allow_all_robots, pacing_seconds=0.0)
        rep_without = await svc.enrich_target(website_url=url_no_reg, db_path=db_path, fetch_fn=fetcher, robots_fn=_allow_all_robots, pacing_seconds=0.0)

    assert rep_with.company.registration_id == "HRB 248910"
    assert rep_with.company.registration_id_status == "extracted_unverified"
    assert rep_with.company.registry_verified is False
    assert "Registration identifier extracted from website; official registry verification not performed." in rep_with.markdown_report

    d6_with = next(d for d in rep_with.score.breakdown if d.dimension == "Legitimacy & Evidence Depth")
    d6_without = next(d for d in rep_without.score.breakdown if d.dimension == "Legitimacy & Evidence Depth")
    # Regex extraction alone MUST NOT award extra registry verification points!
    assert d6_with.points_awarded == d6_without.points_awarded
    assert "Legal registry ID verified" not in d6_with.rationale


# ============================================================================
# Phase 2E — Stale / Historical / Undated vs. Current Buying Signals
# ============================================================================

@pytest.mark.anyio
async def test_stale_2019_and_undated_sites_emit_zero_current_buying_signals(isolated_remediation_db):
    db_path, _ = isolated_remediation_db
    stale_url = "https://old-dormant.com"
    undated_url = "https://undated-hiring.com"
    fresh_url = "https://fresh-hiring.com"

    fetcher = _make_mock_fetcher({
        stale_url: _MockResponse(
            stale_url, 200,
            "<html><head><title>OldCorp Inc.</title></head><body>"
            "<p>In 2019 we raised $5M Series A. We are hiring Senior AI Engineer.</p>"
            "<footer>© 2019 OldCorp Inc.</footer></body></html>",
            {},
        ),
        undated_url: _MockResponse(
            undated_url, 200,
            "<html><head><title>UndatedCorp Inc.</title></head><body>"
            "<p>We are hiring Senior AI Engineer and expanding into Europe. Strategic partnership announced.</p>"
            "</body></html>",
            {},
        ),
        fresh_url: _MockResponse(
            fresh_url, 200,
            "<html><head><title>FreshCorp Inc.</title></head><body>"
            "<time datetime='2026-10-15'>October 15, 2026</time>"
            "<p>In 2026 we raised $12M Series A and we are hiring Senior AI Engineer.</p>"
            "<footer>© 2026 FreshCorp Inc.</footer></body></html>",
            {},
        ),
    })

    svc = LeadIntelligenceService()
    with patch("backend.intelligence.page_collector.validate_outbound_url", side_effect=lambda u: (True, u, "")):
        rep_stale = await svc.enrich_target(website_url=stale_url, db_path=db_path, fetch_fn=fetcher, robots_fn=_allow_all_robots, pacing_seconds=0.0)
        rep_undated = await svc.enrich_target(website_url=undated_url, db_path=db_path, fetch_fn=fetcher, robots_fn=_allow_all_robots, pacing_seconds=0.0)
        rep_fresh = await svc.enrich_target(website_url=fresh_url, db_path=db_path, fetch_fn=fetcher, robots_fn=_allow_all_robots, pacing_seconds=0.0)

    # Stale 2019 site: 0 current buying signals & 0 buying-signal points, historical audit preserved
    assert rep_stale.company.activity_status == "stale_or_dormant"
    assert rep_stale.verified_buying_signals == []
    d4_stale = next(d for d in rep_stale.score.breakdown if d.dimension == "Buying Signals & Momentum")
    assert d4_stale.points_awarded == 0
    assert "Historical / Stale / Undated Buying References" in rep_stale.markdown_report

    # Undated site: missing dates NEVER treated as current!
    assert rep_undated.verified_buying_signals == []
    d4_undated = next(d for d in rep_undated.score.breakdown if d.dimension == "Buying Signals & Momentum")
    assert d4_undated.points_awarded == 0

    # Current 2026 site: earns active hiring + expansion signals
    assert len(rep_fresh.verified_buying_signals) >= 2
    assert all(s.freshness_status == "current" for s in rep_fresh.verified_buying_signals)
    d4_fresh = next(d for d in rep_fresh.score.breakdown if d.dimension == "Buying Signals & Momentum")
    assert d4_fresh.points_awarded >= 12


# ============================================================================
# Phase 3F — SQLite Concurrency (6 Simultaneous + 4 Same-Domain Concurrent)
# ============================================================================

@pytest.mark.anyio
async def test_concurrent_enrichments_six_domains_and_four_same_domain_zero_lock_errors(isolated_remediation_db):
    db_path, _ = isolated_remediation_db
    svc = LeadIntelligenceService(concurrency=6)

    async def slow_mx(_dom: str):
        await asyncio.sleep(0.20)
        return True

    page_map = {}
    urls = [f"https://concurrent-{i}.de" for i in range(6)]
    for i, u in enumerate(urls):
        page_map[u] = _MockResponse(
            u, 200,
            f"<html><head><title>ConcurrentCo {i} GmbH</title></head><body>"
            f"<h1>ConcurrentCo {i} GmbH</h1><p>Berlin, Germany. Mail: info@concurrent-{i}.de</p>"
            f"<footer>© 2026 ConcurrentCo {i} GmbH</footer></body></html>",
            {},
        )
    fetcher = _make_mock_fetcher(page_map)

    with patch("backend.intelligence.page_collector.validate_outbound_url", side_effect=lambda u: (True, u, "")):
        results = await asyncio.gather(
            *[
                svc.enrich_target(
                    website_url=u,
                    db_path=db_path,
                    fetch_fn=fetcher,
                    robots_fn=_allow_all_robots,
                    mx_resolver=slow_mx,
                    pacing_seconds=0.0,
                )
                for u in urls
            ]
        )
        assert len(results) == 6
        assert len({r.company.id for r in results}) == 6

        # Now run 4 simultaneous enrichments targeting the EXACT same domain -> zero duplicates or lock errors!
        same_results = await asyncio.gather(
            *[
                svc.enrich_target(
                    website_url=urls[0],
                    db_path=db_path,
                    fetch_fn=fetcher,
                    robots_fn=_allow_all_robots,
                    mx_resolver=slow_mx,
                    pacing_seconds=0.0,
                )
                for _ in range(4)
            ]
        )
        assert len({r.company.id for r in same_results}) == 1

    conn = sqlite3.connect(db_path)
    assert conn.execute("SELECT COUNT(*) FROM companies").fetchone()[0] == 6
    conn.close()


def test_sqlite_lock_retry_only_retries_transient_locks():
    attempts = {"n": 0}

    def flaky_lock():
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise sqlite3.OperationalError("database is locked")
        return "ok"

    assert run_with_sqlite_lock_retry(flaky_lock, max_retries=4, base_delay=0.005) == "ok"
    assert attempts["n"] == 3

    non_lock_attempts = {"n": 0}

    def syntax_err():
        non_lock_attempts["n"] += 1
        raise sqlite3.OperationalError("no such table: bogus")

    with pytest.raises(sqlite3.OperationalError, match="no such table"):
        run_with_sqlite_lock_retry(syntax_err, max_retries=4, base_delay=0.005)
    assert non_lock_attempts["n"] == 1  # Never retried non-lock error!


# ============================================================================
# Phase 3G — Contact Extraction (ABN, Umlauts, San Francisco, MX vs Mailbox)
# ============================================================================

@pytest.mark.anyio
async def test_contact_extraction_abn_umlauts_city_stoplist_and_missing_dnspython(isolated_remediation_db):
    db_path, _ = isolated_remediation_db
    au_url = "https://abn-clean.com.au"
    de_url = "https://umlaut-team.de"
    de_team = "https://umlaut-team.de/team"

    fetcher = _make_mock_fetcher({
        au_url: _MockResponse(
            au_url, 200,
            "<html><head><title>AussieGrid Pty Ltd</title></head><body>"
            "<p>Sydney NSW 2000, Australia. ABN 51 824 753 556. ACN 123 456 789. Contact us today.</p>"
            "<footer>© 2026 AussieGrid Pty Ltd</footer></body></html>",
            {},
        ),
        de_url: _MockResponse(
            de_url, 200,
            "<html><head><title>Umlaut Robotics GmbH</title></head><body>"
            "<h1>Umlaut Robotics GmbH</h1><a href='/team'>Team</a>"
            "<p>Tel: +49 89 55501920 | Email: info@umlaut-team.de | Email: juergen@umlaut-team.de | Email: klaus.meier@umlaut-team.de</p>"
            "<footer>© 2026 Umlaut Robotics GmbH</footer></body></html>",
            {},
        ),
        de_team: _MockResponse(
            de_team, 200,
            "<html><body><h1>Leadership Team</h1>"
            "<p>Jürgen Müller - CTO</p>"
            "<p>Stefan Schröder - CEO</p>"
            "<p>San Francisco - Founder</p>"
            "<p>New York - CEO</p>"
            "</body></html>",
            {},
        ),
    })

    svc = LeadIntelligenceService()
    with patch("backend.intelligence.page_collector.validate_outbound_url", side_effect=lambda u: (True, u, "")):
        au_rep = await svc.enrich_target(website_url=au_url, db_path=db_path, fetch_fn=fetcher, robots_fn=_allow_all_robots, pacing_seconds=0.0)
        # Run German site with real default MX lookup when dnspython is simulated missing
        with patch.dict("sys.modules", {"dns": None, "dns.resolver": None}):
            de_rep = await svc.enrich_target(website_url=de_url, db_path=db_path, fetch_fn=fetcher, robots_fn=_allow_all_robots, pacing_seconds=0.0)

    # 1. ABN / ACN NEVER parsed as phone numbers!
    assert au_rep.company.registration_id == "ABN 51 824 753 556"
    assert [c for c in au_rep.contacts if c.phone] == []

    # 2. German umlaut executives extracted; city names ("San Francisco", "New York") rejected!
    dm_names = {c.full_name for c in de_rep.contacts if c.contact_type == "decision_maker" and c.full_name}
    assert "Jürgen Müller" in dm_names
    assert "Stefan Schröder" in dm_names
    assert "San Francisco" not in dm_names
    assert "New York" not in dm_names

    # 3. Valid prefixed telephone extracted cleanly
    phones = [c for c in de_rep.contacts if c.phone]
    assert len(phones) == 1 and "+49" in (phones[0].phone_e164_preview or "")

    # 4. Functional vs employee classification + explicit missing dnspython handling + mailbox_verified=False
    by_email = {c.email: c for c in de_rep.contacts if c.email}
    assert by_email["info@umlaut-team.de"].contact_type == "functional"
    assert by_email["klaus.meier@umlaut-team.de"].contact_type == "employee"
    assert by_email["info@umlaut-team.de"].email_syntax_valid is True
    assert by_email["info@umlaut-team.de"].domain_mx_exists is None
    assert by_email["info@umlaut-team.de"].mailbox_verified is False
    assert by_email["info@umlaut-team.de"].email_verification_status == "syntax_valid_mx_unchecked"
    assert "dnspython" in (by_email["info@umlaut-team.de"].mx_lookup_note or "").lower()


# ============================================================================
# Phase 3H & 3I — Competitor/Entity Classification & First-Party Tech Detection
# ============================================================================

@pytest.mark.anyio
async def test_buyer_historical_agency_mention_not_competitor_and_tech_prose_ignored(isolated_remediation_db):
    db_path, _ = isolated_remediation_db
    buyer_url = "https://truebuyer-robotics.com"
    consult_url = "https://advisory-consult.co.uk"

    fetcher = _make_mock_fetcher({
        buyer_url: _MockResponse(
            buyer_url, 200,
            "<html><head><title>TrueBuyer Robotics Inc.</title>"
            "<link rel='stylesheet' href='/static/tailwind.min.css'>"
            "<script src='https://cdn.segment.com/analytics.js'></script></head><body>"
            "<h1>Autonomous Mobile Robots & Industrial Robotics</h1>"
            "<p>Austin TX 78701. Previously we hired a digital agency for our brochure site, "
            "now we build ROS2 autonomous robotics and embedded IoT sensors.</p>"
            "<p>Our blog compares tailwindcss vs bootstrap and links to "
            "<a href='https://partner.example/developers'>partner developers</a> and "
            "<a href='https://apps.apple.com/us/app/authy/id494168017'>Authy 2FA</a>.</p>"
            "<a href='/developers'>TrueBuyer API Docs</a>"
            "<footer>© 2026 TrueBuyer Robotics Inc.</footer></body></html>",
            {"server": "nginx/1.25.0"},
        ),
        consult_url: _MockResponse(
            consult_url, 200,
            "<html><head><title>Sterling Advisory Ltd</title></head><body>"
            "<h1>IT Consultancy & Technology Advisory Services</h1>"
            "<p>London EC2A 4NE, United Kingdom. Our blog discusses tailwindcss and react.</p>"
            "<footer>© 2026 Sterling Advisory Ltd</footer></body></html>",
            {},
        ),
    })

    svc = LeadIntelligenceService()
    with patch("backend.intelligence.page_collector.validate_outbound_url", side_effect=lambda u: (True, u, "")):
        buyer_rep = await svc.enrich_target(website_url=buyer_url, db_path=db_path, fetch_fn=fetcher, robots_fn=_allow_all_robots, pacing_seconds=0.0)
        consult_rep = await svc.enrich_target(website_url=consult_url, db_path=db_path, fetch_fn=fetcher, robots_fn=_allow_all_robots, pacing_seconds=0.0)

    # Buyer with historical agency mention is NOT a competitor!
    assert buyer_rep.company.is_competitor is False
    assert buyer_rep.company.entity_classification == "technology_vendor"
    assert not any(p.code == "COMPETITOR_AGENCY" for p in buyer_rep.score.penalties)

    # Tech stack: genuine assets detected with context/strength; third-party Authy & partner /developers excluded!
    tech_by_name = {t.technology: t for t in buyer_rep.tech_stack}
    assert "Apple App Store App" not in tech_by_name  # Authy excluded!
    assert tech_by_name["Nginx"].evidence_strength == "confirmed"
    assert tech_by_name["Nginx"].context == "first_party"
    assert tech_by_name["Segment"].context == "third_party_integration"
    assert tech_by_name["Tailwind CSS"].detection_method == "link_href"
    assert tech_by_name["Public API / Swagger Docs"].detection_method == "first_party_link"

    # Consultancy classified distinctly; prose "tailwindcss" & "react" ignored!
    assert consult_rep.company.entity_classification == "consultancy"
    assert consult_rep.company.is_competitor is False
    assert consult_rep.tech_stack == []


# ============================================================================
# Phase 3J — Duplicate Resolution (3-Company Group + Legal ID + Subdomains)
# ============================================================================

def test_duplicate_resolution_all_pairs_and_constraints(isolated_remediation_db):
    db_path, _ = isolated_remediation_db
    conn = sqlite3.connect(db_path)
    apply_intelligence_migrations(conn)

    # 3-company group: [USA, Germany, Germany] -> must find Germany-Germany pair!
    c_us, _ = resolve_or_create_company(conn, website_url="https://alphamotion.us", company_name="Alpha Motion Inc.", country="USA")
    c_de1, _ = resolve_or_create_company(conn, website_url="https://alphamotion-berlin.de", company_name="Alpha Motion GmbH", country="Germany")
    c_de2, _ = resolve_or_create_company(conn, website_url="https://alphamotion-munich.de", company_name="Alpha Motion AG", country="Germany")

    # Distinct legal IDs in same country should NOT be flagged as duplicate
    resolve_or_create_company(conn, website_url="https://beta1.de", company_name="Beta Corp GmbH", country="Germany", registration_id="HRB 111111")
    resolve_or_create_company(conn, website_url="https://beta2.de", company_name="Beta Corp AG", country="Germany", registration_id="HRB 222222")

    # Shared unverified registration ID across distinct domains in same country -> NOT auto-merged, queued for review!
    c_sh1, _ = resolve_or_create_company(conn, website_url="https://gamma-one.de", company_name="Gamma One GmbH", country="Germany", registration_id="HRB 777777")
    c_sh2, existed_sh2 = resolve_or_create_company(conn, website_url="https://gamma-two.de", company_name="Gamma Two GmbH", country="Germany", registration_id="HRB 777777")
    assert existed_sh2 is False and c_sh1.id != c_sh2.id

    conn.commit()
    dups = find_probable_duplicates(conn)
    pair_sets = [{d.primary_company.id, d.duplicate_company.id} for d in dups]

    assert {c_de1.id, c_de2.id} in pair_sets
    assert {c_sh1.id, c_sh2.id} in pair_sets
    assert not any(c_us.id in ps for ps in pair_sets)
    assert extract_registrable_domain("https://robotics.acme.co.uk") == "acme.co.uk"
    conn.close()


# ============================================================================
# Phase 4 — Medium-Severity Fixes (Referential Integrity, Dedupe, Contradictions,
#           Unreachable Tier 1 Cap, Dead Schema Removal, Full 9-Route Auth & E2E)
# ============================================================================

def test_referential_integrity_rejects_dangling_evidence_ids(isolated_remediation_db):
    db_path, _ = isolated_remediation_db
    comp = CompanyEntity(
        id="comp-ref-1", canonical_domain="ref.example", canonical_name="Ref Co",
        normalized_name="ref", website_url="https://ref.example", first_seen_at="2026-11-30T00:00:00Z",
    )
    snap = WebsiteSnapshot(
        id="snap-1", company_id="comp-ref-1", requested_url="https://ref.example",
        final_url="https://ref.example", http_status=200, observed_at="2026-11-30T00:00:00Z",
    )
    bad_sig = LeadSignal(
        id="sig-bad", company_id="comp-ref-1", signal_class="pain_point",
        claim_kind="inferred_opportunity", category="ai_automation",
        title="Bad ref", explanation="Dangling evidence_id", confidence=0.7,
        evidence_ids=["ev-does-not-exist"], observed_at="2026-11-30T00:00:00Z",
    )
    score = ExplainableLeadScore(
        id="sc-1", company_id="comp-ref-1", total_score=20, confidence_score=0.3,
        qualification_tier="tier_3", scored_at="2026-11-30T00:00:00Z",
    )

    with pytest.raises(ValueError, match="invalid or non-verified evidence_id"):
        build_lead_intelligence_report(
            company=comp, score=score, snapshot=snap,
            verified_facts=[], tech_stack=[], contacts=[], signals=[bad_sig],
        )

    conn = sqlite3.connect(db_path)
    apply_intelligence_migrations(conn)
    with pytest.raises(ValueError, match="invalid or non-verified evidence_id"):
        persist_intelligence_bundle(
            conn=conn, company=comp, snapshot=snap, evidence=[], tech_stack=[],
            contacts=[], signals=[bad_sig], score=score,
            report=build_lead_intelligence_report(
                company=comp, score=score, snapshot=snap,
                verified_facts=[], tech_stack=[], contacts=[], signals=[],
            ),
        )
    conn.close()


@pytest.mark.anyio
async def test_re_enrichment_does_not_duplicate_lead_evidence_and_contradiction_and_tier1_cap(isolated_remediation_db):
    db_path, _ = isolated_remediation_db
    # 1. Re-enrichment deduplication check
    url = "https://repeat-check.de"
    fetcher = _make_mock_fetcher({
        url: _MockResponse(
            url, 200,
            "<html><head><title>Repeat Robotics GmbH</title></head><body>"
            "<h1>Repeat Robotics GmbH</h1><p>Munich, Germany. Industrial robotics & AI automation.</p>"
            "<footer>© 2026 Repeat Robotics GmbH</footer></body></html>",
            {},
        ),
    })
    svc = LeadIntelligenceService()
    with patch("backend.intelligence.page_collector.validate_outbound_url", side_effect=lambda u: (True, u, "")):
        r1 = await svc.enrich_target(website_url=url, db_path=db_path, fetch_fn=fetcher, robots_fn=_allow_all_robots, pacing_seconds=0.0)
        conn = sqlite3.connect(db_path)
        ev_count_1 = conn.execute("SELECT COUNT(*) FROM lead_evidence WHERE company_id = ?", (r1.company.id,)).fetchone()[0]
        conn.close()

        await svc.enrich_target(website_url=url, db_path=db_path, fetch_fn=fetcher, robots_fn=_allow_all_robots, pacing_seconds=0.0)
        conn = sqlite3.connect(db_path)
        ev_count_2 = conn.execute("SELECT COUNT(*) FROM lead_evidence WHERE company_id = ?", (r1.company.id,)).fetchone()[0]
        rep_count = conn.execute("SELECT COUNT(*) FROM lead_intelligence_reports WHERE company_id = ?", (r1.company.id,)).fetchone()[0]
        conn.close()

    assert ev_count_2 == ev_count_1  # Zero evidence duplication on re-enrich!
    assert rep_count == 2            # Historical timestamped reports preserved!

    # 2. Contradiction detection (.de TLD vs Australian ABN) & Unreachable Tier 1 Cap (0 contacts -> cannot be tier_1!)
    comp_unreach = CompanyEntity(
        id="comp-unreach", canonical_domain="conflict-firm.de", canonical_name="Conflict Firm",
        normalized_name="conflict firm", country="Australia", business_model="Robotics / Automation OEM or Integrator",
        entity_classification="technology_vendor", website_url="https://conflict-firm.de",
        website_accessible=True, business_presence_observed=True, legal_identity_extracted=True,
        legitimacy_status="legal_identity_extracted", activity_status="active", first_seen_at="2026-11-30T00:00:00Z",
    )
    snap_ok = WebsiteSnapshot(
        id="snap-ok", company_id="comp-unreach", requested_url="https://conflict-firm.de",
        final_url="https://conflict-firm.de", http_status=200, https_enforced=True,
        pages_inspected=4, copyright_year=2026, observed_at="2026-11-30T00:00:00Z",
    )
    ev1 = EvidenceItem(
        id="ev-c1", company_id="comp-unreach", category="identity",
        claim_key="registration_id_extracted_unverified", claim_value="ABN 51 824 753 556 (extracted_unverified)",
        source_url="https://conflict-firm.de", extraction_method="dom_pattern", observed_at="2026-11-30T00:00:00Z",
    )
    ev2 = EvidenceItem(
        id="ev-c2", company_id="comp-unreach", category="business_model",
        claim_key="business_model", claim_value="Robotics", source_url="https://conflict-firm.de/about",
        extraction_method="dom_pattern", observed_at="2026-11-30T00:00:00Z",
    )
    sigs = [
        LeadSignal(id="s1", company_id="comp-unreach", signal_class="service_fit", claim_kind="inferred_opportunity", category="robotics_automation", title="Fit 1", explanation="x", confidence=0.9, evidence_ids=["ev-c2"], observed_at="2026-11-30T00:00:00Z"),
        LeadSignal(id="s2", company_id="comp-unreach", signal_class="service_fit", claim_kind="inferred_opportunity", category="ai_automation", title="Fit 2", explanation="x", confidence=0.9, evidence_ids=["ev-c2"], observed_at="2026-11-30T00:00:00Z"),
        LeadSignal(id="s3", company_id="comp-unreach", signal_class="pain_point", claim_kind="inferred_opportunity", category="web_mobile_apps", title="Gap 1", explanation="x", confidence=0.85, evidence_ids=["ev-c2"], observed_at="2026-11-30T00:00:00Z"),
        LeadSignal(id="s4", company_id="comp-unreach", signal_class="pain_point", claim_kind="inferred_opportunity", category="backend_cloud", title="Gap 2", explanation="x", confidence=0.85, evidence_ids=["ev-c2"], observed_at="2026-11-30T00:00:00Z"),
        LeadSignal(id="s5", company_id="comp-unreach", signal_class="buying_signal", claim_kind="verified_fact", category="hiring", title="Hiring", explanation="x", confidence=0.9, freshness_status="current", evidence_date="2026", evidence_ids=["ev-c2"], observed_at="2026-11-30T00:00:00Z"),
    ]
    sc = compute_explainable_lead_score(
        company=comp_unreach, snapshot=snap_ok, evidence=[ev1, ev2],
        tech_stack=[], contacts=[], signals=sigs,
    )
    assert len(sc.contradictions) >= 1
    assert any(p.code == "EVIDENCE_CONTRADICTION" for p in sc.penalties)
    # Even with high score, zero public reach contacts MUST NOT receive tier_1!
    assert sc.total_score >= 70
    assert sc.qualification_tier != "tier_1"


def test_dead_schema_parameters_removed():
    assert "use_playwright_fallback" not in IntelligenceEnrichRequest.model_fields
    assert "enable_intelligence_enrichment" not in DiscoveryPlan.model_fields


def test_all_nine_intelligence_api_routes_auth_negative_and_e2e_authenticated(isolated_remediation_db):
    db_path, _ = isolated_remediation_db

    # 1. Negative authorization tests across ALL 9 endpoints (missing, invalid, malformed header)
    all_routes = [
        ("GET", "/api/intelligence/taxonomy", None),
        ("POST", "/api/intelligence/enrich", {"urls": ["https://example.com"]}),
        ("GET", "/api/intelligence/companies", None),
        ("GET", "/api/intelligence/companies/comp-missing", None),
        ("GET", "/api/intelligence/companies/comp-missing/report?format=markdown", None),
        ("POST", "/api/intelligence/companies/comp-missing/re-enrich", None),
        ("GET", "/api/intelligence/duplicates", None),
        ("POST", "/api/intelligence/duplicates/resolve", {"primary_company_id": "a", "duplicate_company_id": "b", "action": "keep_separate"}),
        ("GET", "/api/intelligence/export-csv", None),
    ]
    for bad_headers in (
        {"X-Skip-Auth-Injection": "1"},
        {"Authorization": "Bearer wrong-invalid-token"},
        {"Authorization": "Basic dXNlcjpwYXNz"},
    ):
        client_bad = TestClient(app, headers=bad_headers)
        for method, path, payload in all_routes:
            r = client_bad.request(method, path, json=payload)
            assert r.status_code == 401, f"Expected 401 for {method} {path} with {bad_headers}, got {r.status_code}"

    # 2. Authenticated E2E tests across ALL 9 routes
    client = TestClient(app)

    # Route 1: GET /api/intelligence/taxonomy
    r_tax = client.get("/api/intelligence/taxonomy")
    assert r_tax.status_code == 200
    assert len(r_tax.json()["target_markets"]) == 5

    # Route 2: POST /api/intelligence/enrich (422 empty, then 200 mocked)
    assert client.post("/api/intelligence/enrich", json={}).status_code == 422

    u1 = "https://api-e2e-one.de"
    u2 = "https://api-e2e-two.de"
    fetcher = _make_mock_fetcher({
        u1: _MockResponse(u1, 200, "<html><head><title>=SUM(A1:A2) GmbH</title></head><body><h1>ApiDup GmbH</h1><p>Munich, Germany. Robotics.</p><footer>© 2026 ApiDup GmbH</footer></body></html>", {}),
        u2: _MockResponse(u2, 200, "<html><head><title>ApiDup AG</title></head><body><h1>ApiDup AG</h1><p>Berlin, Germany. Robotics.</p><footer>© 2026 ApiDup AG</footer></body></html>", {}),
    })

    with (
        patch("backend.intelligence.page_collector.validate_outbound_url", side_effect=lambda u: (True, u, "")),
        patch("backend.intelligence.page_collector.safe_fetch_get", side_effect=fetcher),
        patch("backend.intelligence.page_collector.is_allowed_by_robots", side_effect=_allow_all_robots),
    ):
        r_enr = client.post("/api/intelligence/enrich", json={"urls": [u1, u2]})
        assert r_enr.status_code == 200
        enr_body = r_enr.json()
        assert enr_body["processed_count"] == 2
        cid1 = enr_body["reports"][0]["company_id"]

        # Route 3: GET /api/intelligence/companies
        r_list = client.get("/api/intelligence/companies")
        assert r_list.status_code == 200
        assert r_list.json()["total"] == 2

        # Route 4: GET /api/intelligence/companies/{company_id}
        r_det = client.get(f"/api/intelligence/companies/{cid1}")
        assert r_det.status_code == 200
        assert r_det.json()["company_id"] == cid1
        assert client.get("/api/intelligence/companies/comp-does-not-exist").status_code == 404

        # Route 5: GET /api/intelligence/companies/{company_id}/report?format=markdown
        r_md = client.get(f"/api/intelligence/companies/{cid1}/report?format=markdown")
        assert r_md.status_code == 200
        assert "text/markdown" in r_md.headers["content-type"]
        assert "# Lead Intelligence Report:" in r_md.text

        # Route 6: POST /api/intelligence/companies/{company_id}/re-enrich
        r_re = client.post(f"/api/intelligence/companies/{cid1}/re-enrich")
        assert r_re.status_code == 200
        assert r_re.json()["company_id"] == cid1

    # Route 7 & 8: GET /api/intelligence/duplicates & POST /api/intelligence/duplicates/resolve
    # Seed a duplicate pair with identical normalized name in same country
    conn = sqlite3.connect(db_path)
    apply_intelligence_migrations(conn)
    c_a, _ = resolve_or_create_company(conn, website_url="https://dup-route-1.de", company_name="Orbit Systems GmbH", country="Germany")
    c_b, _ = resolve_or_create_company(conn, website_url="https://dup-route-2.de", company_name="Orbit Systems AG", country="Germany")
    conn.commit()
    conn.close()

    r_dups = client.get("/api/intelligence/duplicates")
    assert r_dups.status_code == 200
    assert r_dups.json()["total"] >= 1

    r_res = client.post(
        "/api/intelligence/duplicates/resolve",
        json={"primary_company_id": c_a.id, "duplicate_company_id": c_b.id, "action": "keep_separate"},
    )
    assert r_res.status_code == 200
    assert r_res.json()["action"] == "keep_separate"

    # Route 9: GET /api/intelligence/export-csv — verify all formula prefixes (=, +, -, @) are escaped!
    conn = sqlite3.connect(db_path)
    for idx, formula_name in enumerate(("=CMD|' /C calc'!A0", "+1+1", "-2+3", "@SUM(A1:A9)")):
        resolve_or_create_company(
            conn,
            website_url=f"https://formula-{idx}.example.com",
            company_name=formula_name,
            country="USA",
        )
    conn.commit()
    conn.close()

    r_csv = client.get("/api/intelligence/export-csv")
    assert r_csv.status_code == 200
    for prefix in ("'=CMD|", "'+1+1", "'-2+3", "'@SUM(A1:A9)"):
        assert prefix in r_csv.text, f"Expected formula-escaped '{prefix}' in CSV export"

