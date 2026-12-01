"""
Subphase A.3.6 / A.3.9 — Structured Lead Intelligence Report Builder.

Constructs timestamped JSON and Markdown dossiers strictly separating:
  Section A: VERIFIED FACTS (with clickable source URLs and UTC observation timestamps)
  Section B: INFERRED AGENCY OPPORTUNITIES (explicitly labeled, linked to verified evidence IDs)

Enforces strict referential integrity on all `evidence_ids` across signals, tech detections,
contacts, and score breakdowns before assembling a report.
"""
import uuid
from datetime import datetime, timezone
from typing import List, Optional, Set

from .markets import TARGET_SERVICES, UNVERIFIED_REGISTRY_NOTICE
from .models import (
    CompanyEntity,
    EvidenceItem,
    ExplainableLeadScore,
    LeadIntelligenceReport,
    LeadSignal,
    PublicContact,
    TechStackDetection,
    WebsiteSnapshot,
)


def _service_label(key: str) -> str:
    meta = TARGET_SERVICES.get(key)
    return str(meta["label"]) if meta else key


def validate_evidence_references(
    *,
    company_id: str,
    verified_facts: List[EvidenceItem],
    tech_stack: List[TechStackDetection],
    contacts: List[PublicContact],
    signals: List[LeadSignal],
    score: Optional[ExplainableLeadScore] = None,
) -> None:
    """
    Enforces strict referential integrity: every evidence_id referenced by signals,
    tech detections, contacts, or score breakdowns MUST exist in `verified_facts`,
    belong to `company_id`, and have `claim_kind == 'verified_fact'`.
    """
    valid_ids: Set[str] = {
        e.id
        for e in verified_facts
        if e.company_id == company_id and e.claim_kind == "verified_fact"
    }

    for sig in signals:
        missing = [eid for eid in sig.evidence_ids if eid not in valid_ids]
        if missing:
            raise ValueError(
                f"LeadSignal '{sig.title}' ({sig.id}) references invalid or non-verified evidence_id(s): {missing}"
            )

    for det in tech_stack:
        if det.evidence_id not in valid_ids:
            raise ValueError(
                f"TechStackDetection '{det.technology}' ({det.id}) references invalid evidence_id: {det.evidence_id}"
            )

    for cnt in contacts:
        if cnt.evidence_id not in valid_ids:
            raise ValueError(
                f"PublicContact '{cnt.id}' references invalid evidence_id: {cnt.evidence_id}"
            )

    if score is not None:
        for dim in score.breakdown:
            missing = [eid for eid in dim.evidence_ids if eid not in valid_ids]
            if missing:
                raise ValueError(
                    f"ScoreDimensionBreakdown '{dim.dimension}' references invalid evidence_id(s): {missing}"
                )


def build_lead_intelligence_report(
    company: CompanyEntity,
    score: ExplainableLeadScore,
    snapshot: Optional[WebsiteSnapshot],
    verified_facts: List[EvidenceItem],
    tech_stack: List[TechStackDetection],
    contacts: List[PublicContact],
    signals: List[LeadSignal],
    *,
    lead_id: Optional[str] = None,
) -> LeadIntelligenceReport:
    """Assembles a complete, auditable LeadIntelligenceReport with referential integrity & Markdown rendering."""
    validate_evidence_references(
        company_id=company.id,
        verified_facts=verified_facts,
        tech_stack=tech_stack,
        contacts=contacts,
        signals=signals,
        score=score,
    )

    now_iso = datetime.now(timezone.utc).isoformat()
    # Only CURRENT verified buying signals belong in verified_buying_signals; stale/historical/undated are kept separately!
    verified_buying = [
        s for s in signals
        if s.signal_class == "buying_signal"
        and s.claim_kind == "verified_fact"
        and s.freshness_status == "current"
    ]
    non_current_buying = [
        s for s in signals
        if s.signal_class == "buying_signal"
        and s.freshness_status != "current"
    ]
    inferred_ops = [s for s in signals if s.claim_kind == "inferred_opportunity"]

    source_urls = list(dict.fromkeys([e.source_url for e in verified_facts if e.source_url]))
    if company.website_url and company.website_url not in source_urls:
        source_urls.insert(0, company.website_url)

    svc_labels = [_service_label(k) for k in score.recommended_services]
    loc = ", ".join(p for p in (company.city, company.country) if p) or "Location Unconfirmed"
    tier_label = score.qualification_tier.replace("_", " ").upper()

    reg_display = "None observed"
    if company.registration_id:
        if company.registry_verified:
            reg_display = f"{company.registration_id} (registry_verified)"
        else:
            reg_display = f"{company.registration_id} (extracted_unverified — {UNVERIFIED_REGISTRY_NOTICE})"

    summary_text = (
        f"{company.canonical_name} ({loc}) — Score {score.total_score}/100 ({tier_label}, "
        f"Evidence Coverage Confidence {int(score.confidence_score * 100)}%). "
        f"Classification: {company.entity_classification}; Legitimacy: {company.legitimacy_status} "
        f"(registry_verified={str(company.registry_verified).lower()}); Activity: {company.activity_status}. "
        f"Recommended services: {', '.join(svc_labels) if svc_labels else 'None confirmed yet'}."
    )

    ev_by_id = {e.id: e for e in verified_facts}
    lines: List[str] = [
        f"# Lead Intelligence Report: {company.canonical_name}",
        "",
        f"- **Generated At (UTC):** `{now_iso}`",
        f"- **Canonical Domain:** `{company.canonical_domain}` ({company.website_url})",
        f"- **Location:** {loc}",
        f"- **Legal Entity / Registration:** {company.legal_name or 'Not published'} | {reg_display}",
        f"- **Legitimacy Breakdown:** `legitimacy_status={company.legitimacy_status}` | `website_accessible={company.website_accessible}` | `business_presence_observed={company.business_presence_observed}` | `legal_identity_extracted={company.legal_identity_extracted}` | `registry_verified={company.registry_verified}`",
        f"- **Entity Classification & Business Model:** `{company.entity_classification}` — {company.business_model or 'Unknown / Needs Review'}"
        + (" *(Flagged: Potential Competitor Agency)*" if company.is_competitor else ""),
        f"- **Fit Score:** **{score.total_score} / 100** (`{tier_label}`) | **Evidence Coverage Confidence:** **{int(score.confidence_score * 100)}%** *(measures source depth & corroboration, not guaranteed factual certainty)*",
        f"- **Recommended Agency Services:** {', '.join(svc_labels) if svc_labels else 'None confirmed'}",
        "",
        "---",
        "",
        "## 1. Explainable Score Breakdown",
        "",
        "| Dimension | Points | Rationale |",
        "| :--- | :---: | :--- |",
    ]
    for d in score.breakdown:
        lines.append(f"| {d.dimension} | {d.points_awarded} / {d.max_points} | {d.rationale} |")
    if score.penalties:
        lines.append("")
        lines.append("**Applied Modifiers / Caps:**")
        for p in score.penalties:
            lines.append(f"- `{p.code}` ({p.points_delta:+d}): {p.reason}")
    if score.contradictions:
        lines.append("")
        lines.append("**Detected Evidence Contradictions:**")
        for c_note in score.contradictions:
            lines.append(f"- {c_note}")

    lines.extend([
        "",
        "---",
        "",
        "## 2. VERIFIED FACTS (Directly Observed Public Evidence)",
        "",
    ])
    if snapshot:
        lines.append(
            f"- **Website Health:** HTTP `{snapshot.http_status}` | HTTPS Enforced: `{snapshot.https_enforced}` | "
            f"TTFB: `{snapshot.ttfb_ms}ms` | Pages Inspected: `{snapshot.pages_inspected}` | "
            f"Copyright: `{snapshot.copyright_year or 'n/a'}` | Latest Content Date: `{snapshot.latest_content_date or 'n/a'}`"
        )
    if tech_stack:
        tech_str = ", ".join(
            f"{(t.technology + ' ' + t.version).strip() if t.version else t.technology} ({t.evidence_strength}, {t.context})"
            for t in tech_stack
        )
        lines.append(f"- **Detected Technology Stack:** {tech_str}")
    else:
        lines.append("- **Detected Technology Stack:** None observed.")

    lines.append("")
    lines.append("### Public Contacts & Decision-Makers")
    if contacts:
        for c in contacts:
            ev = ev_by_id.get(c.evidence_id)
            src = ev.source_url if ev else (c.profile_url or company.website_url)
            label = c.full_name or c.email or c.phone or "Contact Form"
            role = f" — {c.role_title}" if c.role_title else ""
            email_info = ""
            if c.email:
                mx_part = f"domain_mx={c.domain_mx_exists}, mailbox_verified={c.mailbox_verified}"
                email_info = f" | Email: `{c.email}` ({c.email_verification_status}; {mx_part})"
            phone_info = f" | Phone: `{c.phone}`" + (f" (`{c.phone_e164_preview}`)" if c.phone_e164_preview else "") if c.phone else ""
            lines.append(f"- **[{c.contact_type.upper()}]** {label}{role}{email_info}{phone_info} — Source: {src}")
    else:
        lines.append("- No publicly listed contacts or decision-makers observed (zero fabricated entries).")

    if verified_buying:
        lines.append("")
        lines.append("### Current Verified Buying Signals")
        for bs in verified_buying:
            cites = [ev_by_id[eid].source_url for eid in bs.evidence_ids if eid in ev_by_id]
            cite_str = ", ".join(dict.fromkeys(cites)) or company.website_url
            lines.append(
                f"- **{bs.title}** (Freshness: `{bs.freshness_status}`, Date: `{bs.evidence_date or 'n/a'}`, Confidence {int(bs.confidence * 100)}%): "
                f"{bs.explanation} — Source: {cite_str}"
            )

    if non_current_buying:
        lines.append("")
        lines.append("### Historical / Stale / Undated Buying References (Excluded from Current Score)")
        for nb in non_current_buying:
            cites = [ev_by_id[eid].source_url for eid in nb.evidence_ids if eid in ev_by_id]
            cite_str = ", ".join(dict.fromkeys(cites)) or company.website_url
            lines.append(
                f"- **[{nb.freshness_status.upper()}] {nb.title}** (Date: `{nb.evidence_date or 'undated'}`): "
                f"{nb.explanation} — Source: {cite_str}"
            )

    lines.extend([
        "",
        "---",
        "",
        "## 3. INFERRED AGENCY OPPORTUNITIES (Evidence-Linked Hypotheses — Require Human Review)",
        "",
    ])
    if inferred_ops:
        for op in inferred_ops:
            cites = [ev_by_id[eid].source_url for eid in op.evidence_ids if eid in ev_by_id]
            cite_str = ", ".join(dict.fromkeys(cites)) or company.website_url
            lines.append(
                f"- **[INFERRED · {op.signal_class.upper()}] {op.title}** (Confidence {int(op.confidence * 100)}%): "
                f"{op.explanation} *(Cited evidence: {len(op.evidence_ids)} verified fact(s) — {cite_str})*"
            )
    else:
        lines.append("- No evidence-supported agency opportunities inferred yet.")

    lines.extend([
        "",
        "---",
        "",
        "## 4. Source URLs & Observation Audit Trail",
        "",
    ])
    for u in source_urls:
        lines.append(f"- {u}")

    markdown_report = "\n".join(lines)

    return LeadIntelligenceReport(
        id=f"rep-{uuid.uuid4().hex[:12]}",
        company_id=company.id,
        lead_id=lead_id,
        report_version="v1.1",
        generated_at=now_iso,
        summary_text=summary_text,
        company=company,
        score=score,
        snapshot=snapshot,
        verified_facts=verified_facts,
        tech_stack=tech_stack,
        contacts=contacts,
        verified_buying_signals=verified_buying,
        inferred_opportunities=inferred_ops,
        source_urls=source_urls,
        markdown_report=markdown_report,
    )
