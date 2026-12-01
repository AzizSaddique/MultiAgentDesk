"""
Subphase A.3.6 / A.3.9 — Lead Intelligence Service Orchestrator.

Concurrency & Security Guarantees:
1. Validates & normalizes URLs BEFORE any company resolution or database access.
   SSRF-blocked URLs raise `SSRFSecurityError` with ZERO SQLite writes.
2. Executes ALL async network & DNS MX I/O completely outside any SQLite connection
   or transaction — never holds an open SQLite write lock across async I/O.
3. Persists results in a short, atomic, lock-retry-protected SQLite transaction.
4. Sanitizes error responses in batch workflows so internal stack traces or filesystem
   paths are never leaked to API callers.
"""
import asyncio
import logging
from typing import Callable, Dict, List, Optional
from urllib.parse import urlparse

from ..dispatch_tracker import global_dispatch_tracker
from ..security.url_validator import SSRFSecurityError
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
    run_with_sqlite_lock_retry,
)
from .tech_detector import detect_tech_stack

logger = logging.getLogger("agentdesk.intelligence.service")


def _normalize_target_url(raw_url: str) -> str:
    cleaned = (raw_url or "").strip()
    if not cleaned:
        raise SSRFSecurityError("Empty target URL is not permitted.")
    parsed = urlparse(cleaned)
    if parsed.scheme and parsed.scheme.lower() not in ("http", "https"):
        raise SSRFSecurityError(f"Unsupported URL scheme '{parsed.scheme}'; only http/https are permitted.")
    if not parsed.scheme:
        cleaned = "https://" + cleaned
    return cleaned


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
        """
        Executes the full 10-capability intelligence pipeline for a single company URL or lead.
        - Rejected/SSRF-blocked URLs abort with `SSRFSecurityError` before ANY database write.
        - All network & DNS MX I/O completes BEFORE opening any SQLite connection.
        """
        normalized_url = _normalize_target_url(website_url)

        async with self._semaphore:
            # ------------------------------------------------------------------
            # PHASE A: All async network & DNS MX I/O (ZERO SQLite locks held!)
            # ------------------------------------------------------------------
            collection = await collect_company_pages(
                normalized_url,
                max_pages=max_pages,
                pacing_seconds=pacing_seconds,
                fetch_fn=fetch_fn,
                robots_fn=robots_fn,
            )

            # Hard SSRF invariant: Blocked URL -> rejected result -> ZERO database writes!
            if collection.ssrf_blocked:
                raise SSRFSecurityError(
                    collection.ssrf_reason or f"Target URL '{normalized_url}' blocked by SSRF security policy."
                )

            temp_id = "comp-pending"
            snapshot_tmp, ev_legit_tmp, id_summary = analyze_site_legitimacy_and_activity(
                temp_id,
                collection,
                lead_id=lead_id,
                fallback_company_name=company_name,
                fallback_country=fallback_country,
                fallback_city=fallback_city,
            )

            tech_stack_tmp, ev_tech_tmp = detect_tech_stack(temp_id, collection.pages, lead_id=lead_id)

            pre_evidence = list(ev_legit_tmp) + list(ev_tech_tmp)
            biz_model, entity_classification, is_competitor, ev_biz_tmp, service_signals_tmp = (
                classify_business_model_and_service_fit(
                    temp_id,
                    collection.pages,
                    snapshot_tmp,
                    tech_stack_tmp,
                    pre_evidence,
                    lead_id=lead_id,
                    fallback_description=fallback_description,
                )
            )
            pre_evidence.extend(ev_biz_tmp)

            # Async DNS MX I/O runs cleanly with NO SQLite connection open!
            contacts_tmp, ev_contacts_tmp = await extract_public_contacts(
                temp_id,
                collection.pages,
                lead_id=lead_id,
                country=id_summary.get("country"),
                mx_resolver=mx_resolver,
            )
            pre_evidence.extend(ev_contacts_tmp)

            ev_signals_tmp, pain_and_buying_signals_tmp = detect_pain_points_and_buying_signals(
                temp_id,
                collection.pages,
                snapshot_tmp,
                tech_stack_tmp,
                pre_evidence,
                biz_model,
                activity_status=id_summary["activity_status"],
                lead_id=lead_id,
            )
            pre_evidence.extend(ev_signals_tmp)
            all_signals_tmp = list(service_signals_tmp) + list(pain_and_buying_signals_tmp)

            # ------------------------------------------------------------------
            # PHASE B: Short, atomic, lock-retry-protected SQLite persistence
            # ------------------------------------------------------------------
            def _persist_short_tx() -> LeadIntelligenceReport:
                conn = get_intelligence_connection(db_path=db_path)
                try:
                    # Short transaction: resolve canonical company + rebind IDs + score + persist atomically
                    company, _was_existing = resolve_or_create_company(
                        conn,
                        website_url=normalized_url,
                        final_url=collection.final_url,
                        company_name=(
                            id_summary.get("company_name")
                            or company_name
                            or extract_canonical_domain(normalized_url)
                        ),
                        legal_name=id_summary.get("legal_name"),
                        registration_id=id_summary.get("registration_id"),
                        registration_id_status=id_summary.get("registration_id_status", "none"),
                        country=id_summary.get("country"),
                        city=id_summary.get("city"),
                        registry_verified=bool(id_summary.get("registry_verified", False)),
                    )

                    cid = company.id
                    snapshot = snapshot_tmp.model_copy(update={"company_id": cid})
                    evidence = [e.model_copy(update={"company_id": cid}) for e in pre_evidence]
                    tech_stack = [t.model_copy(update={"company_id": cid}) for t in tech_stack_tmp]
                    contacts = [c.model_copy(update={"company_id": cid}) for c in contacts_tmp]
                    all_signals = [s.model_copy(update={"company_id": cid}) for s in all_signals_tmp]

                    company = company.model_copy(
                        update={
                            "business_model": biz_model,
                            "entity_classification": entity_classification,
                            "is_competitor": is_competitor,
                            "website_accessible": bool(id_summary.get("website_accessible", False)),
                            "business_presence_observed": bool(id_summary.get("business_presence_observed", False)),
                            "legal_identity_extracted": bool(id_summary.get("legal_identity_extracted", False)),
                            "registry_verified": bool(id_summary.get("registry_verified", False)),
                            "registration_id_status": id_summary.get("registration_id_status", "none"),
                            "legitimacy_status": id_summary["legitimacy_status"],
                            "activity_status": id_summary["activity_status"],
                        }
                    )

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

            return await asyncio.to_thread(run_with_sqlite_lock_retry, _persist_short_tx)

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
            target_label = str(t["website_url"] or t["lead_id"])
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
            except SSRFSecurityError:
                errors.append({
                    "target": target_label,
                    "error": "Target URL rejected by outbound SSRF security policy.",
                })
            except ValueError:
                errors.append({
                    "target": target_label,
                    "error": "Target URL or domain is invalid.",
                })
            except Exception as exc:
                logger.warning("Intelligence enrichment failed for target '%s': %s", target_label, type(exc).__name__)
                errors.append({
                    "target": target_label,
                    "error": "Enrichment failed due to an internal processing error.",
                })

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
        def _op() -> Dict[str, str]:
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
        return run_with_sqlite_lock_retry(_op)

    def export_csv(self, company_ids: Optional[List[str]] = None) -> str:
        conn = get_intelligence_connection()
        try:
            return export_intelligence_csv(conn, company_ids=company_ids)
        finally:
            conn.close()


global_lead_intelligence_service = LeadIntelligenceService()
