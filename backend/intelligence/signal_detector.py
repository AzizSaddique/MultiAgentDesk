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
INLINE_COPYRIGHT_RE = re.compile(
    r"(?:©|&copy;|copyright)\s*(?:20\d{2}\s*[-–—]\s*)?20\d{2}[^\n.!?;]{0,80}",
    re.IGNORECASE,
)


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


def _extract_buying_signal_text(html: str) -> str:
    """
    Extracts body text for buying-signal scanning while excluding <footer>,
    role="contentinfo", script/style blocks, and inline copyright clauses so
    footer copyright years or footer boilerplate cannot leak into buying signals.
    """
    soup = BeautifulSoup(html, "html.parser")
    for el in soup.find_all(["footer", "script", "style", "noscript"]):
        el.decompose()
    for el in soup.find_all(attrs={"role": re.compile(r"^contentinfo$", re.I)}):
        el.decompose()
    raw_lines = soup.get_text("\n", strip=True)[:24000]
    cleaned_lines: List[str] = []
    for line in raw_lines.splitlines():
        clean_line = INLINE_COPYRIGHT_RE.sub(" ", line)
        clean_line = re.sub(r"[ \t]+", " ", clean_line).strip()
        if clean_line:
            cleaned_lines.append(clean_line)
    return "\n".join(cleaned_lines)[:18000]


def _extract_match_clause(text: str, start: int, end: int) -> Tuple[str, int]:
    """
    Extracts the enclosing sentence/line clause for a regex match without crossing
    HTML block newlines or unrelated sentences. Returns (clause_text, relative_match_offset).
    """
    left_bound = max(0, start - 160)
    right_bound = min(len(text), end + 160)

    # Find nearest block/sentence boundary to the left
    clause_start = left_bound
    for idx in range(start - 1, left_bound - 1, -1):
        ch = text[idx]
        if ch in "\n!?;":
            clause_start = idx + 1
            break
        if ch == "." and (idx + 1 >= len(text) or text[idx + 1].isspace()):
            clause_start = idx + 1
            break

    # Find nearest block/sentence boundary to the right
    clause_end = right_bound
    for idx in range(end, right_bound):
        ch = text[idx]
        if ch in "\n!?;":
            clause_end = idx
            break
        if ch == "." and (idx + 1 >= len(text) or text[idx + 1].isspace()):
            clause_end = idx + 1
            break

    clause = text[clause_start:clause_end].strip()
    rel_offset = max(0, start - clause_start)
    return clause, rel_offset


def _classify_evidence_freshness(
    *,
    snippet_window: str,
    page_dates: List[str],
    snapshot: WebsiteSnapshot,
    activity_status: str,
    current_year: int,
    match_offset: int = 0,
) -> Tuple[FreshnessStatus, Optional[str]]:
    """
    Deterministically classifies signal freshness into:
      'current' | 'stale' | 'historical' | 'undated'.

    Rules:
    1. Strip any copyright text from `snippet_window`. If the matched clause cites an explicit
       historical year (<= current_year - 2) — and is not superseded by a closer current year
       in that exact same clause — return 'historical' immediately (footer/copyright NEVER overrides).
    2. If the matched clause cites an explicit current year/date (>= current_year - 1) and the
       site is not parked, return 'current'.
    3. Otherwise evaluate page-level <time>/JSON-LD dates, site dormancy/parked status,
       sitemap lastmod, and active copyright year.
    4. No date anywhere -> 'undated' (NEVER promoted to 'current').
    """
    clean_window = INLINE_COPYRIGHT_RE.sub(" ", snippet_window or "")

    # 1. Inspect explicit ISO dates or years in the exact matched clause
    local_iso_dates = ISO_DATE_RE.findall(clean_window)
    year_matches = [
        (int(m.group(1)), m.start(), m.group(1))
        for m in YEAR_TOKEN_RE.finditer(clean_window)
        if 2005 <= int(m.group(1)) <= current_year + 1
    ]

    if year_matches:
        years_only = [y for y, _, _ in year_matches]
        max_local_year = max(years_only)
        min_local_year = min(years_only)

        # Pick the year closest to the matched signal phrase when a single clause mentions multiple years
        nearest_yr, _, nearest_str = min(year_matches, key=lambda item: abs(item[1] - match_offset))
        matching_iso = [d for d in local_iso_dates if d.startswith(str(nearest_yr))]
        best_str = max(matching_iso) if matching_iso else nearest_str

        if max_local_year <= current_year - 2:
            return "historical", best_str
        if min_local_year <= current_year - 2 and nearest_yr <= current_year - 2:
            return "historical", best_str
        if snapshot.is_parked:
            return "stale", best_str
        if nearest_yr >= current_year - 1:
            return "current", best_str
        return "historical", best_str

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
    # PART A: Buying-Signal Detection with Footer Exclusion & Per-Clause Freshness
    # ------------------------------------------------------------------
    # Bucket matches by freshness_status so historical & current clauses on the same page
    # remain cleanly separated (historical never overrides separate current evidence and vice versa).
    hiring_by_freshness: dict[FreshnessStatus, dict] = {}
    expansion_by_freshness: dict[FreshnessStatus, dict] = {}
    compliance_matches: List[str] = []
    compliance_url: Optional[str] = None

    def _record_bucket(
        buckets: dict,
        freshness: FreshnessStatus,
        term: str,
        clause: str,
        url: str,
        ev_date: Optional[str],
    ) -> None:
        entry = buckets.setdefault(
            freshness,
            {"terms": [], "clauses": [], "url": url, "date": ev_date},
        )
        if term.lower() not in [t.lower() for t in entry["terms"]]:
            entry["terms"].append(term)
        if clause and clause not in entry["clauses"]:
            entry["clauses"].append(clause)
        if ev_date and (not entry["date"] or ev_date > entry["date"]):
            entry["date"] = ev_date

    for page in pages:
        full_soup = BeautifulSoup(page.html, "html.parser")
        p_dates = _extract_page_dates(full_soup)
        buying_txt = _extract_buying_signal_text(page.html)
        full_txt = re.sub(r"\s+", " ", full_soup.get_text(" ", strip=True))[:18000]

        if page.page_role in ("careers", "homepage", "team_leadership"):
            for pat in HIRING_ROLE_PATTERNS:
                for m in re.finditer(pat, buying_txt, re.IGNORECASE):
                    clause, rel_off = _extract_match_clause(buying_txt, m.start(), m.end())
                    fr, ev_dt = _classify_evidence_freshness(
                        snippet_window=clause,
                        page_dates=p_dates,
                        snapshot=snapshot,
                        activity_status=activity_status,
                        current_year=current_year,
                        match_offset=rel_off,
                    )
                    _record_bucket(hiring_by_freshness, fr, m.group(0).strip(), clause, page.final_url, ev_dt)

        if page.page_role in ("news_blog", "homepage", "team_leadership"):
            for pat in EXPANSION_PATTERNS:
                for m in re.finditer(pat, buying_txt, re.IGNORECASE):
                    clause, rel_off = _extract_match_clause(buying_txt, m.start(), m.end())
                    fr, ev_dt = _classify_evidence_freshness(
                        snippet_window=clause,
                        page_dates=p_dates,
                        snapshot=snapshot,
                        activity_status=activity_status,
                        current_year=current_year,
                        match_offset=rel_off,
                    )
                    _record_bucket(expansion_by_freshness, fr, m.group(0).strip(), clause, page.final_url, ev_dt)

        for pat in COMPLIANCE_PATTERNS:
            m = re.search(pat, full_txt, re.IGNORECASE)
            if m and m.group(0).lower() not in [c.lower() for c in compliance_matches]:
                compliance_matches.append(m.group(0).strip())
                compliance_url = compliance_url or page.final_url

    ats_detections = [t for t in tech_stack if t.category == "hiring_ats"]
    if hiring_by_freshness:
        for fr in ("current", "historical", "stale", "undated"):
            bucket = hiring_by_freshness.get(fr)  # type: ignore[arg-type]
            if not bucket:
                continue
            terms = bucket["terms"]
            ev_dt = bucket["date"]
            src_url = bucket["url"]
            ev_ids: List[str] = [t.evidence_id for t in ats_detections] if fr == "current" else []
            ev_h = _add_ev(
                "hiring",
                "active_technical_hiring" if fr == "current" else f"{fr}_hiring_reference",
                f"{', '.join(terms[:5])} [freshness={fr}]",
                f"Hiring/role terms observed ({fr}, date={ev_dt or 'undated'}): {bucket['clauses'][0][:140]}",
                src_url,
            )
            ev_ids.append(ev_h.id)

            details = [f"Technical/engineering hiring wording observed ({', '.join(terms[:4])})"]
            if ats_detections and fr == "current":
                details.append(f"ATS integration detected ({', '.join(t.technology for t in ats_detections)})")
            if fr == "current":
                title = "Active Technical Hiring Signal"
                expl = "; ".join(details) + f" (freshness: current, date: {ev_dt})."
                conf = 0.92 if ats_detections else 0.85
            else:
                title = f"{fr.capitalize()} Hiring Reference (Not Counted as Current)"
                expl = "; ".join(details) + f" — classified as '{fr}' (date: {ev_dt or 'none'}); excluded from current buying signals."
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
                    freshness_status=fr,  # type: ignore[arg-type]
                    evidence_date=ev_dt,
                    evidence_ids=list(dict.fromkeys(ev_ids)),
                    observed_at=now_iso,
                )
            )
    elif ats_detections:
        ats_freshness, ats_ev_date = _classify_evidence_freshness(
            snippet_window="",
            page_dates=[],
            snapshot=snapshot,
            activity_status=activity_status,
            current_year=current_year,
        )
        ats_names = ", ".join(t.technology for t in ats_detections)
        title = (
            "Active Technical Hiring Signal"
            if ats_freshness == "current"
            else f"{ats_freshness.capitalize()} Hiring Reference (Not Counted as Current)"
        )
        expl = (
            f"ATS integration detected ({ats_names}) (freshness: current, date: {ats_ev_date})."
            if ats_freshness == "current"
            else f"ATS integration detected ({ats_names}) — classified as '{ats_freshness}' (date: {ats_ev_date or 'none'}); excluded from current buying signals."
        )
        signals.append(
            LeadSignal(
                id=f"sig-{uuid.uuid4().hex[:12]}",
                company_id=company_id,
                signal_class="buying_signal",
                claim_kind="verified_fact",
                category="hiring",
                title=title,
                explanation=expl,
                confidence=0.85 if ats_freshness == "current" else 0.55,
                freshness_status=ats_freshness,
                evidence_date=ats_ev_date,
                evidence_ids=list(dict.fromkeys(t.evidence_id for t in ats_detections)),
                observed_at=now_iso,
            )
        )

    for fr in ("current", "historical", "stale", "undated"):
        bucket = expansion_by_freshness.get(fr)  # type: ignore[arg-type]
        if not bucket:
            continue
        terms = bucket["terms"]
        ev_dt = bucket["date"]
        src_url = bucket["url"]
        clause_preview = bucket["clauses"][0][:140] if bucket["clauses"] else ", ".join(terms[:4])
        ev_exp = _add_ev(
            "expansion",
            "growth_or_funding_signal" if fr == "current" else f"{fr}_expansion_reference",
            f"{', '.join(terms[:4])} [freshness={fr}]",
            f"Expansion/funding language observed ({fr}, date={ev_dt or 'undated'}): {clause_preview}",
            src_url,
        )
        if fr == "current":
            exp_title = "Commercial Expansion / Funding Momentum"
            exp_expl = f"Public site references recent expansion/funding activity ({ev_dt}): {', '.join(terms[:4])}."
            exp_conf = 0.84
        else:
            exp_title = f"{fr.capitalize()} Expansion / Funding Mention (Not Counted as Current)"
            exp_expl = (
                f"Public site mentions {', '.join(terms[:4])}, but evidence freshness is '{fr}' "
                f"(date: {ev_dt or 'none'}); excluded from active buying signals."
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
                freshness_status=fr,  # type: ignore[arg-type]
                evidence_date=ev_dt,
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
