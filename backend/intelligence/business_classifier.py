"""
Subphase A.3.4 — Business Model & 6-Agency-Service Fit Classifier.

Classifies target companies into B2B archetypes, flags competitor software agencies,
and produces evidence-linked `inferred_opportunity` signals for our 6 target agency services:
1. AI Automation
2. Custom Software Development
3. Web & Mobile Applications
4. Backend & Cloud Development
5. IoT & Embedded Systems
6. Robotics & Automation
"""
import re
import uuid
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

from bs4 import BeautifulSoup

from .markets import TARGET_SERVICES
from .models import EvidenceItem, LeadSignal, TechStackDetection, WebsiteSnapshot
from .page_collector import FetchedPage


BUSINESS_MODEL_RULES: List[Tuple[str, List[str], bool]] = [
    # (archetype_name, cue_patterns, is_competitor_agency)
    (
        "Robotics / Automation OEM or Integrator",
        [r"\brobotics?\b", r"\bautonomous\s+mobile\s+robot\b", r"\bamr\b", r"\bagv\b", r"\bplc\b", r"\bscada\b", r"\bindustrial\s+automation\b", r"\bmechatronics\b", r"\bcobot\b", r"\bros2?\b"],
        False,
    ),
    (
        "IoT / Connected Hardware Maker",
        [r"\biot\b", r"\binternet\s+of\s+things\b", r"\bembedded\s+systems?\b", r"\bfirmware\b", r"\bsmart\s+sensors?\b", r"\btelemetry\b", r"\bconnected\s+devices?\b", r"\blorawan\b", r"\bbluetooth\s+low\s+energy\b", r"\bedge\s+devices?\b"],
        False,
    ),
    (
        "Industrial / Manufacturing / Energy",
        [r"\bmanufacturing\b", r"\bfabrication\b", r"\bindustrial\s+equipment\b", r"\benergy\s+storage\b", r"\bsolar\s+epc\b", r"\bwarehouse\s+operations?\b", r"\bsupply\s+chain\b", r"\bfreight\b", r"\blogistics\b"],
        False,
    ),
    (
        "B2B SaaS / Software Product",
        [r"\bpricing\b", r"\bbook\s+a\s+demo\b", r"\bstart\s+free\s+trial\b", r"\bplatform\b", r"\bsaas\b", r"\benterprise\s+(?:plan|ai|software)\b", r"\bai\s+automation\b", r"\bmicroservices\b", r"\bapi\s+documentation\b", r"\bintegrations\b"],
        False,
    ),
    (
        "E-Commerce / Marketplace",
        [r"\badd\s+to\s+cart\b", r"\bcheckout\b", r"\bmarketplace\b", r"\bshop\s+now\b", r"\bstorefront\b"],
        False,
    ),
    (
        "Software Agency / Consultancy (Potential Competitor)",
        [r"\bsoftware\s+development\s+agency\b", r"\bcustom\s+software\s+agency\b", r"\bweb\s+development\s+agency\b", r"\bdigital\s+agency\b", r"\bwe\s+build\s+custom\s+software\s+for\s+clients\b", r"\boutsource\s+software\b", r"\bstaff\s+augmentation\b", r"\bdedicated\s+development\s+team\b"],
        True,
    ),
]


def classify_business_model_and_service_fit(
    company_id: str,
    pages: List[FetchedPage],
    snapshot: WebsiteSnapshot,
    tech_stack: List[TechStackDetection],
    existing_evidence: List[EvidenceItem],
    *,
    lead_id: Optional[str] = None,
    fallback_description: str = "",
) -> Tuple[str, bool, List[EvidenceItem], List[LeadSignal]]:
    """
    Returns (business_model, is_competitor, new_verified_evidence, inferred_service_fit_signals).
    Every inferred service-fit signal strictly cites >= 1 verified EvidenceItem.
    """
    now_iso = datetime.now(timezone.utc).isoformat()
    new_evidence: List[EvidenceItem] = []
    service_signals: List[LeadSignal] = []

    if not pages and not fallback_description:
        return "Unknown / Needs Review", False, [], []

    # Build searchable text map per page
    page_texts: List[Tuple[str, str]] = []
    for p in pages:
        soup = BeautifulSoup(p.html, "html.parser")
        txt = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))[:15000]
        page_texts.append((p.final_url, txt))
    if not page_texts and fallback_description:
        page_texts.append((snapshot.final_url or snapshot.requested_url, fallback_description))

    combined_text = " ".join(t for _, t in page_texts)
    combined_lower = combined_text.lower()

    # 1. Classify Business Model & Competitor Flag
    best_model = "Unknown / Needs Review"
    best_hits = 0
    is_competitor = False
    competitor_hits: List[str] = []
    best_matches: List[str] = []
    best_src_url = page_texts[0][0]

    for model_name, patterns, comp_flag in BUSINESS_MODEL_RULES:
        hits: List[str] = []
        hit_url = page_texts[0][0]
        for pat in patterns:
            for src_url, txt in page_texts:
                m = re.search(pat, txt, re.IGNORECASE)
                if m:
                    hits.append(m.group(0))
                    hit_url = src_url
                    break
        if comp_flag and len(hits) >= 1:
            is_competitor = True
            competitor_hits = hits
        if len(hits) > best_hits:
            best_hits = len(hits)
            best_model = model_name
            best_matches = hits
            best_src_url = hit_url

    if is_competitor and len(competitor_hits) >= 2:
        best_model = "Software Agency / Consultancy (Potential Competitor)"
        best_matches = competitor_hits

    if best_hits >= 1:
        ev_bm = EvidenceItem(
            id=f"ev-{uuid.uuid4().hex[:12]}",
            company_id=company_id,
            lead_id=lead_id,
            claim_kind="verified_fact",
            category="business_model",
            claim_key="business_model",
            claim_value=best_model,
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
            evidence_snippet=f"Agency/outsourcing wording observed: {', '.join(competitor_hits[:4])}",
            source_url=best_src_url,
            extraction_method="dom_pattern",
            confidence=0.88,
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
                    evidence_ids=list(dict.fromkeys(cited_ev_ids)),
                    observed_at=now_iso,
                )
            )

    return best_model, is_competitor, new_evidence, service_signals

