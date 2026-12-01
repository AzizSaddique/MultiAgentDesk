# Phase A.3.8 — Executive Independent Audit Report

**Project:** AgentDesk  
**Target:** Phase A.3 Lead Intelligence Engine (`backend/intelligence/`, `backend/main.py`, `src/components/LeadIntelligencePanel.tsx`, `src/components/LeadDiscovery.tsx`)  
**Audit Date:** 2026-11-30  
**Mode:** Strictly Read-Only Independent Adversarial Audit (Zero source, schema, firewall, or production DB mutations)

---

## 1. Final Verdict

### **CONDITIONAL — Specific fixes required before pilot.**

> [!IMPORTANT]
> **Verdict Rationale:**
> The Phase A.3 security foundation (Bearer authentication on all `/api/intelligence/*` routes, SSRF-pinned `safe_fetch_get`, pinned `robots.txt` validation, RFC 4180 CSV formula escaping, zero automatic outreach, preserved human approval gate, and isolated test DB protection) is structurally sound, and all `241` existing backend tests, `npm run build`, and `cargo check` pass.
>
> **However, independent adversarial probing reproduced multiple High-severity reliability, accuracy, and epistemic-integrity defects** that must be fixed before running a controlled 5-company real-world pilot:
> 1. **SQLite Concurrency Crash (`3/4` concurrent enrichments fail):** `service.py::enrich_target` holds an open uncommitted SQLite write lock across `await extract_public_contacts()` (DNS MX I/O), causing `sqlite3.OperationalError: database is locked` under concurrent enrichment.
> 2. **Legitimacy & Registry Overclaims:** `legitimacy_checker.py` awards `legitimacy_status = "verified"` to any 2-page accessible website (even a hobby blog with zero legal markers), and `scoring_engine.py` labels regex-extracted text as `"Legal registry ID verified"` without any authoritative registry lookup.
> 3. **Contact Extraction Corruption & Blind Spots:** Australian ABN numbers (`51 824 753 556`) are misparsed as telephone numbers (`+61824753556`), German umlaut executive names (`Jürgen Müller`) are missed by ASCII-only team regexes while `"San Francisco"` is falsely extracted as `"Founder"`, and `"mx_verified_public"` overstates domain MX checks as mailbox verification (while `dnspython` is not installed in the runtime environment).
> 4. **Stale Evidence Treated as Current Buying Signals:** A dormant 2019 site (`activity_status = "stale_or_dormant"`) still emits `"Active Technical Hiring Signal"` and `"Commercial Expansion / Funding Momentum"` (`12/15` pts).
> 5. **False-Positive Competitor Penalties & Weak Tech Fingerprints:** Mentioning `"digital agency"` once on a buyer's page triggers a `-25` competitor penalty; prose mentioning `"tailwindcss"` or third-party links to `/developers` or `apps.apple.com` trigger high-confidence (`0.88–0.96`) tech stack claims.
> 6. **SSRF-Blocked Targets Persisted to SQLite & Missing Streaming Cap:** Blocked SSRF targets (`169.254.169.254`) still create junk `companies` rows in SQLite; `safe_fetch_get()` buffers full response bodies in memory before `page_collector.py` slices to 2 MB.
> 7. **UI Omissions & Duplicate Detection Bugs:** `LeadIntelligencePanel.tsx` never renders `activeReport.verified_buying_signals` in any visual tab, `LeadDiscovery.tsx` does not clear `pendingEnrichLeadIds` after enrichment, and `find_probable_duplicates()` misses duplicate pairs when a 3+ company name group starts with a different country.

---

## 2. Findings Overview by Severity

| Severity | Count | Summary |
| :--- | :---: | :--- |
| **Critical** | **0** | No SSRF bypass, authentication bypass, arbitrary file read, automatic email dispatch, or production DB corruption found. |
| **High** | **9** | SQLite write-lock crash under concurrency; legitimacy inflation (`verified` on 2-page blog + registry overclaim); ABN misparsed as phone + city extracted as Founder / German umlauts missed; stale 2019 buying signals; competitor false-positive penalty; weak prose/3rd-party tech fingerprints; SSRF-blocked IPs persisted in `companies`; 3-company duplicate group missed; missing streaming byte cap in `safe_fetch_get`. |
| **Medium** | **7** | Misleading `mx_verified_public` wording + missing `dnspython` package; `evidence_ids` referential integrity unvalidated in models/storage; re-enrichment duplicates `lead_evidence` count; `verified_buying_signals` missing from UI dossier tabs + stale `pendingEnrichLeadIds`; dead/unwired parameters (`enable_intelligence_enrichment`, `use_playwright_fallback`, `MULTI_PART_TLDS`); raw exception strings in batch error payloads; zero contradiction detection in confidence/scoring. |
| **Low** | **3** | Unused `/api/intelligence/companies/{id}/report?format=markdown` client helper; missing pagination controls in `LeadIntelligencePanel.tsx`; test quality gaps (untested API routes & missing CSV escaping assertion in `test_lead_intelligence.py`). |

---

## 3. Independent Verification & Production Database Proof

| Verification Check | Result |
| :--- | :--- |
| **Full Backend Suite (`pytest backend/tests -q`)** | `241 passed, 0 failed, 0 skipped` (`32.53s`) |
| **Frontend Production Build (`npm run build`)** | Exit `0` (`41 modules`, `802ms`) |
| **Tauri Rust Core (`cargo check`)** | Exit `0` (`0.46s`) |
| **Production DB (`storage/dispatches.db`, `?mode=ro`)** | `discovered_leads: 149`, `discovery_jobs: 6`, `dispatched_records: 0`, `draft_records: 378`, `PRAGMA integrity_check: ok`, historical FK rows `124` & `125` preserved |
| **Production DB SHA-256 (Pre & Post Audit)** | `00d57835a22450734d74693b9ac662acbfcf72313a1b1dc4b4d06f6960afc6c9` (**IDENTICAL**) |

---

## 4. Pilot Gate Decision

Do **not** launch the 5-company controlled pilot until the **P0 Pre-Pilot Must-Fix** items in `remediation_backlog.md` (specifically fixing concurrent SQLite locking, stopping SSRF junk-company persistence, fixing ABN-as-phone & executive false positives, gating stale buying signals, tightening legitimacy/registry wording, fixing competitor/tech false positives, adding streaming byte caps, and rendering `verified_buying_signals` in the UI) are resolved and verified.

