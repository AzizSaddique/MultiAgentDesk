# Phase A.3.10 — Concurrency, Rollback & Persistence Integrity Verification

**Inspected Modules:** `backend/intelligence/service.py`, `backend/intelligence/storage.py`, `backend/intelligence/migrations.py`, `backend/intelligence/identity_resolver.py`, `backend/intelligence/report_builder.py`.

---

## 1. Independent Concurrency & Persistence Matrix

| Verification Test | Isolated Setup | Observed Result | Verdict |
| :--- | :--- | :--- | :---: |
| **6 Concurrent Distinct-Company Enrichments** | `asyncio.gather` across 6 domains with 200ms async MX I/O | `6/6 LeadIntelligenceReport`, `0` lock errors, exact `6` canonical `companies` rows | **PASS** |
| **4 Concurrent Requests for Same Company** | `asyncio.gather` targeting `concurrent-0.de` simultaneously | `4/4` succeeded, converged onto **1** canonical `company.id` (`0` duplicate companies) | **PASS** |
| **4 Concurrent Enrichments (350ms MX Probe 12)** | Original A.3.8 failure scenario | `4/4 LeadIntelligenceReport` (previously `3/4` crashed `database is locked`) | **PASS** |
| **Re-Enrichment of Existing Company** | Two sequential runs on `repeat-check.de` & `random-blog.org` | `lead_evidence` count stayed `4 -> 4` (zero duplication) while `lead_intelligence_reports` preserved both runs (`2` rows) | **PASS** |
| **Injected Mid-Transaction Persistence Crash Rollback (`E1_injected_crash`)** | Monkeypatched `persist_intelligence_bundle` to insert a partial `lead_evidence` row and raise `RuntimeError("INJECTED_PERSIST_CRASH")` AFTER `resolve_or_create_company` inserted into `companies` | Full SQLite rollback confirmed: `companies=0`, `lead_evidence=0`, `website_snapshots=0`, `lead_intelligence_scores=0`, `lead_intelligence_reports=0` (**zero partially persisted records!**) | **PASS** |
| **In-Flight Task Cancellation (`E2_cancellation`)** | Cancelled `enrich_target()` 100ms into a 5s async MX lookup | `CANCELLED_CLEANLY`, `cancel_test.db` was **never even created** (`db_file_created=False`, zero DB writes) | **PASS** |
| **Bounded Lock-Only Retry (`run_with_sqlite_lock_retry`)** | Transient `OperationalError("database is locked")` vs non-lock `OperationalError("no such table")` | Retried transient lock `3` times -> `"ok"`; non-lock failed immediately on attempt `1` | **PASS** |
| **Referential Validation of `evidence_ids`** | Dangling `evidence_ids=["ev-does-not-exist"]` passed to `build_lead_intelligence_report` and `persist_intelligence_bundle` | Both raised `ValueError` before any DB commit | **PASS** |
| **Uncapped CSV Export (`> 100` Companies)** | Seeded `105` companies including `=HYPERLINK(...)` in isolated DB | Exported all **`105` data rows** (`formula_escaped=True`) | **PASS** |

---

## 2. Minor Observation
- `storage.py::query_companies_intelligence` (line 371) queries `SELECT id FROM discovered_leads WHERE company_id = ?`, assuming `DispatchTracker` has already initialized `discovered_leads` (true in all runtime/API paths, only fails if a caller opens a brand-new SQLite file directly with `apply_intelligence_migrations` without `DispatchTracker`). Non-blocking; optionally guard with table-existence check in a future cleanup.

