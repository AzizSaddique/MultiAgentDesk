"""
Subphase A.3.5 / A.3.9 — Public Decision-Maker & Contact Extractor + Safe DNS MX Checker.

Strict Ethical, Accuracy & Zero-Fabrication Rules:
- Extracts ONLY publicly published business emails, phone numbers, and executive names
  from the company's own public pages (/contact, /about, /team, /leadership, /impressum)
  and Schema.org JSON-LD Person / ContactPoint markup.
- NEVER guesses or synthesizes email patterns (no first.last@domain generation).
- Prevents registration identifiers (Australian ABN/ACN, German HRB/HRA, UK Company No., VAT)
  from being misparsed as telephone numbers.
- Supports Unicode Latin/German executive names (ä, ö, ü, ß, Ä, Ö, Ü) while rejecting city,
  country, and UI heading strings (e.g., "San Francisco").
- Clearly distinguishes email syntax validity, domain MX record existence, and mailbox
  verification (`mailbox_verified` is strictly False unless genuinely verified — NEVER
  inferred from DNS MX). Handles missing `dnspython` explicitly and safely.
"""
import asyncio
import json
import re
import uuid
from datetime import datetime, timezone
from typing import Callable, Dict, List, Optional, Set, Tuple
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from ..providers.playwright_scraper import _clean_extracted_emails
from ..services.lead_discovery import evaluate_phone_verification
from .markets import COUNTRY_ALIASES, MARKET_CONFIGS
from .models import ContactType, EvidenceItem, PublicContact
from .page_collector import FetchedPage


DECISION_MAKER_ROLES = (
    "ceo", "chief executive officer", "founder", "co-founder", "cofounder",
    "cto", "chief technology officer", "cio", "chief information officer",
    "coo", "chief operating officer", "vp engineering", "vp of engineering",
    "head of engineering", "head of product", "head of technology", "head of ai",
    "director of engineering", "managing director", "geschäftsführer",
    "geschäftsführerin", "geschaeftsfuehrer", "vorstand", "inhaber",
    "president", "head of operations", "procurement director", "technical director",
)

FUNCTIONAL_LOCAL_PARTS = (
    "info", "contact", "hello", "hi", "sales", "support", "help", "office",
    "admin", "team", "careers", "jobs", "hr", "press", "media", "legal",
    "privacy", "security", "kontakt", "service", "mail", "enquiries", "inquiries",
    "partnerships", "business", "marketing", "billing", "finance", "noreply",
    "no-reply", "hello", "welcome", "general", "feedback",
)

DISPOSABLE_DOMAINS = (
    "mailinator.com", "guerrillamail.com", "tempmail.com", "10minutemail.com",
    "yopmail.com", "trashmail.com", "sharklasers.com",
)

EMAIL_SYNTAX_RE = re.compile(r"^[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}$")

# Non-person stoplist: all known target-market cities, countries, regions, and common UI headings
_GEO_AND_UI_STOP_PHRASES: Set[str] = {
    "united states", "united kingdom", "great britain", "north america", "south america",
    "new zealand", "hong kong", "san francisco", "new york", "los angeles", "san jose",
    "san diego", "palo alto", "gold coast", "quebec city", "silicon valley",
    "about us", "contact us", "our team", "meet our", "read more", "learn more",
    "privacy policy", "terms of service", "legal notice", "head office", "main office",
    "get started", "book demo", "free trial", "case studies", "open roles", "open positions",
    "customer support", "technical support", "company overview", "leadership team",
}
for _country_name, _cfg in MARKET_CONFIGS.items():
    _GEO_AND_UI_STOP_PHRASES.add(_country_name.lower())
    for _city in _cfg.get("cities", ()):  # type: ignore[union-attr]
        _GEO_AND_UI_STOP_PHRASES.add(str(_city).lower())
for _alias in COUNTRY_ALIASES:
    if len(_alias) > 2:
        _GEO_AND_UI_STOP_PHRASES.add(_alias.lower())

_NON_PERSON_FIRST_WORDS: Set[str] = {
    "our", "the", "meet", "contact", "about", "view", "click", "read", "learn",
    "join", "apply", "office", "headquarters", "campus", "building", "street",
    "avenue", "suite", "floor", "north", "south", "east", "west", "central",
    "new", "san", "los", "las", "santa", "saint", "fort", "mount", "port",
    "greater", "metro", "downtown", "global", "regional", "international",
    "team", "leadership", "management", "founders", "executives", "board",
    "staff", "people", "company", "organization",
}

# Spans to mask out before free-text phone scanning (prevents ABN/ACN/HRB/VAT/Company No. collisions!)
REGISTRATION_AND_ID_MASK_PATTERNS = (
    re.compile(r"\bABN\s*[:#]?\s*\d[\d\s\-]{8,16}\b", re.IGNORECASE),
    re.compile(r"\bACN\s*[:#]?\s*\d[\d\s\-]{7,14}\b", re.IGNORECASE),
    re.compile(r"\bHR[AB]\s*[:#]?\s*\d[\d\s\-]{2,10}[A-Z]?\b", re.IGNORECASE),
    re.compile(r"\b(?:USt[\-\s]?IdNr|VAT|UID|Steuernummer)\s*[:#.]?\s*[A-Z]{0,2}\s*\d[\d\s\-./]{6,16}\b", re.IGNORECASE),
    re.compile(r"\b(?:Company|Registration)\s+(?:No\.?|Number)\s*[:#]?\s*[A-Z]{0,2}\d[\d\s\-]{5,12}\b", re.IGNORECASE),
    re.compile(r"\bISO\s*\d{4,5}(?:[:\-]\d{4})?\b", re.IGNORECASE),
    re.compile(r"\b\d{4}[-./]\d{2}[-./]\d{2}\b"),
)

# Explicit telephone prefix required for free-text (non-tel:) phone extraction
PHONE_PREFIX_RE = re.compile(
    r"(?:tel(?:efon|ephone)?|phone|ph|fon|call|mobile|mob|office|fax|t)\s*[:.#\-]?\s*$",
    re.IGNORECASE,
)


def _is_valid_email_syntax(email: str) -> bool:
    if not email or len(email) > 254 or ".." in email:
        return False
    return bool(EMAIL_SYNTAX_RE.match(email.strip()))


def _is_plausible_person_name(name: str) -> bool:
    """Rejects geographic locations, countries, UI phrases, and malformed tokens."""
    cleaned = re.sub(r"\s+", " ", (name or "")).strip(" ,.;:-–—")
    if not cleaned:
        return False
    low = cleaned.lower()
    if low in _GEO_AND_UI_STOP_PHRASES:
        return False
    # Strip optional honorific for token checks
    tokens = [t for t in cleaned.split() if t.lower().rstrip(".") not in ("dr", "prof", "dipl", "ing")]
    if len(tokens) < 2 or len(tokens) > 4:
        return False
    if tokens[0].lower() in _NON_PERSON_FIRST_WORDS:
        return False
    # Reject if any two-word window matches a known city/country/UI phrase
    for i in range(len(tokens)):
        if tokens[i].lower() in _GEO_AND_UI_STOP_PHRASES:
            return False
        if i + 1 < len(tokens):
            pair = f"{tokens[i].lower()} {tokens[i + 1].lower()}"
            if pair in _GEO_AND_UI_STOP_PHRASES:
                return False
    return True


def _default_mx_lookup_sync(domain: str, timeout: float = 2.5) -> Tuple[Optional[bool], str]:
    """
    Read-only DNS MX lookup using dnspython if installed.
    Returns (mx_exists, diagnostic_note):
    - (True, "Domain MX record exists; mailbox existence not verified")
    - (False, "No DNS MX record found for domain")
    - (None, "dnspython unavailable; domain MX check skipped" | timeout note)
    """
    try:
        import dns.resolver  # type: ignore
    except ImportError:
        return None, "dnspython unavailable; domain MX check not performed (mailbox unverified)"
    try:
        resolver = dns.resolver.Resolver()
        resolver.lifetime = timeout
        resolver.timeout = timeout
        answers = resolver.resolve(domain, "MX")
        if len(answers) > 0:
            return True, "Domain MX record exists; mailbox existence not verified"
        return False, "No DNS MX record found for domain"
    except Exception as exc:
        err_name = type(exc).__name__
        if err_name in ("NXDOMAIN", "NoAnswer", "NoNameservers"):
            return False, f"No DNS MX record found for domain ({err_name})"
        return None, f"DNS MX lookup inconclusive ({err_name}); mailbox unverified"


async def verify_domain_mx(
    domain: str,
    *,
    mx_resolver: Optional[Callable[[str], Optional[bool]]] = None,
    timeout: float = 2.5,
) -> Tuple[Optional[bool], str]:
    """Async wrapper for read-only DNS MX check with pluggable resolver for offline tests."""
    clean_domain = (domain or "").strip().lower()
    if not clean_domain or "." not in clean_domain:
        return False, "Invalid email domain"
    if mx_resolver is not None:
        res = mx_resolver(clean_domain)
        if asyncio.iscoroutine(res):
            res = await res
        if isinstance(res, tuple) and len(res) == 2:
            return res[0], str(res[1])
        if res is True:
            return True, "Domain MX record exists; mailbox existence not verified"
        if res is False:
            return False, "No DNS MX record found for domain"
        return None, "Domain MX check unavailable; mailbox unverified"
    try:
        return await asyncio.wait_for(
            asyncio.to_thread(_default_mx_lookup_sync, clean_domain, timeout),
            timeout=timeout + 0.5,
        )
    except Exception:
        return None, "DNS MX lookup timed out; mailbox unverified"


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
        # Enforce NANP 10/11-digit validation for USA and Canada
        if country in ("USA", "Canada"):
            if len(digits) == 10:
                return f"+1{digits}"
            if len(digits) == 11 and digits.startswith("1"):
                return f"+{digits}"
            return None
        if digits.startswith(code_digits):
            return f"+{digits}"
        if digits.startswith("0"):
            return f"{code}{digits[1:]}"
        return f"{code}{digits}"
    return None


def _is_decision_maker_role(role: str) -> bool:
    r = (role or "").lower()
    return any(re.search(rf"\b{re.escape(kw)}\b", r) for kw in DECISION_MAKER_ROLES)


def _classify_email_contact_type(
    email: str,
    extracted_executives: Optional[List[Tuple[str, str]]] = None,
) -> Tuple[ContactType, Optional[str], Optional[str]]:
    """
    Classifies a publicly listed email into:
    - 'functional' (role/shared inbox like info@, sales@, kontakt@, support@)
    - 'decision_maker' (ONLY if local part matches an explicitly extracted public executive on the same site)
    - 'employee' (named individual business email not matched to an executive title)
    Never guesses or synthesizes email addresses.
    """
    local = (email.split("@")[0] if "@" in email else "").lower().strip()
    if not local:
        return "functional", None, None

    if (
        local in FUNCTIONAL_LOCAL_PARTS
        or any(local.startswith(f"{fp}.") or local.startswith(f"{fp}-") or local.startswith(f"{fp}_") for fp in FUNCTIONAL_LOCAL_PARTS)
    ):
        return "functional", None, None

    # Check if local part cleanly matches an extracted executive name (without inventing anything)
    if extracted_executives:
        norm_local = re.sub(r"[^a-zäöüß]", "", local)
        for exec_name, exec_role in extracted_executives:
            name_tokens = [
                re.sub(r"[^a-zäöüß]", "", tok.lower())
                for tok in exec_name.split()
                if tok.lower().rstrip(".") not in ("dr", "prof")
            ]
            name_tokens = [t for t in name_tokens if len(t) >= 3]
            if not name_tokens:
                continue
            first = name_tokens[0]
            last = name_tokens[-1] if len(name_tokens) >= 2 else ""
            if norm_local in (first, last, f"{first}{last}", f"{first[0]}{last}"):
                return "decision_maker", exec_name, exec_role

    return "employee", None, None


def _mask_registration_spans(text: str) -> str:
    """Replaces registration numbers and dates with spaces so phone regex cannot collide with them."""
    masked = text
    for pat in REGISTRATION_AND_ID_MASK_PATTERNS:
        masked = pat.sub(lambda m: " " * len(m.group(0)), masked)
    return masked


async def extract_public_contacts(
    company_id: str,
    pages: List[FetchedPage],
    *,
    lead_id: Optional[str] = None,
    country: Optional[str] = None,
    mx_resolver: Optional[Callable[[str], Optional[bool]]] = None,
) -> Tuple[List[PublicContact], List[EvidenceItem]]:
    """
    Extracts publicly listed decision-makers, business emails (with syntax + read-only DNS MX status,
    never claiming mailbox verification), phones (excluding ABN/ACN/HRB collisions), and contact forms.
    Never fabricates contacts or guesses emails.
    """
    now_iso = datetime.now(timezone.utc).isoformat()
    contacts: List[PublicContact] = []
    evidence_items: List[EvidenceItem] = []

    seen_emails: Dict[str, PublicContact] = {}
    seen_executives: set = set()
    extracted_exec_list: List[Tuple[str, str]] = []
    seen_phones: set = set()
    mx_cache: Dict[str, Tuple[Optional[bool], str]] = {}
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

    async def _evaluate_email(email_addr: str) -> Tuple[str, bool, Optional[bool], str]:
        syntax_ok = _is_valid_email_syntax(email_addr)
        if not syntax_ok:
            return "invalid", False, None, "Email syntax invalid"
        dom = email_addr.split("@")[-1].lower().strip()
        if dom in DISPOSABLE_DOMAINS:
            return "needs_review", True, False, "Disposable email domain"
        if dom not in mx_cache:
            mx_cache[dom] = await verify_domain_mx(dom, mx_resolver=mx_resolver)
        mx_ok, mx_note = mx_cache[dom]
        if mx_ok is True:
            return "domain_mx_valid", True, True, mx_note
        if mx_ok is False:
            return "syntax_valid_no_mx", True, False, mx_note
        return "syntax_valid_mx_unchecked", True, None, mx_note

    # First pass: extract JSON-LD, Impressum, and Team executives across pages so email pass can link them accurately
    parsed_pages: List[Tuple[FetchedPage, BeautifulSoup, str, str]] = []
    for page in pages:
        soup = BeautifulSoup(page.html, "html.parser")
        parsed = urlparse(page.final_url)
        domain = (parsed.hostname or "").lower().replace("www.", "")
        # Preserve block boundaries with newlines so headings don't bleed into adjacent person names
        page_text = soup.get_text("\n", strip=True)
        parsed_pages.append((page, soup, domain, page_text))

        # 1. JSON-LD Person extraction (highest precision)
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
                        if not _is_plausible_person_name(full_name):
                            continue
                        role = str(item.get("jobTitle") or "").strip()
                        p_email = str(item.get("email") or "").replace("mailto:", "").strip()
                        if p_email and not _clean_extracted_emails({p_email}, domain):
                            p_email = ""
                        key = (full_name.lower(), role.lower())
                        if key not in seen_executives and ((role and _is_decision_maker_role(role)) or p_email):
                            seen_executives.add(key)
                            if role and _is_decision_maker_role(role):
                                extracted_exec_list.append((full_name, role))
                            if p_email:
                                email_stat, syn_ok, mx_ok, mx_note = await _evaluate_email(p_email)
                            else:
                                email_stat, syn_ok, mx_ok, mx_note = "not_found", None, None, None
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
                                contact_type="decision_maker" if _is_decision_maker_role(role) else "employee",
                                email=p_email or None,
                                email_verification_status=email_stat,
                                email_syntax_valid=syn_ok,
                                domain_mx_exists=mx_ok,
                                mailbox_verified=False,
                                mx_lookup_note=mx_note,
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
                r"\b(Geschäftsführer(?:in)?|Managing\s+Director|Vorstand|Vertretungsberechtigt(?:er)?|Inhaber)\s*[:\-]\s*([A-ZÄÖÜÀ-ÖØ-Þ][a-zäöüßà-öø-ÿA-ZÄÖÜ.\-]+(?:\s+[A-ZÄÖÜÀ-ÖØ-Þ][a-zäöüßà-öø-ÿA-ZÄÖÜ.\-]+){1,3})",
                page_text,
            ):
                role_label = m.group(1).strip()
                person_name = m.group(2).strip().rstrip(",.;")
                person_name = re.split(
                    r"\b(?:Registergericht|Amtsgericht|Handelsregister|HRB|HRA|Telefon|Tel|E-Mail|Email|USt)\b",
                    person_name,
                )[0].strip()
                if _is_plausible_person_name(person_name) and (person_name.lower(), role_label.lower()) not in seen_executives:
                    seen_executives.add((person_name.lower(), role_label.lower()))
                    extracted_exec_list.append((person_name, role_label))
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

        # 3. Team / Leadership page executive extraction (Unicode-aware + city/UI stoplist!)
        if page.page_role in ("team_leadership", "homepage"):
            role_alt = "|".join(
                re.escape(r)
                for r in (
                    "CEO", "CTO", "COO", "CIO", "Founder", "Co-Founder",
                    "VP Engineering", "VP of Engineering", "Head of Engineering",
                    "Head of Product", "Head of AI", "Managing Director",
                    "Geschäftsführer", "Geschäftsführerin", "Technical Director",
                )
            )
            name_pat = r"(?:(?:Dr\.|Prof\.)[ \t]+)?[A-ZÄÖÜÀ-ÖØ-Þ][a-zäöüßà-öø-ÿ\-]+(?:[ \t]+[A-ZÄÖÜÀ-ÖØ-Þ][a-zäöüßà-öø-ÿ\-]+){1,2}"
            pat_name_first = rf"(?<![A-Za-zÄÖÜäöüß])({name_pat})[ \t]*[,|\-–—][ \t]*((?:{role_alt})(?:[ \t]*[&/][ \t]*(?:{role_alt}))?)\b"
            pat_role_first = rf"\b({role_alt})[ \t]*[:\-–—][ \t]*({name_pat})(?![A-Za-zÄÖÜäöüß])"

            for is_name_first, pat in ((True, pat_name_first), (False, pat_role_first)):
                for m in re.finditer(pat, page_text):
                    if is_name_first:
                        person_name, role_label = m.group(1).strip(), m.group(2).strip()
                    else:
                        role_label, person_name = m.group(1).strip(), m.group(2).strip()
                    if not _is_plausible_person_name(person_name):
                        continue
                    if (person_name.lower(), role_label.lower()) not in seen_executives:
                        seen_executives.add((person_name.lower(), role_label.lower()))
                        extracted_exec_list.append((person_name, role_label))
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

    # Second pass: extract public emails, phones (excluding ABN/ACN/HRB), and contact forms
    for page, soup, domain, page_text in parsed_pages:
        # 4. Public emails (mailto: links and page text, cleaned with existing filter — ZERO guessing!)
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
            email_stat, syn_ok, mx_ok, mx_note = await _evaluate_email(em)
            if not syn_ok:
                continue
            ctype, matched_name, matched_role = _classify_email_contact_type(em, extracted_exec_list)
            ev = _add_ev(
                "public_email",
                em,
                f"Public business email '{em}' (syntax_valid=true, domain_mx={mx_ok}, mailbox_verified=false; {mx_note}) on {page.final_url}",
                page.final_url,
                "dns_mx" if mx_ok is not None else "dom_pattern",
                conf=0.94 if mx_ok is True else 0.85,
            )
            c = PublicContact(
                id=f"cnt-{uuid.uuid4().hex[:12]}",
                company_id=company_id,
                full_name=matched_name,
                role_title=matched_role,
                contact_type=ctype,
                email=em,
                email_verification_status=email_stat,
                email_syntax_valid=syn_ok,
                domain_mx_exists=mx_ok,
                mailbox_verified=False,
                mx_lookup_note=mx_note,
                mx_valid=mx_ok,
                profile_url=page.final_url,
                evidence_id=ev.id,
                observed_at=now_iso,
            )
            contacts.append(c)
            seen_emails[em.lower()] = c

        # 5. Public phone numbers: explicit tel: links OR prefixed free-text numbers (masking ABN/ACN/HRB/VAT!)
        raw_phones: List[str] = []
        for a in soup.find_all("a", href=True):
            href = str(a.get("href") or "")
            if href.lower().startswith("tel:"):
                cand_tel = href[4:].split("?")[0].strip()
                if cand_tel:
                    raw_phones.append(cand_tel)

        masked_text = _mask_registration_spans(page_text)
        for m_tel in re.finditer(
            r"(?:\+\d{1,3}[\s.\-]?)?(?:\(\d{1,4}\)[\s.\-]?)?\d{2,4}[\s.\-]\d{3,4}(?:[\s.\-]\d{2,4})?",
            masked_text,
        ):
            cand = m_tel.group(0).strip()
            digits_only = re.sub(r"\D", "", cand)
            if not (8 <= len(digits_only) <= 15):
                continue
            if re.match(r"^20\d{2}[-./]\d{2}", cand):
                continue
            # Require either explicit international '+' prefix OR a telephone label immediately preceding
            preceding = masked_text[max(0, m_tel.start() - 22):m_tel.start()]
            has_intl_plus = cand.startswith("+")
            has_phone_label = bool(PHONE_PREFIX_RE.search(preceding))
            if not (has_intl_plus or has_phone_label):
                continue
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
