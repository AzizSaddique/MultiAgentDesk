"""
Subphase A.3.6 — Evidence-Backed Business Pain-Point & Buying-Signal Detector.

Strict Epistemic Rule:
- Every Buying Signal cites observable public facts (careers/ATS roles, recent press/expansion,
  enterprise compliance badges, developer/API ecosystem).
- Every Pain Point is strictly tagged `claim_kind = 'inferred_opportunity'` and MUST cite
  >= 1 verified EvidenceItem (if no supporting fact exists, zero pain points are emitted).
"""
import re
import uuid
from datetime import datetime, timezone
from typing import List, Optional, Tuple

from bs4 import BeautifulSoup

from .models import EvidenceItem, LeadSignal, TechStackDetection, WebsiteSnapshot
from .page_collector import FetchedPage


HIRING_ROLE_PATTERNS = (
    r"\b(?:senior|lead|staff|principal)?\s*(?:ai|ml|machine\s+learning|llm)\s+engineer\b",
    r"\b(?:software|full[\-\s]?stack|backend|frontend|cloud|devops|platform|mobile|ios|android)\s+(?:engineer|developer)\b",
    r"\b(?:embedded|firmware|robotics|ros|ros2|iot|automation|mechatronics)\s+(?:engineer|developer)\b",
    r"\bsoftwareentwickler\b",
    r"\bembedded[\-\s]?entwickler\b",
    r"\bwe\s+are\s+hiring\b",
    r"\bopen\s+(?:positions|roles)\b",
    r"\boffene\s+stellen\b",
)

EXPANSION_PATTERNS = (
    r"\bseries\s+[a-d]\b",
    r"\bseed\s+round\b",
    r"\braised\s+[$€£]\s*\d+(?:\.\d+)?\s*(?:m|million|b|billion)\b",
    r"\bnew\s+(?:office|headquarters|facility|product\s+launch)\b",
    r"\bexpanding\s+(?:into|to)\s+(?:north\s+america|europe|uk|us|usa|germany|australia|canada)\b",
    r"\bstrategic\s+partnership\b",
)

COMPLIANCE_PATTERNS = (
    r"\bsoc\s*2\b",
    r"\biso\s*27001\b",
    r"\biso\s*9001\b",
    r"\bhipaa\b",
    r"\bgdpr\s+compliant\b",
    r"\btisax\b",
    r"\bce\s+certified\b",
)


def detect_pain_points_and_buying_signals(
    company_id: str,
    pages: List[FetchedPage],
    snapshot: WebsiteSnapshot,
    tech_stack: List[TechStackDetection],
    existing_evidence: List[EvidenceItem],
    business_model: str,
    *,
    lead_id: Optional[str] = None,
) -> Tuple[List[EvidenceItem], List[LeadSignal]]:
    """
    Returns (new_verified_evidence, list_of_LeadSignals [pain_points + buying_signals]).
    """
    now_iso = datetime.now(timezone.utc).isoformat()
    new_evidence: List[EvidenceItem] = []
    signals: List[LeadSignal] = []

    def _add_ev(category: str, key: str, val: str, snippet: str, src: str, method: str = "dom_pattern", conf: float = 0.9) -> EvidenceItem:
        ev = EvidenceItem(
            id=f"ev-{uuid.uuid4().hex[:12]}",
            company_id=company_id,
            lead_id=lead_id,
            claim_kind="verified_fact",
            category=category,
            claim_key=key,
            claim_value=val,
            evidence_snippet=(snippet or "")[:240],
            source_url=src,
            extraction_method=method,
            confidence=conf,
            observed_at=now_iso,
        )
        new_evidence.append(ev)
        return ev

    # ------------------------------------------------------------------
    # PART A: Buying-Signal Detection (Grounded in Observable Page Facts)
    # ------------------------------------------------------------------
    hiring_matches: List[str] = []
    hiring_url: Optional[str] = None
    expansion_matches: List[str] = []
    expansion_url: Optional[str] = None
    compliance_matches: List[str] = []
    compliance_url: Optional[str] = None

    for page in pages:
        soup = BeautifulSoup(page.html, "html.parser")
        txt = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))[:18000]

        if page.page_role in ("careers", "homepage", "team_leadership"):
            for pat in HIRING_ROLE_PATTERNS:
                m = re.search(pat, txt, re.IGNORECASE)
                if m and m.group(0).lower() not in [h.lower() for h in hiring_matches]:
                    hiring_matches.append(m.group(0).strip())
                    hiring_url = hiring_url or page.final_url

        if page.page_role in ("news_blog", "homepage", "team_leadership"):
            for pat in EXPANSION_PATTERNS:
                m = re.search(pat, txt, re.IGNORECASE)
                if m and m.group(0).lower() not in [e.lower() for e in expansion_matches]:
                    expansion_matches.append(m.group(0).strip())
                    expansion_url = expansion_url or page.final_url

        for pat in COMPLIANCE_PATTERNS:
            m = re.search(pat, txt, re.IGNORECASE)
            if m and m.group(0).lower() not in [c.lower() for c in compliance_matches]:
                compliance_matches.append(m.group(0).strip())
                compliance_url = compliance_url or page.final_url

    ats_detections = [t for t in tech_stack if t.category == "hiring_ats"]
    if hiring_matches or ats_detections:
        ev_ids: List[str] = [t.evidence_id for t in ats_detections]
        if hiring_matches and hiring_url:
            ev_h = _add_ev(
                "hiring",
                "active_technical_hiring",
                ", ".join(hiring_matches[:5]),
                f"Hiring/role terms observed: {', '.join(hiring_matches[:5])}",
                hiring_url,
            )
            ev_ids.append(ev_h.id)
        if ev_ids:
            details = []
            if hiring_matches:
                details.append(f"Open technical/engineering roles observed ({', '.join(hiring_matches[:4])})")
            if ats_detections:
                details.append(f"Active ATS platform detected ({', '.join(t.technology for t in ats_detections)})")
            signals.append(
                LeadSignal(
                    id=f"sig-{uuid.uuid4().hex[:12]}",
                    company_id=company_id,
                    signal_class="buying_signal",
                    claim_kind="verified_fact",
                    category="hiring",
                    title="Active Technical Hiring Signal",
                    explanation="; ".join(details) + ".",
                    confidence=0.92 if (hiring_matches and ats_detections) else 0.85,
                    evidence_ids=list(dict.fromkeys(ev_ids)),
                    observed_at=now_iso,
                )
            )

    if expansion_matches and expansion_url:
        ev_exp = _add_ev(
            "expansion",
            "growth_or_funding_signal",
            ", ".join(expansion_matches[:4]),
            f"Expansion/funding language observed: {', '.join(expansion_matches[:4])}",
            expansion_url,
        )
        signals.append(
            LeadSignal(
                id=f"sig-{uuid.uuid4().hex[:12]}",
                company_id=company_id,
                signal_class="buying_signal",
                claim_kind="verified_fact",
                category="expansion",
                title="Commercial Expansion / Funding Momentum",
                explanation=f"Public site references recent expansion/funding activity: {', '.join(expansion_matches[:4])}.",
                confidence=0.84,
                evidence_ids=[ev_exp.id],
                observed_at=now_iso,
            )
        )

    if compliance_matches and compliance_url:
        ev_cmp = _add_ev(
            "compliance",
            "enterprise_compliance_markers",
            ", ".join(compliance_matches[:4]),
            f"Enterprise compliance markers observed: {', '.join(compliance_matches[:4])}",
            compliance_url,
        )
        signals.append(
            LeadSignal(
                id=f"sig-{uuid.uuid4().hex[:12]}",
                company_id=company_id,
                signal_class="buying_signal",
                claim_kind="verified_fact",
                category="compliance",
                title="Enterprise Maturity & Compliance Posture",
                explanation=f"Verified enterprise security/quality standards ({', '.join(compliance_matches[:4])}) indicate B2B budget maturity.",
                confidence=0.90,
                evidence_ids=[ev_cmp.id],
                observed_at=now_iso,
            )
        )

    # ------------------------------------------------------------------
    # PART B: Evidence-Based Pain Points (Strictly `inferred_opportunity`)
    # ------------------------------------------------------------------
    all_ev = list(existing_evidence) + new_evidence

    def _find_ev(key: str) -> Optional[EvidenceItem]:
        return next((e for e in all_ev if e.claim_key == key), None)

    # 1. Missing HTTPS
    if snapshot.http_status == 200 and not snapshot.https_enforced:
        tls_ev = _find_ev("https_enforced")
        if tls_ev:
            signals.append(
                LeadSignal(
                    id=f"sig-{uuid.uuid4().hex[:12]}",
                    company_id=company_id,
                    signal_class="pain_point",
                    claim_kind="inferred_opportunity",
                    category="backend_cloud",
                    title="Missing HTTPS / Transport Security Modernization",
                    explanation="Public website loaded over plaintext HTTP without HTTPS enforcement, indicating infrastructure modernization need.",
                    confidence=0.90,
                    evidence_ids=[tls_ev.id],
                    observed_at=now_iso,
                )
            )

    # 2. Missing Mobile Viewport
    if snapshot.http_status == 200 and snapshot.has_mobile_viewport is False:
        vp_ev = _find_ev("mobile_viewport")
        if vp_ev:
            signals.append(
                LeadSignal(
                    id=f"sig-{uuid.uuid4().hex[:12]}",
                    company_id=company_id,
                    signal_class="pain_point",
                    claim_kind="inferred_opportunity",
                    category="web_mobile_apps",
                    title="Missing Responsive Mobile Viewport Configuration",
                    explanation="Homepage omits <meta name='viewport'>, signaling likely mobile UX degradation and web modernization opportunity.",
                    confidence=0.82,
                    evidence_ids=[vp_ev.id],
                    observed_at=now_iso,
                )
            )

    # 3. Slow TTFB or Heavy Payload
    avail_ev = _find_ev("http_status")
    if avail_ev and snapshot.ttfb_ms is not None and snapshot.ttfb_ms >= 1500:
        signals.append(
            LeadSignal(
                id=f"sig-{uuid.uuid4().hex[:12]}",
                company_id=company_id,
                signal_class="pain_point",
                claim_kind="inferred_opportunity",
                category="backend_cloud",
                title="Slow Server Response Latency (TTFB >= 1.5s)",
                explanation=f"Homepage Time-to-First-Byte measured {snapshot.ttfb_ms}ms, suggesting backend caching, CDN, or cloud architecture optimization opportunity.",
                confidence=0.80,
                evidence_ids=[avail_ev.id],
                observed_at=now_iso,
            )
        )

    # 4. Outdated CMS or Legacy jQuery 1.x/2.x
    for det in tech_stack:
        t_low = det.technology.lower()
        ver = det.version or ""
        if t_low == "wordpress" and ver and (ver.startswith("4.") or ver.startswith("5.")):
            signals.append(
                LeadSignal(
                    id=f"sig-{uuid.uuid4().hex[:12]}",
                    company_id=company_id,
                    signal_class="pain_point",
                    claim_kind="inferred_opportunity",
                    category="custom_software",
                    title=f"Outdated WordPress Version ({ver}) Modernization Opportunity",
                    explanation=f"Public generator tag reports WordPress {ver}; outdated CMS versions create maintenance and security friction suited for custom web modernization.",
                    confidence=0.86,
                    evidence_ids=[det.evidence_id],
                    observed_at=now_iso,
                )
            )
        elif t_low == "jquery" and ver and (ver.startswith("1.") or ver.startswith("2.")):
            signals.append(
                LeadSignal(
                    id=f"sig-{uuid.uuid4().hex[:12]}",
                    company_id=company_id,
                    signal_class="pain_point",
                    claim_kind="inferred_opportunity",
                    category="web_mobile_apps",
                    title=f"Legacy Frontend Stack (jQuery {ver})",
                    explanation=f"Detected legacy jQuery {ver} dependency; indicates potential benefit from modern React/TypeScript frontend architecture.",
                    confidence=0.82,
                    evidence_ids=[det.evidence_id],
                    observed_at=now_iso,
                )
            )

    # 5. Manual Conversion / Missing Self-Service Portal on Active B2B Site
    if snapshot.http_status == 200 and not snapshot.is_parked and avail_ev:
        if not snapshot.has_booking_widget and not snapshot.has_customer_portal:
            signals.append(
                LeadSignal(
                    id=f"sig-{uuid.uuid4().hex[:12]}",
                    company_id=company_id,
                    signal_class="pain_point",
                    claim_kind="inferred_opportunity",
                    category="ai_automation",
                    title="No Visible Self-Service Portal or Automated Scheduling",
                    explanation="Inspected public pages show no customer self-service portal or automated demo/booking workflow; opportunity for AI inquiry triage or client portal.",
                    confidence=0.68,
                    evidence_ids=[avail_ev.id],
                    observed_at=now_iso,
                )
            )

    # 6. Hardware / IoT / Robotics Company Without Visible Mobile App Links
    if business_model in ("IoT / Connected Hardware Maker", "Robotics / Automation OEM or Integrator"):
        has_mobile_app = any(t.technology in ("Apple App Store App", "Google Play App") for t in tech_stack)
        bm_ev = _find_ev("business_model")
        if not has_mobile_app and bm_ev:
            signals.append(
                LeadSignal(
                    id=f"sig-{uuid.uuid4().hex[:12]}",
                    company_id=company_id,
                    signal_class="pain_point",
                    claim_kind="inferred_opportunity",
                    category="web_mobile_apps",
                    title="Connected Hardware / Robotics Without Visible Companion Mobile App",
                    explanation="Public site evidences IoT/robotics hardware offerings without visible iOS/Android companion app links; opportunity for companion mobile/cloud control interfaces.",
                    confidence=0.70,
                    evidence_ids=[bm_ev.id],
                    observed_at=now_iso,
                )
            )

    return new_evidence, signals

