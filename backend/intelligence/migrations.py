"""
Idempotent, Versioned, Strictly Additive SQLite Migrations for Phase A.3 Lead Intelligence.

Safety Guarantees:
- Never drops tables, never deletes or overwrites historical rows (149 leads, 6 jobs, FK rows 124/125).
- Uses CREATE TABLE IF NOT EXISTS, CREATE INDEX IF NOT EXISTS, and guarded ALTER TABLE ADD COLUMN.
- Enables WAL mode and busy_timeout for safe concurrent access.
"""
import sqlite3
from datetime import datetime, timezone
from typing import List


LATEST_MIGRATION_VERSION = 1


def _table_columns(conn: sqlite3.Connection, table_name: str) -> List[str]:
    cur = conn.execute(f"PRAGMA table_info({table_name})")
    return [row[1] for row in cur.fetchall()]


def apply_intelligence_migrations(conn: sqlite3.Connection) -> List[int]:
    """
    Applies all pending additive Phase A.3 migrations idempotently to an open SQLite connection.
    Returns list of newly applied migration version numbers.
    """
    applied_now: List[int] = []

    # Enable WAL mode & busy timeout (safe no-op for :memory: DBs)
    try:
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA synchronous = NORMAL;")
        conn.execute("PRAGMA busy_timeout = 10000;")
    except Exception:
        pass

    conn.execute("""
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            applied_at TEXT NOT NULL
        )
    """)

    existing_versions = {
        row[0] for row in conn.execute("SELECT version FROM schema_migrations").fetchall()
    }

    if 1 not in existing_versions:
        _apply_v1_lead_intelligence_schema(conn)
        conn.execute(
            "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
            (1, "001_phaseA3_lead_intelligence", datetime.now(timezone.utc).isoformat()),
        )
        applied_now.append(1)

    _ensure_additive_columns(conn)
    conn.commit()
    return applied_now


def _ensure_additive_columns(conn: sqlite3.Connection) -> None:
    """Idempotently adds Phase A.3.9 honesty/epistemic columns to existing tables."""
    additions = {
        "companies": [
            ("registration_id_status", "TEXT NOT NULL DEFAULT 'none'"),
            ("entity_classification", "TEXT NOT NULL DEFAULT 'unknown'"),
            ("website_accessible", "INTEGER NOT NULL DEFAULT 0"),
            ("business_presence_observed", "INTEGER NOT NULL DEFAULT 0"),
            ("legal_identity_extracted", "INTEGER NOT NULL DEFAULT 0"),
            ("registry_verified", "INTEGER NOT NULL DEFAULT 0"),
        ],
        "tech_stack_detections": [
            ("detection_method", "TEXT NOT NULL DEFAULT 'dom_pattern'"),
            ("context", "TEXT NOT NULL DEFAULT 'first_party'"),
            ("evidence_strength", "TEXT NOT NULL DEFAULT 'fingerprint'"),
        ],
        "company_contacts": [
            ("email_syntax_valid", "INTEGER"),
            ("domain_mx_exists", "INTEGER"),
            ("mailbox_verified", "INTEGER NOT NULL DEFAULT 0"),
            ("mx_lookup_note", "TEXT"),
        ],
        "lead_signals": [
            ("freshness_status", "TEXT NOT NULL DEFAULT 'undated'"),
            ("evidence_date", "TEXT"),
        ],
        "lead_intelligence_scores": [
            ("contradictions_json", "TEXT NOT NULL DEFAULT '[]'"),
        ],
    }
    existing_tables = {
        row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }
    for tbl, col_specs in additions.items():
        if tbl not in existing_tables:
            continue
        cols = set(_table_columns(conn, tbl))
        for col_name, col_def in col_specs:
            if col_name not in cols:
                conn.execute(f"ALTER TABLE {tbl} ADD COLUMN {col_name} {col_def}")


def _apply_v1_lead_intelligence_schema(conn: sqlite3.Connection) -> None:
    """Migration 001: Create additive Lead Intelligence Engine tables and nullable link columns."""
    # 1. Canonical Company Entities
    conn.execute("""
        CREATE TABLE IF NOT EXISTS companies (
            id TEXT PRIMARY KEY,
            canonical_domain TEXT NOT NULL UNIQUE,
            canonical_name TEXT NOT NULL,
            normalized_name TEXT NOT NULL,
            legal_name TEXT,
            registration_id TEXT,
            country TEXT,
            city TEXT,
            website_url TEXT NOT NULL,
            business_model TEXT,
            is_competitor INTEGER NOT NULL DEFAULT 0,
            legitimacy_status TEXT NOT NULL DEFAULT 'unverified',
            activity_status TEXT NOT NULL DEFAULT 'unknown',
            first_seen_at TEXT NOT NULL,
            last_enriched_at TEXT,
            merged_into_company_id TEXT,
            FOREIGN KEY (merged_into_company_id) REFERENCES companies(id)
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_companies_norm_name ON companies(normalized_name, country)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_companies_country ON companies(country)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_companies_reg_id ON companies(registration_id)")

    # 2. Company Aliases (alternate domains, redirects, names, kept-separate audit markers)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS company_aliases (
            id TEXT PRIMARY KEY,
            company_id TEXT NOT NULL,
            alias_type TEXT NOT NULL,
            alias_value TEXT NOT NULL,
            source_url TEXT,
            observed_at TEXT NOT NULL,
            UNIQUE(alias_type, alias_value),
            FOREIGN KEY (company_id) REFERENCES companies(id)
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_company_aliases_company ON company_aliases(company_id)")

    # 2b. Operator Duplicate Decisions (audit log for explicit 'keep_separate' or 'merge')
    conn.execute("""
        CREATE TABLE IF NOT EXISTS company_duplicate_decisions (
            pair_key TEXT PRIMARY KEY,
            primary_company_id TEXT NOT NULL,
            secondary_company_id TEXT NOT NULL,
            decision TEXT NOT NULL,
            decided_at TEXT NOT NULL
        )
    """)

    # 3. Atomic Evidence Store
    conn.execute("""
        CREATE TABLE IF NOT EXISTS lead_evidence (
            id TEXT PRIMARY KEY,
            company_id TEXT NOT NULL,
            lead_id TEXT,
            claim_kind TEXT NOT NULL DEFAULT 'verified_fact',
            category TEXT NOT NULL,
            claim_key TEXT NOT NULL,
            claim_value TEXT NOT NULL,
            evidence_snippet TEXT,
            source_url TEXT NOT NULL,
            extraction_method TEXT NOT NULL,
            confidence REAL NOT NULL DEFAULT 1.0,
            observed_at TEXT NOT NULL,
            FOREIGN KEY (company_id) REFERENCES companies(id)
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_evidence_company ON lead_evidence(company_id, category)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_evidence_lead ON lead_evidence(lead_id)")

    # 4. Website Availability, TLS & Activity Snapshots
    conn.execute("""
        CREATE TABLE IF NOT EXISTS website_snapshots (
            id TEXT PRIMARY KEY,
            company_id TEXT NOT NULL,
            requested_url TEXT NOT NULL,
            final_url TEXT,
            http_status INTEGER,
            https_enforced INTEGER NOT NULL DEFAULT 0,
            tls_valid INTEGER,
            tls_issuer TEXT,
            tls_expires_at TEXT,
            ttfb_ms INTEGER,
            payload_kb REAL,
            pages_inspected INTEGER NOT NULL DEFAULT 0,
            robots_txt_status TEXT,
            copyright_year INTEGER,
            latest_content_date TEXT,
            is_parked INTEGER NOT NULL DEFAULT 0,
            has_mobile_viewport INTEGER,
            has_contact_form INTEGER,
            has_customer_portal INTEGER,
            has_booking_widget INTEGER,
            diagnostics_json TEXT NOT NULL DEFAULT '[]',
            observed_at TEXT NOT NULL,
            FOREIGN KEY (company_id) REFERENCES companies(id)
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_snapshots_company ON website_snapshots(company_id, observed_at DESC)")

    # 5. Technology Stack Detections
    conn.execute("""
        CREATE TABLE IF NOT EXISTS tech_stack_detections (
            id TEXT PRIMARY KEY,
            company_id TEXT NOT NULL,
            technology TEXT NOT NULL,
            category TEXT NOT NULL,
            version TEXT,
            confidence REAL NOT NULL,
            evidence_id TEXT NOT NULL,
            observed_at TEXT NOT NULL,
            FOREIGN KEY (company_id) REFERENCES companies(id),
            FOREIGN KEY (evidence_id) REFERENCES lead_evidence(id)
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_tech_company ON tech_stack_detections(company_id)")

    # 6. Public Contacts & Decision-Makers
    conn.execute("""
        CREATE TABLE IF NOT EXISTS company_contacts (
            id TEXT PRIMARY KEY,
            company_id TEXT NOT NULL,
            full_name TEXT,
            role_title TEXT,
            contact_type TEXT NOT NULL,
            email TEXT,
            email_verification_status TEXT NOT NULL DEFAULT 'not_found',
            mx_valid INTEGER,
            phone TEXT,
            phone_e164_preview TEXT,
            phone_verification_status TEXT NOT NULL DEFAULT 'not_found',
            profile_url TEXT,
            evidence_id TEXT NOT NULL,
            observed_at TEXT NOT NULL,
            FOREIGN KEY (company_id) REFERENCES companies(id),
            FOREIGN KEY (evidence_id) REFERENCES lead_evidence(id)
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_contacts_company ON company_contacts(company_id)")

    # 7. Pain Points, Buying Signals & Service-Fit Inferences
    conn.execute("""
        CREATE TABLE IF NOT EXISTS lead_signals (
            id TEXT PRIMARY KEY,
            company_id TEXT NOT NULL,
            signal_class TEXT NOT NULL,
            claim_kind TEXT NOT NULL,
            category TEXT NOT NULL,
            title TEXT NOT NULL,
            explanation TEXT NOT NULL,
            confidence REAL NOT NULL,
            evidence_ids_json TEXT NOT NULL,
            observed_at TEXT NOT NULL,
            FOREIGN KEY (company_id) REFERENCES companies(id)
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_signals_company ON lead_signals(company_id, signal_class)")

    # 8. Explainable Lead Intelligence Scores
    conn.execute("""
        CREATE TABLE IF NOT EXISTS lead_intelligence_scores (
            id TEXT PRIMARY KEY,
            company_id TEXT NOT NULL,
            lead_id TEXT,
            total_score INTEGER NOT NULL,
            confidence_score REAL NOT NULL,
            qualification_tier TEXT NOT NULL,
            recommended_services_json TEXT NOT NULL,
            breakdown_json TEXT NOT NULL,
            penalties_json TEXT NOT NULL DEFAULT '[]',
            scoring_version TEXT NOT NULL DEFAULT 'v1.0',
            scored_at TEXT NOT NULL,
            FOREIGN KEY (company_id) REFERENCES companies(id)
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_scores_company ON lead_intelligence_scores(company_id, scored_at DESC)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_scores_tier ON lead_intelligence_scores(qualification_tier, total_score DESC)")

    # 9. Persisted Lead Intelligence Reports
    conn.execute("""
        CREATE TABLE IF NOT EXISTS lead_intelligence_reports (
            id TEXT PRIMARY KEY,
            company_id TEXT NOT NULL,
            lead_id TEXT,
            report_version TEXT NOT NULL DEFAULT 'v1.0',
            summary_text TEXT NOT NULL,
            report_json TEXT NOT NULL,
            markdown_report TEXT NOT NULL,
            generated_at TEXT NOT NULL,
            FOREIGN KEY (company_id) REFERENCES companies(id)
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_reports_company ON lead_intelligence_reports(company_id, generated_at DESC)")

    # 10. Non-destructive nullable link columns on existing discovered_leads table (if present)
    existing_tables = {
        row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }
    if "discovered_leads" in existing_tables:
        cols = _table_columns(conn, "discovered_leads")
        if "company_id" not in cols:
            conn.execute("ALTER TABLE discovered_leads ADD COLUMN company_id TEXT")
        if "intelligence_score" not in cols:
            conn.execute("ALTER TABLE discovered_leads ADD COLUMN intelligence_score INTEGER")
        if "qualification_tier" not in cols:
            conn.execute("ALTER TABLE discovered_leads ADD COLUMN qualification_tier TEXT")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_disc_leads_company ON discovered_leads(company_id)")

