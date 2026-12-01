# Phase A.3.8 — Test Quality & Verification Report

**Audit Date:** 2026-11-30  
**Scope:** Full backend pytest suite (`backend/tests/`), Phase A.3 test suite (`backend/tests/test_lead_intelligence.py`), frontend build (`npm run build`), Tauri Rust check (`cargo check`), and independent adversarial verification probes.

---

## 1. Independent Build & Test Execution Results

All verification commands were run cleanly against isolated temporary databases (production `storage/dispatches.db` verified untouched by SHA-256 before and after):

| Verification Command | Result | Duration | Notes |
| :--- | :--- | :---: | :--- |
| `$env:PYTHONPATH="." ; pytest backend/tests -q` | **241 passed, 0 failed, 0 skipped** | `32.53s` | 1 non-fatal warning; all 12 tests in `test_lead_intelligence.py` + 229 pre-A.3 tests passed. |
| `npm run build` | **PASS (Exit 0)** | `802ms` | `✓ 41 modules transformed` via Vite + TypeScript production build. |
| `cargo check --manifest-path src-tauri/Cargo.toml` | **PASS (Exit 0)** | `0.46s` | Clean Rust compilation with zero errors. |
| Independent Adversarial Probe Suite (`adversarial_a3_probe.py`, 12 probes) | **10 defects reproduced** | `<3s` | Executed against isolated temp SQLite DB with `AGENTDESK_BLOCK_PROD_DB=1`; empirically proved ARCH-01/02, SEC-02, LEG-01, TECH-01, BIZ-01, CNT-01/02, SIG-01, ARCH-04/05. |

---

## 2. Test Quality & Coverage Assessment (`backend/tests/test_lead_intelligence.py`)

### Strengths
- **Deterministic Offline Fixtures:** Uses `tmp_path` SQLite databases and deterministic `_MockResponse` page maps (`test_lead_intelligence.py:40–74`), requiring zero live network calls and zero production DB access.
- **Real Production Functions Exercised:** Executes `LeadIntelligenceService.enrich_target()`, `apply_intelligence_migrations()`, `resolve_or_create_company()`, `find_probable_duplicates()`, `resolve_duplicate_pair()`, and `/api/discovery/transfer-outreach` end-to-end.
- **Core Guardrails Verified:** Verifies migration idempotency, empty `evidence_ids` rejection by `LeadSignal`, ATO mod-89 ABN validation, parked-domain cap (`<= 15`), competitor penalty (`-25`), `401` Bearer auth on 5 routes, and outreach `status == "drafted"`.

---

## 3. Confirmed Test Quality & Coverage Gaps

### FINDING TST-01 (MEDIUM) — `test_intelligence_endpoints_require_bearer_auth_and_export_escapes_formulas` Never Tests CSV Formula Escaping
- **File & Function:** `backend/tests/test_lead_intelligence.py::test_intelligence_endpoints_require_bearer_auth_and_export_escapes_formulas` (lines 409–428).
- **Evidence:** Despite explicitly claiming `and_export_escapes_formulas` in both its function name and module docstring (line 12), the test **only** checks `401` on 5 unauthenticated routes and `200` on `GET /api/intelligence/taxonomy`. It **never** creates a formula-injection payload (`=CMD|...`, `+1+1`, `@SUM(...)`), never calls `GET /api/intelligence/export-csv` while authenticated, and never asserts that CSV formulas are escaped! (Our independent Probe 11 verified that escaping *does* work via `storage.py`, but no regression test protects it.)
- **Reproduction Method:** Read `backend/tests/test_lead_intelligence.py:409-428` — zero references to `export-csv` with `auth_client` and zero formula assertions.
- **Recommended Remediation:** Add an authenticated `TestClient` test that inserts a company with name `"=CMD|' /C calc'!A0"`, calls `GET /api/intelligence/export-csv`, and asserts `"'=CMD|"` is present and unescaped `"=CMD|"` is absent.

### FINDING TST-02 (MEDIUM) — 7 of 9 `/api/intelligence/*` Routes Lack Authenticated E2E `TestClient` Tests
- **File & Function:** `backend/tests/test_lead_intelligence.py` (entire file, 490 lines).
- **Evidence:** Out of 9 `/api/intelligence/*` API routes, only `GET /api/intelligence/taxonomy` has an authenticated `TestClient` test. The remaining 8 routes (`POST /api/intelligence/enrich`, `GET /api/intelligence/companies`, `GET /api/intelligence/companies/{id}`, `GET /api/intelligence/companies/{id}/report?format=markdown`, `POST /api/intelligence/companies/{id}/re-enrich`, `GET /api/intelligence/duplicates`, `POST /api/intelligence/duplicates/resolve`, `GET /api/intelligence/export-csv`) have **zero** authenticated FastAPI route-level tests in `test_lead_intelligence.py`, and 4 of those routes (`companies/{id}`, `companies/{id}/report`, `re-enrich`, `duplicates/resolve`) are also omitted from the `401` auth loop!
- **Recommended Remediation:** Add a dedicated API contract test suite covering both `401` unauthenticated rejection and `200`/`400`/`404`/`422` authenticated behavior across all 9 `/api/intelligence/*` endpoints.

### FINDING TST-03 (LOW) — Happy-Path Fixtures & Monkeypatched URL Validation Mask Adversarial Edge Cases
- **File & Function:** `backend/tests/test_lead_intelligence.py` (lines 181, 236, 295, 320, 343, 459).
- **Evidence:**
  1. Five of the pipeline tests monkeypatch `backend.intelligence.page_collector.validate_outbound_url` to unconditionally return `(True, u, "")`. Only 1 test (`test_ssrf_blocked_in_intelligence_collector`, L400) exercises real SSRF validation (`169.254.169.254`), and that test **asserted `report.company.activity_status == "unreachable"`** without noticing that `169.254.169.254` was persisted into `companies` (Finding SEC-02)!
  2. Zero negative/adversarial tests exist for: concurrent `enrich_target` calls (ARCH-01), 3-company duplicate groups (ARCH-02), 2-page hobby blog legitimacy inflation (LEG-01), ABN-as-phone collision (CNT-01), German umlaut names & city-as-Founder (CNT-02), stale 2019 buying signals (SIG-01), buyer mentioning `"digital agency"` (BIZ-01), prose/third-party tech false positives (TECH-01), SSRF redirect-to-private-IP / IPv6 `[::1]` / `file://` through `page_collector`, or oversized response body streaming caps (SEC-01).
- **Recommended Remediation:** Convert all 12 independent probes from this audit into permanent regression tests in `backend/tests/test_lead_intelligence_adversarial.py` as each P0 remediation lands.

