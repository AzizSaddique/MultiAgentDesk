# Phase A.3.10 — Remaining Risks & Mandatory Pre-Pilot Conditions

**Current Gate Verdict:** **`CONDITIONAL — Specific issues must be fixed before pilot.`**  
**Note:** The 5-company pilot has **NOT** been started. Only **3 focused, surgical fixes** (2 High, 1 Medium — ~35 lines of code plus regression tests) stand between the current codebase and a clean **PASS** for the controlled 5-company pilot.

---

## 1. Mandatory Pre-Pilot Fixes (Must Complete Before Pilot)

| Priority | ID | Severity | Exact File & Function | Empirical Reproduction | Exact Recommended Fix |
| :---: | :---: | :---: | :--- | :--- | :--- |
| **P0** | **A310-01** | **HIGH (Security)** | `backend/security/url_validator.py::safe_fetch_get` (L639, 660–664) & `safe_fetch_get_sync` (L721, 742–746) | `a310_independent_probe.py` Tests A & A2: 2-lookup DNS rebinding resolver (`93.184.216.34` -> `127.0.0.1` / `169.254.169.254`) bypassed validation and passed `pinned_ip="127.0.0.1"` / `"169.254.169.254"` directly to `create_pinned_transport` / `create_pinned_sync_transport`. | Resolve DNS **once per hop** via a unified `validate_and_resolve_outbound_url()` returning validated IPs, pin directly to `str(validated_ips[0])`, and assert `not is_prohibited_ip(pinned_ip)[0]` before creating the transport. Add 2-lookup DNS rebinding regression tests for both async and sync functions. |
| **P0** | **A310-02** | **HIGH (UI Runtime)** | `src/components/LeadIntelligencePanel.tsx` (L130–175) & `src/components/LeadDiscovery.tsx` (L604–608) | Calling `onPendingEnrichConsumed?.()` synchronously at line 137 mutates `initialLeadIdsToEnrich` from `[...]` to `[]` mid-flight, triggering React's `useEffect` cleanup (`cancelled = true`), permanently locking `isEnriching = true` (infinite spinner) and dropping the enriched dossier and table reload. | Track component unmount separately with `isMountedRef` (`useEffect(() => () => { isMountedRef.current = false; }, [])`), guard duplicate consumption via a ref, call `onPendingEnrichConsumed?.()` without setting `cancelled = true` on prop change, and always reset `isEnriching` in `.finally()` if `isMountedRef.current` is `true`. |
| **P1** | **A310-03** | **MEDIUM (Accuracy)** | `backend/intelligence/signal_detector.py::_classify_evidence_freshness` (L107–120) & `detect_pain_points_and_buying_signals` (L210–233) | `a310_independent_probe.py` Test D1: `<p>In 2019 we raised $5M Series A.</p><footer>© 2026 CompactCo Inc.</footer>` captured `[2019, 2026]` in `local_years`, skipped the historical branch, fell through to `copyright_year == 2026`, and emitted `"Commercial Expansion / Funding Momentum"` (`5/15` pts). | Strip `<footer>` tags (and `© 20xx` copyright strings) before building buying-signal text windows, and classify as `"historical"` whenever an explicit historical year (`<= current_year - 2`) appears directly in the match clause. Add a regression test for a compact 2026-footer + 2019-Series-A page. |

---

## 2. Non-Blocking Operational / Low-Priority Notes

| ID | Severity | Location | Summary & Guidance |
| :---: | :---: | :--- | :--- |
| **A310-04** | **LOW** | `backend/security/url_validator.py::_build_decompressor` (L83–95) | Reject stacked/chained `Content-Encoding` headers (e.g., `gzip, gzip`) or decode layer-by-layer with bounded `max_length`. |
| **A310-05** | **LOW (Ops)** | Host Python environment (`contact_extractor.py::_default_mx_lookup_sync`) | `dnspython` is not installed in the host venv; safely handled as `syntax_valid_mx_unchecked` (`mailbox_verified=False`). Optionally run `pip install dnspython` before the pilot if live domain MX validation is desired. |
| **A310-06** | **LOW** | `backend/intelligence/storage.py::query_companies_intelligence` (L371) | Guard `SELECT id FROM discovered_leads` with a table-existence check for standalone SQLite DBs initialized without `DispatchTracker`. |

---

## 3. Pilot Launch Conditions (After Fixing A310-01, A310-02, A310-03)

Once A310-01, A310-02, and A310-03 are fixed and verified with regression tests, the controlled 5-company pilot may proceed under the isolation protocol in `audit_output/phaseA_3_8/pilot_readiness.md` (`AGENTDESK_DB_PATH=<temp_dir>/pilot_5co.db`, `AGENTDESK_BLOCK_PROD_DB=1`, zero automated outreach, max 5 public B2B websites across USA/UK/CA/AU/DE, manual evidence-by-evidence audit).

