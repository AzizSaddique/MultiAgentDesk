"""
Subphase A.3.6 — Structured Lead Intelligence Report Builder.

Constructs timestamped JSON and Markdown dossiers strictly separating:
  Section A: VERIFIED FACTS (with clickable source URLs and UTC observation timestamps)
  Section B: INFERRED AGENCY OPPORTUNITIES (explicitly labeled, linked to verified evidence IDs)
"""
import uuid
from datetime import datetime, timezone
from typing import List, Optional

from .markets import TARGET_SERVICES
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
    """Assembles a complete, auditable LeadIntelligenceReport with Markdown rendering."""
    now_iso = datetime.now(timezone.utc).isoformat()
    verified_buying = [s for s in signals if s.signal_class == "buying_signal" and s.claim_kind == "verified_fact"]
    inferred_ops = [s for s in signals if s.claim_kind == "inferred_opportunity"]

    source_urls = list(dict.fromkeys([e.source_url for e in verified_facts if e.source_url]))
    if company.website_url and company.website_url not in source_urls:
        source_urls.insert(0, company.website_url)

    svc_labels = [_service_label(k) for k in score.recommended_services]
    loc = ", ".join(p for p in (company.city, company.country) if p) or "Location Unconfirmed"
    tier_label = score.qualification_tier.replace("_", " ").upper()

    summary_text = (
        f"{company.canonical_name} ({loc}) — Score {score.total_score}/100 ({tier_label}, "
        f"Confidence {int(score.confidence_score * 100)}%). "
        f"Legitimacy: {company.legitimacy_status}; Activity: {company.activity_status}. "
        f"Recommended services: {', '.join(svc_labels) if svc_labels else 'None confirmed yet'}."
    )

    ev_by_id = {e.id: e for e in verified_facts}
    lines: List[str] = [
        f"# Lead Intelligence Report: {company.canonical_name}",
        "",
        f"- **Generated At (UTC):** `{now_iso}`",
        f"- **Canonical Domain:** `{company.canonical_domain}` ({company.website_url})",
        f"- **Location:** {loc}",
        f"- **Legal Entity / Registration:** {company.legal_name or 'Not published'} | {company.registration_id or 'None observed'}",
        f"- **Business Model:** {company.business_model or 'Unknown / Needs Review'}"
        + (" *(Flagged: Potential Competitor Agency)*" if company.is_competitor else ""),
        f"- **Fit Score:** **{score.total_score} / 100** (`{tier_label}`) | **Evidence Confidence:** **{int(score.confidence_score * 100)}%**",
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
            f"{t.technology} {t.version}".strip() if t.version else t.technology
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
            email_info = f" | Email: `{c.email}` ({c.email_verification_status})" if c.email else ""
            phone_info = f" | Phone: `{c.phone}`" + (f" (`{c.phone_e164_preview}`)" if c.phone_e164_preview else "") if c.phone else ""
            lines.append(f"- **[{c.contact_type.upper()}]** {label}{role}{email_info}{phone_info} — Source: {src}")
    else:
        lines.append("- No publicly listed contacts or decision-makers observed (zero fabricated entries).")

    if verified_buying:
        lines.append("")
        lines.append("### Verified Buying Signals")
        for bs in verified_buying:
            cites = [ev_by_id[eid].source_url for eid in bs.evidence_ids if eid in ev_by_id]
            cite_str = ", ".join(dict.fromkeys(cites)) or company.website_url
            lines.append(f"- **{bs.title}** (Confidence {int(bs.confidence * 100)}%): {bs.explanation} — Source: {cite_str}")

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
        report_version="v1.0",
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

