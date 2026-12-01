# Phase A.3.8 — Architecture & Integration Audit

**Audit Date:** 2026-11-30  
**Scope:** All 14 modules in `backend/intelligence/`, integration with `backend/main.py`, `backend/dispatch_tracker.py`, `backend/services/lead_discovery.py`, and SQLite migrations.

---

## 1. Module Reachability & Integration Audit

All 14 modules under `backend/intelligence/` were inspected for live reachability through `backend/main.py` → `global_lead_intelligence_service`:
- **Reachable & Integrated:** `models.py`, `markets.py`, `migrations.py`, `identity_resolver.py`, `page_collector.py`, `legitimacy_checker.py`, `tech_detector.py`, `business_classifier.py`, `contact_extractor.py`, `signal_detector.py`, `scoring_engine.py`, `report_builder.py`, `storage.py`, `service.py`.
- **No hidden seed/directory dependencies:** Live intelligence enrichment (`LeadIntelligenceService.enrich_target`) never falls back to `PublicBusinessDirectoryProvider` or seed fixtures.
- **Backward compatibility:** Existing `/api/discovery/*` routes and all `229` pre-A.3 tests pass without regression.
- **Migrations:** `migrations.py::apply_intelligence_migrations` is strictly additive (`CREATE TABLE IF NOT EXISTS`, guarded `ALTER TABLE ADD COLUMN`, idempotent `schema_migrations` ledger).

---

## 2. Confirmed Architectural & Integration Findings

### FINDING ARCH-01 (HIGH) — SQLite Write Lock Held Across Async Network I/O (`database is locked`)
- **File & Function:** `backend/intelligence/service.py::LeadIntelligenceService.enrich_target` (lines 98–197) + `backend/intelligence/identity_resolver.py::resolve_or_create_company` (lines 110–198).
- **Evidence:** `service.py:101` opens a SQLite connection, invokes `resolve_or_create_company(conn, ...)` which executes an uncommitted `INSERT`/`UPDATE`, and then executes `await extract_public_contacts(...)` (async DNS MX lookups) while holding the open SQLite write transaction! Meanwhile `LeadIntelligenceService.__init__` sets `self._semaphore = asyncio.Semaphore(4)`.
- **Reproduction Method:** Executed Probe 12 (`asyncio.gather` of 4 concurrent `enrich_target()` calls with a 350ms async `mx_resolver`). **Actual output:** `["LeadIntelligenceReport", "OperationalError: database is locked", "OperationalError: database is locked", "OperationalError: database is locked"]` (3 of 4 crashed!).
- **Recommended Remediation:** Commit `resolve_or_create_company` immediately (or close the DB connection before running async `extract_public_contacts`), and only open the write transaction during `persist_intelligence_bundle()` after all async I/O completes.

### FINDING ARCH-02 (HIGH) — 3-Company Duplicate Group Misses Same-Country Pair
- **File & Function:** `backend/intelligence/identity_resolver.py::find_probable_duplicates` (lines 234–273).
- **Evidence:** The function groups companies by `normalized_name`, picks `primary = group[0]`, and only compares `group[0]` against `group[1:]`. If `group[0]` is in `USA` and `group[1]`, `group[2]` are both in `Germany`, `USA vs Germany` is skipped and `group[1] vs group[2]` is never compared!
- **Reproduction Method:** Probe 8 inserted `Alpha Motion Inc. (USA)`, `Alpha Motion GmbH (Germany)`, and `Alpha Motion AG (Germany)`. `find_probable_duplicates(conn)` returned `[]` (`missed_de_pair = True`).
- **Recommended Remediation:** Iterate all pairwise combinations `(i, j)` for `0 <= i < j < len(group)` (or partition by `(normalized_name, country)` first, then compare unknown-country records pairwise).

### FINDING ARCH-03 (MEDIUM) — Unvalidated `evidence_ids` Referential Integrity
- **File & Function:** `backend/intelligence/models.py::LeadSignal._enforce_evidence_grounding` (line 141), `backend/intelligence/storage.py::persist_intelligence_bundle` (lines 176–186), `backend/intelligence/report_builder.py::build_lead_intelligence_report`.
- **Evidence:** `LeadSignal` only checks `if not self.evidence_ids:`. Neither `LeadIntelligenceReport` nor `persist_intelligence_bundle()` validates that every referenced `evidence_id` actually exists in `lead_evidence`, belongs to the same `company_id`, and has `claim_kind == 'verified_fact'`. `lead_signals.evidence_ids_json` has no relational junction table or FK enforcement.
- **Reproduction Method:** Construct a `LeadSignal(evidence_ids=["ev-does-not-exist"])` and pass it to `persist_intelligence_bundle()` — succeeds with zero error.
- **Recommended Remediation:** Validate inside `build_lead_intelligence_report()` and `persist_intelligence_bundle()` that every `evidence_id` in `signals` and `score.breakdown` is a subset of `{e.id for e in verified_facts if e.company_id == company.id and e.claim_kind == 'verified_fact'}`, raising `ValueError` otherwise.

### FINDING ARCH-04 (MEDIUM) — Re-Enrichment Accumulates Duplicate `lead_evidence` Rows
- **File & Function:** `backend/intelligence/storage.py::persist_intelligence_bundle` (lines 106–125) and `query_companies_intelligence` (line 277).
- **Evidence:** Re-enriching a company deletes prior `tech_stack_detections`, `company_contacts`, and `lead_signals` (lines 107–109), but appends fresh UUID-keyed rows to `lead_evidence` without scoping `query_companies_intelligence`'s `evidence_count` to the latest run.
- **Reproduction Method:** Probe 7 ran `enrich_target()` twice on `random-blog.org` (4 verified facts per run). `SELECT COUNT(*) FROM lead_evidence WHERE company_id = ?` grew from `4` to `8`.
- **Recommended Remediation:** Add a `run_id` / `report_id` column on `lead_evidence` (or prune superseded evidence rows not referenced by retained snapshots/reports, or count only the latest report's `verified_facts`).

### FINDING ARCH-05 (MEDIUM) — Dead / Unwired Schema Parameters & Unused Subdomain Constant
- **File & Function:**
  - `backend/models.py:192` (`DiscoveryPlan.enable_intelligence_enrichment`) — declared, never read by `LeadDiscoveryService`.
  - `backend/intelligence/models.py:210` (`IntelligenceEnrichRequest.use_playwright_fallback`) — declared, never read by `LeadIntelligenceService`.
  - `backend/intelligence/identity_resolver.py:22` (`MULTI_PART_TLDS`) — declared, never used in `extract_canonical_domain()`.
- **Evidence:** Repository-wide grep confirmed each identifier appears only at its declaration line. Probe 9 confirmed `extract_canonical_domain("https://robotics.siemens.de")` returns `"robotics.siemens.de"` instead of collapsing or aliasing under `"siemens.de"`.
- **Recommended Remediation:** Either wire `enable_intelligence_enrichment` and `use_playwright_fallback` cleanly (with tests) or remove them from public API schemas until implemented so callers are not misled. Implement proper eTLD+1 extraction using `MULTI_PART_TLDS` (or `tldextract`/Public Suffix List) while preserving subdomain alias links.

### FINDING ARCH-06 (MEDIUM) — Cross-Country Merge Risk on Unverified `registration_id`
- **File & Function:** `backend/intelligence/identity_resolver.py::resolve_or_create_company` (lines 130–136).
- **Evidence:** Matches existing companies by `WHERE registration_id = ?` alone, without verifying `country` or guarding against noisy regex false positives (e.g., two German sites quoting a third-party platform's `HRB` in a footer widget).
- **Recommended Remediation:** Require `(registration_id, country)` match AND restrict `registration_id` matching to high-confidence formats (valid checksum ABN, full UK Company No., or HRB with matching court/legal suffix), or queue registration-ID conflicts with differing domains for human confirmation.

