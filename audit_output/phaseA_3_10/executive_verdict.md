# Phase A.3.10 — Executive Independent Verification Verdict

**Project:** AgentDesk (`C:\Users\azize\source\AgentDesk`)  
**Audit Date:** 2026-12-01  
**Scope:** Independent, strictly read-only post-remediation verification of Phase A.3.9 (`audit_output/phaseA_3_9/`, 21 modified files + 1 new test file on `main` above `2783f5f`).  
**Mode:** Strictly Audit-Only (zero modifications to application source code, tests, schema, firewall, installer, Git history, or production database).

---

## 1. Final Verdict

### **CONDITIONAL — Specific issues must be fixed before pilot.**

> [!IMPORTANT]
> **Independent Verification Rationale:**
> Phase A.3.9 genuinely resolved almost all previously identified Phase A.3.8 defects — including SSRF zero-DB-write rejection, streaming byte caps (uncompressed, gzip, deflate, misleading/negative/missing `Content-Length`, cancellation & timeout stream closure), legitimacy separation, unverified registration-ID honesty, SQLite concurrency & rollback atomicity, ABN/ACN/HRB phone collision masking, German umlaut executive extraction, negative-context competitor filtering, DOM-scoped tech detection, all-pairs duplicate detection, uncapped CSV formula escaping, and full 9-route Bearer auth/E2E coverage. All `272` backend tests, `12/12` Phase A.3.8 probes, `tsc --noEmit`, `npm run build`, and `cargo check` pass.
>
> **However, independent adversarial probing and source-level inspection uncovered 2 High-severity defects and 1 Medium-severity defect that existing unit tests missed and that MUST be fixed before running the controlled 5-company pilot:**
>
> 1. **FINDING A310-01 (HIGH — Security: 2-Lookup DNS Rebinding TOCTOU in `safe_fetch_get` & `safe_fetch_get_sync`):**  
>    `backend/security/url_validator.py::safe_fetch_get` (lines 639, 660–664) and `safe_fetch_get_sync` (lines 721, 742–746) resolve DNS inside `validate_outbound_url()`, discard the resolved IP list, and then call `resolve_domain_ips()` a **second time** before `create_pinned_transport()` **without validating `is_prohibited_ip()` on the second lookup**. Independent adversarial probing (`a310_independent_probe.py`) proved that a 2-lookup DNS rebinding server returning `93.184.216.34` on lookup #1 and `127.0.0.1` / `169.254.169.254` on lookup #2 causes `safe_fetch_get` to pin TCP directly to `127.0.0.1` and `safe_fetch_get_sync` to pin directly to `169.254.169.254`!
>
> 2. **FINDING A310-02 (HIGH — UI Runtime Regression: `LeadIntelligencePanel` Infinite Spinner & Dropped Results on `Enrich Selected`):**  
>    Phase A.3.9's fix in `src/components/LeadIntelligencePanel.tsx` (lines 130–175) calls `onPendingEnrichConsumed?.()` synchronously at line 137 inside `useEffect(..., [initialLeadIdsToEnrich])`. That immediately updates parent `LeadDiscovery.tsx` state (`setPendingEnrichLeadIds([])`), re-rendering `LeadIntelligencePanel` with `initialLeadIdsToEnrich = []` while `enrichLeadsIntelligence()` is still in flight. React immediately runs the effect cleanup (`cancelled = true`), causing `.then()`, `.catch()`, and `.finally()` to short-circuit — **leaving `isEnriching` permanently stuck at `true` (infinite spinner) and never loading the enriched dossier or updated companies list!**
>
> 3. **FINDING A310-03 (MEDIUM — Buying-Signal Freshness Edge Case on Compact Pages):**  
>    `backend/intelligence/signal_detector.py::_classify_evidence_freshness` (lines 107–120) uses a ±120-character window around expansion/hiring matches without stripping `<footer>` copyright text. On a compact active 2026 page (`<p>In 2019 we raised $5M Series A.</p><footer>© 2026 CompactCo Inc.</footer>`), `local_years` contains `[2019, 2026]`, skipping the `max_local_year <= current_year - 2` check and falling through to `snapshot.copyright_year == 2026` — falsely emitting `"Commercial Expansion / Funding Momentum"` as `"current"` (`5/15` pts).

---

## 2. Independent Verification Scorecard

| Verification Domain | Verdict | Evidence |
| :--- | :---: | :--- |
| **SSRF Zero-Write & Hostile URLs** | **PASS** | 11 blocked SSRF vectors + 8 hostile URLs (`user:pass@`, `:8443`, `javascript:`, `data:`, `.local`, `::ffff:127.0.0.1`, `%31%32%37...`) rejected with `0` DB rows. |
| **2-Lookup DNS Rebinding TOCTOU** | **FAIL (A310-01)** | Empirically pinned `127.0.0.1` (`safe_fetch_get`) and `169.254.169.254` (`safe_fetch_get_sync`) on 2-lookup DNS rebinding! |
| **Streaming Byte Caps & Stream Closure** | **PASS (minor A310-04)** | Uncompressed, gzip bomb, deflate bomb, lying/oversized/negative/missing `Content-Length`, mid-stream `ReadTimeout`, and `CancelledError` all abort cleanly and close streams. |
| **Proxy Fail-Closed (`SecureEgressProxy`)** | **PASS** | Unauth `407`, metadata `403`, post-stop `FAIL_CLOSED:ConnectTimeout`. |
| **Legitimacy & Registry Honesty** | **PASS** | Hobby blog & personal portfolio -> `unknown`; parked -> `parked` (`<= 15`); unreachable 503 -> `unreachable` (`tier_3`); extracted IDs -> `extracted_unverified` (`0` registry pts). |
| **Buying Signals & Scoring** | **CONDITIONAL (A310-03)** | Dormant 2019 & undated sites emit `0` current signals; compact 2026-footer + 2019-expansion page leaks `5/15` pts. |
| **Contacts, Classification & Tech** | **PASS** | `0` false phones from ABN/ACN/HRB/USt-IdNr/Steuernummer/Co No.; German umlauts extracted; cities rejected; negative-context agency filter & DOM-scoped tech verified. |
| **Identity Resolution, Concurrency & Rollback** | **PASS** | All-pairs 3-company duplicates, `6/6` concurrent + `4/4` same-domain concurrent, re-enrich dedupe (`4 -> 4`), injected persistence crash rolled back to `0` partial rows, in-flight cancel left `0` DB file. |
| **API Auth, CSV Export & UI Runtime** | **FAIL (A310-02)** | All 9 API routes (`401` + authenticated) and 105-row formula-safe CSV PASS; **UI `Enrich Selected` effect has a live React cleanup race causing an infinite spinner and dropped results.** |
| **Production DB Integrity (`?mode=ro`)** | **PASS** | `storage/dispatches.db` SHA-256 `00d57835a22450734d74693b9ac662acbfcf72313a1b1dc4b4d06f6960afc6c9` **IDENTICAL** pre/post; `149 / 6 / 0 / 378`, `ok`, FK `124 & 125` preserved. |

