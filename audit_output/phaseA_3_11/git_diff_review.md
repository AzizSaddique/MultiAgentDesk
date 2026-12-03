# Phase A.3.11 — Git Diff & Change Scope Review

**Branch:** `main`  
**Current HEAD:** `d3745d6` (prior baseline `f771e0f`; user committed the initial A.3.11 remediation as `d3745d6`, and the 2-line JSX syntax fix in `src/components/LeadDiscovery.tsx` plus refreshed report timestamps remain uncommitted in the working tree)  
**Git Operations Performed:** Read-only `git status` / `git diff` only (zero commits, pushes, resets, or rebases).

---

## 1. Modified & Added Files Inventory

### Tracked Source Files Modified (4 files, +495 / -212 lines)
| File | Task | Summary of Diff |
| :--- | :---: | :--- |
| `backend/security/url_validator.py` | **Task 1 (A310-01)** | Added `validate_and_resolve_outbound_url()` & `_assert_safe_pinned_ip()`; updated `validate_target_url`, `validate_outbound_url`, `create_pinned_transport`, `create_pinned_sync_transport`, `safe_fetch_get`, `safe_fetch_get_sync` to resolve DNS once per hop and pin validated IPs directly. |
| `src/components/LeadIntelligencePanel.tsx` | **Task 2 (A310-02)** | Added `isMountedRef`, `inFlightBatchKeyRef`, `lastConsumedBatchKeyRef`, fresh callback/filter refs, and `formatEnrichmentBanner()`; decoupled pending-ID consumption from request lifecycle so parent clearing `pendingEnrichLeadIds` never cancels in-flight enrichment. |
| `src/components/LeadDiscovery.tsx` | **Task 2 (A310-02)** | Added `hasOpenedIntelligence` and memoized `handlePendingEnrichConsumed`; switched workspace tabs via visibility container so completed enrichment results survive tab switching. Follow-up working-tree fix (`2026-12-03`): removed 2 stray orphan `</>` and `)}` tokens at lines 1683–1684 left in `d3745d6` so `tsc --noEmit` and `npm run build` pass cleanly. |
| `backend/intelligence/signal_detector.py` | **Task 3 (A310-03)** | Added `_extract_buying_signal_text()` (decomposes `<footer>`, `role="contentinfo"`, inline copyright) and `_extract_match_clause()`; updated `_classify_evidence_freshness()` and freshness-bucketed buying signal emission so historical clauses are never overridden by footer copyright years and separate current evidence remains detectable. |

### New Targeted Regression Tests Added (2 files)
- `backend/tests/test_phase_a3_11_remediation.py` (`6` backend tests covering Task 1 & Task 3)
- `src/tests/leadIntelligenceLifecycle.test.mjs` (`7` React 18 UI lifecycle tests covering Task 2)

### Audit Reports Present
- `audit_output/phaseA_3_10/` (from previous read-only audit)
- `audit_output/phaseA_3_11/` (11 Phase A.3.11 reports)

---

## 2. Hygiene & Secret Scan Verification
- **Zero existing tests modified or weakened.**
- **Zero production database files or backups modified.**
- **Zero secrets, API keys, tokens, or customer records in diff.**
- **Zero unrelated security controls, firewall scripts, or installer configs touched.**

