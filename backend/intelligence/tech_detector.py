"""
Subphase A.3.4 — Deterministic Technology Stack Fingerprint Detector.

Zero-fabrication guarantee: Every detected technology must match an explicit observable
signature in HTTP headers, <meta name="generator">, script/link asset URLs, or DOM markup,
and is backed by an immutable EvidenceItem recording the exact matched snippet and source URL.
"""
import re
import uuid
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

from .models import EvidenceItem, TechStackDetection
from .page_collector import FetchedPage


# Signature tuple: (technology, category, surface: 'header'|'html', pattern, version_group_or_None, confidence)
TECH_SIGNATURES: List[Tuple[str, str, str, str, Optional[int], float]] = [
    # CMS & Site Builders
    ("WordPress", "cms", "html", r'<meta[^>]+name=["\']generator["\'][^>]+content=["\']WordPress(?:\s+([0-9.]+))?["\']', 1, 0.98),
    ("WordPress", "cms", "html", r"/wp-content/(?:themes|plugins)/", None, 0.95),
    ("TYPO3", "cms", "html", r'<meta[^>]+name=["\']generator["\'][^>]+content=["\']TYPO3(?:\s+CMS\s*([0-9.]+))?', 1, 0.98),
    ("TYPO3", "cms", "html", r"typo3conf/|typo3temp/", None, 0.92),
    ("Drupal", "cms", "html", r'<meta[^>]+name=["\']generator["\'][^>]+content=["\']Drupal(?:\s+([0-9.]+))?', 1, 0.98),
    ("Webflow", "cms", "html", r'data-wf-site=|content=["\']Webflow["\']', None, 0.95),
    ("Shopify", "ecommerce", "html", r"cdn\.shopify\.com|Shopify\.theme", None, 0.98),
    ("Wix", "cms", "html", r'content=["\']Wix\.com|static\.wixstatic\.com', None, 0.96),
    ("HubSpot CMS", "cms", "html", r"js\.hs-scripts\.com|hs-banner\.com", None, 0.92),
    ("Magento", "ecommerce", "html", r"Mage\.Cookies|/static/version\d+/frontend/", None, 0.92),

    # Frontend Frameworks & Libraries
    ("Next.js", "frontend", "html", r"/_next/static/|__NEXT_DATA__", None, 0.98),
    ("React", "frontend", "html", r"data-reactroot|react-dom(?:\.production)?\.min\.js|__REACT_DEVTOOLS", None, 0.90),
    ("Vue.js", "frontend", "html", r"data-v-[0-9a-f]{6,}|vue(?:\.runtime)?(?:\.global)?(?:\.prod)?\.js", None, 0.92),
    ("Nuxt.js", "frontend", "html", r"/_nuxt/|__NUXT__", None, 0.96),
    ("Angular", "frontend", "html", r"ng-version=[\"']([0-9.]+)[\"']", 1, 0.96),
    ("Svelte", "frontend", "html", r"svelte-[a-z0-9]{5,}", None, 0.88),
    ("jQuery", "frontend", "html", r"jquery[-.]([0-9]+\.[0-9]+(?:\.[0-9]+)?)(?:\.min)?\.js", 1, 0.96),
    ("jQuery", "frontend", "html", r"jquery(?:\.min)?\.js", None, 0.88),
    ("Bootstrap", "frontend", "html", r"bootstrap[-.]([0-9]+\.[0-9]+(?:\.[0-9]+)?)(?:\.min)?\.(?:css|js)", 1, 0.92),
    ("Tailwind CSS", "frontend", "html", r"tailwindcss|tailwind(?:\.min)?\.css", None, 0.88),

    # Backend & Web Servers (Headers)
    ("Nginx", "backend", "header", r"^server:\s*nginx(?:/([0-9.]+))?", 1, 0.96),
    ("Apache", "backend", "header", r"^server:\s*apache(?:/([0-9.]+))?", 1, 0.96),
    ("Microsoft IIS", "backend", "header", r"^server:\s*microsoft-iis(?:/([0-9.]+))?", 1, 0.96),
    ("PHP", "backend", "header", r"^x-powered-by:\s*php(?:/([0-9.]+))?", 1, 0.96),
    ("ASP.NET", "backend", "header", r"^x-powered-by:\s*asp\.net|^x-aspnet-version:\s*([0-9.]+)", 1, 0.96),
    ("Express.js", "backend", "header", r"^x-powered-by:\s*express\b", None, 0.95),

    # Cloud & CDN (Headers)
    ("Cloudflare", "cloud_cdn", "header", r"^cf-ray:|^server:\s*cloudflare", None, 0.98),
    ("AWS CloudFront", "cloud_cdn", "header", r"^x-amz-cf-id:|^via:.*cloudfront", None, 0.98),
    ("Vercel", "cloud_cdn", "header", r"^x-vercel-id:|^server:\s*vercel", None, 0.98),
    ("Netlify", "cloud_cdn", "header", r"^x-nf-request-id:|^server:\s*netlify", None, 0.98),
    ("Azure Front Door / Cloud", "cloud_cdn", "header", r"^x-azure-ref:|^x-msedge-ref:", None, 0.96),
    ("Fastly", "cloud_cdn", "header", r"^x-served-by:.*cache-|^fastly-debug-digest:", None, 0.95),

    # Analytics, CRM & Marketing
    ("Google Analytics 4 / Tag Manager", "analytics", "html", r"googletagmanager\.com/(?:gtag/js|gtm\.js)", None, 0.96),
    ("Segment", "analytics", "html", r"cdn\.segment\.com/analytics\.js", None, 0.96),
    ("Mixpanel", "analytics", "html", r"cdn\.mxpnl\.com|mixpanel\.init", None, 0.95),
    ("Intercom", "crm_marketing", "html", r"widget\.intercom\.io", None, 0.96),
    ("Salesforce / Pardot", "crm_marketing", "html", r"pi\.pardot\.com|force\.com/embeddedservice", None, 0.95),
    ("Stripe", "ecommerce", "html", r"js\.stripe\.com/v\d+", None, 0.96),

    # Hiring / ATS Platforms (Strong Buying-Signal Support)
    ("Greenhouse ATS", "hiring_ats", "html", r"boards\.greenhouse\.io|job-boards\.greenhouse\.io", None, 0.98),
    ("Lever ATS", "hiring_ats", "html", r"jobs\.lever\.co", None, 0.98),
    ("Personio ATS", "hiring_ats", "html", r"jobs\.personio\.(?:de|com)", None, 0.98),
    ("Workable ATS", "hiring_ats", "html", r"apply\.workable\.com", None, 0.96),
    ("Ashby ATS", "hiring_ats", "html", r"jobs\.ashbyhq\.com", None, 0.98),
    ("Workday ATS", "hiring_ats", "html", r"myworkdayjobs\.com", None, 0.96),

    # Developer / Mobile / Product Ecosystem
    ("Apple App Store App", "dev_platform", "html", r"apps\.apple\.com/[a-z]{2}/app/", None, 0.96),
    ("Google Play App", "dev_platform", "html", r"play\.google\.com/store/apps/details", None, 0.96),
    ("Public API / Swagger Docs", "dev_platform", "html", r"swagger-ui|redoc\.standalone|/api-docs|/developers", None, 0.90),
]


def detect_tech_stack(
    company_id: str,
    pages: List[FetchedPage],
    *,
    lead_id: Optional[str] = None,
) -> Tuple[List[TechStackDetection], List[EvidenceItem]]:
    """
    Scans collected pages' HTTP headers and HTML markup for deterministic tech signatures.
    Returns (detections, evidence_items) deduplicated by technology name (preferring versioned match).
    """
    now_iso = datetime.now(timezone.utc).isoformat()
    best_by_tech: Dict[str, Tuple[TechStackDetection, EvidenceItem]] = {}

    for page in pages:
        header_lines = [f"{k}: {v}" for k, v in (page.headers or {}).items()]
        html_chunk = (page.html or "")[:500_000]

        for tech_name, category, surface, pattern, ver_group, conf in TECH_SIGNATURES:
            existing = best_by_tech.get(tech_name)
            if existing and existing[0].version:
                continue  # Already captured with explicit version

            matched_snippet = ""
            version: Optional[str] = None
            method = "http_header" if surface == "header" else "dom_pattern"

            if surface == "header":
                for line in header_lines:
                    m = re.search(pattern, line, re.IGNORECASE)
                    if m:
                        matched_snippet = line[:200]
                        if ver_group and m.lastindex and m.lastindex >= ver_group and m.group(ver_group):
                            version = m.group(ver_group).strip()
                        break
            else:
                m = re.search(pattern, html_chunk, re.IGNORECASE)
                if m:
                    start = max(0, m.start() - 25)
                    end = min(len(html_chunk), m.end() + 45)
                    matched_snippet = re.sub(r"\s+", " ", html_chunk[start:end]).strip()[:200]
                    if "meta" in pattern:
                        method = "html_meta"
                    if ver_group and m.lastindex and m.lastindex >= ver_group and m.group(ver_group):
                        version = m.group(ver_group).strip()

            if not matched_snippet:
                continue

            # Replace existing only if new match adds version or higher confidence
            if existing and not version and existing[0].confidence >= conf:
                continue

            ev = EvidenceItem(
                id=f"ev-{uuid.uuid4().hex[:12]}",
                company_id=company_id,
                lead_id=lead_id,
                claim_kind="verified_fact",
                category="tech_stack",
                claim_key=f"tech:{tech_name}",
                claim_value=f"{tech_name} {version}".strip() if version else tech_name,
                evidence_snippet=matched_snippet,
                source_url=page.final_url,
                extraction_method=method,
                confidence=conf,
                observed_at=now_iso,
            )
            det = TechStackDetection(
                id=f"tech-{uuid.uuid4().hex[:12]}",
                company_id=company_id,
                technology=tech_name,
                category=category,
                version=version,
                confidence=conf,
                evidence_id=ev.id,
                observed_at=now_iso,
            )
            best_by_tech[tech_name] = (det, ev)

    detections = [pair[0] for pair in best_by_tech.values()]
    evidence_items = [pair[1] for pair in best_by_tech.values()]
    return detections, evidence_items

