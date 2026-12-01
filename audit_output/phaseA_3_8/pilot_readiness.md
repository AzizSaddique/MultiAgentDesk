# Phase A.3.8 — Controlled Real-World Pilot Readiness & Protocol

**Audit Date:** 2026-11-30  
**Current Gate Status:** **HOLD — CONDITIONAL (Specific P0 fixes required before pilot execution)**  
**Note:** Per Phase A.3.8 strict audit rules, **no pilot has been executed yet**. This document specifies the mandatory pre-pilot gate criteria and the controlled 5-company pilot design to run *after* P0 remediation is verified.

---

## 1. Go / No-Go Pre-Pilot Gate Checklist

The controlled 5-company real-world pilot MUST NOT start until all **10 P0 Pre-Pilot Blockers** below are resolved and verified by automated regression tests:

- [ ] **ARCH-01 (Concurrency):** Commit/close SQLite before async `extract_public_contacts()` so concurrent `enrich_target()` calls never raise `sqlite3.OperationalError: database is locked`.
- [ ] **SEC-01 (Memory DoS):** Enforce streaming `max_bytes` cap (`2 MB`) and HTML/XML `Content-Type` validation inside `backend/security/url_validator.py::safe_fetch_get()`.
- [ ] **SEC-02 (SSRF Hygiene):** Reject SSRF-blocked targets immediately without persisting junk rows into `companies`.
- [ ] **LEG-01 & LEG-02 (Legitimacy & Registry Honesty):** Remove the `len(pages) >= 2 -> "verified"` rule; replace `"Legal registry ID verified"` with honest `"Self-published registration ID pattern extracted (unverified against official registry)"` labeling.
- [ ] **CNT-01 & CNT-02 (Contact Integrity):** Exclude `ABN`/`ACN`/`HRB`/`VAT` spans from free-text phone extraction; require `tel:` or phone prefix; support German/Unicode umlauts (`äöüß`) and block city/location names from decision-maker extraction.
- [ ] **CNT-03 (Runtime MX Honesty):** Install `dnspython` in the backend Python environment and relabel `mx_verified_public` to make clear that only domain MX (not mailbox existence) was checked.
- [ ] **SIG-01 (Recency Gating):** Suppress active hiring/expansion buying signals on `stale_or_dormant` sites or historical year mentions (`<= current_year - 2`).
- [ ] **BIZ-01 & TECH-01 (Classification & Tech Precision):** Require `>= 2` agency cues or primary positioning + negative-context filtering for `is_competitor`; scope tech signatures to DOM asset attributes (`<script src>`, `<link href>`, `<meta>`) and same-domain links instead of raw prose.
- [ ] **ARCH-02 (Duplicate Detection):** Fix `find_probable_duplicates()` to evaluate all pairwise combinations inside name groups.
- [ ] **UI-01 & UI-02 (UI Integrity):** Render `verified_buying_signals` in the dossier UI and clear `pendingEnrichLeadIds` after consumption so tab switches do not re-trigger live network enrichment.

---

## 2. Controlled 5-Company Pilot Execution Protocol (Post-Remediation)

Once all P0 items pass verification, execute the first real-world test under strict isolation:

### A. Scope & Target Selection (Exactly 5 Public B2B Websites)
Manually select **5 real, publicly accessible B2B company websites** — one per target market — with **no authentication walls, no CAPTCHAs, and standard public corporate pages**:
1. **Germany (DE):** Mid-market industrial robotics / automation GmbH with public `/impressum` and `/karriere`.
2. **United Kingdom (UK):** B2B SaaS / AI firm with public Companies House number and careers page.
3. **Australia (AU):** Commercial IoT / engineering `Pty Ltd` with public `ABN` and contact details.
4. **USA (US):** Mid-market custom hardware/cloud B2B company (`Inc.` or `LLC`).
5. **Canada (CA):** Canadian B2B software / embedded / logistics company (`.ca`).

### B. Hard Isolation & Safety Controls
- **Isolated Database Only:** Launch backend with:
  - `AGENTDESK_DB_PATH=<temp_dir>/pilot_5co.db`
  - `AGENTDESK_BLOCK_PROD_DB=1`
  - Verify `storage/dispatches.db` SHA-256 before and after the pilot.
- **Zero Automated Outreach:** Do **not** invoke Gmail/SMTP dispatch or `/api/outreach/send`; confirm `dispatched_records == 0` in both pilot and production DBs.
- **Conservative Crawl Pacing:** Enforce `pacing_seconds >= 1.5`, `MAX_PAGES_PER_COMPANY <= 5`, strict `robots.txt` adherence, and single-batch execution (`<= 5` targets).
- **No Sensitive Data Persistence:** Store only publicly published business metadata; redact any unexpected personal data before archiving pilot logs.

### C. Human Evidence-by-Evidence Audit Rubric (Mandatory Scoring)
For each of the 5 pilot dossiers, a human reviewer independently visits the cited `source_url`s and grades:

| Evaluation Metric | Pilot Pass Threshold |
| :--- | :---: |
| **Factual Precision of `verified_facts`** (every claim matches live page) | `>= 95%` (`0` fabricated claims) |
| **Legitimacy & Registry Label Honesty** (zero overclaiming unverified registries) | `100%` |
| **Technology Detection Precision** (no prose/3rd-party false positives) | `>= 90%` |
| **Contact & Decision-Maker Precision** (no ABN-as-phone, no city-as-Founder, accurate German names) | `>= 95%` |
| **Buying-Signal Recency & Accuracy** (zero stale/2019 signals awarded current points) | `100%` |
| **Competitor Flag Accuracy** (`0` legitimate buyers penalized `-25`) | `100%` |
| **Runtime Stability** (`0` SQLite lock errors, `0` uncaught 500s, clean `robots.txt` handling) | `100%` |
| **Production DB Integrity** (`storage/dispatches.db` SHA-256 unchanged) | `100%` |

Only if all 8 pilot thresholds pass should Phase A.3 proceed to broader production discovery workflows or Phase 6.3 candidate review.

