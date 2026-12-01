# Phase A.3.9 — SQLite Concurrency, Storage & Referential Integrity Report

**Affected Modules:**
- `backend/intelligence/service.py`
- `backend/intelligence/storage.py`
- `backend/intelligence/migrations.py`
- `backend/intelligence/report_builder.py`

---

## 1. SQLite Concurrency Remediation (Phase 3F — ARCH-01)

### Root Cause Previously Found
`service.py::LeadIntelligenceService.enrich_target()` opened a SQLite connection and ran an uncommitted `INSERT`/`UPDATE` in `resolve_or_create_company()`, then held that write lock across `await extract_public_contacts()` (DNS MX network I/O). Under 4 concurrent enrichments with 350ms MX lookups, **3 of 4 crashed** with `sqlite3.OperationalError: database is locked`.

### Implemented Fix
1. **Complete Separation of Network I/O and SQLite Persistence:**
   - **Phase A (Zero DB Connections Open):** `collect_company_pages()`, `analyze_site_legitimacy_and_activity()`, `detect_tech_stack()`, `classify_business_model_and_service_fit()`, `await extract_public_contacts()` (DNS MX I/O), and `detect_pain_points_and_buying_signals()` all complete using an in-memory placeholder ID before ANY SQLite connection is opened.
   - **Phase B (Short Atomic Persistence Transaction):** `_persist_short_tx()` runs synchronously via `await asyncio.to_thread(run_with_sqlite_lock_retry, _persist_short_tx)`, opening SQLite (`timeout=10.0`, `PRAGMA busy_timeout = 10000`, `WAL` mode), resolving/creating the canonical company, rebinding `company.id`, computing score/report, committing atomically in milliseconds, and immediately closing the connection in `finally`.
2. **Bounded Lock-Only Retry/Backoff (`storage.py::run_with_sqlite_lock_retry`):**
   - Retries **exclusively** transient `sqlite3.OperationalError` with `"locked"` or `"busy"` in the message (up to 5 retries with jittered exponential backoff `0.04s * 2^attempt`). Non-lock SQLite errors (e.g., syntax/schema/constraint errors) fail immediately on attempt 1.
3. **Concurrent Same-Domain Deduplication:**
   - `resolve_or_create_company()` handles `sqlite3.IntegrityError` on `UNIQUE(canonical_domain)` by cleanly re-selecting and updating the winning canonical row.

---

## 2. Storage Hygiene & Referential Integrity (Phase 4 — ARCH-03, ARCH-04, SEC-05)

- **Referential Validation (`validate_evidence_references`):** Enforced in both `report_builder.py::build_lead_intelligence_report` and `storage.py::persist_intelligence_bundle`. Any `LeadSignal`, `TechStackDetection`, `PublicContact`, or `ScoreDimensionBreakdown` referencing a nonexistent, cross-company, or non-`verified_fact` `evidence_id` raises `ValueError` before persistence.
- **Re-Enrichment Evidence Deduplication (`ARCH-04`):** `persist_intelligence_bundle()` clears superseded `lead_evidence` for `company.id` immediately after clearing superseded detections/contacts/signals, keeping `lead_evidence` aligned to the latest canonical run while preserving immutable historical snapshots (`website_snapshots`) and full timestamped dossiers (`lead_intelligence_reports`).
- **Uncapped CSV Export (`SEC-05`):** Added `unbounded=True` to `query_companies_intelligence()` so `export_intelligence_csv()` exports all matching companies rather than silently truncating at 100 rows.

---

## 3. Verification Results
- `test_concurrent_enrichments_six_domains_and_four_same_domain_zero_lock_errors`: **6/6** simultaneous distinct-domain enrichments and **4/4** simultaneous same-domain enrichments (with 200ms async MX I/O) succeeded with **0 lock errors** and **exact 6 canonical `companies` rows**.
- Probe 12 (4 simultaneous enrichments with 350ms MX I/O): **4/4 `LeadIntelligenceReport`** (previously 3/4 crashed).
- `test_re_enrichment_does_not_duplicate_lead_evidence_and_contradiction_and_tier1_cap`: `ev_count_2 == ev_count_1` while `rep_count == 2`.
- `test_referential_integrity_rejects_dangling_evidence_ids`: Verified `ValueError` raised in both report builder and storage persistence.

