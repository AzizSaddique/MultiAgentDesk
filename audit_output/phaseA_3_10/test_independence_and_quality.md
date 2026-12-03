# Phase A.3.10 — Test Independence, Quality & Full Regression Results

**Verification Date:** 2026-12-01  
**Mode:** Strictly Read-Only Audit (zero test files or assertions modified, deleted, or skipped).

---

## 1. Exact Regression Suite Execution Counts

| Command / Suite | Passed | Failed | Skipped | Duration | Exit Code |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Full Backend Suite** (`$env:PYTHONPATH="." ; pytest backend/tests -q`) | **272** | **0** | **0** | `68.21s` | **0** |
| — Including `test_lead_intelligence.py` (`12`) + `test_lead_intelligence_remediation.py` (`31`) + `test_ssrf_protection.py` (`59`) + all pre-A.3 suites (`170`) | **272** | **0** | **0** | `68.21s` | **0** |
| **Phase A.3.8 12-Probe Script Re-Run** (`verify_a39_probes.py`) | **12/12** | **0** | **0** | `<3s` | **0** |
| **Phase A.3.10 New Independent Adversarial Suite** (`a310_independent_probe.py`) | **22 checks PASS** | **3 NEW FINDINGS** (`A310-01` async & sync DNS TOCTOU, `A310-03` compact 2019+2026 page) | **0** | `<5s` | **0** |
| **TypeScript Check** (`npx tsc --noEmit`) | **PASS** | **0** | — | — | **0** |
| **Vite Production Build** (`npm run build`) | **PASS (41 modules)** | **0** | — | `2.87s` | **0** |
| **Tauri Rust Check** (`cargo check --manifest-path src-tauri/Cargo.toml`) | **PASS** | **0** | — | `2.25s` | **0** |

---

## 2. Test Quality & Independence Assessment

### Verified Strengths
- **No Weakened Security Assertions:** Inspected `git diff backend/tests/test_lead_intelligence.py`; all edits strengthened assertions (requiring `SSRFSecurityError` + `0` DB rows instead of allowing persisted blocked IPs; requiring `registry_verified is False` and `mailbox_verified is False`; adding explicit CSV formula escaping and all 9 routes to `401` checks).
- **Zero Skipped Tests & Zero Unmocked External Network Calls:** Every deterministic backend test uses isolated `tmp_path` SQLite DBs (`AGENTDESK_BLOCK_PROD_DB=1`) and mocked transports/fetchers.
- **Real Production Functions Tested:** Tests exercise real `safe_fetch_get`, `safe_fetch_get_sync`, `LeadIntelligenceService`, `resolve_or_create_company`, `find_probable_duplicates`, `persist_intelligence_bundle`, and FastAPI `app` routes.

### Identified Test Coverage Gaps (Explaining Why A310-01, A310-02, A310-03 Slipped Through A.3.9)
1. **DNS Rebinding Test Gap (`A310-01`):** `test_lead_intelligence_remediation.py:219` tested a resolver returning `[93.184.216.34, 10.0.0.1]` on the *first* call (caught by `validate_outbound_url`), rather than a **2-lookup stateful rebinding resolver** returning `[93.184.216.34]` on call #1 and `[127.0.0.1]` on call #2!
2. **Frontend Component Runtime Test Gap (`A310-02`):** No React Testing Library / Vitest component test mounts `<LeadDiscovery />` + `<LeadIntelligencePanel />` to exercise `Enrich Selected` → `onPendingEnrichConsumed` → async resolution, so the `useEffect` cleanup race went undetected by `tsc` and `vite build`.
3. **Compact-Page Freshness Window Test Gap (`A310-03`):** `test_stale_2019_and_undated_sites_emit_zero_current_buying_signals` tested a 2019 page with a `© 2019` footer, not a compact active page with a `© 2026` footer adjacent to a `"In 2019 we raised..."` paragraph.

