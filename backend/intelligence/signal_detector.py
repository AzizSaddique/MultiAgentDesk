"""
Subphase A.3.6 / A.3.9 — Evidence-Backed Business Pain-Point & Buying-Signal Detector.

Strict Epistemic & Freshness Rules:
- Every Buying Signal classifies freshness strictly into:
  `current` | `stale` | `historical` | `undated`.
- Missing dates are NEVER treated as `current` (they are tagged `undated`).
- Dormant / stale websites (e.g., 2019 copyright / `stale_or_dormant`) and historical
  announcements (explicit year <= current_year - 2) NEVER emit current active buying signals;
  they are preserved as `stale` / `historical` evidence for audit transparency with 0 current
  buying-signal score points.
- Commercial expansion requires specific supporting evidence (concrete funding round/amount
  or explicit facility/geographic expansion) plus current date evidence.
- Every Pain Point and commercial maturity interpretation is strictly tagged
  `claim_kind = 'inferred_opportunity'` and MUST cite >= 1 verified EvidenceItem.
"""
import json
import re
import uuid
from datetime import datetime, timezone
from typing import List, Optional, Tuple

from bs4 import BeautifulSoup

from .models import EvidenceItem, FreshnessStatus, LeadSignal, TechStackDetection, WebsiteSnapshot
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

# Specific commercial expansion / funding patterns (no vague single-word triggers)
EXPANSION_PATTERNS = (
    r"\bseries\s+[a-d](?:\s+(?:funding|round|expansion|investment))?\b",
    r"\bseed\s+round\b",
    r"\braised\s+[$€£]\s*\d+(?:\.\d+)?\s*(?:m|million|b|billion)\b",
    r"\bopened\s+(?:a\s+)?new\s+(?:office|headquarters|facility|factory|plant)\b",
    r"\bnew\s+(?:office|headquarters|facility)\s+in\s+[A-Z][a-z]+\b",
    r"\bexpanding\s+(?:into|to|across)\s+(?:north\s+america|europe|uk|us|usa|germany|australia|canada)\b",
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

ISO_DATE_RE = re.compile(r"\b(20\d{2}-\d{2}-\d{2})\b")
YEAR_TOKEN_RE = re.compile(r"\b(20\d{2})\b")


def _extract_page_dates(soup: BeautifulSoup) -> List[str]:
    dates: List[str] = []
    for time_el in soup.find_all("time", attrs={"datetime": True}):
        m = re.match(r"^(20\d{2}-\d{2}-\d{2})", str(time_el.get("datetime") or ""))
        if m:
            dates.append(m.group(1))
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "")
            items = data if isinstance(data, list) else data.get("@graph", [data]) if isinstance(data, dict) else []
            for item in items:
                if not isinstance(item, dict):
                    continue
                for k in ("datePublished", "dateModified", "datePosted"):
                    v = item.get(k)
                    if isinstance(v, str) and re.match(r"^20\d{2}-\d{2}-\d{2}", v):
                        dates.append(v[:10])
        except Exception:
            pass
    return dates


def _classify_evidence_freshness(
    *,
    snippet_window: str,
    page_dates: List[str],
    snapshot: WebsiteSnapshot,
    activity_status: str,
    current_year: int,
) -> Tuple[FreshnessStatus, Optional[str]]:
    """
    Deterministically classifies signal freshness into:
      'current' | 'stale' | 'historical' | 'undated'.

    Rules:
    1. Explicit older year in the match context (<= current_year - 2) -> 'historical'.
    2. Parked or stale_or_dormant website (e.g. copyright <= current_year - 3 without
       newer page publication dates) -> 'stale'.
    3. Explicit recent date/year in match context, page <time>/JSON-LD, sitemap_lastmod,
       or active recent copyright (>= current_year - 1) -> 'current'.
    4. No date anywhere -> 'undated' (NEVER promoted to 'current').
    """
    # 1. Inspect explicit ISO dates or years in the local snippet window around the match
    local_iso_dates = ISO_DATE_RE.findall(snippet_window)
    local_years = [int(y) for y in YEAR_TOKEN_RE.findall(snippet_window) if 2005 <= int(y) <= current_year + 1]

    if local_years:
        max_local_year = max(local_years)
        min_local_year = min(local_years)
        best_local_str = max(local_iso_dates) if local_iso_dates else str(max_local_year)
        if max_local_year <= current_year - 2:
            return "historical", best_local_str
        # If the site itself is parked/dormant, still treat as stale unless explicitly dated current
        if snapshot.is_parked:
            return "stale", best_local_str
        if max_local_year >= current_year - 1 and min_local_year >= current_year - 1:
            return "current", best_local_str

    # 2. Check page-level publication dates (<time>, JSON-LD datePublished/datePosted)
    if page_dates:
        latest_page_date = max(page_dates)
        page_yr = int(latest_page_date[:4])
        if page_yr <= current_year - 2:
            return "historical", latest_page_date
        if not snapshot.is_parked and page_yr >= current_year - 1:
            return "current", latest_page_date

    # 3. Check site-wide freshness / dormancy indicators
    if snapshot.is_parked or activity_status == "stale_or_dormant":
        ev_dt = snapshot.latest_content_date or (str(snapshot.copyright_year) if snapshot.copyright_year else None)
        return "stale", ev_dt

    if snapshot.latest_content_date:
        ld_yr = int(snapshot.latest_content_date[:4])
        if ld_yr <= current_year - 2:
            return "stale", snapshot.latest_content_date
        if ld_yr >= current_year - 1:
            return "current", snapshot.latest_content_date

    if snapshot.copyright_year is not None:
        if snapshot.copyright_year <= current_year - 3:
            return "stale", str(snapshot.copyright_year)
        if snapshot.copyright_year >= current_year - 1:
            return "current", str(snapshot.copyright_year)
        # current_year - 2 copyright alone without newer dates is stale
        return "stale", str(snapshot.copyright_year)

    # 4. Missing date anywhere -> strictly 'undated' (NEVER treated as current)
    return "undated", None


def detect_pain_points_and_buying_signals(
    company_id: str,
    pages: List[FetchedPage],
    snapshot: WebsiteSnapshot,
    tech_stack: List[TechStackDetection],
    existing_evidence: List[EvidenceItem],
    business_model: str,
    *,
    activity_status: str = "unknown",
    lead_id: Optional[str] = None,
) -> Tuple[List[EvidenceItem], List[LeadSignal]]:
    """
    Returns (new_verified_evidence, list_of_LeadSignals [pain_points + buying_signals]).
    """
    now_dt = datetime.now(timezone.utc)
    now_iso = now_dt.isoformat()
    current_year = now_dt.year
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
    # PART A: Buying-Signal Detection with Strict Freshness Gating
    # ------------------------------------------------------------------
    hiring_matches: List[str] = []
    hiring_windows: List[str] = []
    hiring_page_dates: List[str] = []
    hiring_url: Optional[str] = None

    expansion_matches: List[str] = []
    expansion_windows: List[str] = []
    expansion_page_dates: List[str] = []
    expansion_url: Optional[str] = None

    compliance_matches: List[str] = []
    compliance_url: Optional[str] = None

    for page in pages:
        soup = BeautifulSoup(page.html, "html.parser")
        p_dates = _extract_page_dates(soup)
        txt = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))[:18000]

        if page.page_role in ("careers", "homepage", "team_leadership"):
            for pat in HIRING_ROLE_PATTERNS:
                m = re.search(pat, txt, re.IGNORECASE)
                if m and m.group(0).lower() not in [h.lower() for h in hiring_matches]:
                    hiring_matches.append(m.group(0).strip())
                    win = txt[max(0, m.start() - 100):min(len(txt), m.end() + 100)]
                    hiring_windows.append(win)
                    hiring_page_dates.extend(p_dates)
                    hiring_url = hiring_url or page.final_url

        if page.page_role in ("news_blog", "homepage", "team_leadership"):
            for pat in EXPANSION_PATTERNS:
                m = re.search(pat, txt, re.IGNORECASE)
                if m and m.group(0).lower() not in [e.lower() for e in expansion_matches]:
                    expansion_matches.append(m.group(0).strip())
                    win = txt[max(0, m.start() - 120):min(len(txt), m.end() + 120)]
                    expansion_windows.append(win)
                    expansion_page_dates.extend(p_dates)
                    expansion_url = expansion_url or page.final_url

        for pat in COMPLIANCE_PATTERNS:
            m = re.search(pat, txt, re.IGNORECASE)
            if m and m.group(0).lower() not in [c.lower() for c in compliance_matches]:
                compliance_matches.append(m.group(0).strip())
                compliance_url = compliance_url or page.final_url

    ats_detections = [t for t in tech_stack if t.category == "hiring_ats"]
    if hiring_matches or ats_detections:
        hiring_freshness, hiring_ev_date = _classify_evidence_freshness(
            snippet_window=" ".join(hiring_windows),
            page_dates=hiring_page_dates,
            snapshot=snapshot,
            activity_status=activity_status,
            current_year=current_year,
        )
        ev_ids: List[str] = [t.evidence_id for t in ats_detections]
        if hiring_matches and hiring_url:
            ev_h = _add_ev(
                "hiring",
                "active_technical_hiring" if hiring_freshness == "current" else f"{hiring_freshness}_hiring_reference",
                f"{', '.join(hiring_matches[:5])} [freshness={hiring_freshness}]",
                f"Hiring/role terms observed ({hiring_freshness}, date={hiring_ev_date or 'undated'}): {', '.join(hiring_matches[:5])}",
                hiring_url,
            )
            ev_ids.append(ev_h.id)

        if ev_ids:
            details = []
            if hiring_matches:
                details.append(f"Technical/engineering hiring wording observed ({', '.join(hiring_matches[:4])})")
            if ats_detections:
                details.append(f"ATS integration detected ({', '.join(t.technology for t in ats_detections)})")
            if hiring_freshness == "current":
                title = "Active Technical Hiring Signal"
                expl = "; ".join(details) + f" (freshness: current, date: {hiring_ev_date})."
                conf = 0.92 if (hiring_matches and ats_detections) else 0.85
            else:
                title = f"{hiring_freshness.capitalize()} Hiring Reference (Not Counted as Current)"
                expl = "; ".join(details) + f" — classified as '{hiring_freshness}' (date: {hiring_ev_date or 'none'}); excluded from current buying signals."
                conf = 0.55

            signals.append(
                LeadSignal(
                    id=f"sig-{uuid.uuid4().hex[:12]}",
                    company_id=company_id,
                    signal_class="buying_signal",
                    claim_kind="verified_fact",
                    category="hiring",
                    title=title,
                    explanation=expl,
                    confidence=conf,
                    freshness_status=hiring_freshness,
                    evidence_date=hiring_ev_date,
                    evidence_ids=list(dict.fromkeys(ev_ids)),
                    observed_at=now_iso,
                )
            )

    if expansion_matches and expansion_url:
        exp_freshness, exp_ev_date = _classify_evidence_freshness(
            snippet_window=" ".join(expansion_windows),
            page_dates=expansion_page_dates,
            snapshot=snapshot,
            activity_status=activity_status,
            current_year=current_year,
        )
        ev_exp = _add_ev(
            "expansion",
            "growth_or_funding_signal" if exp_freshness == "current" else f"{exp_freshness}_expansion_reference",
            f"{', '.join(expansion_matches[:4])} [freshness={exp_freshness}]",
            f"Expansion/funding language observed ({exp_freshness}, date={exp_ev_date or 'undated'}): {expansion_windows[0][:140]}",
            expansion_url,
        )
        if exp_freshness == "current":
            exp_title = "Commercial Expansion / Funding Momentum"
            exp_expl = f"Public site references recent expansion/funding activity ({exp_ev_date}): {', '.join(expansion_matches[:4])}."
            exp_conf = 0.84
        else:
            exp_title = f"{exp_freshness.capitalize()} Expansion / Funding Mention (Not Counted as Current)"
            exp_expl = (
                f"Public site mentions {', '.join(expansion_matches[:4])}, but evidence freshness is '{exp_freshness}' "
                f"(date: {exp_ev_date or 'none'}); excluded from active buying signals."
            )
            exp_conf = 0.50

        signals.append(
            LeadSignal(
                id=f"sig-{uuid.uuid4().hex[:12]}",
                company_id=company_id,
                signal_class="buying_signal",
                claim_kind="verified_fact",
                category="expansion",
                title=exp_title,
                explanation=exp_expl,
                confidence=exp_conf,
                freshness_status=exp_freshness,
                evidence_date=exp_ev_date,
                evidence_ids=[ev_exp.id],
                observed_at=now_iso,
            )
        )

    if compliance_matches and compliance_url:
        # Fact: compliance text observed on page. Commercial interpretation: inferred_opportunity (SIG-02).
        cmp_freshness, cmp_ev_date = _classify_evidence_freshness(
            snippet_window="",
            page_dates=[],
            snapshot=snapshot,
            activity_status=activity_status,
            current_year=current_year,
        )
        ev_cmp = _add_ev(
            "compliance",
            "enterprise_compliance_markers",
            ", ".join(compliance_matches[:4]),
            f"Self-published compliance/certification text observed: {', '.join(compliance_matches[:4])}",
            compliance_url,
        )
        signals.append(
            LeadSignal(
                id=f"sig-{uuid.uuid4().hex[:12]}",
                company_id=company_id,
                signal_class="buying_signal",
                claim_kind="inferred_opportunity",
                category="compliance",
                title="Inferred Enterprise Compliance Posture",
                explanation=(
                    f"Self-published security/quality standards ({', '.join(compliance_matches[:4])}) observed on public pages; "
                    "inferred indicator of enterprise operational maturity (requires human review)."
                ),
                confidence=0.80 if cmp_freshness == "current" else 0.55,
                freshness_status=cmp_freshness,
                evidence_date=cmp_ev_date,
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
                    freshness_status="current",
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
                    freshness_status="current",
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
                freshness_status="current",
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
                    freshness_status="current",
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
                    freshness_status="current",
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
                    freshness_status="current",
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
                    freshness_status="current",
                    evidence_ids=[bm_ev.id],
                    observed_at=now_iso,
                )
            )

    return new_evidence, signals
