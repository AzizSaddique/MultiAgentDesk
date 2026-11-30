"""
Subphase A.3.5 — Public Decision-Maker & Contact Extractor + Safe DNS MX Checker.

Strict Ethical & Zero-Fabrication Rules:
- Extracts ONLY publicly published business emails, phone numbers, and executive names
  from the company's own public pages (/contact, /about, /team, /leadership, /impressum)
  and Schema.org JSON-LD Person / ContactPoint markup.
- NEVER guesses or synthesizes email patterns (no first.last@domain generation).
- Classifies contacts into: `decision_maker` | `functional` | `contact_form`.
- Performs safe, read-only DNS MX verification (zero outbound port-25 SMTP probing).
"""
import asyncio
import json
import re
import uuid
from datetime import datetime, timezone
from typing import Callable, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from ..providers.playwright_scraper import _clean_extracted_emails
from ..services.lead_discovery import evaluate_phone_verification
from .markets import MARKET_CONFIGS
from .models import EvidenceItem, PublicContact
from .page_collector import FetchedPage


DECISION_MAKER_ROLES = (
    "ceo", "chief executive officer", "founder", "co-founder", "cofounder",
    "cto", "chief technology officer", "cio", "chief information officer",
    "coo", "chief operating officer", "vp engineering", "vp of engineering",
    "head of engineering", "head of product", "head of technology", "head of ai",
    "director of engineering", "managing director", "geschäftsführer",
    "geschaeftsfuehrer", "vorstand", "inhaber", "president", "head of operations",
    "procurement director", "technical director",
)

FUNCTIONAL_LOCAL_PARTS = (
    "info", "contact", "hello", "hi", "sales", "support", "help", "office",
    "admin", "team", "careers", "jobs", "hr", "press", "media", "legal",
    "privacy", "security", "kontakt", "service", "mail", "enquiries", "inquiries",
    "partnerships", "business", "marketing", "billing", "finance",
)

DISPOSABLE_DOMAINS = (
    "mailinator.com", "guerrillamail.com", "tempmail.com", "10minutemail.com",
    "yopmail.com", "trashmail.com", "sharklasers.com",
)


def _default_mx_lookup_sync(domain: str, timeout: float = 2.5) -> Optional[bool]:
    """
    Read-only DNS MX lookup using dnspython if installed.
    Returns True (valid MX found), False (NXDOMAIN/NoAnswer), or None (resolver unavailable/timeout).
    """
    try:
        import dns.resolver  # type: ignore
    except ImportError:
        return None
    try:
        resolver = dns.resolver.Resolver()
        resolver.lifetime = timeout
        resolver.timeout = timeout
        answers = resolver.resolve(domain, "MX")
        return len(answers) > 0
    except Exception as exc:
        err_name = type(exc).__name__
        if err_name in ("NXDOMAIN", "NoAnswer", "NoNameservers"):
            return False
        return None


async def verify_domain_mx(
    domain: str,
    *,
    mx_resolver: Optional[Callable[[str], Optional[bool]]] = None,
    timeout: float = 2.5,
) -> Optional[bool]:
    """Async wrapper for read-only DNS MX check with pluggable resolver for offline tests."""
    clean_domain = (domain or "").strip().lower()
    if not clean_domain or "." not in clean_domain:
        return False
    if mx_resolver is not None:
        res = mx_resolver(clean_domain)
        if asyncio.iscoroutine(res):
            return await res
        return res
    try:
        return await asyncio.wait_for(
            asyncio.to_thread(_default_mx_lookup_sync, clean_domain, timeout),
            timeout=timeout + 0.5,
        )
    except Exception:
        return None


def _format_e164_preview(raw_phone: str, country: Optional[str]) -> Optional[str]:
    """Returns a non-destructive E.164 display preview while preserving the original raw string."""
    if not raw_phone:
        return None
    stripped = raw_phone.strip()
    digits = re.sub(r"\D", "", stripped)
    if len(digits) < 7 or len(digits) > 15:
        return None
    if stripped.startswith("+"):
        return f"+{digits}"
    if stripped.startswith("00") and len(digits) > 9:
        return f"+{digits[2:]}"
    if country and country in MARKET_CONFIGS:
        code = str(MARKET_CONFIGS[country]["calling_code"])
        code_digits = code.lstrip("+")
        if digits.startswith(code_digits):
            return f"+{digits}"
        if digits.startswith("0"):
            return f"{code}{digits[1:]}"
        return f"{code}{digits}"
    return None


def _is_decision_maker_role(role: str) -> bool:
    r = (role or "").lower()
    return any(re.search(rf"\b{re.escape(kw)}\b", r) for kw in DECISION_MAKER_ROLES)


def _classify_email_contact_type(email: str) -> str:
    local = (email.split("@")[0] if "@" in email else "").lower().strip()
    if not local or local in FUNCTIONAL_LOCAL_PARTS or any(local.startswith(f"{fp}.") for fp in FUNCTIONAL_LOCAL_PARTS):
        return "functional"
    return "functional"  # Only upgrade to 'decision_maker' when paired with a verified public executive name/role!


async def extract_public_contacts(
    company_id: str,
    pages: List[FetchedPage],
    *,
    lead_id: Optional[str] = None,
    country: Optional[str] = None,
    mx_resolver: Optional[Callable[[str], Optional[bool]]] = None,
) -> Tuple[List[PublicContact], List[EvidenceItem]]:
    """
    Extracts publicly listed decision-makers, business emails (with DNS MX status),
    phones, and public contact form URLs. Never fabricates contacts or emails.
    """
    now_iso = datetime.now(timezone.utc).isoformat()
    contacts: List[PublicContact] = []
    evidence_items: List[EvidenceItem] = []

    seen_emails: Dict[str, PublicContact] = {}
    seen_executives: set = set()
    seen_phones: set = set()
    mx_cache: Dict[str, Optional[bool]] = {}
    contact_form_recorded = False

    def _add_ev(key: str, val: str, snippet: str, src: str, method: str, conf: float = 0.95) -> EvidenceItem:
        ev = EvidenceItem(
            id=f"ev-{uuid.uuid4().hex[:12]}",
            company_id=company_id,
            lead_id=lead_id,
            claim_kind="verified_fact",
            category="contact",
            claim_key=key,
            claim_value=val,
            evidence_snippet=(snippet or "")[:240],
            source_url=src,
            extraction_method=method,
            confidence=conf,
            observed_at=now_iso,
        )
        evidence_items.append(ev)
        return ev

    async def _get_mx(email_addr: str) -> Tuple[str, Optional[bool]]:
        dom = email_addr.split("@")[-1].lower().strip()
        if dom in DISPOSABLE_DOMAINS:
            return "needs_review", False
        if dom not in mx_cache:
            mx_cache[dom] = await verify_domain_mx(dom, mx_resolver=mx_resolver)
        mx_ok = mx_cache[dom]
        if mx_ok is True:
            return "mx_verified_public", True
        if mx_ok is False:
            return "publicly_listed_no_mx", False
        return "publicly_listed", None

    for page in pages:
        soup = BeautifulSoup(page.html, "html.parser")
        parsed = urlparse(page.final_url)
        domain = (parsed.hostname or "").lower().replace("www.", "")
        page_text = soup.get_text(" ", strip=True)

        # 1. JSON-LD Person / ContactPoint extraction (highest precision)
        for script in soup.find_all("script", type="application/ld+json"):
            try:
                data = json.loads(script.string or "")
                items = data if isinstance(data, list) else data.get("@graph", [data]) if isinstance(data, dict) else []
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    t = item.get("@type")
                    types = t if isinstance(t, list) else [t]
                    if "Person" in types and item.get("name"):
                        full_name = str(item["name"]).strip()
                        role = str(item.get("jobTitle") or "").strip()
                        p_email = str(item.get("email") or "").replace("mailto:", "").strip()
                        if p_email and not _clean_extracted_emails({p_email}, domain):
                            p_email = ""
                        key = (full_name.lower(), role.lower())
                        if key not in seen_executives and (role and _is_decision_maker_role(role) or p_email):
                            seen_executives.add(key)
                            email_stat, mx_ok = await _get_mx(p_email) if p_email else ("not_found", None)
                            ev = _add_ev(
                                "decision_maker",
                                f"{full_name} ({role})" if role else full_name,
                                f"JSON-LD Person: {full_name}, jobTitle='{role}', email='{p_email}'",
                                page.final_url,
                                "json_ld",
                                conf=0.98,
                            )
                            c = PublicContact(
                                id=f"cnt-{uuid.uuid4().hex[:12]}",
                                company_id=company_id,
                                full_name=full_name,
                                role_title=role or None,
                                contact_type="decision_maker" if _is_decision_maker_role(role) else "functional",
                                email=p_email or None,
                                email_verification_status=email_stat,
                                mx_valid=mx_ok,
                                profile_url=page.final_url,
                                evidence_id=ev.id,
                                observed_at=now_iso,
                            )
                            contacts.append(c)
                            if p_email:
                                seen_emails[p_email.lower()] = c
            except Exception:
                pass

        # 2. German Impressum statutory Geschäftsführer / Vorstand / Inhaber extraction
        if page.page_role == "legal_impressum" or "impressum" in page.final_url.lower() or "geschäftsführer" in page_text.lower():
            for m in re.finditer(
                r"\b(Geschäftsführer(?:in)?|Managing\s+Director|Vorstand|Vertretungsberechtigt(?:er)?|Inhaber)\s*[:\-]\s*([A-ZÄÖÜ][a-zäöüßA-ZÄÖÜ.\-]+(?:\s+[A-ZÄÖÜ][a-zäöüßA-ZÄÖÜ.\-]+){1,3})",
                page_text,
            ):
                role_label = m.group(1).strip()
                person_name = m.group(2).strip().rstrip(",.;")
                # Avoid capturing trailing legal words
                person_name = re.split(r"\b(?:Registergericht|Amtsgericht|Handelsregister|HRB|HRA|Telefon|Tel|E-Mail|Email|USt)\b", person_name)[0].strip()
                if len(person_name.split()) >= 2 and (person_name.lower(), role_label.lower()) not in seen_executives:
                    seen_executives.add((person_name.lower(), role_label.lower()))
                    ev = _add_ev(
                        "decision_maker",
                        f"{person_name} ({role_label})",
                        m.group(0)[:180],
                        page.final_url,
                        "dom_pattern",
                        conf=0.95,
                    )
                    contacts.append(
                        PublicContact(
                            id=f"cnt-{uuid.uuid4().hex[:12]}",
                            company_id=company_id,
                            full_name=person_name,
                            role_title=role_label,
                            contact_type="decision_maker",
                            profile_url=page.final_url,
                            evidence_id=ev.id,
                            observed_at=now_iso,
                        )
                    )

        # 3. Team / Leadership page executive extraction ("Name — CTO" or "CTO: Name")
        if page.page_role in ("team_leadership", "homepage"):
            role_alt = "|".join(re.escape(r) for r in ("CEO", "CTO", "COO", "Founder", "Co-Founder", "VP Engineering", "VP of Engineering", "Head of Engineering", "Head of Product", "Managing Director"))
            for pat in (
                rf"\b([A-Z][a-z]+(?:\s+[A-Z][a-z\-]+){{1,2}})\s*[,|\-–—]\s*((?:{role_alt})(?:\s*[&/]\s*(?:{role_alt}))?)\b",
                rf"\b({role_alt})\s*[:\-–—]\s*([A-Z][a-z]+(?:\s+[A-Z][a-z\-]+){{1,2}})\b",
            ):
                for m in re.finditer(pat, page_text):
                    if pat.startswith(r"\b([A-Z]"):
                        person_name, role_label = m.group(1).strip(), m.group(2).strip()
                    else:
                        role_label, person_name = m.group(1).strip(), m.group(2).strip()
                    if any(bad in person_name.lower() for bad in ("our ", "the ", "meet ", "contact ", "about ")):
                        continue
                    if (person_name.lower(), role_label.lower()) not in seen_executives:
                        seen_executives.add((person_name.lower(), role_label.lower()))
                        ev = _add_ev(
                            "decision_maker",
                            f"{person_name} ({role_label})",
                            m.group(0)[:180],
                            page.final_url,
                            "dom_pattern",
                            conf=0.88,
                        )
                        contacts.append(
                            PublicContact(
                                id=f"cnt-{uuid.uuid4().hex[:12]}",
                                company_id=company_id,
                                full_name=person_name,
                                role_title=role_label,
                                contact_type="decision_maker",
                                profile_url=page.final_url,
                                evidence_id=ev.id,
                                observed_at=now_iso,
                            )
                        )

        # 4. Public emails (mailto: links and page text, cleaned with existing filter)
        raw_emails = set()
        for a in soup.find_all("a", href=True):
            href = str(a.get("href") or "")
            if href.lower().startswith("mailto:"):
                raw_emails.add(href[7:].split("?")[0].strip())
        for em in re.findall(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}", page_text):
            raw_emails.add(em)

        cleaned_emails = _clean_extracted_emails(raw_emails, domain)
        for em in cleaned_emails[:6]:
            if em.lower() in seen_emails:
                continue
            email_stat, mx_ok = await _get_mx(em)
            ev = _add_ev(
                "public_email",
                em,
                f"Public business email '{em}' ({email_stat}) on {page.final_url}",
                page.final_url,
                "dns_mx" if mx_ok is not None else "dom_pattern",
                conf=0.96 if mx_ok is True else 0.85,
            )
            c = PublicContact(
                id=f"cnt-{uuid.uuid4().hex[:12]}",
                company_id=company_id,
                contact_type=_classify_email_contact_type(em),
                email=em,
                email_verification_status=email_stat,
                mx_valid=mx_ok,
                profile_url=page.final_url,
                evidence_id=ev.id,
                observed_at=now_iso,
            )
            contacts.append(c)
            seen_emails[em.lower()] = c

        # 5. Public phone numbers (tel: links and text, preserving raw string)
        raw_phones: List[str] = []
        for a in soup.find_all("a", href=True):
            href = str(a.get("href") or "")
            if href.lower().startswith("tel:"):
                raw_phones.append(href[4:].strip())
        for m_tel in re.finditer(r"(?:\+\d{1,3}[\s.\-]?)?(?:\(\d{2,4}\)[\s.\-]?)?\d{3,4}[\s.\-]\d{3,4}(?:[\s.\-]\d{2,4})?", page_text):
            cand = m_tel.group(0).strip()
            digits_only = re.sub(r"\D", "", cand)
            if 8 <= len(digits_only) <= 15 and not re.match(r"^20\d{2}[-./]\d{2}", cand):
                raw_phones.append(cand)

        for ph in raw_phones[:3]:
            digits_key = re.sub(r"\D", "", ph)
            if digits_key in seen_phones:
                continue
            p_status, _ = evaluate_phone_verification(ph, provider_verified=False)
            if p_status in ("not_found", "invalid"):
                continue
            seen_phones.add(digits_key)
            e164 = _format_e164_preview(ph, country)
            ev = _add_ev(
                "public_phone",
                ph,
                f"Public telephone '{ph}' (preview: {e164 or 'n/a'}) on {page.final_url}",
                page.final_url,
                "dom_pattern",
                conf=0.90,
            )
            contacts.append(
                PublicContact(
                    id=f"cnt-{uuid.uuid4().hex[:12]}",
                    company_id=company_id,
                    contact_type="functional",
                    phone=ph,
                    phone_e164_preview=e164,
                    phone_verification_status=p_status,
                    profile_url=page.final_url,
                    evidence_id=ev.id,
                    observed_at=now_iso,
                )
            )

        # 6. Public contact form fallback if on contact page
        if not contact_form_recorded and page.page_role == "contact" and soup.find("form"):
            contact_form_recorded = True
            ev = _add_ev(
                "contact_form",
                page.final_url,
                f"Public contact inquiry form available at {page.final_url}",
                page.final_url,
                "dom_pattern",
                conf=0.90,
            )
            contacts.append(
                PublicContact(
                    id=f"cnt-{uuid.uuid4().hex[:12]}",
                    company_id=company_id,
                    contact_type="contact_form",
                    profile_url=page.final_url,
                    evidence_id=ev.id,
                    observed_at=now_iso,
                )
            )

    return contacts, evidence_items

