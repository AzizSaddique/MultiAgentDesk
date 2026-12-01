"""
Subphase A.3.4 / A.3.9 — Business Model, Entity Classification & 6-Agency-Service Fit Classifier.

Separates:
- `entity_classification`: buyer | agency | technology_vendor | consultancy | unknown
- `is_competitor`: True ONLY when affirmative evidence shows the company actively sells
  overlapping software/engineering agency services (never triggered by historical buyer mentions
  such as "Previously we hired a digital agency").
- Evidence-linked `inferred_opportunity` signals for our 6 target agency services.
"""
import re
import uuid
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

from bs4 import BeautifulSoup

from .markets import TARGET_SERVICES
from .models import EntityClassification, EvidenceItem, LeadSignal, TechStackDetection, WebsiteSnapshot
from .page_collector import FetchedPage


# (archetype_name, entity_classification, cue_patterns, is_agency_or_consultancy)
BUSINESS_MODEL_RULES: List[Tuple[str, EntityClassification, List[str], bool]] = [
    (
        "Robotics / Automation OEM or Integrator",
        "technology_vendor",
        [r"\brobotics?\b", r"\bautonomous\s+mobile\s+robot\b", r"\bamr\b", r"\bagv\b", r"\bplc\b", r"\bscada\b", r"\bindustrial\s+automation\b", r"\bmechatronics\b", r"\bcobot\b", r"\bros2?\b"],
        False,
    ),
    (
        "IoT / Connected Hardware Maker",
        "technology_vendor",
        [r"\biot\b", r"\binternet\s+of\s+things\b", r"\bembedded\s+systems?\b", r"\bfirmware\b", r"\bsmart\s+sensors?\b", r"\btelemetry\b", r"\bconnected\s+devices?\b", r"\blorawan\b", r"\bbluetooth\s+low\s+energy\b", r"\bedge\s+devices?\b"],
        False,
    ),
    (
        "Industrial / Manufacturing / Energy",
        "buyer",
        [r"\bmanufacturing\b", r"\bfabrication\b", r"\bindustrial\s+equipment\b", r"\benergy\s+storage\b", r"\bsolar\s+epc\b", r"\bwarehouse\s+operations?\b", r"\bsupply\s+chain\b", r"\bfreight\b", r"\blogistics\b"],
        False,
    ),
    (
        "B2B SaaS / Software Product",
        "technology_vendor",
        [r"\bpricing\b", r"\bbook\s+a\s+demo\b", r"\bstart\s+free\s+trial\b", r"\bplatform\b", r"\bsaas\b", r"\benterprise\s+(?:plan|ai|software)\b", r"\bai\s+automation\b", r"\bmicroservices\b", r"\bapi\s+documentation\b", r"\bintegrations\b"],
        False,
    ),
    (
        "E-Commerce / Marketplace",
        "buyer",
        [r"\badd\s+to\s+cart\b", r"\bcheckout\b", r"\bmarketplace\b", r"\bshop\s+now\b", r"\bstorefront\b"],
        False,
    ),
    (
        "IT / Technology Consultancy",
        "consultancy",
        [
            r"\bit\s+consultancy\b", r"\btechnology\s+consultancy\b", r"\bmanagement\s+consulting\b",
            r"\bdigital\s+transformation\s+consultancy\b", r"\badvisory\s+services\b",
        ],
        True,
    ),
    (
        "Software Agency / Consultancy (Potential Competitor)",
        "agency",
        [
            r"\bsoftware\s+development\s+agency\b",
            r"\bcustom\s+software\s+agency\b",
            r"\bweb\s+development\s+agency\b",
            r"\bdigital\s+agency\b",
            r"\bwe\s+build\s+custom\s+software\s+for\s+clients\b",
            r"\bcustom\s+software\s+for\s+clients\b",
            r"\boutsource\s+software\b",
            r"\bstaff\s+augmentation\b",
            r"\bdedicated\s+development\s+team\b",
            r"\bhire\s+our\s+developers\b",
        ],
        True,
    ),
]

# Negative context patterns immediately preceding an agency phrase (indicates buyer, NOT competitor!)
NEGATIVE_AGENCY_CONTEXT_RE = re.compile(
    r"(?:previously|formerly|used\s+to|we\s+hired|hired\s+a|hired\s+an|worked\s+with\s+a|"
    r"working\s+with\s+a|partnered\s+with\s+a|replace\s+our|replacing\s+our|instead\s+of\s+a|"
    r"not\s+an?|no\s+agencies|no\s+recruiters|avoid\s+hiring\s+a)\s*$",
    re.IGNORECASE,
)

# Strong agency primary-positioning phrases (when appearing in <title>, <h1>, or <meta description>)
AGENCY_PRIMARY_RE = re.compile(
    r"\b(?:software\s+development\s+agency|custom\s+software\s+agency|web\s+development\s+agency|"
    r"digital\s+agency|staff\s+augmentation|dedicated\s+development\s+team|software\s+outsourcing)\b",
    re.IGNORECASE,
)


def _match_non_negated(pattern: str, text: str) -> Optional[str]:
    """Finds first regex match not preceded by negative/historical buyer context."""
    for m in re.finditer(pattern, text, re.IGNORECASE):
        prefix = text[max(0, m.start() - 70):m.start()]
        if NEGATIVE_AGENCY_CONTEXT_RE.search(prefix):
            continue
        return m.group(0)
    return None


def _extract_primary_positioning(soup: BeautifulSoup) -> str:
    parts: List[str] = []
    if soup.title and soup.title.string:
        parts.append(soup.title.string.strip())
    meta_desc = soup.find("meta", attrs={"name": re.compile(r"^description$", re.I)})
    if meta_desc and meta_desc.get("content"):
        parts.append(str(meta_desc.get("content")).strip())
    for h1 in soup.find_all("h1")[:3]:
        parts.append(h1.get_text(" ", strip=True))
    return " ".join(parts)


def classify_business_model_and_service_fit(
    company_id: str,
    pages: List[FetchedPage],
    snapshot: WebsiteSnapshot,
    tech_stack: List[TechStackDetection],
    existing_evidence: List[EvidenceItem],
    *,
    lead_id: Optional[str] = None,
    fallback_description: str = "",
) -> Tuple[str, EntityClassification, bool, List[EvidenceItem], List[LeadSignal]]:
    """
    Returns (business_model, entity_classification, is_competitor, new_verified_evidence, inferred_service_fit_signals).
    Every inferred service-fit signal strictly cites >= 1 verified EvidenceItem.
    """
    now_iso = datetime.now(timezone.utc).isoformat()
    new_evidence: List[EvidenceItem] = []
    service_signals: List[LeadSignal] = []

    if not pages and not fallback_description:
        return "Unknown / Needs Review", "unknown", False, [], []

    # Build searchable text map per page + primary positioning (<title>/<h1>/<meta description>)
    page_texts: List[Tuple[str, str]] = []
    primary_texts: List[Tuple[str, str]] = []
    for p in pages:
        soup = BeautifulSoup(p.html, "html.parser")
        primary_texts.append((p.final_url, _extract_primary_positioning(soup)))
        # Remove script/style/noscript noise before body text extraction
        for noisy in soup.find_all(["script", "style", "noscript"]):
            noisy.decompose()
        txt = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))[:15000]
        page_texts.append((p.final_url, txt))

    if not page_texts and fallback_description:
        page_texts.append((snapshot.final_url or snapshot.requested_url, fallback_description))
        primary_texts.append((snapshot.final_url or snapshot.requested_url, fallback_description))

    # 1. Score all business archetypes with context-aware competitor detection
    best_non_agency_model = "Unknown / Needs Review"
    best_non_agency_class: EntityClassification = "unknown"
    best_non_agency_hits = 0
    best_non_agency_matches: List[str] = []
    best_non_agency_url = page_texts[0][0]

    agency_hits: List[str] = []
    agency_url = page_texts[0][0]
    consultancy_hits: List[str] = []
    consultancy_url = page_texts[0][0]

    agency_in_primary = False
    for src_url, ptxt in primary_texts:
        m_prim = _match_non_negated(AGENCY_PRIMARY_RE.pattern, ptxt)
        if m_prim:
            agency_in_primary = True
            agency_url = src_url
            if m_prim.lower() not in [h.lower() for h in agency_hits]:
                agency_hits.append(m_prim)

    for model_name, ent_class, patterns, is_agency_group in BUSINESS_MODEL_RULES:
        hits: List[str] = []
        hit_url = page_texts[0][0]
        for pat in patterns:
            for src_url, txt in page_texts:
                matched = _match_non_negated(pat, txt) if is_agency_group else None
                if not is_agency_group:
                    m = re.search(pat, txt, re.IGNORECASE)
                    matched = m.group(0) if m else None
                if matched:
                    hits.append(matched)
                    hit_url = src_url
                    break

        if ent_class == "agency":
            for h in hits:
                if h.lower() not in [x.lower() for x in agency_hits]:
                    agency_hits.append(h)
            if hits:
                agency_url = hit_url
        elif ent_class == "consultancy":
            consultancy_hits = hits
            if hits:
                consultancy_url = hit_url
        else:
            if len(hits) > best_non_agency_hits:
                best_non_agency_hits = len(hits)
                best_non_agency_model = model_name
                best_non_agency_class = ent_class
                best_non_agency_matches = hits
                best_non_agency_url = hit_url

    # Determine competitor status strictly from affirmative selling evidence
    is_competitor = False
    if agency_in_primary:
        is_competitor = True
    elif len(agency_hits) >= 2 and len(agency_hits) >= best_non_agency_hits:
        is_competitor = True
    elif len(agency_hits) >= 2 and best_non_agency_class not in ("buyer", "technology_vendor"):
        is_competitor = True

    if is_competitor:
        best_model = "Software Agency / Consultancy (Potential Competitor)"
        entity_classification: EntityClassification = "agency"
        best_matches = agency_hits
        best_src_url = agency_url
        best_hits = len(agency_hits)
    elif len(consultancy_hits) >= 1 and len(consultancy_hits) >= best_non_agency_hits:
        best_model = "IT / Technology Consultancy"
        entity_classification = "consultancy"
        best_matches = consultancy_hits
        best_src_url = consultancy_url
        best_hits = len(consultancy_hits)
    elif best_non_agency_hits >= 1:
        best_model = best_non_agency_model
        entity_classification = best_non_agency_class
        best_matches = best_non_agency_matches
        best_src_url = best_non_agency_url
        best_hits = best_non_agency_hits
    else:
        best_model = "Unknown / Needs Review"
        entity_classification = "unknown"
        best_matches = []
        best_src_url = page_texts[0][0]
        best_hits = 0

    if best_hits >= 1:
        ev_bm = EvidenceItem(
            id=f"ev-{uuid.uuid4().hex[:12]}",
            company_id=company_id,
            lead_id=lead_id,
            claim_kind="verified_fact",
            category="business_model",
            claim_key="business_model",
            claim_value=f"{best_model} [{entity_classification}]",
            evidence_snippet=f"Matched domain cues: {', '.join(best_matches[:5])}",
            source_url=best_src_url,
            extraction_method="dom_pattern",
            confidence=min(0.95, 0.65 + 0.1 * len(best_matches)),
            observed_at=now_iso,
        )
        new_evidence.append(ev_bm)

    if is_competitor:
        ev_comp = EvidenceItem(
            id=f"ev-{uuid.uuid4().hex[:12]}",
            company_id=company_id,
            lead_id=lead_id,
            claim_kind="verified_fact",
            category="business_model",
            claim_key="competitor_agency_cue",
            claim_value="true",
            evidence_snippet=f"Overlapping agency service-selling cues observed: {', '.join(agency_hits[:4])}",
            source_url=agency_url,
            extraction_method="dom_pattern",
            confidence=0.90 if agency_in_primary else 0.85,
            observed_at=now_iso,
        )
        new_evidence.append(ev_comp)

    # 2. Evidence-linked Service-Fit Mapping across all 6 target agency services
    tech_by_name = {t.technology.lower(): t for t in tech_stack}

    for svc_key, svc_meta in TARGET_SERVICES.items():
        svc_label = str(svc_meta["label"])
        keywords: List[str] = list(svc_meta["keywords"])  # type: ignore[arg-type]

        matched_kws: List[str] = []
        matched_url = page_texts[0][0]
        for kw in keywords:
            pat = rf"\b{re.escape(kw)}\b"
            for src_url, txt in page_texts:
                if re.search(pat, txt, re.IGNORECASE):
                    matched_kws.append(kw)
                    matched_url = src_url
                    break

        cited_ev_ids: List[str] = []
        rationale_parts: List[str] = []

        if matched_kws:
            ev_kw = EvidenceItem(
                id=f"ev-{uuid.uuid4().hex[:12]}",
                company_id=company_id,
                lead_id=lead_id,
                claim_kind="verified_fact",
                category="business_model",
                claim_key=f"service_domain_cue:{svc_key}",
                claim_value=", ".join(matched_kws[:5]),
                evidence_snippet=f"Observed terms related to {svc_label}: {', '.join(matched_kws[:5])}",
                source_url=matched_url,
                extraction_method="dom_pattern",
                confidence=min(0.95, 0.60 + 0.10 * len(matched_kws)),
                observed_at=now_iso,
            )
            new_evidence.append(ev_kw)
            cited_ev_ids.append(ev_kw.id)
            rationale_parts.append(f"Public site mentions {', '.join(matched_kws[:4])}")

        # Cross-link verifiable technical gaps to agency services
        if svc_key == "web_mobile_apps":
            if snapshot.has_mobile_viewport is False:
                vp_ev = next((e for e in existing_evidence if e.claim_key == "mobile_viewport"), None)
                if vp_ev:
                    cited_ev_ids.append(vp_ev.id)
                    rationale_parts.append("Homepage lacks mobile viewport meta tag")
            for legacy_cms in ("wordpress", "typo3", "drupal", "wix"):
                if legacy_cms in tech_by_name:
                    cited_ev_ids.append(tech_by_name[legacy_cms].evidence_id)
                    rationale_parts.append(f"Runs on {tech_by_name[legacy_cms].technology}")
                    break

        if svc_key == "backend_cloud" and snapshot.ttfb_ms and snapshot.ttfb_ms >= 1500:
            avail_ev = next((e for e in existing_evidence if e.claim_key == "http_status"), None)
            if avail_ev:
                cited_ev_ids.append(avail_ev.id)
                rationale_parts.append(f"Observed slow homepage TTFB ({snapshot.ttfb_ms}ms)")

        if cited_ev_ids and (len(matched_kws) >= 2 or len(cited_ev_ids) >= 2):
            conf = round(min(0.92, 0.55 + 0.08 * len(matched_kws) + 0.08 * len(cited_ev_ids)), 2)
            service_signals.append(
                LeadSignal(
                    id=f"sig-{uuid.uuid4().hex[:12]}",
                    company_id=company_id,
                    signal_class="service_fit",
                    claim_kind="inferred_opportunity",
                    category=svc_key,
                    title=f"Service Fit: {svc_label}",
                    explanation="; ".join(rationale_parts) + ".",
                    confidence=conf,
                    freshness_status="undated",
                    evidence_ids=list(dict.fromkeys(cited_ev_ids)),
                    observed_at=now_iso,
                )
            )

    return best_model, entity_classification, is_competitor, new_evidence, service_signals
