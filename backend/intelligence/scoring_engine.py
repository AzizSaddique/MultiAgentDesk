"""
Subphase A.3.6 / A.3.9 — Explainable 100-Point Lead Scoring & Confidence Engine.

Scoring Rubric (100 Points Total — ZERO Points for Missing Evidence):
  1. Market & ICP Fit (0 - 25 pts)
  2. Agency Service Alignment (0 - 20 pts)
  3. Technical Need / Modernization Gap (0 - 20 pts)
  4. Buying Signals & Momentum (0 - 15 pts) — STRICTLY `freshness_status == 'current'` only!
  5. Contact & Decision-Maker Reach (0 - 10 pts) — Distinguishes domain MX vs mailbox verification
  6. Legitimacy & Evidence Depth (0 - 10 pts) — ZERO registry verification pts for regex alone!

Explicit Modifiers / Caps:
  - Parked domain -> hard cap <= 15 (Tier 3)
  - Unreachable website -> hard cap <= 35 (cannot be Tier 1)
  - Competitor software agency -> -25 penalty (cannot be Tier 1)
  - Unreachable / zero public reach channels -> cannot receive Tier 1 (capped at Tier 2)
  - Evidence contradictions -> -0.15 confidence penalty per contradiction
"""
import uuid
from datetime import datetime, timezone
from typing import List, Optional, Set

from .markets import MARKET_CONFIGS, TARGET_MARKETS, UNVERIFIED_REGISTRY_NOTICE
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


def _detect_evidence_contradictions(
    company: CompanyEntity,
    snapshot: WebsiteSnapshot,
    evidence: List[EvidenceItem],
    signals: List[LeadSignal],
) -> List[str]:
    """Detects factual contradictions across collected evidence records."""
    contradictions: List[str] = []

    # 1. Multi-country conflict: domain TLD country vs. extracted company country or registration IDs
    dom = (company.canonical_domain or "").lower()
    tld_country: Optional[str] = None
    for country_name, cfg in MARKET_CONFIGS.items():
        for tld in cfg["tlds"]:  # type: ignore[index]
            if dom.endswith(str(tld)):
                tld_country = country_name
                break
        if tld_country:
            break

    reg_countries: Set[str] = set()
    for ev in evidence:
        if ev.claim_key in ("registration_id_extracted_unverified", "registration_id"):
            val_upper = ev.claim_value.upper()
            if val_upper.startswith(("HRB", "HRA")):
                reg_countries.add("Germany")
            elif val_upper.startswith("UK-CO-"):
                reg_countries.add("UK")
            elif val_upper.startswith(("ABN", "ACN")):
                reg_countries.add("Australia")

    if tld_country and company.country and tld_country.lower() != company.country.lower():
        contradictions.append(
            f"Geographic contradiction: domain TLD indicates {tld_country} while extracted company country is {company.country}."
        )
    if len(reg_countries) > 1:
        contradictions.append(
            f"Multi-jurisdiction registration contradiction: extracted registration patterns span {', '.join(sorted(reg_countries))}."
        )
    elif tld_country and reg_countries and tld_country not in reg_countries:
        contradictions.append(
            f"Jurisdiction contradiction: domain TLD indicates {tld_country} while extracted registration ID indicates {', '.join(sorted(reg_countries))}."
        )

    # 2. Stale/dormant website paired with hiring or expansion text
    has_stale_or_hist_signal = any(
        s.signal_class == "buying_signal" and s.freshness_status in ("stale", "historical")
        for s in signals
    )
    if company.activity_status == "stale_or_dormant" and has_stale_or_hist_signal:
        contradictions.append(
            f"Freshness contradiction: site activity is 'stale_or_dormant' (copyright {snapshot.copyright_year or 'n/a'}) alongside hiring/expansion claims."
        )

    # 3. Parked domain paired with business/legal claims
    if snapshot.is_parked and (company.registration_id or company.business_model not in (None, "Unknown / Needs Review")):
        contradictions.append(
            "Legitimacy contradiction: parked-domain signature detected alongside corporate/business claims."
        )

    return contradictions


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
    """Computes transparent 100-point fit score, separate confidence score, contradictions, and tier."""
    now_iso = datetime.now(timezone.utc).isoformat()
    target_markets_set = {m.lower() for m in (requested_markets or TARGET_MARKETS)}
    breakdown: List[ScoreDimensionBreakdown] = []
    penalties: List[ScorePenalty] = []

    def _ev_ids_for(category: str, key_prefix: str = "") -> List[str]:
        return [
            e.id for e in evidence
            if e.claim_kind == "verified_fact"
            and e.category == category
            and (not key_prefix or e.claim_key.startswith(key_prefix))
        ]

    # ------------------------------------------------------------------
    # 1. Market & ICP Fit (Max 25 pts)
    # ------------------------------------------------------------------
    d1_pts = 0
    d1_notes: List[str] = []
    d1_ev: List[str] = []

    if company.country and company.country.lower() in target_markets_set:
        d1_pts += 10
        d1_notes.append(f"Observed target market ({company.country})")
        d1_ev.extend(
            _ev_ids_for("identity", "geographic_presence")
            or _ev_ids_for("identity", "registration_id")
        )
    else:
        d1_notes.append("Target market (USA/UK/CA/AU/DE) not observed")

    if company.business_model and company.business_model != "Unknown / Needs Review" and not company.is_competitor:
        d1_pts += 8
        d1_notes.append(f"B2B business model identified ({company.business_model})")
        d1_ev.extend(_ev_ids_for("business_model", "business_model"))
    elif company.is_competitor:
        d1_notes.append("Identified as software agency / potential competitor")
    else:
        d1_notes.append("Business model unconfirmed")

    if snapshot.pages_inspected >= 2 and company.activity_status == "active" and company.business_presence_observed:
        d1_pts += 7
        d1_notes.append("Active multi-page B2B web presence")
        d1_ev.extend(_ev_ids_for("activity")[:2])
    elif snapshot.pages_inspected >= 1 and company.activity_status in ("active", "low_activity") and company.business_presence_observed:
        d1_pts += 3
        d1_notes.append(f"Operational business website ({company.activity_status})")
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
    # 4. Buying Signals & Momentum (Max 15 pts) — STRICTLY current signals only!
    # ------------------------------------------------------------------
    current_buying = [
        s for s in signals
        if s.signal_class == "buying_signal" and s.freshness_status == "current"
    ]
    non_current_buying = [
        s for s in signals
        if s.signal_class == "buying_signal" and s.freshness_status != "current"
    ]
    d4_pts = 0
    d4_ev: List[str] = []
    d4_notes: List[str] = []
    for bs in current_buying:
        if bs.category == "hiring":
            d4_pts += 7
            d4_notes.append(f"Current technical hiring ({bs.evidence_date}) (+7)")
        elif bs.category == "expansion":
            d4_pts += 5
            d4_notes.append(f"Current expansion/funding activity ({bs.evidence_date}) (+5)")
        elif bs.category == "compliance":
            d4_pts += 3
            d4_notes.append("Current compliance posture observed (+3)")
        d4_ev.extend(bs.evidence_ids)

    d4_pts = min(15, d4_pts)
    if non_current_buying:
        d4_notes.append(
            f"{len(non_current_buying)} stale/historical/undated buying reference(s) excluded (0 pts)"
        )
    if not d4_notes:
        d4_notes.append("No current public buying signals observed (0 pts)")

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
    mx_valid_emails = [
        c for c in contacts
        if c.email and c.email_verification_status in ("domain_mx_valid", "mx_verified_public")
    ]
    public_emails = [
        c for c in contacts
        if c.email and c.email_verification_status in (
            "domain_mx_valid", "syntax_valid_mx_unchecked", "mx_verified_public", "publicly_listed"
        )
    ]
    phones_or_forms = [c for c in contacts if c.phone or c.contact_type == "contact_form"]

    if decision_makers:
        d5_pts += 4
        d5_ev.append(decision_makers[0].evidence_id)
        d5_notes.append(f"{len(decision_makers)} public decision-maker(s) identified (+4)")

    if mx_valid_emails:
        d5_pts += 4
        d5_ev.append(mx_valid_emails[0].evidence_id)
        d5_notes.append("Public business email (domain MX record exists; mailbox unverified) (+4)")
    elif public_emails:
        d5_pts += 3
        d5_ev.append(public_emails[0].evidence_id)
        d5_notes.append("Public business email listed (syntax valid; domain MX unchecked) (+3)")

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
    #    ZERO registry-verification points awarded for regex extraction alone!
    # ------------------------------------------------------------------
    d6_pts = 0
    d6_ev: List[str] = []
    d6_notes: List[str] = []

    if company.registry_verified:
        d6_pts += 4
        d6_ev.extend(_ev_ids_for("identity", "registration_id"))
        d6_notes.append(f"Authoritative corporate registry verified ({company.registration_id}) (+4)")
    else:
        if company.registration_id:
            d6_ev.extend(_ev_ids_for("identity", "registration_id"))
            d6_notes.append(
                f"{UNVERIFIED_REGISTRY_NOTICE} ({company.registration_id}; 0 registry verification pts)"
            )
        if company.legal_identity_extracted:
            d6_pts += 2
            d6_ev.extend(_ev_ids_for("identity", "legal_name") or _ev_ids_for("identity", "legal_page_present"))
            d6_notes.append("Self-published legal identity / notice markers extracted (+2)")

    if snapshot.http_status == 200 and snapshot.https_enforced and not snapshot.is_parked:
        d6_pts += 3
        d6_ev.extend(_ev_ids_for("tls", "https_enforced"))
        d6_notes.append("Healthy HTTPS website (+3)")

    verified_only = [e for e in evidence if e.claim_kind == "verified_fact"]
    unique_sources = {e.source_url for e in verified_only}
    if len(unique_sources) >= 2 and len(verified_only) >= 6:
        d6_pts += 3
        d6_notes.append(f"Multi-page corroboration ({len(unique_sources)} URLs, {len(verified_only)} verified facts) (+3)")
    elif len(verified_only) >= 3:
        d6_pts += 1
        d6_notes.append(f"Single-page evidence ({len(verified_only)} verified facts) (+1)")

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
                reason="Software/digital agency selling overlapping services detected; penalized by -25.",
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
    # Independent Evidence Confidence Score (0.00 - 1.00) + Contradiction Penalty
    # ------------------------------------------------------------------
    contradictions = _detect_evidence_contradictions(company, snapshot, verified_only, signals)

    conf = 0.0
    if snapshot.http_status == 200 and not snapshot.is_parked:
        conf += 0.30
    if snapshot.pages_inspected >= 2:
        conf += 0.20
    if snapshot.pages_inspected >= 4:
        conf += 0.10
    if company.registry_verified:
        conf += 0.20
    elif company.legal_identity_extracted:
        conf += 0.15
    elif company.business_presence_observed:
        conf += 0.08
    if len(verified_only) >= 8:
        conf += 0.15
    elif len(verified_only) >= 4:
        conf += 0.08
    if public_emails or decision_makers:
        conf += 0.10

    if contradictions:
        conf -= 0.15 * len(contradictions)
        penalties.append(
            ScorePenalty(
                code="EVIDENCE_CONTRADICTION",
                points_delta=0,
                reason=f"{len(contradictions)} evidence contradiction(s) detected; confidence reduced by {int(min(1.0, 0.15 * len(contradictions)) * 100)}%.",
                evidence_ids=[],
            )
        )

    confidence_score = round(max(0.0, min(1.0, conf)), 2)

    # Qualification Tier — unreachable sites & companies without any public reach channel CANNOT receive tier_1!
    has_public_reach = bool(public_emails or phones_or_forms)
    tier: QualificationTier
    if snapshot.is_parked or company.activity_status == "unreachable" or total_score < 50:
        tier = "tier_3"
    elif (
        total_score >= 75
        and confidence_score >= 0.65
        and company.activity_status == "active"
        and not company.is_competitor
        and has_public_reach
    ):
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
        contradictions=contradictions,
        scoring_version="v1.1",
        scored_at=now_iso,
    )
