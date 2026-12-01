"""
Subphase A.3.3 — Company Legitimacy, Availability, TLS & Activity Analyzer.

Extracts strictly verifiable facts from collected pages:
- Legal entity name, registration numbers (DE HRB/HRA, UK Co No., AU ABN/ACN)
- Market country & city evidence across USA, UK, Canada, Australia, Germany
- Parked/placeholder domain detection
- Website availability, HTTPS enforcement, latency, payload, mobile viewport,
  contact form, customer portal, booking widget presence
- Business activity indicators (copyright year, sitemap lastmod, article dates)
"""
import json
import re
import uuid
from datetime import datetime, timezone
from typing import List, Optional, Tuple

from bs4 import BeautifulSoup

from .identity_resolver import extract_canonical_domain
from .markets import (
    UNVERIFIED_REGISTRY_NOTICE,
    extract_market_registration_ids,
    infer_country_from_text_and_domain,
    normalize_country,
)
from .models import ActivityStatus, EvidenceItem, LegitimacyStatus, RegistrationIdStatus, WebsiteSnapshot
from .page_collector import SiteCollectionResult


PARKED_SIGNATURES = (
    "this domain is for sale",
    "buy this domain",
    "domain parked",
    "parked free, courtesy of",
    "sedo domain parking",
    "dan.com",
    "hugedomains.com",
    "godaddy.com/domainsearch",
    "afternic.com",
    "domain may be for sale",
    "coming soon — website under construction",
    "diese domain steht zum verkauf",
    "domain zu verkaufen",
    "welcome to nginx",
    "apache2 ubuntu default page",
    "iis windows server",
    "account suspended",
)

PERSONAL_HOBBY_SIGNATURES = (
    "personal hobby",
    "hobby page",
    "personal blog",
    "my personal website",
    "personal portfolio",
    "just a personal",
)

BOOKING_PATTERNS = (
    "calendly.com", "acuityscheduling.com", "meetings.hubspot.com",
    "cal.com", "savvycal.com", "book a demo", "schedule a call", "schedule a demo",
)

PORTAL_PATTERNS = (
    "/login", "/signin", "/sign-in", "/portal", "/client-portal",
    "/customer-portal", "/dashboard", "/app/", "/my-account",
)


def analyze_site_legitimacy_and_activity(
    company_id: str,
    collection: SiteCollectionResult,
    *,
    lead_id: Optional[str] = None,
    fallback_company_name: str = "",
    fallback_country: Optional[str] = None,
    fallback_city: Optional[str] = None,
) -> Tuple[WebsiteSnapshot, List[EvidenceItem], dict]:
    """
    Analyzes collected website pages and returns:
    (WebsiteSnapshot, verified_evidence_items, extracted_identity_fields_dict).
    """
    now_iso = datetime.now(timezone.utc).isoformat()
    current_year = datetime.now(timezone.utc).year
    evidence: List[EvidenceItem] = []

    def _add_ev(category: str, key: str, value: str, snippet: str, src: str, method: str, conf: float = 1.0) -> EvidenceItem:
        ev = EvidenceItem(
            id=f"ev-{uuid.uuid4().hex[:12]}",
            company_id=company_id,
            lead_id=lead_id,
            claim_kind="verified_fact",
            category=category,
            claim_key=key,
            claim_value=value,
            evidence_snippet=(snippet or "")[:240],
            source_url=src,
            extraction_method=method,
            confidence=conf,
            observed_at=now_iso,
        )
        evidence.append(ev)
        return ev

    # Availability & HTTPS evidence
    if collection.http_status is not None:
        _add_ev(
            "availability",
            "http_status",
            str(collection.http_status),
            f"HTTP {collection.http_status} in {collection.ttfb_ms}ms ({collection.payload_kb} KB)",
            collection.final_url,
            "http_header",
        )
    if collection.https_enforced:
        _add_ev(
            "tls",
            "https_enforced",
            "true",
            f"Final URL served over HTTPS: {collection.final_url}",
            collection.final_url,
            "http_header",
        )
    elif collection.http_status == 200:
        _add_ev(
            "tls",
            "https_enforced",
            "false",
            f"Homepage served over plaintext HTTP: {collection.final_url}",
            collection.final_url,
            "http_header",
        )

    is_parked = False
    has_mobile_viewport: Optional[bool] = None
    has_contact_form = False
    has_customer_portal = False
    has_booking_widget = False
    copyright_years: List[int] = []
    content_dates: List[str] = []
    if collection.sitemap_latest_date:
        content_dates.append(collection.sitemap_latest_date)
        _add_ev(
            "activity",
            "sitemap_lastmod",
            collection.sitemap_latest_date,
            f"Latest sitemap.xml <lastmod>: {collection.sitemap_latest_date}",
            collection.final_url,
            "sitemap",
        )

    extracted_name = ""
    legal_name: Optional[str] = None
    registration_id: Optional[str] = None
    detected_country: Optional[str] = None
    detected_city: Optional[str] = None
    has_legal_page = False
    has_org_schema = False
    has_business_structure = False
    is_personal_or_hobby = False

    combined_text_parts: List[str] = []

    for idx, page in enumerate(collection.pages):
        soup = BeautifulSoup(page.html, "html.parser")
        body_node = soup.body if soup.body is not None else soup
        page_text = body_node.get_text(" ", strip=True)
        page_lower = page_text.lower()
        html_lower = page.html.lower()
        combined_text_parts.append(page_text[:12000])

        if page.page_role in ("legal_impressum", "security_trust"):
            has_legal_page = True
            has_business_structure = True
            _add_ev(
                "identity",
                "legal_page_present",
                page.page_role,
                f"Public legal/trust page available at {page.final_url}",
                page.final_url,
                "dom_pattern",
            )
        elif page.page_role in ("careers", "product_tech", "contact"):
            has_business_structure = True

        if any(sig in page_lower for sig in PERSONAL_HOBBY_SIGNATURES):
            is_personal_or_hobby = True

        # Homepage-specific structural checks
        if idx == 0:
            # Parked domain detection
            for sig in PARKED_SIGNATURES:
                if sig in page_lower:
                    is_parked = True
                    _add_ev(
                        "identity",
                        "parked_domain",
                        "true",
                        f"Matched parked-domain signature: '{sig}'",
                        page.final_url,
                        "dom_pattern",
                    )
                    break

            # Mobile viewport meta
            vp = soup.find("meta", attrs={"name": re.compile(r"^viewport$", re.I)})
            has_mobile_viewport = bool(vp and vp.get("content"))
            _add_ev(
                "availability",
                "mobile_viewport",
                str(has_mobile_viewport).lower(),
                str(vp)[:160] if vp else "No <meta name='viewport'> tag detected on homepage",
                page.final_url,
                "html_meta",
            )

            # Schema.org Organization / og:site_name / title
            for script in soup.find_all("script", type="application/ld+json"):
                try:
                    data = json.loads(script.string or "")
                    items = data if isinstance(data, list) else data.get("@graph", [data]) if isinstance(data, dict) else []
                    for item in items:
                        if not isinstance(item, dict):
                            continue
                        t = item.get("@type")
                        types = t if isinstance(t, list) else [t]
                        if any(x in ("Organization", "Corporation", "LocalBusiness") for x in types):
                            has_org_schema = True
                            has_business_structure = True
                            if item.get("name") and not extracted_name:
                                extracted_name = str(item["name"]).strip()
                                _add_ev("identity", "company_name", extracted_name, f"JSON-LD Organization.name: {extracted_name}", page.final_url, "json_ld")
                            if item.get("legalName") and not legal_name:
                                legal_name = str(item["legalName"]).strip()
                                _add_ev("identity", "legal_name", legal_name, f"JSON-LD legalName: {legal_name}", page.final_url, "json_ld")
                        dp = item.get("datePublished") or item.get("dateModified")
                        if isinstance(dp, str) and re.match(r"^\d{4}-\d{2}-\d{2}", dp):
                            content_dates.append(dp[:10])
                except Exception:
                    pass

            if not extracted_name:
                og = soup.find("meta", property="og:site_name")
                if og and og.get("content"):
                    extracted_name = str(og["content"]).strip()
                    _add_ev("identity", "company_name", extracted_name, f"og:site_name: {extracted_name}", page.final_url, "html_meta")
                elif soup.title and soup.title.string:
                    raw_title = soup.title.string.strip()
                    for sep in (" | ", " - ", " – ", " — ", " :: "):
                        if sep in raw_title:
                            raw_title = raw_title.split(sep)[0].strip()
                            break
                    if raw_title:
                        extracted_name = raw_title
                        _add_ev("identity", "company_name", extracted_name, f"<title>: {raw_title}", page.final_url, "html_meta", conf=0.85)

        # Conversion / portal / booking checks across pages
        if not has_contact_form:
            for form in soup.find_all("form"):
                form_str = str(form).lower()
                if any(k in form_str for k in ("email", "message", "inquiry", "contact", "nachricht", "textarea")):
                    has_contact_form = True
                    _add_ev("activity", "contact_form", "true", "Interactive inquiry/contact <form> detected", page.final_url, "dom_pattern")
                    break

        if not has_customer_portal:
            for a in soup.find_all("a", href=True):
                href_l = (a.get("href") or "").lower()
                if any(p in href_l for p in PORTAL_PATTERNS):
                    has_customer_portal = True
                    _add_ev("activity", "customer_portal", "true", f"Portal/login link detected: {a.get('href')}", page.final_url, "dom_pattern")
                    break

        if not has_booking_widget:
            for bp in BOOKING_PATTERNS:
                if bp in html_lower:
                    has_booking_widget = True
                    _add_ev("activity", "booking_widget", "true", f"Booking/demo widget marker: '{bp}'", page.final_url, "dom_pattern")
                    break

        # Copyright year extraction
        for m in re.finditer(r"(?:©|&copy;|copyright)\s*(?:20\d{2}\s*[-–]\s*)?(20\d{2})\b", page_text, re.IGNORECASE):
            yr = int(m.group(1))
            if 2005 <= yr <= current_year + 1:
                copyright_years.append(yr)

        # <time datetime="YYYY-MM-DD"> extraction
        for time_el in soup.find_all("time", attrs={"datetime": True}):
            dt_val = str(time_el.get("datetime") or "")
            m_dt = re.match(r"^(\d{4}-\d{2}-\d{2})", dt_val)
            if m_dt:
                content_dates.append(m_dt.group(1))

        # Market-specific legal registration IDs (DE HRB, UK Co No., AU ABN/ACN) — strictly extracted_unverified
        regs = extract_market_registration_ids(page_text)
        for reg_country, reg_val, reg_snippet in regs:
            if not registration_id:
                registration_id = reg_val
            if not detected_country:
                detected_country = reg_country
            _add_ev(
                "identity",
                "registration_id_extracted_unverified",
                f"{reg_val} (extracted_unverified)",
                f"{reg_snippet} — {UNVERIFIED_REGISTRY_NOTICE}",
                page.final_url,
                "dom_pattern",
                conf=0.80,
            )

        # Legal entity name pattern (e.g., "Acme Robotics GmbH", "Solis Pty Ltd", "Vertex Systems Inc.")
        if not legal_name:
            m_legal = re.search(
                r"\b([A-Z][A-Za-z0-9&\-\s]{2,45}\s+(?:GmbH\s*&\s*Co\.?\s*KG|GmbH|AG|UG|Pty\.?\s*Ltd\.?|Limited|Ltd\.?|PLC|LLP|Inc\.?|LLC|Corp\.?))\b",
                page_text,
            )
            if m_legal:
                cand_legal = re.sub(r"\s+", " ", m_legal.group(1)).strip()
                if len(cand_legal) >= 5:
                    legal_name = cand_legal
                    _add_ev("identity", "legal_name", legal_name, f"Legal entity suffix observed: '{legal_name}'", page.final_url, "dom_pattern", conf=0.9)

    # Infer market country/city from combined text + canonical domain
    domain = extract_canonical_domain(collection.final_url)
    combined_text = " ".join(combined_text_parts)
    inferred_country, inferred_city, loc_snippet = infer_country_from_text_and_domain(domain, combined_text)
    if inferred_country and not detected_country:
        detected_country = inferred_country
    if inferred_city and not detected_city:
        detected_city = inferred_city
    if detected_country and loc_snippet:
        _add_ev("identity", "geographic_presence", f"{detected_city + ', ' if detected_city else ''}{detected_country}", loc_snippet, collection.final_url, "dom_pattern", conf=0.9)

    final_country = normalize_country(detected_country or fallback_country)
    final_city = detected_city or fallback_city

    max_copyright = max(copyright_years) if copyright_years else None
    if max_copyright:
        _add_ev("activity", "copyright_year", str(max_copyright), f"Latest copyright year observed: {max_copyright}", collection.final_url, "dom_pattern")

    latest_date = max(content_dates) if content_dates else None
    if latest_date:
        _add_ev("activity", "latest_content_date", latest_date, f"Latest published/modified date: {latest_date}", collection.final_url, "dom_pattern")

    # Separate website accessibility, business presence, legal identity extraction, and authoritative registry verification.
    # IMPORTANT: Website accessibility (even across 2+ pages) NEVER establishes company legitimacy,
    # and regex extraction NEVER establishes authoritative registry_verified status.
    website_accessible = bool(collection.http_status == 200 and collection.pages and not is_parked)
    has_geo_evidence = bool(detected_country and loc_snippet)
    legal_identity_extracted = bool(
        website_accessible
        and not is_personal_or_hobby
        and (
            registration_id
            or (legal_name and (has_legal_page or has_geo_evidence))
            or (has_org_schema and bool(legal_name))
        )
    )
    business_presence_observed = bool(
        website_accessible
        and not is_personal_or_hobby
        and (
            legal_identity_extracted
            or has_legal_page
            or has_org_schema
            or bool(legal_name)
            or has_business_structure
            or has_contact_form
        )
    )
    # Authoritative external corporate registry lookup is not performed in offline/web-only inspection.
    registry_verified = False
    registration_id_status: RegistrationIdStatus = "extracted_unverified" if registration_id else "none"

    legitimacy_status: LegitimacyStatus
    if is_parked:
        legitimacy_status = "parked"
    elif registry_verified:
        legitimacy_status = "registry_verified"
    elif legal_identity_extracted:
        legitimacy_status = "legal_identity_extracted"
    elif business_presence_observed:
        legitimacy_status = "business_presence_observed"
    elif not website_accessible:
        legitimacy_status = "unverified"
    else:
        # Generic/personal/hobby/minimal accessible websites without business/legal identity markers
        legitimacy_status = "unknown"

    # Classify activity_status
    activity_status: ActivityStatus
    if collection.http_status != 200 or not collection.pages:
        activity_status = "unreachable"
    elif is_parked:
        activity_status = "stale_or_dormant"
    elif (latest_date and latest_date >= f"{current_year - 1}-01-01") or (max_copyright and max_copyright >= current_year - 1):
        activity_status = "active"
    elif max_copyright and max_copyright <= current_year - 3:
        activity_status = "stale_or_dormant"
    elif len(collection.pages) >= 2:
        activity_status = "low_activity"
    else:
        activity_status = "unknown"

    snapshot = WebsiteSnapshot(
        id=f"snap-{uuid.uuid4().hex[:12]}",
        company_id=company_id,
        requested_url=collection.requested_url,
        final_url=collection.final_url,
        http_status=collection.http_status,
        https_enforced=collection.https_enforced,
        tls_valid=True if collection.https_enforced and collection.http_status == 200 else None,
        ttfb_ms=collection.ttfb_ms,
        payload_kb=collection.payload_kb,
        pages_inspected=len(collection.pages),
        robots_txt_status=collection.robots_txt_status,
        copyright_year=max_copyright,
        latest_content_date=latest_date,
        is_parked=is_parked,
        has_mobile_viewport=has_mobile_viewport,
        has_contact_form=has_contact_form,
        has_customer_portal=has_customer_portal,
        has_booking_widget=has_booking_widget,
        diagnostics=collection.diagnostics,
        observed_at=now_iso,
    )

    identity_summary = {
        "company_name": extracted_name or fallback_company_name,
        "legal_name": legal_name,
        "registration_id": registration_id,
        "registration_id_status": registration_id_status,
        "country": final_country,
        "city": final_city,
        "website_accessible": website_accessible,
        "business_presence_observed": business_presence_observed,
        "legal_identity_extracted": legal_identity_extracted,
        "registry_verified": registry_verified,
        "legitimacy_status": legitimacy_status,
        "activity_status": activity_status,
        "has_legal_page": has_legal_page,
    }
    return snapshot, evidence, identity_summary

