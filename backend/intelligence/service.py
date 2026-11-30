"""
Subphase A.3.6 — Lead Intelligence Service Orchestrator.

Coordinates the complete evidence-driven B2B Lead Intelligence pipeline:
  1. Safe multi-page website collection (SSRF pinned + robots.txt + budget limits)
  2. Legitimacy, availability, TLS, market & activity verification
  3. Canonical company identity resolution & cross-job deduplication
  4. Deterministic tech stack fingerprinting
  5. Business model & 6-agency-service fit classification
  6. Public contact & decision-maker extraction + DNS MX verification
  7. Evidence-linked pain-point & buying-signal detection
  8. 100-point explainable scoring + confidence calculation
  9. Structured JSON & Markdown LeadIntelligenceReport generation + SQLite persistence
"""
import asyncio
import logging
from typing import Callable, Dict, List, Optional, Tuple

from ..dispatch_tracker import global_dispatch_tracker
from .business_classifier import classify_business_model_and_service_fit
from .contact_extractor import extract_public_contacts
from .identity_resolver import (
    COMPANY_SELECT_COLS,
    _row_to_company,
    extract_canonical_domain,
    find_probable_duplicates,
    resolve_duplicate_pair,
    resolve_or_create_company,
)
from .legitimacy_checker import analyze_site_legitimacy_and_activity
from .models import (
    CompaniesListResponse,
    DuplicateResolveRequest,
    DuplicatesReviewResponse,
    IntelligenceEnrichRequest,
    IntelligenceEnrichResponse,
    LeadIntelligenceReport,
)
from .page_collector import collect_company_pages
from .report_builder import build_lead_intelligence_report
from .scoring_engine import compute_explainable_lead_score
from .signal_detector import detect_pain_points_and_buying_signals
from .storage import (
    export_intelligence_csv,
    get_intelligence_connection,
    get_latest_report,
    persist_intelligence_bundle,
    query_companies_intelligence,
)
from .tech_detector import detect_tech_stack

logger = logging.getLogger("agentdesk.intelligence.service")


class LeadIntelligenceService:
    """Orchestrates on-demand, batch, and inline B2B Lead Intelligence enrichment."""

    def __init__(self, concurrency: int = 4):
        self._semaphore = asyncio.Semaphore(max(1, concurrency))

    async def enrich_target(
        self,
        *,
        website_url: str,
        company_name: str = "",
        lead_id: Optional[str] = None,
        fallback_country: Optional[str] = None,
        fallback_city: Optional[str] = None,
        fallback_description: str = "",
        requested_markets: Optional[List[str]] = None,
        requested_services: Optional[List[str]] = None,
        max_pages: int = 5,
        db_path: Optional[str] = None,
        fetch_fn: Optional[Callable] = None,
        robots_fn: Optional[Callable] = None,
        mx_resolver: Optional[Callable] = None,
        pacing_seconds: float = 0.25,
    ) -> LeadIntelligenceReport:
        """Executes the full 10-capability intelligence pipeline for a single company URL or lead."""
        async with self._semaphore:
            # 1. Safe multi-page collection (SSRF pinned + robots.txt enforced)
            collection = await collect_company_pages(
                website_url,
                max_pages=max_pages,
                pacing_seconds=pacing_seconds,
                fetch_fn=fetch_fn,
                robots_fn=robots_fn,
            )

            # 2. Pre-extract legitimacy/identity using temporary placeholder ID, then resolve canonical company
            temp_id = "comp-pending"
            snapshot_tmp, ev_legit_tmp, id_summary = analyze_site_legitimacy_and_activity(
                temp_id,
                collection,
                lead_id=lead_id,
                fallback_company_name=company_name,
                fallback_country=fallback_country,
                fallback_city=fallback_city,
            )

            conn = get_intelligence_connection(db_path=db_path)
            try:
                company, _was_existing = resolve_or_create_company(
                    conn,
                    website_url=website_url,
                    final_url=collection.final_url,
                    company_name=id_summary.get("company_name") or company_name or extract_canonical_domain(website_url),
                    legal_name=id_summary.get("legal_name"),
                    registration_id=id_summary.get("registration_id"),
                    country=id_summary.get("country"),
                    city=id_summary.get("city"),
                )

                # Rebind company_id onto snapshot and initial legitimacy evidence
                snapshot = snapshot_tmp.model_copy(update={"company_id": company.id})
                evidence = [e.model_copy(update={"company_id": company.id}) for e in ev_legit_tmp]

                # 3. Deterministic tech stack detection
                tech_stack, ev_tech = detect_tech_stack(company.id, collection.pages, lead_id=lead_id)
                evidence.extend(ev_tech)

                # 4. Business model & 6-service agency fit classification
                biz_model, is_competitor, ev_biz, service_signals = classify_business_model_and_service_fit(
                    company.id,
                    collection.pages,
                    snapshot,
                    tech_stack,
                    evidence,
                    lead_id=lead_id,
                    fallback_description=fallback_description,
                )
                evidence.extend(ev_biz)

                # 5. Public decision-maker & contact extraction + DNS MX verification
                contacts, ev_contacts = await extract_public_contacts(
                    company.id,
                    collection.pages,
                    lead_id=lead_id,
                    country=company.country,
                    mx_resolver=mx_resolver,
                )
                evidence.extend(ev_contacts)

                # 6. Evidence-linked pain points & buying signals
                ev_signals, pain_and_buying_signals = detect_pain_points_and_buying_signals(
                    company.id,
                    collection.pages,
                    snapshot,
                    tech_stack,
                    evidence,
                    biz_model,
                    lead_id=lead_id,
                )
                evidence.extend(ev_signals)
                all_signals = list(service_signals) + list(pain_and_buying_signals)

                # Update in-memory CompanyEntity with verified attributes before scoring
                company = company.model_copy(
                    update={
                        "business_model": biz_model,
                        "is_competitor": is_competitor,
                        "legitimacy_status": id_summary["legitimacy_status"],
                        "activity_status": id_summary["activity_status"],
                    }
                )

                # 7. Explainable 100-point scoring + independent confidence score
                score = compute_explainable_lead_score(
                    company=company,
                    snapshot=snapshot,
                    evidence=evidence,
                    tech_stack=tech_stack,
                    contacts=contacts,
                    signals=all_signals,
                    lead_id=lead_id,
                    requested_markets=requested_markets,
                    requested_services=requested_services,
                )

                # 8. Build structured JSON & Markdown Lead Intelligence Report
                report = build_lead_intelligence_report(
                    company=company,
                    score=score,
                    snapshot=snapshot,
                    verified_facts=evidence,
                    tech_stack=tech_stack,
                    contacts=contacts,
                    signals=all_signals,
                    lead_id=lead_id,
                )

                # 9. Persist atomically
                persist_intelligence_bundle(
                    conn=conn,
                    company=company,
                    snapshot=snapshot,
                    evidence=evidence,
                    tech_stack=tech_stack,
                    contacts=contacts,
                    signals=all_signals,
                    score=score,
                    report=report,
                    lead_id=lead_id,
                )
                return report
            finally:
                conn.close()

    async def enrich_batch(
        self,
        request: IntelligenceEnrichRequest,
        *,
        db_path: Optional[str] = None,
        fetch_fn: Optional[Callable] = None,
        robots_fn: Optional[Callable] = None,
        mx_resolver: Optional[Callable] = None,
    ) -> IntelligenceEnrichResponse:
        """Enriches a batch of existing lead IDs and/or user-supplied public URLs."""
        import backend.dispatch_tracker as dt_mod
        active_tracker = getattr(dt_mod, "global_dispatch_tracker", global_dispatch_tracker)

        reports: List[LeadIntelligenceReport] = []
        errors: List[Dict[str, str]] = []

        targets: List[Dict[str, object]] = []
        for lid in request.lead_ids:
            lead_row = active_tracker.get_discovered_lead(lid)
            if not lead_row:
                errors.append({"target": lid, "error": f"Discovered lead '{lid}' not found."})
                continue
            targets.append({
                "website_url": lead_row.get("website", ""),
                "company_name": lead_row.get("company_name", ""),
                "lead_id": lead_row.get("id"),
                "fallback_country": lead_row.get("country") or None,
                "fallback_city": lead_row.get("city") or None,
                "fallback_description": lead_row.get("services_description") or "",
            })

        for u in request.urls:
            clean_u = (u or "").strip()
            if clean_u:
                targets.append({
                    "website_url": clean_u,
                    "company_name": "",
                    "lead_id": None,
                    "fallback_country": None,
                    "fallback_city": None,
                    "fallback_description": "",
                })

        for t in targets:
            try:
                rep = await self.enrich_target(
                    website_url=str(t["website_url"]),
                    company_name=str(t["company_name"]),
                    lead_id=t["lead_id"],  # type: ignore[arg-type]
                    fallback_country=t["fallback_country"],  # type: ignore[arg-type]
                    fallback_city=t["fallback_city"],  # type: ignore[arg-type]
                    fallback_description=str(t["fallback_description"]),
                    requested_markets=request.target_markets or None,
                    requested_services=request.target_services or None,
                    max_pages=request.max_pages_per_domain,
                    db_path=db_path,
                    fetch_fn=fetch_fn,
                    robots_fn=robots_fn,
                    mx_resolver=mx_resolver,
                )
                reports.append(rep)
            except Exception as exc:
                errors.append({"target": str(t["website_url"] or t["lead_id"]), "error": str(exc)[:180]})

        return IntelligenceEnrichResponse(
            status="completed" if reports or not errors else "failed",
            processed_count=len(reports),
            failed_count=len(errors),
            reports=reports,
            errors=errors,
        )

    def list_companies(self, **kwargs) -> CompaniesListResponse:
        conn = get_intelligence_connection()
        try:
            items, total, total_pages, tier_counts = query_companies_intelligence(conn, **kwargs)
            return CompaniesListResponse(
                companies=items,
                total=total,
                page=kwargs.get("page", 1),
                page_size=kwargs.get("page_size", 25),
                total_pages=total_pages,
                tier_counts=tier_counts,
            )
        finally:
            conn.close()

    def get_company_report(self, company_id: str) -> Optional[LeadIntelligenceReport]:
        conn = get_intelligence_connection()
        try:
            return get_latest_report(conn, company_id)
        finally:
            conn.close()

    async def re_enrich_company(
        self,
        company_id: str,
        *,
        fetch_fn: Optional[Callable] = None,
        robots_fn: Optional[Callable] = None,
        mx_resolver: Optional[Callable] = None,
    ) -> Optional[LeadIntelligenceReport]:
        conn = get_intelligence_connection()
        try:
            row = conn.execute(f"SELECT {COMPANY_SELECT_COLS} FROM companies WHERE id = ?", (company_id,)).fetchone()
            if not row:
                return None
            comp = _row_to_company(row)
        finally:
            conn.close()

        return await self.enrich_target(
            website_url=comp.website_url,
            company_name=comp.canonical_name,
            fallback_country=comp.country,
            fallback_city=comp.city,
            fetch_fn=fetch_fn,
            robots_fn=robots_fn,
            mx_resolver=mx_resolver,
        )

    def list_duplicates(self) -> DuplicatesReviewResponse:
        conn = get_intelligence_connection()
        try:
            dups = find_probable_duplicates(conn)
            return DuplicatesReviewResponse(probable_duplicates=dups, total=len(dups))
        finally:
            conn.close()

    def resolve_duplicate(self, req: DuplicateResolveRequest) -> Dict[str, str]:
        conn = get_intelligence_connection()
        try:
            return resolve_duplicate_pair(
                conn,
                primary_company_id=req.primary_company_id,
                duplicate_company_id=req.duplicate_company_id,
                action=req.action,
            )
        finally:
            conn.close()

    def export_csv(self, company_ids: Optional[List[str]] = None) -> str:
        conn = get_intelligence_connection()
        try:
            return export_intelligence_csv(conn, company_ids=company_ids)
        finally:
            conn.close()


global_lead_intelligence_service = LeadIntelligenceService()

