"""
Target Markets (USA, UK, Canada, Australia, Germany) & 6 Agency Services Catalog.

Provides deterministic geographic normalization, legal-entity/registry regexes,
Australian ABN checksum validation, phone country-code helpers, and service taxonomies.
"""
import re
from typing import Dict, List, Optional, Tuple


TARGET_MARKETS: Tuple[str, ...] = ("USA", "UK", "Canada", "Australia", "Germany")

UNVERIFIED_REGISTRY_NOTICE = (
    "Registration identifier extracted from website; official registry verification not performed."
)

TARGET_SERVICES: Dict[str, Dict[str, object]] = {
    "ai_automation": {
        "label": "AI Automation",
        "keywords": [
            "ai", "ai automation", "artificial intelligence", "machine learning", "llm", "generative ai",
            "workflow automation", "rpa", "document processing", "chatbot", "agentic",
            "predictive analytics", "computer vision", "nlp", "intelligent automation",
        ],
    },
    "custom_software": {
        "label": "Custom Software Development",
        "keywords": [
            "custom software", "enterprise software", "erp", "crm", "b2b platform",
            "saas", "workflow portal", "digital transformation", "legacy modernization",
            "internal tools", "software engineering", "system integration",
        ],
    },
    "web_mobile_apps": {
        "label": "Web & Mobile Applications",
        "keywords": [
            "web app", "mobile app", "ios", "android", "react native", "flutter",
            "customer portal", "client portal", "self-service", "pwa", "responsive",
            "app store", "google play", "dashboard", "ecommerce",
        ],
    },
    "backend_cloud": {
        "label": "Backend & Cloud Development",
        "keywords": [
            "cloud", "aws", "azure", "gcp", "kubernetes", "microservices", "api",
            "graphql", "rest api", "devops", "data pipeline", "scalability",
            "distributed systems", "serverless", "platform engineering",
        ],
    },
    "iot_embedded": {
        "label": "IoT & Embedded Systems",
        "keywords": [
            "iot", "internet of things", "embedded", "firmware", "microcontroller",
            "rtos", "mqtt", "ble", "bluetooth low energy", "lorawan", "edge computing",
            "sensor", "telemetry", "connected device", "smart hardware", "pcb", "fpga",
        ],
    },
    "robotics_automation": {
        "label": "Robotics & Automation",
        "keywords": [
            "robotics", "robot", "autonomous", "amr", "agv", "ros", "ros2", "plc",
            "scada", "mechatronics", "industrial automation", "factory automation",
            "warehouse automation", "motion control", "lidar", "kinematics", "cobot",
        ],
    },
}


COUNTRY_ALIASES: Dict[str, str] = {
    "usa": "USA",
    "us": "USA",
    "u.s.": "USA",
    "u.s.a.": "USA",
    "united states": "USA",
    "united states of america": "USA",
    "uk": "UK",
    "u.k.": "UK",
    "united kingdom": "UK",
    "great britain": "UK",
    "england": "UK",
    "scotland": "UK",
    "wales": "UK",
    "canada": "Canada",
    "ca": "Canada",
    "australia": "Australia",
    "au": "Australia",
    "germany": "Germany",
    "deutschland": "Germany",
    "de": "Germany",
}

MARKET_CONFIGS: Dict[str, Dict[str, object]] = {
    "USA": {
        "tlds": (".us",),
        "calling_code": "+1",
        "legal_suffixes": ("inc.", "inc", "llc", "l.l.c.", "corp.", "corp", "corporation", "co."),
        "cities": (
            "new york", "san francisco", "austin", "seattle", "boston", "chicago",
            "los angeles", "denver", "atlanta", "miami", "dallas", "houston",
            "palo alto", "san jose", "san diego", "detroit", "pittsburgh",
        ),
        "legal_pages": ("/about", "/contact", "/privacy", "/terms", "/legal", "/security", "/trust"),
    },
    "UK": {
        "tlds": (".co.uk", ".uk", ".org.uk"),
        "calling_code": "+44",
        "legal_suffixes": ("ltd", "ltd.", "limited", "plc", "llp"),
        "cities": (
            "london", "manchester", "birmingham", "edinburgh", "bristol",
            "cambridge", "oxford", "leeds", "glasgow", "sheffield", "belfast",
        ),
        "legal_pages": ("/about", "/contact", "/legal", "/privacy", "/terms", "/company"),
    },
    "Canada": {
        "tlds": (".ca",),
        "calling_code": "+1",
        "legal_suffixes": ("inc.", "inc", "ltd.", "ltd", "corp.", "ltée", "ltee", "ulc"),
        "cities": (
            "toronto", "vancouver", "montreal", "montréal", "ottawa", "calgary",
            "edmonton", "waterloo", "kitchener", "halifax", "winnipeg", "quebec city",
        ),
        "legal_pages": ("/about", "/contact", "/privacy", "/terms", "/legal"),
    },
    "Australia": {
        "tlds": (".com.au", ".au", ".net.au", ".org.au"),
        "calling_code": "+61",
        "legal_suffixes": ("pty ltd", "pty. ltd.", "pty limited", "limited", "ltd"),
        "cities": (
            "sydney", "melbourne", "brisbane", "perth", "adelaide",
            "canberra", "gold coast", "hobart", "newcastle",
        ),
        "legal_pages": ("/about", "/contact", "/privacy", "/terms", "/legal"),
    },
    "Germany": {
        "tlds": (".de",),
        "calling_code": "+49",
        "legal_suffixes": ("gmbh", "ag", "ug", "gmbh & co. kg", "kg", "se", "ohg", "gbr"),
        "cities": (
            "berlin", "munich", "münchen", "hamburg", "frankfurt", "stuttgart",
            "cologne", "köln", "düsseldorf", "dusseldorf", "leipzig", "dresden",
            "karlsruhe", "aachen", "nuremberg", "nürnberg", "hannover", "dortmund",
        ),
        "legal_pages": ("/impressum", "/imprint", "/kontakt", "/ueber-uns", "/karriere", "/datenschutz", "/about", "/contact"),
    },
}


def normalize_country(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    cleaned = raw.strip().lower()
    if cleaned in COUNTRY_ALIASES:
        return COUNTRY_ALIASES[cleaned]
    return raw.strip()


def validate_australian_abn(abn_digits: str) -> bool:
    """Validates an 11-digit Australian Business Number (ABN) using the official ATO mod-89 checksum."""
    digits = re.sub(r"\D", "", abn_digits or "")
    if len(digits) != 11:
        return False
    weights = [10, 1, 3, 5, 7, 9, 11, 13, 15, 17, 19]
    nums = [int(ch) for ch in digits]
    nums[0] -= 1
    total = sum(n * w for n, w in zip(nums, weights))
    return total % 89 == 0


def extract_market_registration_ids(text: str) -> List[Tuple[str, str, str]]:
    """
    Extracts public corporate registration identifiers from page text.
    Returns list of (country, registration_id, verbatim_snippet).
    """
    if not text:
        return []
    found: List[Tuple[str, str, str]] = []
    seen = set()

    # 1. Germany: Handelsregister HRB / HRA
    for m in re.finditer(r"\b(HR[AB]\s*\d{3,7}(?:\s*[A-Z])?)\b", text, re.IGNORECASE):
        val = re.sub(r"\s+", " ", m.group(1).upper()).strip()
        if ("Germany", val) not in seen:
            seen.add(("Germany", val))
            start = max(0, m.start() - 35)
            end = min(len(text), m.end() + 35)
            found.append(("Germany", val, text[start:end].strip()))

    # 2. UK: Companies House number (e.g., Company No. 09123456 / SC123456 / NI123456)
    for m in re.finditer(
        r"\b(?:company\s+(?:no\.?|number|registration\s+(?:no\.?|number))|registered\s+in\s+(?:england|wales|scotland|uk)[^.\n]{0,45}?(?:no\.?|number))\s*[:#]?\s*((?:SC|NI|OC|SO|NC)?\d{6,8})\b",
        text,
        re.IGNORECASE,
    ):
        val = f"UK-CO-{m.group(1).upper()}"
        if ("UK", val) not in seen:
            seen.add(("UK", val))
            start = max(0, m.start() - 20)
            end = min(len(text), m.end() + 20)
            found.append(("UK", val, text[start:end].strip()))

    # 3. Australia: ABN (11 digits with ATO checksum) & ACN (9 digits)
    for m in re.finditer(r"\bABN\s*[:#]?\s*(\d{2}\s*\d{3}\s*\d{3}\s*\d{3})\b", text, re.IGNORECASE):
        raw_digits = re.sub(r"\D", "", m.group(1))
        if validate_australian_abn(raw_digits):
            val = f"ABN {raw_digits[:2]} {raw_digits[2:5]} {raw_digits[5:8]} {raw_digits[8:]}"
            if ("Australia", val) not in seen:
                seen.add(("Australia", val))
                start = max(0, m.start() - 20)
                end = min(len(text), m.end() + 20)
                found.append(("Australia", val, text[start:end].strip()))

    for m in re.finditer(r"\bACN\s*[:#]?\s*(\d{3}\s*\d{3}\s*\d{3})\b", text, re.IGNORECASE):
        raw_digits = re.sub(r"\D", "", m.group(1))
        val = f"ACN {raw_digits[:3]} {raw_digits[3:6]} {raw_digits[6:]}"
        if ("Australia", val) not in seen:
            seen.add(("Australia", val))
            start = max(0, m.start() - 20)
            end = min(len(text), m.end() + 20)
            found.append(("Australia", val, text[start:end].strip()))

    return found


def infer_country_from_text_and_domain(domain: str, text: str) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """
    Infers (country, city, evidence_snippet) strictly from observable TLD, postal/address, or city cues.
    Returns (None, None, None) if no observable evidence exists.
    """
    dom = (domain or "").lower()
    lower = (text or "").lower()

    # 1. Strong TLD signals
    for country, cfg in MARKET_CONFIGS.items():
        for tld in cfg["tlds"]:  # type: ignore[index]
            if dom.endswith(tld):
                city = _find_city(country, lower)
                return country, city, f"Country TLD '{tld}' on domain '{dom}'"

    # 2. Registration ID signals (HRB -> Germany, ABN/ACN -> Australia, UK Co No -> UK)
    regs = extract_market_registration_ids(text)
    if regs:
        reg_country, reg_id, snippet = regs[0]
        city = _find_city(reg_country, lower)
        return (
            reg_country,
            city,
            f"Self-published registration pattern {reg_id} (extracted_unverified): {snippet[:100]}",
        )

    # 3. UK postcode / Canadian postal code / US state+ZIP / German Impressum cues
    if re.search(r"\b(?:impressum|geschäftsführer|handelsregister|amtsgericht|ust-idnr)\b", lower):
        city = _find_city("Germany", lower)
        return "Germany", city, "German statutory legal notice marker (Impressum/Handelsregister)"

    if re.search(r"\b[A-Z]{1,2}\d[A-Z\d]?\s+\d[A-Z]{2}\b", text or "") and any(
        k in lower for k in ("united kingdom", "london", "manchester", "england", "scotland", "uk", "+44")
    ):
        city = _find_city("UK", lower)
        return "UK", city, "UK postal code and regional business reference"

    if re.search(r"\b[ABCEGHJ-NPRSTVXY]\d[ABCEGHJ-NPRSTV-Z]\s?\d[ABCEGHJ-NPRSTV-Z]\d\b", text or "") and any(
        k in lower for k in ("canada", "toronto", "vancouver", "montreal", "ontario", "british columbia", "alberta", "quebec")
    ):
        city = _find_city("Canada", lower)
        return "Canada", city, "Canadian postal code and provincial reference"

    if re.search(r"\b(?:NSW|VIC|QLD|WA|SA|TAS|ACT|NT)\s+\d{4}\b", text or "") and any(
        k in lower for k in ("australia", "sydney", "melbourne", "brisbane", "perth", "pty ltd", "+61")
    ):
        city = _find_city("Australia", lower)
        return "Australia", city, "Australian state/postcode business address"

    if re.search(r"\b(?:CA|NY|TX|WA|MA|IL|CO|GA|FL|NC|VA|PA|MI|OH|AZ|OR|UT)\s+\d{5}(?:-\d{4})?\b", text or ""):
        city = _find_city("USA", lower)
        return "USA", city, "US state + ZIP code business address"

    # 4. Explicit country + city mention
    for country, cfg in MARKET_CONFIGS.items():
        city = _find_city(country, lower)
        country_match = re.search(rf"\b{re.escape(country.lower())}\b", lower) or (
            country == "USA" and re.search(r"\bunited states\b", lower)
        ) or (
            country == "UK" and re.search(r"\bunited kingdom\b", lower)
        )
        if country_match:
            return country, city, f"Explicit geographic reference to {country}" + (f" ({city})" if city else "")
        if city:
            return country, city, f"City reference '{city}' ({country})"

    return None, None, None


def _find_city(country: str, lower_text: str) -> Optional[str]:
    cfg = MARKET_CONFIGS.get(country, {})
    for city in cfg.get("cities", ()):  # type: ignore[union-attr]
        if re.search(rf"\b{re.escape(city)}\b", lower_text):
            return city.title()
    return None

