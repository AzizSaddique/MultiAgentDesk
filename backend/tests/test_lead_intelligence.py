"""
Phase A.3 — Comprehensive Offline Acceptance Tests for the B2B Lead Intelligence Engine.

Covers:
1. Additive versioned SQLite migrations & idempotency (zero destruction).
2. Zero-fabrication & strict epistemic separation (`verified_fact` vs `inferred_opportunity`).
3. Five-market offline fixtures: Germany (/impressum + HRB + Geschäftsführer),
   UK (Company No. + Greenhouse hiring + SOC 2), Australia (ATO mod-89 ABN + legacy WordPress/jQuery),
   USA & Canada (Next.js/CloudFront + IoT/embedded hardware).
4. Scoring invariants (0 pts for missing evidence, parked cap <= 15, competitor -25 penalty).
5. Cross-job canonical company identity resolution, redirect aliasing, and explicit duplicate review.
6. SSRF blocking, Bearer 401 auth enforcement, CSV formula escaping, and grounded outreach handoff.
"""
import sqlite3
from dataclasses import dataclass
from typing import Dict
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.dispatch_tracker import DispatchTracker
from backend.intelligence.identity_resolver import (
    extract_canonical_domain,
    find_probable_duplicates,
    normalize_company_name,
    resolve_duplicate_pair,
    resolve_or_create_company,
)
from backend.intelligence.markets import validate_australian_abn
from backend.intelligence.migrations import LATEST_MIGRATION_VERSION, apply_intelligence_migrations
from backend.intelligence.models import LeadSignal
from backend.intelligence.service import LeadIntelligenceService
from backend.main import app, DRAFT_REGISTRY
from backend.models import DiscoveredLeadRecord, DiscoveryJob
from backend.security.url_validator import SSRFSecurityError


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
    async def _fetch(url: str, headers=None, timeout=6.0, max_redirects=5):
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
def isolated_intel_db(tmp_path, monkeypatch):
    db_file = tmp_path / "intel_test.db"
    tracker = DispatchTracker(db_path=str(db_file))
    DRAFT_REGISTRY.clear()
    monkeypatch.setattr("backend.dispatch_tracker.global_dispatch_tracker", tracker)
    monkeypatch.setattr("backend.main.global_dispatch_tracker", tracker)
    return str(db_file), tracker


# ============================================================================
# 1. Additive Migrations & Zero-Fabrication Model Guardrails
# ============================================================================

def test_additive_migrations_idempotent_and_non_destructive(tmp_path):
    db_file = tmp_path / "migrate_test.db"
    conn = sqlite3.connect(str(db_file))
    conn.execute("CREATE TABLE discovered_leads (id TEXT PRIMARY KEY, company_name TEXT)")
    conn.execute("INSERT INTO discovered_leads (id, company_name) VALUES ('hist-1', 'Historical Co')")
    conn.commit()

    first = apply_intelligence_migrations(conn)
    second = apply_intelligence_migrations(conn)

    assert first == [LATEST_MIGRATION_VERSION]
    assert second == []

    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    for expected in (
        "schema_migrations", "companies", "company_aliases", "lead_evidence",
        "website_snapshots", "tech_stack_detections", "company_contacts",
        "lead_signals", "lead_intelligence_scores", "lead_intelligence_reports",
    ):
        assert expected in tables

    # Historical row preserved + nullable link columns added
    row = conn.execute("SELECT id, company_name, company_id, intelligence_score, qualification_tier FROM discovered_leads WHERE id='hist-1'").fetchone()
    assert row == ("hist-1", "Historical Co", None, None, None)
    conn.close()


def test_inferred_opportunity_requires_non_empty_evidence_ids():
    """Zero-fabrication guardrail: LeadSignal rejects empty evidence_ids."""
    with pytest.raises(ValidationError, match="at least one verified evidence_id"):
        LeadSignal(
            id="sig-invalid",
            company_id="comp-1",
            signal_class="pain_point",
            claim_kind="inferred_opportunity",
            category="ai_automation",
            title="Unsupported guess",
            explanation="Invented without evidence",
            confidence=0.8,
            evidence_ids=[],
            observed_at="2026-11-30T00:00:00Z",
        )


def test_australian_abn_checksum_validator():
    assert validate_australian_abn("51 824 753 556") is True   # Valid ATO test ABN
    assert validate_australian_abn("51 824 753 557") is False  # Invalid checksum
    assert validate_australian_abn("12345") is False


# ============================================================================
# 2. Five-Market Offline Fixtures (DE, UK, AU, USA, CA) & Zero-Fabrication
# ============================================================================

@pytest.mark.anyio
async def test_germany_impressum_robotics_intelligence_full_pipeline(isolated_intel_db):
    db_path, _ = isolated_intel_db
    home_url = "https://robowork.de"
    impressum_url = "https://robowork.de/impressum"
    careers_url = "https://robowork.de/karriere"

    home_html = """
    <html><head>
      <title>RoboWork GmbH | Industrial Robotics & Automation</title>
      <meta name="viewport" content="width=device-width, initial-scale=1">
      <meta name="generator" content="TYPO3 CMS 11.5">
      <script src="https://cdn.segment.com/analytics.js"></script>
    </head><body>
      <h1>RoboWork GmbH — Autonomous Mobile Robots (AMR) & ROS2 Industrial Automation</h1>
      <p>Based in Munich, Germany. We engineer industrial robotics, PLC integration, and AI computer vision.</p>
      <a href="/impressum">Impressum</a>
      <a href="/karriere">Karriere</a>
      <footer>© 2026 RoboWork GmbH · ISO 27001 certified</footer>
    </body></html>
    """
    impressum_html = """
    <html><body>
      <h1>Impressum</h1>
      <p>RoboWork GmbH, Maximilianstr. 42, 80539 Munich, Germany</p>
      <p>Geschäftsführer: Dr. Klaus Weber</p>
      <p>Handelsregister: Amtsgericht München, HRB 248910</p>
      <p>Telefon: +49 89 12345678</p>
      <p>E-Mail: <a href="mailto:kontakt@robowork.de">kontakt@robowork.de</a></p>
    </body></html>
    """
    careers_html = """
    <html><body>
      <h1>Offene Stellen / Careers</h1>
      <p>We are hiring Senior Robotics Engineer (ROS2 / C++) and Embedded Engineer.</p>
      <a href="https://jobs.personio.de/robowork">Apply via Personio</a>
    </body></html>
    """

    fetcher = _make_mock_fetcher({
        home_url: _MockResponse(home_url, 200, home_html, {"server": "nginx/1.24.0", "cf-ray": "abc123-MUC"}),
        impressum_url: _MockResponse(impressum_url, 200, impressum_html, {"server": "nginx/1.24.0"}),
        careers_url: _MockResponse(careers_url, 200, careers_html, {"server": "nginx/1.24.0"}),
    })

    svc = LeadIntelligenceService()
    with patch("backend.intelligence.page_collector.validate_outbound_url", side_effect=lambda u: (True, u, "")):
        report = await svc.enrich_target(
            website_url=home_url,
            db_path=db_path,
            fetch_fn=fetcher,
            robots_fn=_allow_all_robots,
            mx_resolver=lambda dom: True,
            pacing_seconds=0.0,
        )

    assert report.company.country == "Germany"
    assert report.company.city == "Munich"
    assert report.company.registration_id == "HRB 248910"
    assert report.company.registration_id_status == "extracted_unverified"
    assert report.company.registry_verified is False
    assert report.company.legal_identity_extracted is True
    assert report.company.business_presence_observed is True
    assert report.company.website_accessible is True
    assert report.company.legitimacy_status == "legal_identity_extracted"
    assert report.company.activity_status == "active"
    assert report.company.is_competitor is False

    tech_names = {t.technology for t in report.tech_stack}
    assert {"TYPO3", "Nginx", "Cloudflare", "Personio ATS", "Segment"}.issubset(tech_names)

    dms = [c for c in report.contacts if c.contact_type == "decision_maker"]
    assert any("Klaus Weber" in (c.full_name or "") for c in dms)
    emails = [c for c in report.contacts if c.email == "kontakt@robowork.de"]
    assert len(emails) == 1
    assert emails[0].email_verification_status == "domain_mx_valid"
    assert emails[0].email_syntax_valid is True
    assert emails[0].domain_mx_exists is True
    assert emails[0].mailbox_verified is False

    assert any(s.category == "hiring" for s in report.verified_buying_signals)
    assert any(s.category == "robotics_automation" for s in report.inferred_opportunities)
    assert report.score.total_score >= 75
    assert report.score.qualification_tier == "tier_1"
    assert report.score.confidence_score >= 0.75
    assert "## 2. VERIFIED FACTS" in report.markdown_report
    assert "## 3. INFERRED AGENCY OPPORTUNITIES" in report.markdown_report
    assert impressum_url in report.source_urls


@pytest.mark.anyio
async def test_australia_legacy_wordpress_abn_and_pain_points(isolated_intel_db):
    db_path, _ = isolated_intel_db
    url = "https://solisgrid.com.au"
    html = """
    <html><head>
      <title>SolisGrid Pty Ltd</title>
      <meta name="generator" content="WordPress 5.4">
      <script src="/wp-content/themes/legacy/jquery-1.12.4.min.js"></script>
    </head><body>
      <h1>SolisGrid Pty Ltd — Commercial IoT Energy Telemetry</h1>
      <p>Sydney NSW 2000, Australia. ABN 51 824 753 556. Connected smart sensors and embedded firmware.</p>
      <footer>© 2025 SolisGrid Pty Ltd</footer>
    </body></html>
    """
    fetcher = _make_mock_fetcher({
        url: _MockResponse(url, 200, html, {"server": "Apache/2.4.52", "x-powered-by": "PHP/7.4"}),
    })

    svc = LeadIntelligenceService()
    with patch("backend.intelligence.page_collector.validate_outbound_url", side_effect=lambda u: (True, u, "")):
        report = await svc.enrich_target(
            website_url=url,
            db_path=db_path,
            fetch_fn=fetcher,
            robots_fn=_allow_all_robots,
            mx_resolver=lambda dom: False,
            pacing_seconds=0.0,
        )

    assert report.company.country == "Australia"
    assert report.company.city == "Sydney"
    assert report.company.registration_id == "ABN 51 824 753 556"
    pain_titles = [s.title for s in report.inferred_opportunities if s.signal_class == "pain_point"]
    assert any("WordPress" in t for t in pain_titles)
    assert any("jQuery" in t for t in pain_titles)
    assert any("Viewport" in t for t in pain_titles)
    # Every inferred opportunity must link to verified evidence IDs present in report.verified_facts
    valid_ev_ids = {e.id for e in report.verified_facts}
    for op in report.inferred_opportunities:
        assert op.evidence_ids and set(op.evidence_ids).issubset(valid_ev_ids)


@pytest.mark.anyio
async def test_uk_companies_house_hiring_and_usa_canada_markets(isolated_intel_db):
    db_path, _ = isolated_intel_db
    uk_url = "https://britannia-ai.co.uk"
    uk_html = """
    <html><head>
      <title>Britannia AI Ltd</title>
      <meta name="viewport" content="width=device-width, initial-scale=1">
      <script src="/_next/static/chunks/main.js"></script>
    </head><body>
      <h1>Britannia AI Ltd — Enterprise AI Automation & Cloud Microservices</h1>
      <p>London EC2A 4NE, United Kingdom. Company No. 09123456. SOC 2 Type II certified.</p>
      <p>Series A expansion across Europe. We are hiring Senior AI Engineer and Cloud DevOps Engineer.</p>
      <a href="https://boards.greenhouse.io/britanniaai">Careers</a>
      <p>Leadership: Alice Thornton - CTO</p>
      <a href="mailto:hello@britannia-ai.co.uk">Email</a>
      <footer>© 2026 Britannia AI Ltd</footer>
    </body></html>
    """
    ca_url = "https://northstar-iot.ca"
    ca_html = """
    <html><head>
      <title>NorthStar Connected Inc.</title>
      <meta name="viewport" content="width=device-width, initial-scale=1">
    </head><body>
      <h1>NorthStar Connected Inc. — Industrial IoT & Embedded Sensors</h1>
      <p>Toronto, ON M5V 2T6, Canada. LoRaWAN telemetry, edge firmware, and AWS backend pipelines.</p>
      <footer>© 2026 NorthStar Connected Inc.</footer>
    </body></html>
    """
    fetcher = _make_mock_fetcher({
        uk_url: _MockResponse(uk_url, 200, uk_html, {"x-amz-cf-id": "cf-uk-1"}),
        ca_url: _MockResponse(ca_url, 200, ca_html, {"x-vercel-id": "yyz1::abc"}),
    })

    svc = LeadIntelligenceService()
    with patch("backend.intelligence.page_collector.validate_outbound_url", side_effect=lambda u: (True, u, "")):
        uk_rep = await svc.enrich_target(website_url=uk_url, db_path=db_path, fetch_fn=fetcher, robots_fn=_allow_all_robots, mx_resolver=lambda d: True, pacing_seconds=0.0)
        ca_rep = await svc.enrich_target(website_url=ca_url, db_path=db_path, fetch_fn=fetcher, robots_fn=_allow_all_robots, mx_resolver=lambda d: True, pacing_seconds=0.0)

    assert uk_rep.company.country == "UK"
    assert uk_rep.company.registration_id == "UK-CO-09123456"
    assert any(t.technology == "Greenhouse ATS" for t in uk_rep.tech_stack)
    assert any(t.technology == "AWS CloudFront" for t in uk_rep.tech_stack)
    assert any(c.full_name == "Alice Thornton" and c.contact_type == "decision_maker" for c in uk_rep.contacts)
    assert uk_rep.score.total_score >= 70

    assert ca_rep.company.country == "Canada"
    assert ca_rep.company.city == "Toronto"
    assert any(t.technology == "Vercel" for t in ca_rep.tech_stack)
    assert any(s.category == "iot_embedded" for s in ca_rep.inferred_opportunities)


@pytest.mark.anyio
async def test_minimal_site_zero_fabrication_and_zero_points_for_missing_evidence(isolated_intel_db):
    db_path, _ = isolated_intel_db
    url = "https://bare-minimal.org"
    fetcher = _make_mock_fetcher({
        url: _MockResponse(url, 200, "<html><head><title>Bare</title></head><body><p>Hello world.</p></body></html>", {}),
    })
    svc = LeadIntelligenceService()
    with patch("backend.intelligence.page_collector.validate_outbound_url", side_effect=lambda u: (True, u, "")):
        report = await svc.enrich_target(website_url=url, db_path=db_path, fetch_fn=fetcher, robots_fn=_allow_all_robots, pacing_seconds=0.0)

    assert report.contacts == []
    assert report.tech_stack == []
    assert report.verified_buying_signals == []
    by_dim = {d.dimension: d.points_awarded for d in report.score.breakdown}
    assert by_dim["Buying Signals & Momentum"] == 0
    assert by_dim["Contact & Decision-Maker Reach"] == 0
    assert report.score.qualification_tier == "tier_3"


@pytest.mark.anyio
async def test_parked_domain_and_competitor_agency_scoring_caps(isolated_intel_db):
    db_path, _ = isolated_intel_db
    parked_url = "https://unused-parked.com"
    comp_url = "https://rival-devshop.com"

    fetcher = _make_mock_fetcher({
        parked_url: _MockResponse(parked_url, 200, "<html><body><h1>This domain is for sale</h1><p>Buy this domain on Sedo domain parking.</p></body></html>", {}),
        comp_url: _MockResponse(comp_url, 200, "<html><head><title>Rival DevShop Inc.</title></head><body><h1>Software Development Agency</h1><p>Austin TX 78701. We build custom software for clients and provide staff augmentation and a dedicated development team.</p><footer>© 2026 Rival DevShop Inc.</footer></body></html>", {}),
    })
    svc = LeadIntelligenceService()
    with patch("backend.intelligence.page_collector.validate_outbound_url", side_effect=lambda u: (True, u, "")):
        parked_rep = await svc.enrich_target(website_url=parked_url, db_path=db_path, fetch_fn=fetcher, robots_fn=_allow_all_robots, pacing_seconds=0.0)
        comp_rep = await svc.enrich_target(website_url=comp_url, db_path=db_path, fetch_fn=fetcher, robots_fn=_allow_all_robots, pacing_seconds=0.0)

    assert parked_rep.snapshot.is_parked is True
    assert parked_rep.score.total_score <= 15
    assert parked_rep.score.qualification_tier == "tier_3"

    assert comp_rep.company.is_competitor is True
    assert any(p.code == "COMPETITOR_AGENCY" and p.points_delta == -25 for p in comp_rep.score.penalties)


# ============================================================================
# 3. Cross-Job Deduplication, Redirect Aliasing & Operator Resolution
# ============================================================================

def test_identity_resolution_dedupe_and_explicit_merge(isolated_intel_db):
    db_path, _ = isolated_intel_db
    conn = sqlite3.connect(db_path)
    apply_intelligence_migrations(conn)

    # Exact domain dedupe across two jobs
    c1, existed1 = resolve_or_create_company(conn, website_url="https://www.ApexRobotics.de/", company_name="Apex Robotics GmbH", country="Germany")
    c2, existed2 = resolve_or_create_company(conn, website_url="https://apexrobotics.de/about", company_name="Apex Robotics", country="Germany")
    assert existed1 is False and existed2 is True
    assert c1.id == c2.id

    # Redirect domain alias
    c3, existed3 = resolve_or_create_company(
        conn,
        website_url="https://old-apex.de",
        final_url="https://apexrobotics.de",
        company_name="Old Apex",
        country="Germany",
    )
    assert existed3 is True and c3.id == c1.id

    # Probable duplicate across distinct domains with same normalized name & country
    c4, existed4 = resolve_or_create_company(conn, website_url="https://apex-robotics-munich.com", company_name="Apex Robotics AG", country="Germany")
    assert existed4 is False and c4.id != c1.id

    dups = find_probable_duplicates(conn)
    assert len(dups) == 1
    assert {dups[0].primary_company.id, dups[0].duplicate_company.id} == {c1.id, c4.id}

    # Explicit operator merge
    res = resolve_duplicate_pair(conn, primary_company_id=c1.id, duplicate_company_id=c4.id, action="merge")
    assert res["action"] == "merge"
    assert find_probable_duplicates(conn) == []
    conn.close()


# ============================================================================
# 4. Security (SSRF, Auth 401, CSV Escaping) & Grounded Outreach Handoff
# ============================================================================

@pytest.mark.anyio
async def test_ssrf_blocked_in_intelligence_collector(isolated_intel_db):
    db_path, _ = isolated_intel_db
    svc = LeadIntelligenceService()
    with pytest.raises(SSRFSecurityError):
        await svc.enrich_target(website_url="http://169.254.169.254/latest/meta-data/", db_path=db_path)

    # Hard invariant: blocked URL -> rejected result -> ZERO database writes!
    conn = sqlite3.connect(db_path)
    apply_intelligence_migrations(conn)
    for tbl in (
        "companies", "company_aliases", "lead_evidence", "website_snapshots",
        "tech_stack_detections", "company_contacts", "lead_signals",
        "lead_intelligence_scores", "lead_intelligence_reports",
    ):
        assert conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0] == 0
    conn.close()


def test_intelligence_endpoints_require_bearer_auth_and_export_escapes_formulas(isolated_intel_db):
    db_path, _ = isolated_intel_db
    unauth = TestClient(app, headers={"X-Skip-Auth-Injection": "1"})
    for method, path in (
        ("GET", "/api/intelligence/taxonomy"),
        ("GET", "/api/intelligence/companies"),
        ("GET", "/api/intelligence/companies/comp-nonexistent"),
        ("GET", "/api/intelligence/companies/comp-nonexistent/report"),
        ("POST", "/api/intelligence/companies/comp-nonexistent/re-enrich"),
        ("GET", "/api/intelligence/duplicates"),
        ("POST", "/api/intelligence/duplicates/resolve"),
        ("GET", "/api/intelligence/export-csv"),
        ("POST", "/api/intelligence/enrich"),
    ):
        payload = None
        if path.endswith("/enrich"):
            payload = {"urls": ["https://example.com"]}
        elif path.endswith("/resolve"):
            payload = {"primary_company_id": "a", "duplicate_company_id": "b", "action": "keep_separate"}
        r = unauth.request(method, path, json=payload)
        assert r.status_code == 401
        assert r.headers.get("X-Content-Type-Options") == "nosniff"

    auth_client = TestClient(app)
    r_tax = auth_client.get("/api/intelligence/taxonomy")
    assert r_tax.status_code == 200
    body = r_tax.json()
    assert set(body["target_markets"]) == {"USA", "UK", "Canada", "Australia", "Germany"}
    assert len(body["target_services"]) == 6

    # Explicitly test CSV formula injection escaping via authenticated export-csv
    conn = sqlite3.connect(db_path)
    apply_intelligence_migrations(conn)
    resolve_or_create_company(
        conn,
        website_url="https://formula-test.example.com",
        company_name="=CMD|' /C calc'!A0",
        country="USA",
    )
    conn.commit()
    conn.close()

    r_csv = auth_client.get("/api/intelligence/export-csv")
    assert r_csv.status_code == 200
    assert "'=CMD|" in r_csv.text
    assert ",=CMD|" not in r_csv.text


@pytest.mark.anyio
async def test_grounded_outreach_handoff_preserves_human_approval_gate(isolated_intel_db):
    db_path, tracker = isolated_intel_db

    # Seed an isolated discovery job + lead
    tracker.save_discovery_job(DiscoveryJob(id="job-handoff-1", prompt="robotics germany", status="completed", created_at="2026-11-30T00:00:00Z"))
    tracker.save_discovered_lead(DiscoveredLeadRecord(
        id="lead-handoff-1",
        job_id="job-handoff-1",
        company_name="KukaBot GmbH",
        website="https://kukabot.de",
        industry="Robotics",
        city="Munich",
        country="Germany",
        services_description="Industrial robotics",
        email="",
        email_verification_status="not_found",
        discovered_at="2026-11-30T00:00:00Z",
    ))

    # Enrich that lead using offline fixture providing Impressum executive & verified email
    home_html = "<html><head><title>KukaBot GmbH</title></head><body><h1>KukaBot GmbH</h1><p>Munich, Germany. Robotics & AI automation. <a href='/impressum'>Impressum</a></p><footer>© 2026 KukaBot GmbH</footer></body></html>"
    imp_html = "<html><body><p>Geschäftsführer: Anna Becker</p><p>HRB 99120</p><a href='mailto:anna@kukabot.de'>anna@kukabot.de</a></body></html>"
    fetcher = _make_mock_fetcher({
        "https://kukabot.de": _MockResponse("https://kukabot.de", 200, home_html, {}),
        "https://kukabot.de/impressum": _MockResponse("https://kukabot.de/impressum", 200, imp_html, {}),
    })

    svc = LeadIntelligenceService()
    with patch("backend.intelligence.page_collector.validate_outbound_url", side_effect=lambda u: (True, u, "")):
        rep = await svc.enrich_target(
            website_url="https://kukabot.de",
            company_name="KukaBot GmbH",
            lead_id="lead-handoff-1",
            db_path=db_path,
            fetch_fn=fetcher,
            robots_fn=_allow_all_robots,
            mx_resolver=lambda d: True,
            pacing_seconds=0.0,
        )

    # Confirm discovered_leads linked non-destructively
    updated_lead = tracker.get_discovered_lead("lead-handoff-1")
    assert updated_lead["company_id"] == rep.company.id
    assert updated_lead["intelligence_score"] == rep.score.total_score

    # Transfer to outreach -> must remain 'drafted', never auto-send, and inherit verified decision-maker
    client = TestClient(app)
    res = client.post(
        "/api/discovery/transfer-outreach",
        json={"job_id": "job-handoff-1", "lead_ids": ["lead-handoff-1"]},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["created_count"] == 1
    draft = data["drafts"][0]
    assert draft["status"] == "drafted"  # Human approval gate preserved!
    assert draft["recipient_name"] == "Anna Becker"
    assert draft["recipient_email"] == "anna@kukabot.de"
    assert draft["has_verified_email"] is True

