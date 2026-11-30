"""
Subphase A.3.6 — Explainable 100-Point Lead Scoring & Confidence Engine.

Scoring Rubric (100 Points Total — ZERO Points for Missing Evidence):
  1. Market & ICP Fit (0 - 25 pts)
  2. Agency Service Alignment (0 - 20 pts)
  3. Technical Need / Modernization Gap (0 - 20 pts)
  4. Buying Signals & Momentum (0 - 15 pts)
  5. Contact & Decision-Maker Reach (0 - 10 pts)
  6. Legitimacy & Evidence Depth (0 - 10 pts)

Explicit Modifiers / Caps:
  - Parked domain -> hard cap <= 15 (Tier 3)
  - Unreachable website -> hard cap <= 35
  - Competitor software agency -> -25 penalty

Separate Evidence Confidence Score (0.00 - 1.00):
  Measures how thoroughly verified the underlying evidence is (crawl completeness,
  multi-page corroboration, legal verification, and verified contact signals).
"""
import uuid
from datetime import datetime, timezone
from typing import List, Optional

from .markets import TARGET_MARKETS
from .models import (
    CompanyEntity,
    EvidenceItem,
    ExplainableLeadScore,
    LeadSignal,
    PublicContact,
    QualificationTier,
    ScoreDimensionBreakdown,
    ScorePenalty,
    TechStackDetection,
    WebsiteSnapshot,
)


def compute_explainable_lead_score(
    company: CompanyEntity,
    snapshot: WebsiteSnapshot,
    evidence: List[EvidenceItem],
    tech_stack: List[TechStackDetection],
    contacts: List[PublicContact],
    signals: List[LeadSignal],
    *,
    lead_id: Optional[str] = None,
    requested_markets: Optional[List[str]] = None,
    requested_services: Optional[List[str]] = None,
) -> ExplainableLeadScore:
    """Computes transparent 100-point fit score, separate confidence score, and tier."""
    now_iso = datetime.now(timezone.utc).isoformat()
    target_markets_set = {m.lower() for m in (requested_markets or TARGET_MARKETS)}
    breakdown: List[ScoreDimensionBreakdown] = []
    penalties: List[ScorePenalty] = []

    def _ev_ids_for(category: str, key_prefix: str = "") -> List[str]:
        return [
            e.id for e in evidence
            if e.category == category and (not key_prefix or e.claim_key.startswith(key_prefix))
        ]

    # ------------------------------------------------------------------
    # 1. Market & ICP Fit (Max 25 pts)
    # ------------------------------------------------------------------
    d1_pts = 0
    d1_notes: List[str] = []
    d1_ev: List[str] = []

    if company.country and company.country.lower() in target_markets_set:
        d1_pts += 10
        d1_notes.append(f"Verified target market ({company.country})")
        d1_ev.extend(_ev_ids_for("identity", "geographic_presence") or _ev_ids_for("identity", "registration_id"))
    else:
        d1_notes.append("Target market (USA/UK/CA/AU/DE) not verified")

    if company.business_model and company.business_model != "Unknown / Needs Review" and not company.is_competitor:
        d1_pts += 8
        d1_notes.append(f"B2B business model identified ({company.business_model})")
        d1_ev.extend(_ev_ids_for("business_model", "business_model"))
    elif company.is_competitor:
        d1_notes.append("Identified as software agency / potential competitor")
    else:
        d1_notes.append("Business model unconfirmed")

    if snapshot.pages_inspected >= 2 and company.activity_status == "active":
        d1_pts += 7
        d1_notes.append("Active multi-page B2B web presence")
        d1_ev.extend(_ev_ids_for("activity")[:2])
    elif snapshot.pages_inspected >= 1 and company.activity_status in ("active", "low_activity"):
        d1_pts += 3
        d1_notes.append(f"Operational website ({company.activity_status})")
        d1_ev.extend(_ev_ids_for("availability", "http_status"))

    d1_pts = min(25, d1_pts)
    breakdown.append(
        ScoreDimensionBreakdown(
            dimension="Market & ICP Fit",
            points_awarded=d1_pts,
            max_points=25,
            rationale="; ".join(d1_notes),
            evidence_ids=list(dict.fromkeys(d1_ev)),
        )
    )

    # ------------------------------------------------------------------
    # 2. Agency Service Alignment (Max 20 pts)
    # ------------------------------------------------------------------
    service_signals = [s for s in signals if s.signal_class == "service_fit"]
    if requested_services:
        req_set = {s.lower() for s in requested_services}
        aligned = [s for s in service_signals if s.category.lower() in req_set]
        other_svc = [s for s in service_signals if s.category.lower() not in req_set]
        ordered_services = aligned + other_svc
    else:
        ordered_services = sorted(service_signals, key=lambda x: x.confidence, reverse=True)

    d2_pts = 0
    d2_ev: List[str] = []
    if ordered_services:
        d2_pts += 12
        d2_ev.extend(ordered_services[0].evidence_ids)
        if len(ordered_services) >= 2:
            d2_pts += 8
            d2_ev.extend(ordered_services[1].evidence_ids)
        d2_rationale = f"Evidence aligns with {len(ordered_services)} agency service(s): {', '.join(s.category for s in ordered_services[:3])}"
    else:
        d2_rationale = "No verified domain evidence matching target agency services (0 pts)"

    d2_pts = min(20, d2_pts)
    breakdown.append(
        ScoreDimensionBreakdown(
            dimension="Agency Service Alignment",
            points_awarded=d2_pts,
            max_points=20,
            rationale=d2_rationale,
            evidence_ids=list(dict.fromkeys(d2_ev)),
        )
    )

    # ------------------------------------------------------------------
    # 3. Technical Need / Modernization Gap (Max 20 pts)
    # ------------------------------------------------------------------
    pain_points = [s for s in signals if s.signal_class == "pain_point"]
    d3_pts = 0
    d3_ev: List[str] = []
    if pain_points:
        # 7 pts per high-confidence pain point (>=0.80), 5 pts otherwise, capped at 20
        for pp in pain_points:
            d3_pts += 7 if pp.confidence >= 0.80 else 5
            d3_ev.extend(pp.evidence_ids)
        d3_pts = min(20, d3_pts)
        d3_rationale = f"{len(pain_points)} evidence-linked modernization/automation gap(s) detected"
    elif tech_stack:
        d3_pts = 4
        d3_ev.extend([t.evidence_id for t in tech_stack[:2]])
        d3_rationale = f"Tech stack fingerprinted ({len(tech_stack)} technologies); no acute legacy defects observed"
    else:
        d3_rationale = "No verifiable technical gaps or stack fingerprints observed (0 pts)"

    breakdown.append(
        ScoreDimensionBreakdown(
            dimension="Technical Need & Modernization Gap",
            points_awarded=d3_pts,
            max_points=20,
            rationale=d3_rationale,
            evidence_ids=list(dict.fromkeys(d3_ev)),
        )
    )

    # ------------------------------------------------------------------
    # 4. Buying Signals & Momentum (Max 15 pts)
    # ------------------------------------------------------------------
    buying_signals = [s for s in signals if s.signal_class == "buying_signal"]
    d4_pts = 0
    d4_ev: List[str] = []
    d4_notes: List[str] = []
    for bs in buying_signals:
        if bs.category == "hiring":
            d4_pts += 7
            d4_notes.append("Active technical hiring (+7)")
        elif bs.category == "expansion":
            d4_pts += 5
            d4_notes.append("Expansion/funding activity (+5)")
        elif bs.category == "compliance":
            d4_pts += 3
            d4_notes.append("Enterprise compliance posture (+3)")
        d4_ev.extend(bs.evidence_ids)
    d4_pts = min(15, d4_pts)
    if not d4_notes:
        d4_notes.append("No public buying signals observed (0 pts)")

    breakdown.append(
        ScoreDimensionBreakdown(
            dimension="Buying Signals & Momentum",
            points_awarded=d4_pts,
            max_points=15,
            rationale="; ".join(d4_notes),
            evidence_ids=list(dict.fromkeys(d4_ev)),
        )
    )

    # ------------------------------------------------------------------
    # 5. Contact & Decision-Maker Reach (Max 10 pts)
    # ------------------------------------------------------------------
    d5_pts = 0
    d5_ev: List[str] = []
    d5_notes: List[str] = []

    decision_makers = [c for c in contacts if c.contact_type == "decision_maker"]
    mx_verified_emails = [c for c in contacts if c.email and c.email_verification_status == "mx_verified_public"]
    public_emails = [c for c in contacts if c.email and c.email_verification_status in ("mx_verified_public", "publicly_listed")]
    phones_or_forms = [c for c in contacts if c.phone or c.contact_type == "contact_form"]

    if decision_makers:
        d5_pts += 4
        d5_ev.append(decision_makers[0].evidence_id)
        d5_notes.append(f"{len(decision_makers)} public decision-maker(s) identified (+4)")

    if mx_verified_emails:
        d5_pts += 4
        d5_ev.append(mx_verified_emails[0].evidence_id)
        d5_notes.append("MX-verified public business email (+4)")
    elif public_emails:
        d5_pts += 3
        d5_ev.append(public_emails[0].evidence_id)
        d5_notes.append("Public business email listed (+3)")

    if phones_or_forms:
        d5_pts += 2
        d5_ev.append(phones_or_forms[0].evidence_id)
        d5_notes.append("Public telephone or contact form available (+2)")

    if not d5_notes:
        d5_notes.append("No public decision-makers, emails, or contact forms observed (0 pts)")

    d5_pts = min(10, d5_pts)
    breakdown.append(
        ScoreDimensionBreakdown(
            dimension="Contact & Decision-Maker Reach",
            points_awarded=d5_pts,
            max_points=10,
            rationale="; ".join(d5_notes),
            evidence_ids=list(dict.fromkeys(d5_ev)),
        )
    )

    # ------------------------------------------------------------------
    # 6. Legitimacy & Evidence Depth (Max 10 pts)
    # ------------------------------------------------------------------
    d6_pts = 0
    d6_ev: List[str] = []
    d6_notes: List[str] = []

    if company.registration_id:
        d6_pts += 4
        d6_ev.extend(_ev_ids_for("identity", "registration_id"))
        d6_notes.append(f"Legal registry ID verified ({company.registration_id}) (+4)")
    elif company.legal_name:
        d6_pts += 2
        d6_ev.extend(_ev_ids_for("identity", "legal_name"))
        d6_notes.append("Legal entity suffix verified (+2)")

    if snapshot.http_status == 200 and snapshot.https_enforced and not snapshot.is_parked:
        d6_pts += 3
        d6_ev.extend(_ev_ids_for("tls", "https_enforced"))
        d6_notes.append("Healthy HTTPS website (+3)")

    unique_sources = {e.source_url for e in evidence if e.claim_kind == "verified_fact"}
    if len(unique_sources) >= 2 and len(evidence) >= 6:
        d6_pts += 3
        d6_notes.append(f"Multi-page corroboration ({len(unique_sources)} URLs, {len(evidence)} verified facts) (+3)")
    elif len(evidence) >= 3:
        d6_pts += 1
        d6_notes.append(f"Single-page evidence ({len(evidence)} verified facts) (+1)")

    if not d6_notes:
        d6_notes.append("Insufficient legitimacy or multi-page corroboration (0 pts)")

    d6_pts = min(10, d6_pts)
    breakdown.append(
        ScoreDimensionBreakdown(
            dimension="Legitimacy & Evidence Depth",
            points_awarded=d6_pts,
            max_points=10,
            rationale="; ".join(d6_notes),
            evidence_ids=list(dict.fromkeys(d6_ev)),
        )
    )

    # ------------------------------------------------------------------
    # Raw Total + Explicit Penalties & Caps
    # ------------------------------------------------------------------
    raw_total = sum(d.points_awarded for d in breakdown)
    total_score = raw_total

    if company.is_competitor:
        comp_ev = _ev_ids_for("business_model", "competitor_agency_cue")
        total_score = max(0, total_score - 25)
        penalties.append(
            ScorePenalty(
                code="COMPETITOR_AGENCY",
                points_delta=-25,
                reason="Software/digital agency detected; penalized by -25 (reviewable under partner toggle).",
                evidence_ids=comp_ev,
            )
        )

    if snapshot.is_parked:
        parked_ev = _ev_ids_for("identity", "parked_domain")
        if total_score > 15:
            penalties.append(
                ScorePenalty(
                    code="PARKED_DOMAIN_CAP",
                    points_delta=15 - total_score,
                    reason="Parked or placeholder domain detected; score hard-capped at 15 (Tier 3).",
                    evidence_ids=parked_ev,
                )
            )
            total_score = 15

    if company.activity_status == "unreachable" and total_score > 35:
        penalties.append(
            ScorePenalty(
                code="UNREACHABLE_SITE_CAP",
                points_delta=35 - total_score,
                reason="Website unreachable during inspection; score capped at 35.",
                evidence_ids=[],
            )
        )
        total_score = 35

    total_score = max(0, min(100, int(total_score)))

    # ------------------------------------------------------------------
    # Independent Evidence Confidence Score (0.00 - 1.00)
    # ------------------------------------------------------------------
    conf = 0.0
    if snapshot.http_status == 200:
        conf += 0.30
    if snapshot.pages_inspected >= 2:
        conf += 0.20
    if snapshot.pages_inspected >= 4:
        conf += 0.10
    if company.registration_id or company.legal_name:
        conf += 0.15
    if len(evidence) >= 8:
        conf += 0.15
    elif len(evidence) >= 4:
        conf += 0.08
    if public_emails or decision_makers:
        conf += 0.10
    confidence_score = round(max(0.0, min(1.0, conf)), 2)

    # Qualification Tier
    tier: QualificationTier
    if snapshot.is_parked or total_score < 50:
        tier = "tier_3"
    elif total_score >= 75 and confidence_score >= 0.65:
        tier = "tier_1"
    else:
        tier = "tier_2"

    recommended_services = list(dict.fromkeys(
        [s.category for s in ordered_services]
        + [p.category for p in pain_points if p.category]
    ))[:4]

    return ExplainableLeadScore(
        id=f"score-{uuid.uuid4().hex[:12]}",
        company_id=company.id,
        lead_id=lead_id,
        total_score=total_score,
        confidence_score=confidence_score,
        qualification_tier=tier,
        recommended_services=recommended_services,
        breakdown=breakdown,
        penalties=penalties,
        scoring_version="v1.0",
        scored_at=now_iso,
    )

