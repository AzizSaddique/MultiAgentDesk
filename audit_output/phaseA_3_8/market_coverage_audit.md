# Phase A.3.8 — Five-Market Coverage Audit (USA, UK, Canada, Australia, Germany)

**Audit Date:** 2026-11-30  
**Scope:** `backend/intelligence/markets.py`, `backend/intelligence/legitimacy_checker.py`, `backend/intelligence/contact_extractor.py`, `backend/services/lead_discovery.py`.

---

## 1. Per-Market Independent Evaluation

| Target Market | Registration / Legal Patterns | Phone Normalization (`_format_e164_preview`) | Website Conventions & Gaps | Overall Readiness |
| :--- | :--- | :--- | :--- | :---: |
| **Germany (DE)** | Extracts `HRB`/`HRA` (`markets.py:146`) and `/impressum` statutory notices (`page_collector.py:29`). **Gap:** Labeled `"verified"` without Handelsregister lookup (LEG-02); `/team` regex misses umlaut names `ä/ö/ü/ß` (CNT-02); parked check lacks German parking phrases (LEG-04). | Uses `+49`, strips leading trunk `0` (`089...` → `+4989...`). Works cleanly for standard German numbers. | Strong `/impressum`, `/karriere`, `/kontakt`, `TYPO3`, `Personio ATS` support! Missing `GmbH & Co. KG` legal-name edge cases when split across lines. | **CONDITIONAL** (Fix CNT-02 umlauts & LEG-02 wording) |
| **United Kingdom (UK)** | Extracts `Company No. \d{6,8}` / `SC`/`NI`/`OC` prefixes (`markets.py:155`). **Gap:** Labeled `"verified"` without Companies House API lookup (LEG-02); UK postcodes checked via regex. | Uses `+44`, strips leading `0` (`020...` → `+4420...`). Works cleanly. | Supports `.co.uk`/`.uk`, `Ltd`/`PLC`/`LLP`, London/Manchester/Edinburgh/Cambridge/Oxford/Bristol. | **CONDITIONAL** (Fix LEG-02 wording) |
| **Australia (AU)** | Extracts 11-digit `ABN` with **real ATO mod-89 checksum** (`validate_australian_abn`) + 9-digit `ACN`. **CRITICAL BUG (CNT-01):** ABN digits (`51 824 753 556`) are ALSO extracted as a telephone number `+61824753556`! | Uses `+61`, strips leading `0`. Works for genuine phones once ABN collision is fixed. | Supports `.com.au`/`.au`, `Pty Ltd`, state+4-digit postcode (`NSW 2000`, `VIC 3000`). Note: `ACN` has no checksum check (official ASIC mod-10 check could be added). | **NEEDS FIX** (Fix CNT-01 ABN-as-phone bug!) |
| **USA (US)** | Extracts `Inc.`, `LLC`, `Corp.` legal suffixes and US state + 5-digit ZIP codes (`markets.py:224`). Appropriately avoids fabricating federal registration IDs (US corporations are state-registered). | Uses `+1`. **Minor gap:** Does not validate 10-digit NANP length (a 7-digit local string gets `+1` prepended producing an invalid 8-digit E.164 preview). | Supports 17 major US tech/industrial cities; misses several mid-market industrial hubs (Minneapolis, Phoenix, Raleigh, Charlotte, Houston industrial). | **GOOD (Minor phone check)** |
| **Canada (CA)** | Extracts `Inc.`, `Ltd.`, `Ltée`, `ULC` and Canadian postal codes (`A1A 1A1`) + provincial references (`markets.py:213`). | Uses `+1` (shares NANP length caveat with USA). | Supports `.ca`, Toronto/Vancouver/Montreal/Ottawa/Calgary/Waterloo/Edmonton. **Gap:** Does not handle French-Canadian legal pages (`/a-propos`, `/nous-joindre`, `/carrieres`) for Quebec companies. | **GOOD (Minor QC/NANP gaps)** |

---

## 2. Cross-Market Registry Integrity Rule

None of the 5 target markets currently performs an authoritative external corporate registry lookup (UK Companies House API, German Handelsregister, Australian ABR API, US Secretary of State, Corporations Canada). Therefore:
- Every extracted `registration_id` (`HRB`, `UK-CO-*`, `ABN`, `ACN`) MUST be explicitly described in models, UI, scoring rationales, and reports as **`self_published_registration_id` (extracted from website text — not verified against official registry)**.
- Official registry lookup can be added as an optional, API-key-gated enrichment provider in a subsequent iteration without changing the data schema.

