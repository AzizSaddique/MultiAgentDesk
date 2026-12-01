"""
Subphase A.3.4 / A.3.9 — Deterministic, DOM-Scoped Technology Stack Detector.

Zero-fabrication & context-separation guarantees:
- Parses structured HTTP headers, <meta name="generator">, <script src>, <link href>,
  DOM attributes, inline runtime markers, and same-domain vs. third-party links.
- NEVER matches arbitrary prose text (e.g., blog posts mentioning "tailwindcss" or "react").
- NEVER attributes third-party links (e.g., partner.example/developers or unrelated App Store apps)
  as first-party production stack.
- Records detection_method, context (first_party | third_party_integration | third_party_link),
  evidence_strength (confirmed | fingerprint | weak_cue), confidence, source_url, and snippet.
"""
import re
import uuid
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from .models import EvidenceItem, TechContext, TechEvidenceStrength, TechStackDetection
from .page_collector import FetchedPage


# 1. HTTP Header signatures: (tech, category, regex, ver_group, confidence)
HEADER_SIGNATURES: List[Tuple[str, str, str, Optional[int], float]] = [
    ("Nginx", "backend", r"^server:\s*nginx(?:/([0-9.]+))?", 1, 0.96),
    ("Apache", "backend", r"^server:\s*apache(?:/([0-9.]+))?", 1, 0.96),
    ("Microsoft IIS", "backend", r"^server:\s*microsoft-iis(?:/([0-9.]+))?", 1, 0.96),
    ("PHP", "backend", r"^x-powered-by:\s*php(?:/([0-9.]+))?", 1, 0.96),
    ("ASP.NET", "backend", r"^x-powered-by:\s*asp\.net|^x-aspnet-version:\s*([0-9.]+)", 1, 0.96),
    ("Express.js", "backend", r"^x-powered-by:\s*express\b", None, 0.95),
    ("Cloudflare", "cloud_cdn", r"^cf-ray:|^server:\s*cloudflare", None, 0.98),
    ("AWS CloudFront", "cloud_cdn", r"^x-amz-cf-id:|^via:.*cloudfront", None, 0.98),
    ("Vercel", "cloud_cdn", r"^x-vercel-id:|^server:\s*vercel", None, 0.98),
    ("Netlify", "cloud_cdn", r"^x-nf-request-id:|^server:\s*netlify", None, 0.98),
    ("Azure Front Door / Cloud", "cloud_cdn", r"^x-azure-ref:|^x-msedge-ref:", None, 0.96),
    ("Fastly", "cloud_cdn", r"^x-served-by:.*cache-|^fastly-debug-digest:", None, 0.95),
]

# 2. <meta name="generator"> signatures: (tech, category, regex, ver_group, confidence)
META_GENERATOR_SIGNATURES: List[Tuple[str, str, str, Optional[int], float]] = [
    ("WordPress", "cms", r"^wordpress(?:\s+([0-9.]+))?", 1, 0.98),
    ("TYPO3", "cms", r"^typo3(?:\s+cms\s*([0-9.]+))?", 1, 0.98),
    ("Drupal", "cms", r"^drupal(?:\s+([0-9.]+))?", 1, 0.98),
    ("Webflow", "cms", r"^webflow\b", None, 0.96),
    ("Wix", "cms", r"^wix\.com", None, 0.96),
]

# 3. <script src> and <link href> asset signatures:
#    (tech, category, regex, ver_group, confidence, context, strength)
ASSET_URL_SIGNATURES: List[Tuple[str, str, str, Optional[int], float, TechContext, TechEvidenceStrength]] = [
    ("WordPress", "cms", r"/wp-content/(?:themes|plugins)/", None, 0.92, "first_party", "fingerprint"),
    ("TYPO3", "cms", r"(?:^|/)typo3(?:conf|temp)/", None, 0.90, "first_party", "fingerprint"),
    ("Shopify", "ecommerce", r"cdn\.shopify\.com", None, 0.95, "third_party_integration", "fingerprint"),
    ("Wix", "cms", r"static\.wixstatic\.com", None, 0.94, "third_party_integration", "fingerprint"),
    ("HubSpot CMS", "cms", r"js\.hs-scripts\.com|hs-banner\.com", None, 0.90, "third_party_integration", "fingerprint"),
    ("Magento", "ecommerce", r"/static/version\d+/frontend/", None, 0.88, "first_party", "fingerprint"),
    ("Next.js", "frontend", r"/_next/static/", None, 0.96, "first_party", "fingerprint"),
    ("Nuxt.js", "frontend", r"/_nuxt/", None, 0.95, "first_party", "fingerprint"),
    ("React", "frontend", r"react-dom(?:\.production)?(?:\.min)?\.js", None, 0.90, "first_party", "fingerprint"),
    ("Vue.js", "frontend", r"vue(?:\.runtime)?(?:\.global)?(?:\.prod)?(?:\.min)?\.js", None, 0.90, "first_party", "fingerprint"),
    ("jQuery", "frontend", r"jquery[-.]([0-9]+\.[0-9]+(?:\.[0-9]+)?)(?:\.min)?\.js", 1, 0.94, "first_party", "fingerprint"),
    ("jQuery", "frontend", r"(?:^|/)jquery(?:\.min)?\.js(?:$|\?)", None, 0.86, "first_party", "fingerprint"),
    ("Bootstrap", "frontend", r"bootstrap[-.]([0-9]+\.[0-9]+(?:\.[0-9]+)?)(?:\.min)?\.(?:css|js)", 1, 0.90, "first_party", "fingerprint"),
    ("Tailwind CSS", "frontend", r"(?:^|/)tailwind(?:css)?(?:[-.][0-9.]+)?(?:\.min)?\.css(?:$|\?)|cdn\.tailwindcss\.com", None, 0.85, "first_party", "fingerprint"),
    ("Google Analytics 4 / Tag Manager", "analytics", r"googletagmanager\.com/(?:gtag/js|gtm\.js)", None, 0.95, "third_party_integration", "fingerprint"),
    ("Segment", "analytics", r"cdn\.segment\.com/analytics\.js", None, 0.95, "third_party_integration", "fingerprint"),
    ("Mixpanel", "analytics", r"cdn\.mxpnl\.com", None, 0.94, "third_party_integration", "fingerprint"),
    ("Intercom", "crm_marketing", r"widget\.intercom\.io", None, 0.95, "third_party_integration", "fingerprint"),
    ("Salesforce / Pardot", "crm_marketing", r"pi\.pardot\.com|force\.com/embeddedservice", None, 0.94, "third_party_integration", "fingerprint"),
    ("Stripe", "ecommerce", r"js\.stripe\.com/v\d+", None, 0.95, "third_party_integration", "fingerprint"),
    ("Public API / Swagger Docs", "dev_platform", r"swagger-ui|redoc\.standalone", None, 0.90, "first_party", "fingerprint"),
]

# 4. Hiring / ATS third-party link integrations: (tech, regex, confidence)
ATS_LINK_SIGNATURES: List[Tuple[str, str, float]] = [
    ("Greenhouse ATS", r"boards\.greenhouse\.io|job-boards\.greenhouse\.io", 0.96),
    ("Lever ATS", r"jobs\.lever\.co", 0.96),
    ("Personio ATS", r"jobs\.personio\.(?:de|com)", 0.96),
    ("Workable ATS", r"apply\.workable\.com", 0.94),
    ("Ashby ATS", r"jobs\.ashbyhq\.com", 0.96),
    ("Workday ATS", r"myworkdayjobs\.com", 0.94),
]

KNOWN_THIRD_PARTY_UTILITY_APPS = (
    "authy", "authenticator", "google-authenticator", "microsoft-authenticator",
    "whatsapp", "telegram", "zoom", "slack", "teams", "adobe-acrobat", "1password", "okta",
)


def _normalize_host(url: str) -> str:
    try:
        host = (urlparse(url).hostname or "").lower().strip()
        return host[4:] if host.startswith("www.") else host
    except Exception:
        return ""


def _is_same_organization_host(link_host: str, page_host: str) -> bool:
    if not link_host or not page_host:
        return False
    return link_host == page_host or link_host.endswith("." + page_host) or page_host.endswith("." + link_host)


def _brand_tokens_from_host(page_host: str) -> List[str]:
    stem = (page_host.split(".")[0] if page_host else "").lower()
    parts = [p for p in re.split(r"[-_]+", stem) if len(p) >= 3]
    if len(stem) >= 3 and stem not in parts:
        parts.append(stem)
    return parts


def detect_tech_stack(
    company_id: str,
    pages: List[FetchedPage],
    *,
    lead_id: Optional[str] = None,
) -> Tuple[List[TechStackDetection], List[EvidenceItem]]:
    """
    Scans collected pages' HTTP headers and parsed DOM structures for deterministic tech signatures.
    Never matches arbitrary body prose or unrelated third-party links.
    Returns (detections, evidence_items) deduplicated by technology name.
    """
    now_iso = datetime.now(timezone.utc).isoformat()
    best_by_tech: Dict[str, Tuple[TechStackDetection, EvidenceItem]] = {}

    strength_rank = {"confirmed": 3, "fingerprint": 2, "weak_cue": 1}

    def _record(
        tech_name: str,
        category: str,
        version: Optional[str],
        confidence: float,
        detection_method: str,
        context: TechContext,
        evidence_strength: TechEvidenceStrength,
        snippet: str,
        source_url: str,
    ) -> None:
        existing = best_by_tech.get(tech_name)
        if existing:
            prev_det = existing[0]
            prev_rank = strength_rank.get(prev_det.evidence_strength, 0)
            new_rank = strength_rank.get(evidence_strength, 0)
            # Keep stronger or versioned match
            if prev_det.version and not version and prev_rank >= new_rank:
                return
            if not version and prev_rank > new_rank:
                return
            if not version and prev_rank == new_rank and prev_det.confidence >= confidence:
                return

        ev = EvidenceItem(
            id=f"ev-{uuid.uuid4().hex[:12]}",
            company_id=company_id,
            lead_id=lead_id,
            claim_kind="verified_fact",
            category="tech_stack",
            claim_key=f"tech:{tech_name}",
            claim_value=(
                f"{tech_name} {version}".strip() if version else tech_name
            ) + f" [{evidence_strength}, {context}]",
            evidence_snippet=re.sub(r"\s+", " ", snippet or "").strip()[:200],
            source_url=source_url,
            extraction_method=detection_method,
            confidence=confidence,
            observed_at=now_iso,
        )
        det = TechStackDetection(
            id=f"tech-{uuid.uuid4().hex[:12]}",
            company_id=company_id,
            technology=tech_name,
            category=category,
            version=version,
            confidence=confidence,
            detection_method=detection_method,
            context=context,
            evidence_strength=evidence_strength,
            evidence_id=ev.id,
            observed_at=now_iso,
        )
        best_by_tech[tech_name] = (det, ev)

    for page in pages:
        page_host = _normalize_host(page.final_url)
        brand_tokens = _brand_tokens_from_host(page_host)

        # 1. HTTP Headers -> highest authority ('confirmed', 'first_party')
        header_lines = [f"{k}: {v}" for k, v in (page.headers or {}).items()]
        for tech_name, category, pattern, ver_group, conf in HEADER_SIGNATURES:
            for line in header_lines:
                m = re.search(pattern, line, re.IGNORECASE)
                if m:
                    ver = m.group(ver_group).strip() if (ver_group and m.lastindex and m.lastindex >= ver_group and m.group(ver_group)) else None
                    _record(
                        tech_name, category, ver, conf,
                        "http_header", "first_party", "confirmed",
                        line[:200], page.final_url,
                    )
                    break

        html_chunk = (page.html or "")[:500_000]
        if not html_chunk:
            continue
        soup = BeautifulSoup(html_chunk, "html.parser")

        # 2. <meta name="generator"> -> 'confirmed', 'first_party'
        for meta in soup.find_all("meta", attrs={"name": re.compile(r"^generator$", re.I)}):
            content = str(meta.get("content") or "").strip()
            if not content:
                continue
            for tech_name, category, pattern, ver_group, conf in META_GENERATOR_SIGNATURES:
                m = re.search(pattern, content, re.IGNORECASE)
                if m:
                    ver = m.group(ver_group).strip() if (ver_group and m.lastindex and m.lastindex >= ver_group and m.group(ver_group)) else None
                    _record(
                        tech_name, category, ver, conf,
                        "html_meta", "first_party", "confirmed",
                        str(meta)[:200], page.final_url,
                    )

        # 3. <script src="..."> and <link href="..."> assets (NEVER prose text!)
        asset_entries: List[Tuple[str, str]] = []
        for sc in soup.find_all("script", src=True):
            src = str(sc.get("src") or "").strip()
            if src:
                asset_entries.append(("script_src", src))
        for lk in soup.find_all("link", href=True):
            href = str(lk.get("href") or "").strip()
            rel = " ".join(lk.get("rel") or []).lower() if isinstance(lk.get("rel"), list) else str(lk.get("rel") or "").lower()
            if href and (not rel or any(r in rel for r in ("stylesheet", "preload", "modulepreload", "icon", "manifest"))):
                asset_entries.append(("link_href", href))

        for method, asset_url in asset_entries:
            for tech_name, category, pattern, ver_group, conf, ctx, strength in ASSET_URL_SIGNATURES:
                m = re.search(pattern, asset_url, re.IGNORECASE)
                if m:
                    ver = m.group(ver_group).strip() if (ver_group and m.lastindex and m.lastindex >= ver_group and m.group(ver_group)) else None
                    _record(
                        tech_name, category, ver, conf,
                        method, ctx, strength,
                        f"{method}: {asset_url}", page.final_url,
                    )

        # 4. Explicit DOM structural runtime attributes (NOT body text!)
        if soup.find("script", id="__NEXT_DATA__"):
            _record("Next.js", "frontend", None, 0.96, "dom_attribute", "first_party", "fingerprint", '<script id="__NEXT_DATA__">', page.final_url)
        if soup.find(attrs={"data-reactroot": True}):
            _record("React", "frontend", None, 0.90, "dom_attribute", "first_party", "fingerprint", "data-reactroot attribute", page.final_url)
        if soup.find(attrs={"data-wf-site": True}):
            _record("Webflow", "cms", None, 0.94, "dom_attribute", "first_party", "fingerprint", "data-wf-site attribute", page.final_url)
        ng_el = soup.find(attrs={"ng-version": True})
        if ng_el:
            ver = str(ng_el.get("ng-version") or "").strip() or None
            _record("Angular", "frontend", ver, 0.95, "dom_attribute", "first_party", "fingerprint", f'ng-version="{ver}"', page.final_url)

        # Check inline <script> runtime markers (strictly inside <script> tags, never prose!)
        for sc in soup.find_all("script", src=False):
            sc_txt = (sc.string or "")[:40_000]
            if not sc_txt:
                continue
            if "Shopify.theme" in sc_txt:
                _record("Shopify", "ecommerce", None, 0.95, "dom_attribute", "third_party_integration", "fingerprint", "Inline script: Shopify.theme", page.final_url)
            if "window.__NUXT__" in sc_txt or "__NUXT__" in sc_txt:
                _record("Nuxt.js", "frontend", None, 0.94, "dom_attribute", "first_party", "fingerprint", "Inline script: __NUXT__", page.final_url)
            if "mixpanel.init" in sc_txt:
                _record("Mixpanel", "analytics", None, 0.92, "dom_attribute", "third_party_integration", "fingerprint", "Inline script: mixpanel.init", page.final_url)
            if "Mage.Cookies" in sc_txt:
                _record("Magento", "ecommerce", None, 0.90, "dom_attribute", "first_party", "fingerprint", "Inline script: Mage.Cookies", page.final_url)

        # 5. Scoped Anchor Links: Same-domain API docs, Third-party ATS, Brand-matched App Store links
        for a in soup.find_all("a", href=True):
            href = str(a.get("href") or "").strip()
            if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
                continue
            link_text = (a.get_text(" ", strip=True) or "").lower()
            parsed_href = urlparse(href)
            link_host = _normalize_host(href) if parsed_href.scheme in ("http", "https") else page_host
            link_path = (parsed_href.path or "").lower()

            # 5a. Public API / Developer docs -> STRICTLY same-domain links only!
            if _is_same_organization_host(link_host, page_host):
                if re.search(r"(?:^|/)(?:api-docs|developers|swagger|redoc)(?:/|$)", link_path):
                    _record(
                        "Public API / Swagger Docs", "dev_platform", None, 0.85,
                        "first_party_link", "first_party", "fingerprint",
                        f"Same-domain developer/API link: {href}", page.final_url,
                    )

            # 5b. Third-party ATS integrations (Greenhouse, Lever, Personio, etc.)
            for ats_name, ats_pat, ats_conf in ATS_LINK_SIGNATURES:
                if re.search(ats_pat, href, re.IGNORECASE):
                    _record(
                        ats_name, "hiring_ats", None, ats_conf,
                        "third_party_link", "third_party_integration", "fingerprint",
                        f"ATS link: {href}", page.final_url,
                    )

            # 5c. Mobile App Store links -> require brand alignment & reject unrelated utility apps (e.g., Authy)
            if re.search(r"apps\.apple\.com/[a-z]{2}/app/", href, re.IGNORECASE):
                href_low = href.lower()
                if any(util in href_low or util in link_text for util in KNOWN_THIRD_PARTY_UTILITY_APPS):
                    continue
                brand_match = any(tok in href_low or tok in link_text for tok in brand_tokens) or any(
                    cue in link_text for cue in ("download our app", "our ios app", "get our app", "app store")
                )
                if brand_match:
                    _record(
                        "Apple App Store App", "dev_platform", None, 0.88,
                        "third_party_link", "third_party_integration", "fingerprint",
                        f"Brand-aligned App Store link: {href}", page.final_url,
                    )
            elif re.search(r"play\.google\.com/store/apps/details", href, re.IGNORECASE):
                href_low = href.lower()
                if any(util in href_low or util in link_text for util in KNOWN_THIRD_PARTY_UTILITY_APPS):
                    continue
                brand_match = any(tok in href_low or tok in link_text for tok in brand_tokens) or any(
                    cue in link_text for cue in ("download our app", "our android app", "get our app", "google play")
                )
                if brand_match:
                    _record(
                        "Google Play App", "dev_platform", None, 0.88,
                        "third_party_link", "third_party_integration", "fingerprint",
                        f"Brand-aligned Google Play link: {href}", page.final_url,
                    )

    detections = [pair[0] for pair in best_by_tech.values()]
    evidence_items = [pair[1] for pair in best_by_tech.values()]
    return detections, evidence_items
