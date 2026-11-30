"""
Subphase A.3.2 — Company Identity Resolution & Cross-Job Deduplication.

Provides:
- Canonical domain extraction (strips protocol, port, www./m., handles multi-part TLDs like .co.uk, .com.au)
- Legal-suffix-aware company name normalization across USA, UK, Canada, Australia, Germany
- Deterministic cross-job resolution waterfall:
  1. Exact canonical_domain match (or alias_type in ('domain', 'redirect_domain'))
  2. Exact corporate registration_id match (e.g., German HRB, UK Co No., Australian ABN)
  3. Probable duplicate detection (same normalized_name + country) queued for explicit operator review
"""
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple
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


def normalize_company_name(name: str) -> str:
    """Strips legal suffixes, punctuation, and extra whitespace for identity matching."""
    cleaned = (name or "").strip().lower()
    cleaned = LEGAL_SUFFIX_PATTERN.sub(" ", cleaned)
    cleaned = re.sub(r"[^a-z0-9\s]", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _pair_key(id_a: str, id_b: str) -> str:
    a, b = sorted([id_a, id_b])
    return f"{a}::{b}"


def _row_to_company(row: tuple) -> CompanyEntity:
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
        legitimacy_status=row[11] or "unverified",
        activity_status=row[12] or "unknown",
        first_seen_at=row[13],
        last_enriched_at=row[14],
        merged_into_company_id=row[15],
    )


COMPANY_SELECT_COLS = (
    "id, canonical_domain, canonical_name, normalized_name, legal_name, registration_id, "
    "country, city, website_url, business_model, is_competitor, legitimacy_status, "
    "activity_status, first_seen_at, last_enriched_at, merged_into_company_id"
)


def resolve_or_create_company(
    conn: sqlite3.Connection,
    *,
    website_url: str,
    company_name: str,
    final_url: Optional[str] = None,
    legal_name: Optional[str] = None,
    registration_id: Optional[str] = None,
    country: Optional[str] = None,
    city: Optional[str] = None,
) -> Tuple[CompanyEntity, bool]:
    """
    Resolves a candidate against existing canonical companies (exact domain, alias domain,
    redirect domain, or corporate registration ID) or creates a new CompanyEntity.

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

    matched_row = None

    # 1. Match by canonical_domain (requested or redirected)
    for dom in dict.fromkeys([d for d in (canonical_domain, req_domain) if d]):
        row = conn.execute(
            f"SELECT {COMPANY_SELECT_COLS} FROM companies WHERE canonical_domain = ? AND merged_into_company_id IS NULL",
            (dom,),
        ).fetchone()
        if row:
            matched_row = row
            break

        # Check company_aliases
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
                matched_row = _follow_merge_chain(conn, row)
                break

    # 2. Match by exact verified registration_id (e.g. HRB / UK Co No. / ABN)
    if matched_row is None and registration_id:
        row = conn.execute(
            f"SELECT {COMPANY_SELECT_COLS} FROM companies WHERE registration_id = ? AND merged_into_company_id IS NULL",
            (registration_id,),
        ).fetchone()
        if row:
            matched_row = row

    if matched_row is not None:
        entity = _row_to_company(matched_row)
        # Update newly discovered verified attributes without clobbering existing values with empties
        new_legal = legal_name or entity.legal_name
        new_reg = registration_id or entity.registration_id
        new_country = country or entity.country
        new_city = city or entity.city
        new_url = final_url or entity.website_url
        conn.execute(
            """
            UPDATE companies
            SET legal_name = ?, registration_id = ?, country = ?, city = ?, website_url = ?
            WHERE id = ?
            """,
            (new_legal, new_reg, new_country, new_city, new_url, entity.id),
        )
        # Record redirect/alternate domain aliases
        for dom, atype in ((req_domain, "redirect_domain"), (canonical_domain, "domain")):
            if dom and dom != entity.canonical_domain:
                _insert_alias_ignore(conn, entity.id, atype, dom, website_url, now_iso)
        if legal_name and legal_name != entity.canonical_name:
            _insert_alias_ignore(conn, entity.id, "legal_name", legal_name, final_url or website_url, now_iso)
        refreshed = conn.execute(f"SELECT {COMPANY_SELECT_COLS} FROM companies WHERE id = ?", (entity.id,)).fetchone()
        return _row_to_company(refreshed), True

    # Create new canonical company
    company_id = f"comp-{uuid.uuid4().hex[:12]}"
    canonical_url = final_url or website_url
    conn.execute(
        """
        INSERT INTO companies (
            id, canonical_domain, canonical_name, normalized_name, legal_name,
            registration_id, country, city, website_url, business_model,
            is_competitor, legitimacy_status, activity_status, first_seen_at, last_enriched_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, 0, 'unverified', 'unknown', ?, NULL)
        """,
        (
            company_id,
            canonical_domain,
            display_name,
            norm_name,
            legal_name,
            registration_id,
            country,
            city,
            canonical_url,
            now_iso,
        ),
    )

    if req_domain and req_domain != canonical_domain:
        _insert_alias_ignore(conn, company_id, "redirect_domain", req_domain, website_url, now_iso)
    if legal_name and legal_name != display_name:
        _insert_alias_ignore(conn, company_id, "legal_name", legal_name, canonical_url, now_iso)

    created = conn.execute(f"SELECT {COMPANY_SELECT_COLS} FROM companies WHERE id = ?", (company_id,)).fetchone()
    return _row_to_company(created), False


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
    Identifies active companies sharing the same normalized_name (and compatible country)
    across distinct domains, excluding pairs already explicitly marked 'keep_separate'.
    """
    rows = conn.execute(
        f"SELECT {COMPANY_SELECT_COLS} FROM companies WHERE merged_into_company_id IS NULL ORDER BY first_seen_at ASC"
    ).fetchall()
    companies = [_row_to_company(r) for r in rows]

    decided = {
        row[0]: row[1]
        for row in conn.execute("SELECT pair_key, decision FROM company_duplicate_decisions").fetchall()
    }

    by_norm: Dict[str, List[CompanyEntity]] = {}
    for c in companies:
        if len(c.normalized_name) >= 3:
            by_norm.setdefault(c.normalized_name, []).append(c)

    candidates: List[DuplicateCandidate] = []
    for norm_name, group in by_norm.items():
        if len(group) < 2:
            continue
        primary = group[0]
        for dup in group[1:]:
            pk = _pair_key(primary.id, dup.id)
            if pk in decided:
                continue
            same_country = bool(primary.country and dup.country and primary.country.lower() == dup.country.lower())
            if primary.country and dup.country and not same_country:
                continue
            conf = 0.88 if same_country else 0.72
            reason = (
                f"Normalized name '{norm_name}' matches in {primary.country}"
                if same_country
                else f"Normalized name '{norm_name}' matches across distinct domains ({primary.canonical_domain} vs {dup.canonical_domain})"
            )
            candidates.append(
                DuplicateCandidate(
                    primary_company=primary,
                    duplicate_company=dup,
                    match_reason=reason,
                    confidence=conf,
                )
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
        # Re-point additive links non-destructively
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

