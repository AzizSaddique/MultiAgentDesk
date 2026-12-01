"""
Subphase A.3.2 / A.3.9 — Company Identity Resolution & Cross-Job Deduplication.

Provides:
- Canonical domain extraction (strips protocol, port, www./m., handles multi-part TLDs like .co.uk, .com.au)
- Registrable eTLD+1 domain extraction using MULTI_PART_TLDS
- Legal-suffix-aware company name normalization across USA, UK, Canada, Australia, Germany
- Concurrency-safe deterministic cross-job resolution waterfall:
  1. Exact canonical_domain match (or alias_type in ('domain', 'redirect_domain'))
  2. Exact registry_verified registration_id + country match (NEVER silently auto-merging
     unverified cross-domain regex hits — ambiguous pairs are queued for operator review)
  3. All-pairs probable duplicate detection across normalized-name groups and shared
     registration_id pairs with country/legal-ID constraints.
"""
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Dict, List, Optional, Set, Tuple
from urllib.parse import urlparse

from .models import CompanyAlias, CompanyEntity, DuplicateCandidate


MULTI_PART_TLDS = (
    ".co.uk", ".org.uk", ".ac.uk", ".gov.uk",
    ".com.au", ".net.au", ".org.au", ".edu.au",
    ".co.nz", ".co.jp", ".com.br", ".com.sg",
)

LEGAL_SUFFIX_PATTERN = re.compile(
    r"\b(?:gmbh\s*&\s*co\.?\s*kg|pty\.?\s*ltd\.?|pty\.?\s*limited|inc\.?|incorporated|"
    r"l\.?l\.?c\.?|corp\.?|corporation|ltd\.?|limited|plc|llp|gmbh|ag|ug|se|kg|ohg|gbr|"
    r"lt[eé]e|ulc|co\.?)\b\.?",
    re.IGNORECASE,
)


def extract_canonical_domain(raw_url_or_host: str) -> str:
    """Normalizes a URL or hostname to its canonical domain (lowercase, no www./m., no port)."""
    text = (raw_url_or_host or "").strip().lower()
    if not text:
        return ""
    if "://" not in text:
        text = "https://" + text
    parsed = urlparse(text)
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    for prefix in ("www.", "m.", "mobile."):
        if host.startswith(prefix) and len(host) > len(prefix) + 3:
            host = host[len(prefix):]
    return host


def extract_registrable_domain(raw_url_or_host: str) -> str:
    """Extracts registrable eTLD+1 domain using MULTI_PART_TLDS (e.g., sub.firm.co.uk -> firm.co.uk)."""
    host = extract_canonical_domain(raw_url_or_host)
    if not host or "." not in host:
        return host
    for tld in MULTI_PART_TLDS:
        if host.endswith(tld):
            prefix = host[:-len(tld)]
            if not prefix:
                return host
            label = prefix.split(".")[-1]
            return f"{label}{tld}"
    parts = host.split(".")
    if len(parts) >= 2:
        return ".".join(parts[-2:])
    return host


def normalize_company_name(name: str) -> str:
    """Strips legal suffixes, punctuation, and extra whitespace for identity matching."""
    cleaned = (name or "").strip().lower()
    cleaned = LEGAL_SUFFIX_PATTERN.sub(" ", cleaned)
    cleaned = re.sub(r"[^a-z0-9äöüß\s]", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _pair_key(id_a: str, id_b: str) -> str:
    a, b = sorted([id_a, id_b])
    return f"{a}::{b}"


def _normalize_legacy_legitimacy(raw: Optional[str]) -> str:
    allowed = {
        "registry_verified",
        "legal_identity_extracted",
        "business_presence_observed",
        "website_accessible_only",
        "parked",
        "suspicious",
        "unknown",
        "unverified",
    }
    if raw in allowed:
        return raw  # type: ignore[return-value]
    if raw == "verified":
        return "legal_identity_extracted"
    if raw == "partial":
        return "business_presence_observed"
    return "unknown"


def _row_to_company(row: tuple) -> CompanyEntity:
    base_len = len(row)
    return CompanyEntity(
        id=row[0],
        canonical_domain=row[1],
        canonical_name=row[2],
        normalized_name=row[3],
        legal_name=row[4],
        registration_id=row[5],
        country=row[6],
        city=row[7],
        website_url=row[8],
        business_model=row[9],
        is_competitor=bool(row[10]),
        legitimacy_status=_normalize_legacy_legitimacy(row[11]),  # type: ignore[arg-type]
        activity_status=row[12] or "unknown",
        first_seen_at=row[13],
        last_enriched_at=row[14],
        merged_into_company_id=row[15],
        registration_id_status=(row[16] or "none") if base_len > 16 else ("extracted_unverified" if row[5] else "none"),
        entity_classification=(row[17] or "unknown") if base_len > 17 else "unknown",
        website_accessible=bool(row[18]) if base_len > 18 else False,
        business_presence_observed=bool(row[19]) if base_len > 19 else False,
        legal_identity_extracted=bool(row[20]) if base_len > 20 else False,
        registry_verified=bool(row[21]) if base_len > 21 else False,
    )


COMPANY_SELECT_COLS = (
    "id, canonical_domain, canonical_name, normalized_name, legal_name, registration_id, "
    "country, city, website_url, business_model, is_competitor, legitimacy_status, "
    "activity_status, first_seen_at, last_enriched_at, merged_into_company_id, "
    "registration_id_status, entity_classification, website_accessible, "
    "business_presence_observed, legal_identity_extracted, registry_verified"
)


def resolve_or_create_company(
    conn: sqlite3.Connection,
    *,
    website_url: str,
    company_name: str,
    final_url: Optional[str] = None,
    legal_name: Optional[str] = None,
    registration_id: Optional[str] = None,
    registration_id_status: str = "none",
    country: Optional[str] = None,
    city: Optional[str] = None,
    registry_verified: bool = False,
) -> Tuple[CompanyEntity, bool]:
    """
    Resolves a candidate against existing canonical companies (exact domain, alias domain,
    redirect domain, or authoritative registry_verified registration_id + country) or
    creates a new CompanyEntity. Concurrency-safe on UNIQUE(canonical_domain).

    Returns (CompanyEntity, was_existing_match).
    """
    now_iso = datetime.now(timezone.utc).isoformat()
    req_domain = extract_canonical_domain(website_url)
    fin_domain = extract_canonical_domain(final_url) if final_url else req_domain
    canonical_domain = fin_domain or req_domain
    if not canonical_domain:
        raise ValueError(f"Cannot resolve company identity without a valid domain: '{website_url}'")

    display_name = (company_name or canonical_domain.split(".")[0].capitalize()).strip()
    norm_name = normalize_company_name(display_name) or canonical_domain.split(".")[0]
    effective_reg_status = (
        registration_id_status
        if registration_id_status != "none"
        else ("registry_verified" if (registration_id and registry_verified) else ("extracted_unverified" if registration_id else "none"))
    )

    matched_row = _find_existing_company_row(
        conn,
        canonical_domain=canonical_domain,
        req_domain=req_domain,
        registration_id=registration_id,
        country=country,
        registry_verified=registry_verified,
    )

    if matched_row is not None:
        return _update_existing_company(
            conn,
            matched_row=matched_row,
            website_url=website_url,
            final_url=final_url,
            req_domain=req_domain,
            canonical_domain=canonical_domain,
            legal_name=legal_name,
            registration_id=registration_id,
            registration_id_status=effective_reg_status,
            country=country,
            city=city,
            now_iso=now_iso,
        ), True

    # Create new canonical company (handle concurrent UNIQUE(canonical_domain) race safely)
    company_id = f"comp-{uuid.uuid4().hex[:12]}"
    canonical_url = final_url or website_url
    try:
        conn.execute(
            """
            INSERT INTO companies (
                id, canonical_domain, canonical_name, normalized_name, legal_name,
                registration_id, registration_id_status, country, city, website_url,
                business_model, entity_classification, is_competitor,
                website_accessible, business_presence_observed, legal_identity_extracted,
                registry_verified, legitimacy_status, activity_status, first_seen_at, last_enriched_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, 'unknown', 0, 0, 0, 0, ?, 'unknown', 'unknown', ?, NULL)
            """,
            (
                company_id,
                canonical_domain,
                display_name,
                norm_name,
                legal_name,
                registration_id,
                effective_reg_status,
                country,
                city,
                canonical_url,
                1 if registry_verified else 0,
                now_iso,
            ),
        )
    except sqlite3.IntegrityError:
        # Concurrent worker inserted the same canonical_domain first -> resolve to that row cleanly
        existing_row = conn.execute(
            f"SELECT {COMPANY_SELECT_COLS} FROM companies WHERE canonical_domain = ? AND merged_into_company_id IS NULL",
            (canonical_domain,),
        ).fetchone()
        if existing_row is None:
            raise
        return _update_existing_company(
            conn,
            matched_row=existing_row,
            website_url=website_url,
            final_url=final_url,
            req_domain=req_domain,
            canonical_domain=canonical_domain,
            legal_name=legal_name,
            registration_id=registration_id,
            registration_id_status=effective_reg_status,
            country=country,
            city=city,
            now_iso=now_iso,
        ), True

    if req_domain and req_domain != canonical_domain:
        _insert_alias_ignore(conn, company_id, "redirect_domain", req_domain, website_url, now_iso)
    if legal_name and legal_name != display_name:
        _insert_alias_ignore(conn, company_id, "legal_name", legal_name, canonical_url, now_iso)

    created = conn.execute(f"SELECT {COMPANY_SELECT_COLS} FROM companies WHERE id = ?", (company_id,)).fetchone()
    return _row_to_company(created), False


def _find_existing_company_row(
    conn: sqlite3.Connection,
    *,
    canonical_domain: str,
    req_domain: str,
    registration_id: Optional[str],
    country: Optional[str],
    registry_verified: bool,
) -> Optional[tuple]:
    # 1. Match by canonical_domain (requested or redirected) or domain alias
    for dom in dict.fromkeys([d for d in (canonical_domain, req_domain) if d]):
        row = conn.execute(
            f"SELECT {COMPANY_SELECT_COLS} FROM companies WHERE canonical_domain = ? AND merged_into_company_id IS NULL",
            (dom,),
        ).fetchone()
        if row:
            return row

        alias_row = conn.execute(
            "SELECT company_id FROM company_aliases WHERE alias_type IN ('domain', 'redirect_domain') AND alias_value = ?",
            (dom,),
        ).fetchone()
        if alias_row:
            row = conn.execute(
                f"SELECT {COMPANY_SELECT_COLS} FROM companies WHERE id = ?",
                (alias_row[0],),
            ).fetchone()
            if row:
                return _follow_merge_chain(conn, row)

    # 2. Match by registration_id ONLY when authoritative registry_verified AND same country
    #    (unverified regex registration IDs across distinct domains are queued for human review instead!)
    if registration_id and registry_verified and country:
        row = conn.execute(
            f"SELECT {COMPANY_SELECT_COLS} FROM companies WHERE registration_id = ? AND LOWER(country) = LOWER(?) AND registry_verified = 1 AND merged_into_company_id IS NULL",
            (registration_id, country),
        ).fetchone()
        if row:
            return row

    return None


def _update_existing_company(
    conn: sqlite3.Connection,
    *,
    matched_row: tuple,
    website_url: str,
    final_url: Optional[str],
    req_domain: str,
    canonical_domain: str,
    legal_name: Optional[str],
    registration_id: Optional[str],
    registration_id_status: str,
    country: Optional[str],
    city: Optional[str],
    now_iso: str,
) -> CompanyEntity:
    entity = _row_to_company(matched_row)
    new_legal = legal_name or entity.legal_name
    new_reg = registration_id or entity.registration_id
    new_reg_status = registration_id_status if registration_id else entity.registration_id_status
    new_country = country or entity.country
    new_city = city or entity.city
    new_url = final_url or entity.website_url
    conn.execute(
        """
        UPDATE companies
        SET legal_name = ?, registration_id = ?, registration_id_status = ?, country = ?, city = ?, website_url = ?
        WHERE id = ?
        """,
        (new_legal, new_reg, new_reg_status, new_country, new_city, new_url, entity.id),
    )
    for dom, atype in ((req_domain, "redirect_domain"), (canonical_domain, "domain")):
        if dom and dom != entity.canonical_domain:
            _insert_alias_ignore(conn, entity.id, atype, dom, website_url, now_iso)
    if legal_name and legal_name != entity.canonical_name:
        _insert_alias_ignore(conn, entity.id, "legal_name", legal_name, final_url or website_url, now_iso)
    refreshed = conn.execute(f"SELECT {COMPANY_SELECT_COLS} FROM companies WHERE id = ?", (entity.id,)).fetchone()
    return _row_to_company(refreshed)


def _follow_merge_chain(conn: sqlite3.Connection, row: tuple) -> tuple:
    visited = {row[0]}
    current = row
    while current[15]:  # merged_into_company_id
        target_id = current[15]
        if target_id in visited:
            break
        visited.add(target_id)
        nxt = conn.execute(f"SELECT {COMPANY_SELECT_COLS} FROM companies WHERE id = ?", (target_id,)).fetchone()
        if not nxt:
            break
        current = nxt
    return current


def _insert_alias_ignore(
    conn: sqlite3.Connection,
    company_id: str,
    alias_type: str,
    alias_value: str,
    source_url: Optional[str],
    observed_at: str,
) -> None:
    conn.execute(
        """
        INSERT OR IGNORE INTO company_aliases (id, company_id, alias_type, alias_value, source_url, observed_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (f"alias-{uuid.uuid4().hex[:10]}", company_id, alias_type, alias_value, source_url, observed_at),
    )


def find_probable_duplicates(conn: sqlite3.Connection) -> List[DuplicateCandidate]:
    """
    Identifies ALL compatible active company pairs requiring explicit operator review:
    1. All pairwise combinations `(i, j)` within the same `normalized_name` group (never just `group[0]` vs `group[1:]`),
       preserving country constraints and conflicting legal-ID constraints.
    2. Same-country companies sharing an extracted `registration_id` across distinct domains.
    3. Subdomains sharing the same registrable eTLD+1 domain (using `MULTI_PART_TLDS`).
    Never auto-merges ambiguous companies; excludes pairs already in `company_duplicate_decisions`.
    """
    rows = conn.execute(
        f"SELECT {COMPANY_SELECT_COLS} FROM companies WHERE merged_into_company_id IS NULL ORDER BY first_seen_at ASC"
    ).fetchall()
    companies = [_row_to_company(r) for r in rows]

    decided = {
        row[0]: row[1]
        for row in conn.execute("SELECT pair_key, decision FROM company_duplicate_decisions").fetchall()
    }

    candidates: List[DuplicateCandidate] = []
    seen_pairs: Set[str] = set()

    def _compatible_country(a: CompanyEntity, b: CompanyEntity) -> Tuple[bool, bool]:
        if a.country and b.country:
            same = a.country.lower() == b.country.lower()
            return same, same
        return True, False

    def _conflicting_reg_ids(a: CompanyEntity, b: CompanyEntity) -> bool:
        return bool(
            a.registration_id
            and b.registration_id
            and a.registration_id.strip().upper() != b.registration_id.strip().upper()
        )

    def _add_candidate(a: CompanyEntity, b: CompanyEntity, reason: str, confidence: float) -> None:
        pk = _pair_key(a.id, b.id)
        if pk in decided or pk in seen_pairs:
            return
        seen_pairs.add(pk)
        candidates.append(
            DuplicateCandidate(
                primary_company=a,
                duplicate_company=b,
                match_reason=reason,
                confidence=confidence,
            )
        )

    # 1. Shared registration_id in compatible country (highest-priority operator review)
    by_reg: Dict[str, List[CompanyEntity]] = {}
    for c in companies:
        if c.registration_id:
            by_reg.setdefault(c.registration_id.strip().upper(), []).append(c)

    for reg_id, group in by_reg.items():
        if len(group) < 2:
            continue
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                a, b = group[i], group[j]
                ok_country, same_country = _compatible_country(a, b)
                if not ok_country:
                    continue
                conf = 0.92 if same_country else 0.80
                _add_candidate(
                    a,
                    b,
                    f"Shared extracted registration ID '{reg_id}' across distinct domains ({a.canonical_domain} vs {b.canonical_domain}); operator confirmation required",
                    conf,
                )

    # 2. All pairwise comparisons within normalized_name groups (fixes 3+ company group miss!)
    by_norm: Dict[str, List[CompanyEntity]] = {}
    for c in companies:
        if len(c.normalized_name) >= 3:
            by_norm.setdefault(c.normalized_name, []).append(c)

    for norm_name, group in by_norm.items():
        if len(group) < 2:
            continue
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                a, b = group[i], group[j]
                ok_country, same_country = _compatible_country(a, b)
                if not ok_country:
                    continue
                if _conflicting_reg_ids(a, b):
                    continue  # Distinct registration IDs in same country -> distinct legal entities
                conf = 0.88 if same_country else 0.72
                reason = (
                    f"Normalized name '{norm_name}' matches in {a.country}"
                    if same_country
                    else f"Normalized name '{norm_name}' matches across distinct domains ({a.canonical_domain} vs {b.canonical_domain})"
                )
                _add_candidate(a, b, reason, conf)

    # 3. Same registrable eTLD+1 root domain (e.g., robotics.acme.de vs acme.de)
    by_root: Dict[str, List[CompanyEntity]] = {}
    for c in companies:
        root = extract_registrable_domain(c.canonical_domain)
        if root:
            by_root.setdefault(root, []).append(c)

    for root, group in by_root.items():
        if len(group) < 2:
            continue
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                a, b = group[i], group[j]
                if a.canonical_domain == b.canonical_domain:
                    continue
                ok_country, _ = _compatible_country(a, b)
                if not ok_country or _conflicting_reg_ids(a, b):
                    continue
                _add_candidate(
                    a,
                    b,
                    f"Subdomains share registrable root domain '{root}' ({a.canonical_domain} vs {b.canonical_domain})",
                    0.82,
                )

    return candidates


def resolve_duplicate_pair(
    conn: sqlite3.Connection,
    primary_company_id: str,
    duplicate_company_id: str,
    action: str,
) -> Dict[str, str]:
    """
    Applies an explicit operator duplicate resolution decision ('merge' or 'keep_separate').
    Non-destructive: on merge, sets merged_into_company_id, migrates domain alias, and re-links
    discovered_leads.company_id without deleting any historical rows.
    """
    if primary_company_id == duplicate_company_id:
        raise ValueError("Cannot resolve a company against itself.")

    p_row = conn.execute(f"SELECT {COMPANY_SELECT_COLS} FROM companies WHERE id = ?", (primary_company_id,)).fetchone()
    d_row = conn.execute(f"SELECT {COMPANY_SELECT_COLS} FROM companies WHERE id = ?", (duplicate_company_id,)).fetchone()
    if not p_row or not d_row:
        raise ValueError("One or both company IDs were not found.")

    now_iso = datetime.now(timezone.utc).isoformat()
    pk = _pair_key(primary_company_id, duplicate_company_id)

    conn.execute(
        """
        INSERT OR REPLACE INTO company_duplicate_decisions (pair_key, primary_company_id, secondary_company_id, decision, decided_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (pk, primary_company_id, duplicate_company_id, action, now_iso),
    )

    if action == "merge":
        dup = _row_to_company(d_row)
        conn.execute(
            "UPDATE companies SET merged_into_company_id = ? WHERE id = ?",
            (primary_company_id, duplicate_company_id),
        )
        _insert_alias_ignore(conn, primary_company_id, "domain", dup.canonical_domain, dup.website_url, now_iso)
        _insert_alias_ignore(conn, primary_company_id, "name", dup.canonical_name, dup.website_url, now_iso)
        conn.execute(
            "UPDATE discovered_leads SET company_id = ? WHERE company_id = ?",
            (primary_company_id, duplicate_company_id),
        )
        conn.execute(
            "UPDATE lead_evidence SET company_id = ? WHERE company_id = ?",
            (primary_company_id, duplicate_company_id),
        )
        conn.execute(
            "UPDATE company_contacts SET company_id = ? WHERE company_id = ?",
            (primary_company_id, duplicate_company_id),
        )
        conn.execute(
            "UPDATE tech_stack_detections SET company_id = ? WHERE company_id = ?",
            (primary_company_id, duplicate_company_id),
        )
        conn.execute(
            "UPDATE lead_signals SET company_id = ? WHERE company_id = ?",
            (primary_company_id, duplicate_company_id),
        )

    conn.commit()
    return {
        "status": "resolved",
        "action": action,
        "primary_company_id": primary_company_id,
        "duplicate_company_id": duplicate_company_id,
    }
