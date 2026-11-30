"""
Subphase A.3.3 — Safe, Budgeted Multi-Page Collector.

Reuses AgentDesk's SSRF-hardened `safe_fetch_get` (pinned IP transport + redirect validation)
and `is_allowed_by_robots` strictly. Never bypasses robots.txt or SSRF controls.
Enforces strict per-domain budgets:
- Max 5 pages per domain (homepage + highest-priority public subpages: /impressum, /about, /team, /contact, /careers, /security)
- Optional capped sitemap.xml <lastmod> check
- Max 2 MB per response, 8s timeout, polite per-domain pacing
"""
import asyncio
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from ..providers.playwright_scraper import USER_AGENT, is_allowed_by_robots
from ..security.url_validator import SSRFSecurityError, safe_fetch_get, validate_outbound_url

logger = logging.getLogger("agentdesk.intelligence.page_collector")

MAX_RESPONSE_BYTES = 2 * 1024 * 1024  # 2 MB cap per page

# Priority subpage discovery keywords (ranked highest to lowest for B2B intelligence)
SUBPAGE_PRIORITIES: List[Tuple[int, str, Tuple[str, ...]]] = [
    (100, "legal_impressum", ("impressum", "imprint", "rechtliches", "legal-notice")),
    (95, "team_leadership", ("team", "leadership", "management", "executives", "founders", "about-us", "about", "ueber-uns", "über-uns", "company")),
    (90, "contact", ("contact", "kontakt", "get-in-touch", "reach-us")),
    (85, "careers", ("careers", "jobs", "karriere", "hiring", "join-us", "open-roles")),
    (75, "security_trust", ("security", "trust", "compliance", "certifications", "privacy")),
    (70, "product_tech", ("solutions", "services", "products", "platform", "technology", "integrations", "developers", "api", "pricing")),
    (60, "news_blog", ("news", "press", "blog", "insights", "case-studies")),
]


@dataclass
class FetchedPage:
    requested_url: str
    final_url: str
    page_role: str  # homepage | legal_impressum | team_leadership | contact | careers | security_trust | product_tech | news_blog
    status_code: int
    headers: Dict[str, str]
    html: str
    ttfb_ms: int
    payload_kb: float


@dataclass
class SiteCollectionResult:
    requested_url: str
    final_url: str
    https_enforced: bool
    http_status: Optional[int]
    ttfb_ms: Optional[int]
    payload_kb: Optional[float]
    robots_txt_status: str
    pages: List[FetchedPage] = field(default_factory=list)
    sitemap_latest_date: Optional[str] = None
    diagnostics: List[Dict[str, str]] = field(default_factory=list)
    ssrf_blocked: bool = False


async def collect_company_pages(
    target_url: str,
    *,
    max_pages: int = 5,
    timeout: float = 8.0,
    pacing_seconds: float = 0.25,
    fetch_fn: Optional[Callable] = None,
    robots_fn: Optional[Callable] = None,
) -> SiteCollectionResult:
    """
    Collects homepage + high-value public subpages within strict SSRF, robots.txt,
    timeout, size, and page-count budgets.
    `fetch_fn` and `robots_fn` allow deterministic offline fixture testing without altering
    production security defaults.
    """
    max_pages = max(1, min(5, max_pages))
    fetcher = fetch_fn or safe_fetch_get
    robots_checker = robots_fn or is_allowed_by_robots

    is_valid, sanitized_url, reason = validate_outbound_url(target_url)
    if not is_valid:
        return SiteCollectionResult(
            requested_url=target_url,
            final_url=target_url,
            https_enforced=False,
            http_status=None,
            ttfb_ms=None,
            payload_kb=None,
            robots_txt_status="ssrf_blocked",
            diagnostics=[{"url": target_url, "status": "ssrf_blocked", "reason": reason}],
            ssrf_blocked=True,
        )

    allowed, robots_reason = robots_checker(sanitized_url)
    if not allowed:
        return SiteCollectionResult(
            requested_url=target_url,
            final_url=sanitized_url,
            https_enforced=sanitized_url.startswith("https://"),
            http_status=None,
            ttfb_ms=None,
            payload_kb=None,
            robots_txt_status=f"disallowed: {robots_reason}",
            diagnostics=[{"url": sanitized_url, "status": "disallowed_by_robots", "reason": robots_reason}],
        )

    result = SiteCollectionResult(
        requested_url=target_url,
        final_url=sanitized_url,
        https_enforced=sanitized_url.startswith("https://"),
        http_status=None,
        ttfb_ms=None,
        payload_kb=None,
        robots_txt_status="permitted",
    )

    # 1. Fetch homepage
    homepage = await _fetch_single_page(sanitized_url, "homepage", fetcher, timeout, result.diagnostics)
    if homepage is None:
        return result

    result.pages.append(homepage)
    result.final_url = homepage.final_url
    result.http_status = homepage.status_code
    result.ttfb_ms = homepage.ttfb_ms
    result.payload_kb = homepage.payload_kb
    result.https_enforced = homepage.final_url.lower().startswith("https://")

    if homepage.status_code != 200 or not homepage.html:
        return result

    # 2. Discover candidate same-domain subpages from homepage links
    candidates = _rank_subpage_links(homepage.html, homepage.final_url)
    visited = {homepage.final_url.rstrip("/").lower()}

    for role, sub_url in candidates:
        if len(result.pages) >= max_pages:
            break
        norm_sub = sub_url.rstrip("/").lower()
        if norm_sub in visited:
            continue

        sub_valid, sub_sanitized, sub_reason = validate_outbound_url(sub_url)
        if not sub_valid:
            result.diagnostics.append({"url": sub_url, "status": "ssrf_blocked", "reason": sub_reason})
            continue

        sub_allowed, sub_rob_reason = robots_checker(sub_sanitized)
        if not sub_allowed:
            result.diagnostics.append({"url": sub_sanitized, "status": "disallowed_by_robots", "reason": sub_rob_reason})
            continue

        if pacing_seconds > 0:
            await asyncio.sleep(pacing_seconds)

        visited.add(norm_sub)
        page = await _fetch_single_page(sub_sanitized, role, fetcher, min(timeout, 6.0), result.diagnostics)
        if page and page.status_code == 200 and page.html:
            result.pages.append(page)
            visited.add(page.final_url.rstrip("/").lower())

    # 3. Lightweight sitemap.xml <lastmod> check (best effort, SSRF + robots protected)
    parsed_final = urlparse(result.final_url)
    sitemap_url = f"{parsed_final.scheme}://{parsed_final.netloc}/sitemap.xml"
    sm_valid, sm_sanitized, _ = validate_outbound_url(sitemap_url)
    if sm_valid and robots_checker(sm_sanitized)[0]:
        try:
            sm_resp = await fetcher(
                sm_sanitized,
                headers={"User-Agent": USER_AGENT},
                timeout=3.5,
                max_redirects=2,
            )
            if getattr(sm_resp, "status_code", 0) == 200:
                sm_text = (getattr(sm_resp, "text", "") or "")[:200_000]
                dates = re.findall(r"<lastmod>\s*(\d{4}-\d{2}-\d{2})", sm_text)
                if dates:
                    result.sitemap_latest_date = max(dates)
        except SSRFSecurityError as ssrf_err:
            result.diagnostics.append({"url": sitemap_url, "status": "ssrf_blocked", "reason": str(ssrf_err)})
        except Exception:
            pass

    return result


async def _fetch_single_page(
    url: str,
    role: str,
    fetcher: Callable,
    timeout: float,
    diagnostics: List[Dict[str, str]],
) -> Optional[FetchedPage]:
    t0 = time.perf_counter()
    try:
        resp = await fetcher(
            url,
            headers={"User-Agent": USER_AGENT},
            timeout=timeout,
            max_redirects=5,
        )
        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        raw_content = getattr(resp, "content", None)
        if raw_content is not None and len(raw_content) > MAX_RESPONSE_BYTES:
            html_text = raw_content[:MAX_RESPONSE_BYTES].decode("utf-8", errors="ignore")
            payload_kb = round(len(raw_content) / 1024.0, 2)
        else:
            html_text = getattr(resp, "text", "") or ""
            payload_kb = round(len(html_text.encode("utf-8", errors="ignore")) / 1024.0, 2)

        final_url = str(resp.request.url if hasattr(resp, "request") and resp.request else getattr(resp, "url", url))
        headers = {k.lower(): v for k, v in dict(getattr(resp, "headers", {}) or {}).items()}
        return FetchedPage(
            requested_url=url,
            final_url=final_url,
            page_role=role,
            status_code=int(getattr(resp, "status_code", 0)),
            headers=headers,
            html=html_text,
            ttfb_ms=elapsed_ms,
            payload_kb=payload_kb,
        )
    except SSRFSecurityError as ssrf_err:
        diagnostics.append({"url": url, "status": "ssrf_blocked", "reason": str(ssrf_err)})
        return None
    except Exception as exc:
        diagnostics.append({"url": url, "status": "fetch_error", "reason": str(exc)[:140]})
        return None


def _rank_subpage_links(html: str, base_url: str) -> List[Tuple[str, str]]:
    """Extracts and prioritizes same-domain subpages relevant to B2B intelligence."""
    soup = BeautifulSoup(html, "html.parser")
    base_parsed = urlparse(base_url)
    base_host = (base_parsed.hostname or "").lower().replace("www.", "")

    scored: List[Tuple[int, str, str]] = []
    seen_urls = set()

    for a in soup.find_all("a", href=True):
        href = (a.get("href") or "").strip()
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        full_url = urljoin(base_url, href)
        parsed = urlparse(full_url)
        if parsed.scheme not in ("http", "https"):
            continue
        link_host = (parsed.hostname or "").lower().replace("www.", "")
        if link_host != base_host:
            continue
        # Strip fragment
        clean_url = f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
        if clean_url.rstrip("/").lower() == base_url.rstrip("/").lower():
            continue
        if clean_url.lower().endswith((".pdf", ".jpg", ".jpeg", ".png", ".svg", ".zip", ".mp4")):
            continue
        if clean_url.lower() in seen_urls:
            continue

        path_lower = parsed.path.lower()
        link_text = (a.get_text(" ", strip=True) or "").lower()
        combined = f"{path_lower} {link_text}"

        best_priority = 0
        best_role = ""
        for prio, role, keywords in SUBPAGE_PRIORITIES:
            if any(kw in combined for kw in keywords):
                if prio > best_priority:
                    best_priority = prio
                    best_role = role
        if best_priority > 0:
            seen_urls.add(clean_url.lower())
            # Prefer shallower paths
            depth_penalty = min(15, path_lower.count("/") * 2)
            scored.append((best_priority - depth_penalty, best_role, clean_url))

    # Sort descending by priority and keep at most 1 per role first, then fill remaining
    scored.sort(key=lambda x: x[0], reverse=True)
    ordered: List[Tuple[str, str]] = []
    used_roles = set()
    overflow: List[Tuple[str, str]] = []
    for _, role, u in scored:
        if role not in used_roles:
            used_roles.add(role)
            ordered.append((role, u))
        else:
            overflow.append((role, u))
    return ordered + overflow

