"""
Subphase A.3.6 / A.3.9 — SQLite Persistence & Query Repository for Lead Intelligence Engine.

Strictly uses the configured `global_dispatch_tracker.db_path` (never hardcodes production
`storage/dispatches.db`) and enforces `assert_not_blocked_production_db`.
Enforces referential integrity of `evidence_ids`, bounded lock-retry for concurrent writes,
clean re-enrichment evidence replacement (preventing duplication), and uncapped CSV export.
"""
import csv
import io
import json
import random
import sqlite3
import time
from typing import Callable, Dict, List, Optional, Tuple, TypeVar

from ..dispatch_tracker import assert_not_blocked_production_db, global_dispatch_tracker
from .identity_resolver import COMPANY_SELECT_COLS, _row_to_company
from .migrations import apply_intelligence_migrations
from .models import (
    CompanyEntity,
    CompanyIntelligenceSummary,
    EvidenceItem,
    ExplainableLeadScore,
    LeadIntelligenceReport,
    LeadSignal,
    PublicContact,
    ScoreDimensionBreakdown,
    ScorePenalty,
    TechStackDetection,
    WebsiteSnapshot,
)
from .report_builder import validate_evidence_references

T = TypeVar("T")


def _escape_csv_formula(val: str) -> str:
    s = str(val or "")
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + s
    return s


def is_sqlite_lock_error(exc: BaseException) -> bool:
    if not isinstance(exc, sqlite3.OperationalError):
        return False
    msg = str(exc).lower()
    return "locked" in msg or "busy" in msg


def run_with_sqlite_lock_retry(
    operation: Callable[[], T],
    *,
    max_retries: int = 5,
    base_delay: float = 0.04,
) -> T:
    """
    Executes a short synchronous SQLite write operation with bounded exponential backoff
    ONLY for transient SQLite lock/busy OperationalErrors. Never swallows non-lock errors.
    """
    attempt = 0
    while True:
        try:
            return operation()
        except sqlite3.OperationalError as exc:
            if not is_sqlite_lock_error(exc) or attempt >= max_retries:
                raise
            delay = base_delay * (2 ** attempt) + random.uniform(0.0, 0.025)
            time.sleep(delay)
            attempt += 1


def get_intelligence_connection(db_path: Optional[str] = None) -> sqlite3.Connection:
    """Opens a guarded SQLite connection against the active tracker DB and ensures A.3 tables exist."""
    import backend.dispatch_tracker as dt_mod
    active_tracker = getattr(dt_mod, "global_dispatch_tracker", global_dispatch_tracker)
    target = db_path or getattr(active_tracker, "db_path", None) or getattr(active_tracker, "_db_path", None)
    if not target:
        raise RuntimeError("No SQLite database path configured for Lead Intelligence storage.")
    assert_not_blocked_production_db(target)
    conn = sqlite3.connect(target, timeout=10.0)
    run_with_sqlite_lock_retry(lambda: apply_intelligence_migrations(conn))
    return conn


def persist_intelligence_bundle(
    conn: sqlite3.Connection,
    company: CompanyEntity,
    snapshot: WebsiteSnapshot,
    evidence: List[EvidenceItem],
    tech_stack: List[TechStackDetection],
    contacts: List[PublicContact],
    signals: List[LeadSignal],
    score: ExplainableLeadScore,
    report: LeadIntelligenceReport,
    *,
    lead_id: Optional[str] = None,
) -> None:
    """
    Atomically persists all artifacts of a company intelligence run.
    Validates referential integrity of all `evidence_ids` before writing and prevents
    re-enrichment `lead_evidence` duplication while retaining historical reports/snapshots.
    """
    validate_evidence_references(
        company_id=company.id,
        verified_facts=evidence,
        tech_stack=tech_stack,
        contacts=contacts,
        signals=signals,
        score=score,
    )

    with conn:
        conn.execute(
            """
            UPDATE companies
            SET canonical_name = ?, normalized_name = ?, legal_name = ?, registration_id = ?,
                registration_id_status = ?, country = ?, city = ?, website_url = ?,
                business_model = ?, entity_classification = ?, is_competitor = ?,
                website_accessible = ?, business_presence_observed = ?,
                legal_identity_extracted = ?, registry_verified = ?,
                legitimacy_status = ?, activity_status = ?, last_enriched_at = ?
            WHERE id = ?
            """,
            (
                company.canonical_name,
                company.normalized_name,
                company.legal_name,
                company.registration_id,
                company.registration_id_status,
                company.country,
                company.city,
                company.website_url,
                company.business_model,
                company.entity_classification,
                1 if company.is_competitor else 0,
                1 if company.website_accessible else 0,
                1 if company.business_presence_observed else 0,
                1 if company.legal_identity_extracted else 0,
                1 if company.registry_verified else 0,
                company.legitimacy_status,
                company.activity_status,
                report.generated_at,
                company.id,
            ),
        )

        # Replace latest per-company detections/contacts/signals AND current lead_evidence
        # (historical snapshots, scores, and full immutable report_json remain preserved!)
        conn.execute("DELETE FROM tech_stack_detections WHERE company_id = ?", (company.id,))
        conn.execute("DELETE FROM company_contacts WHERE company_id = ?", (company.id,))
        conn.execute("DELETE FROM lead_signals WHERE company_id = ?", (company.id,))
        conn.execute("DELETE FROM lead_evidence WHERE company_id = ?", (company.id,))

        for ev in evidence:
            conn.execute(
                """
                INSERT OR REPLACE INTO lead_evidence (
                    id, company_id, lead_id, claim_kind, category, claim_key, claim_value,
                    evidence_snippet, source_url, extraction_method, confidence, observed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ev.id, ev.company_id, ev.lead_id, ev.claim_kind, ev.category,
                    ev.claim_key, ev.claim_value, ev.evidence_snippet, ev.source_url,
                    ev.extraction_method, ev.confidence, ev.observed_at,
                ),
            )

        conn.execute(
            """
            INSERT OR REPLACE INTO website_snapshots (
                id, company_id, requested_url, final_url, http_status, https_enforced,
                tls_valid, tls_issuer, tls_expires_at, ttfb_ms, payload_kb, pages_inspected,
                robots_txt_status, copyright_year, latest_content_date, is_parked,
                has_mobile_viewport, has_contact_form, has_customer_portal, has_booking_widget,
                diagnostics_json, observed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                snapshot.id, snapshot.company_id, snapshot.requested_url, snapshot.final_url,
                snapshot.http_status, 1 if snapshot.https_enforced else 0,
                None if snapshot.tls_valid is None else (1 if snapshot.tls_valid else 0),
                snapshot.tls_issuer, snapshot.tls_expires_at, snapshot.ttfb_ms,
                snapshot.payload_kb, snapshot.pages_inspected, snapshot.robots_txt_status,
                snapshot.copyright_year, snapshot.latest_content_date,
                1 if snapshot.is_parked else 0,
                None if snapshot.has_mobile_viewport is None else (1 if snapshot.has_mobile_viewport else 0),
                None if snapshot.has_contact_form is None else (1 if snapshot.has_contact_form else 0),
                None if snapshot.has_customer_portal is None else (1 if snapshot.has_customer_portal else 0),
                None if snapshot.has_booking_widget is None else (1 if snapshot.has_booking_widget else 0),
                json.dumps(snapshot.diagnostics), snapshot.observed_at,
            ),
        )

        for det in tech_stack:
            conn.execute(
                """
                INSERT OR REPLACE INTO tech_stack_detections (
                    id, company_id, technology, category, version, confidence,
                    detection_method, context, evidence_strength, evidence_id, observed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    det.id, det.company_id, det.technology, det.category, det.version, det.confidence,
                    det.detection_method, det.context, det.evidence_strength, det.evidence_id, det.observed_at,
                ),
            )

        for cnt in contacts:
            conn.execute(
                """
                INSERT OR REPLACE INTO company_contacts (
                    id, company_id, full_name, role_title, contact_type, email,
                    email_verification_status, email_syntax_valid, domain_mx_exists,
                    mailbox_verified, mx_lookup_note, mx_valid, phone, phone_e164_preview,
                    phone_verification_status, profile_url, evidence_id, observed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    cnt.id, cnt.company_id, cnt.full_name, cnt.role_title, cnt.contact_type,
                    cnt.email, cnt.email_verification_status,
                    None if cnt.email_syntax_valid is None else (1 if cnt.email_syntax_valid else 0),
                    None if cnt.domain_mx_exists is None else (1 if cnt.domain_mx_exists else 0),
                    1 if cnt.mailbox_verified else 0,
                    cnt.mx_lookup_note,
                    None if cnt.mx_valid is None else (1 if cnt.mx_valid else 0),
                    cnt.phone, cnt.phone_e164_preview, cnt.phone_verification_status,
                    cnt.profile_url, cnt.evidence_id, cnt.observed_at,
                ),
            )

        for sig in signals:
            conn.execute(
                """
                INSERT OR REPLACE INTO lead_signals (
                    id, company_id, signal_class, claim_kind, category, title,
                    explanation, confidence, freshness_status, evidence_date,
                    evidence_ids_json, observed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sig.id, sig.company_id, sig.signal_class, sig.claim_kind, sig.category,
                    sig.title, sig.explanation, sig.confidence,
                    sig.freshness_status, sig.evidence_date,
                    json.dumps(sig.evidence_ids), sig.observed_at,
                ),
            )

        conn.execute(
            """
            INSERT OR REPLACE INTO lead_intelligence_scores (
                id, company_id, lead_id, total_score, confidence_score, qualification_tier,
                recommended_services_json, breakdown_json, penalties_json, contradictions_json,
                scoring_version, scored_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                score.id, score.company_id, score.lead_id, score.total_score,
                score.confidence_score, score.qualification_tier,
                json.dumps(score.recommended_services),
                json.dumps([b.model_dump() for b in score.breakdown]),
                json.dumps([p.model_dump() for p in score.penalties]),
                json.dumps(score.contradictions),
                score.scoring_version, score.scored_at,
            ),
        )

        conn.execute(
            """
            INSERT OR REPLACE INTO lead_intelligence_reports (
                id, company_id, lead_id, report_version, summary_text, report_json, markdown_report, generated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                report.id, report.company_id, report.lead_id, report.report_version,
                report.summary_text, report.model_dump_json(), report.markdown_report, report.generated_at,
            ),
        )

        # Non-destructively link additive columns on discovered_leads when enriching an existing lead
        if lead_id:
            conn.execute(
                """
                UPDATE discovered_leads
                SET company_id = ?, intelligence_score = ?, qualification_tier = ?,
                    relevance_score = ?
                WHERE id = ?
                """,
                (company.id, score.total_score, score.qualification_tier, round(score.total_score / 100.0, 2), lead_id),
            )


def get_latest_report(conn: sqlite3.Connection, company_id: str) -> Optional[LeadIntelligenceReport]:
    row = conn.execute(
        "SELECT report_json FROM lead_intelligence_reports WHERE company_id = ? ORDER BY generated_at DESC LIMIT 1",
        (company_id,),
    ).fetchone()
    if not row:
        return None
    return LeadIntelligenceReport.model_validate_json(row[0])


def query_companies_intelligence(
    conn: sqlite3.Connection,
    *,
    country: Optional[str] = None,
    tier: Optional[str] = None,
    min_score: Optional[int] = None,
    service: Optional[str] = None,
    tech: Optional[str] = None,
    activity_status: Optional[str] = None,
    exclude_competitors: bool = False,
    has_decision_maker: bool = False,
    search: Optional[str] = None,
    page: int = 1,
    page_size: int = 25,
    unbounded: bool = False,
) -> Tuple[List[CompanyIntelligenceSummary], int, int, Dict[str, int]]:
    rows = conn.execute(
        f"SELECT {COMPANY_SELECT_COLS} FROM companies WHERE merged_into_company_id IS NULL ORDER BY COALESCE(last_enriched_at, first_seen_at) DESC"
    ).fetchall()

    summaries: List[CompanyIntelligenceSummary] = []
    tier_counts: Dict[str, int] = {"tier_1": 0, "tier_2": 0, "tier_3": 0, "unscored": 0}

    for r in rows:
        comp = _row_to_company(r)
        score_row = conn.execute(
            """
            SELECT total_score, confidence_score, qualification_tier, recommended_services_json
            FROM lead_intelligence_scores
            WHERE company_id = ?
            ORDER BY scored_at DESC LIMIT 1
            """,
            (comp.id,),
        ).fetchone()
        t_score = score_row[0] if score_row else None
        c_score = score_row[1] if score_row else None
        q_tier = score_row[2] if score_row else None
        rec_svcs = json.loads(score_row[3]) if (score_row and score_row[3]) else []

        techs = [
            x[0] for x in conn.execute(
                "SELECT technology FROM tech_stack_detections WHERE company_id = ?", (comp.id,)
            ).fetchall()
        ]
        dm_cnt = conn.execute(
            "SELECT COUNT(*) FROM company_contacts WHERE company_id = ? AND contact_type = 'decision_maker'", (comp.id,)
        ).fetchone()[0]
        ve_cnt = conn.execute(
            """
            SELECT COUNT(*) FROM company_contacts
            WHERE company_id = ? AND email IS NOT NULL AND email != ''
              AND email_verification_status IN ('domain_mx_valid', 'syntax_valid_mx_unchecked', 'mx_verified_public', 'publicly_listed')
            """,
            (comp.id,),
        ).fetchone()[0]
        bs_cnt = conn.execute(
            "SELECT COUNT(*) FROM lead_signals WHERE company_id = ? AND signal_class = 'buying_signal' AND freshness_status = 'current'",
            (comp.id,),
        ).fetchone()[0]
        pp_cnt = conn.execute(
            "SELECT COUNT(*) FROM lead_signals WHERE company_id = ? AND signal_class = 'pain_point'", (comp.id,)
        ).fetchone()[0]
        ev_cnt = conn.execute(
            "SELECT COUNT(*) FROM lead_evidence WHERE company_id = ?", (comp.id,)
        ).fetchone()[0]
        lead_ids = [
            x[0] for x in conn.execute(
                "SELECT id FROM discovered_leads WHERE company_id = ?", (comp.id,)
            ).fetchall()
        ]

        tier_counts[q_tier or "unscored"] = tier_counts.get(q_tier or "unscored", 0) + 1

        if country and (comp.country or "").lower() != country.strip().lower():
            continue
        if tier and (q_tier or "") != tier.strip().lower():
            continue
        if min_score is not None and (t_score is None or t_score < min_score):
            continue
        if service and service.strip().lower() not in [s.lower() for s in rec_svcs]:
            continue
        if tech and not any(tech.strip().lower() in t.lower() for t in techs):
            continue
        if activity_status and comp.activity_status != activity_status:
            continue
        if exclude_competitors and comp.is_competitor:
            continue
        if has_decision_maker and dm_cnt == 0:
            continue
        if search:
            q = search.strip().lower()
            haystack = f"{comp.canonical_name} {comp.canonical_domain} {comp.country or ''} {comp.city or ''} {comp.business_model or ''} {' '.join(techs)}".lower()
            if q not in haystack:
                continue

        summaries.append(
            CompanyIntelligenceSummary(
                company=comp,
                total_score=t_score,
                confidence_score=c_score,
                qualification_tier=q_tier,
                recommended_services=rec_svcs,
                top_technologies=techs[:6],
                decision_maker_count=dm_cnt,
                verified_email_count=ve_cnt,
                buying_signal_count=bs_cnt,
                pain_point_count=pp_cnt,
                evidence_count=ev_cnt,
                linked_lead_ids=lead_ids,
            )
        )

    summaries.sort(key=lambda s: (s.total_score if s.total_score is not None else -1, s.confidence_score or 0.0), reverse=True)
    total = len(summaries)
    if unbounded:
        return summaries, total, 1, tier_counts
    page = max(1, page)
    page_size = max(1, min(100, page_size))
    total_pages = max(1, (total + page_size - 1) // page_size)
    start = (page - 1) * page_size
    return summaries[start:start + page_size], total, total_pages, tier_counts


def export_intelligence_csv(conn: sqlite3.Connection, company_ids: Optional[List[str]] = None) -> str:
    """Exports all matching enriched company intelligence records as formula-safe RFC 4180 CSV."""
    summaries, _, _, _ = query_companies_intelligence(conn, unbounded=True)
    if company_ids:
        id_set = set(company_ids)
        summaries = [s for s in summaries if s.company.id in id_set]

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "company_id", "company_name", "canonical_domain", "legal_name", "registration_id",
        "registration_id_status", "country", "city", "business_model", "entity_classification",
        "is_competitor", "legitimacy_status", "registry_verified", "activity_status",
        "fit_score", "confidence", "qualification_tier", "recommended_services",
        "top_technologies", "decision_makers", "public_emails", "current_buying_signals",
        "pain_points", "source_urls", "last_enriched_at",
    ])
    for s in summaries:
        c = s.company
        rep = get_latest_report(conn, c.id)
        src_urls = " | ".join(rep.source_urls[:5]) if rep else c.website_url
        writer.writerow([
            _escape_csv_formula(c.id),
            _escape_csv_formula(c.canonical_name),
            _escape_csv_formula(c.canonical_domain),
            _escape_csv_formula(c.legal_name or ""),
            _escape_csv_formula(c.registration_id or ""),
            _escape_csv_formula(c.registration_id_status),
            _escape_csv_formula(c.country or ""),
            _escape_csv_formula(c.city or ""),
            _escape_csv_formula(c.business_model or ""),
            _escape_csv_formula(c.entity_classification),
            "true" if c.is_competitor else "false",
            _escape_csv_formula(c.legitimacy_status),
            "true" if c.registry_verified else "false",
            _escape_csv_formula(c.activity_status),
            "" if s.total_score is None else str(s.total_score),
            "" if s.confidence_score is None else f"{s.confidence_score:.2f}",
            _escape_csv_formula(s.qualification_tier or ""),
            _escape_csv_formula(", ".join(s.recommended_services)),
            _escape_csv_formula(", ".join(s.top_technologies)),
            str(s.decision_maker_count),
            str(s.verified_email_count),
            str(s.buying_signal_count),
            str(s.pain_point_count),
            _escape_csv_formula(src_urls),
            _escape_csv_formula(c.last_enriched_at or ""),
        ])
    return buf.getvalue()
