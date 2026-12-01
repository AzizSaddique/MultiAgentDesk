# Phase A.3.8 — Contact Extraction & Buying-Signal Accuracy Audit

**Audit Date:** 2026-11-30  
**Scope:** `backend/intelligence/contact_extractor.py`, `backend/intelligence/signal_detector.py`, and `backend/main.py` outreach handoff.

---

## 1. Confirmed Findings — Contact & Decision-Maker Extraction

### FINDING CNT-01 (HIGH) — Australian ABN Digits Misparsed as a Public Telephone Number
- **File & Function:** `backend/intelligence/contact_extractor.py::extract_public_contacts` (lines 294–318).
- **Evidence:** The free-text phone regex `r"(?:\+\d{1,3}[\s.\-]?)?(?:\(\d{2,4}\)[\s.\-]?)?\d{3,4}[\s.\-]\d{3,4}(?:[\s.\-]\d{2,4})?"` runs on raw page text without excluding numbers preceded by `ABN`, `ACN`, `HRB`, `VAT`, `USt-IdNr`, `Company No.`, or `ISO`.
- **Reproduction Method:** Probe 2 enriched `"Sydney NSW 2000. ABN 51 824 753 556. Contact us today."` **Actual output:** Extracted `phone: "824 753 556"`, `e164: "+61824753556"` from the last 9 digits of the ABN!
- **Recommended Remediation:** Require either a `tel:` link OR an explicit telephone prefix (`Tel`, `Telefon`, `Phone`, `Call`, `Ph`, `T:`, `+`) immediately before free-text phone numbers, and explicitly mask out detected `ABN`/`ACN`/`HRB`/`VAT`/`Company No.` spans before running phone extraction.

### FINDING CNT-02 (HIGH) — Team Regex Misses German Umlaut Executives & Extracts City Names as `"Founder"`
- **File & Function:** `backend/intelligence/contact_extractor.py::extract_public_contacts` (lines 246–272).
- **Evidence:**
  1. The regex uses ASCII-only `[A-Z][a-z]+`, which completely misses German names containing `ä, ö, ü, ß` (`Jürgen Müller`, `Stefan Schröder`, `Björn Köhler`) on `/team` pages!
  2. The regex lacks a geographic/non-person stoplist, allowing `"San Francisco - Founder"` to match as a decision-maker!
- **Reproduction Method:** Probe 10 fed `"Leadership: Jürgen Müller - CTO, Stefan Schröder - CEO. San Francisco - Founder."` on `/team`. **Actual output:** `[{"name": "San Francisco", "role": "Founder"}]` — missed BOTH real German executives AND fabricated `"San Francisco"` as a Founder!
- **Recommended Remediation:**
  1. Support Unicode Latin letters (`[A-ZÄÖÜÀ-ÖØ-Þ][a-zäöüßà-öø-ÿ\-]+`).
  2. Reject known city/country/market names (`MARKET_CONFIGS` cities & countries) and common UI/section phrases (`Privacy Policy`, `Contact Us`, `About Us`, `Read More`) as person names.
  3. Prefer structured DOM card parsing (heading + adjacent sibling role element inside `.team`/`.leadership` containers) over unbounded flat-text regexes.

### FINDING CNT-03 (MEDIUM) — Misleading `"mx_verified_public"` Label Conflates Domain MX With Mailbox Verification (+ Missing `dnspython`)
- **File & Function:** `backend/intelligence/contact_extractor.py::extract_public_contacts` (lines 160–170), `scoring_engine.py:217`, `storage.py:268`, `main.py:946`.
- **Evidence:**
  1. When DNS MX records exist for the email domain, the code sets `email_verification_status = "mx_verified_public"`, reports `"MX-verified public business email (+4)"`, and counts it in `verified_email_count` — failing to clearly state that **only domain-level mail routing (MX) was confirmed, NOT mailbox existence or deliverability**.
  2. Moreover, `dnspython` is listed in `backend/requirements.txt` but **not installed** in the active Python environment (`importlib.util.find_spec('dns') is None`), so `_default_mx_lookup_sync()` silently returns `None` on every live run!
- **Recommended Remediation:** Rename status to `domain_mx_valid_mailbox_unverified` (display label: `"Public Email · Domain MX Valid (Mailbox Unverified)"`), install `dnspython` in the backend venv before any pilot, and distinguish `decision_maker`, `employee`, and `functional` inboxes (currently `_classify_email_contact_type` at lines 114–121 has two identical branches both returning `"functional"`!).

---

## 2. Confirmed Findings — Buying Signals & Pain Points

### FINDING SIG-01 (HIGH) — Expired / Stale Evidence Emitted as Current Buying Signals
- **File & Function:** `backend/intelligence/signal_detector.py::detect_pain_points_and_buying_signals` (lines 89–196).
- **Evidence:** Neither `EXPANSION_PATTERNS` (`"Series A"`, `"raised $5M"`, `"new office"`) nor `HIRING_ROLE_PATTERNS` (`"We are hiring"`, `"AI Engineer"`) checks `snapshot.copyright_year`, `snapshot.latest_content_date`, `company.activity_status`, or surrounding year tokens (e.g., `"In 2019 we raised..."`)!
- **Reproduction Method:** Probe 3 fed a dormant site (`copyright_year = 2019`, `activity_status = "stale_or_dormant"`) with `"In 2019 we raised $5M Series A. We are hiring Senior AI Engineer."`. **Actual output:** Emitted BOTH `"Active Technical Hiring Signal"` (`verified_fact`) and `"Commercial Expansion / Funding Momentum"` (`verified_fact`), awarding **`12 / 15` buying-signal points**!
- **Recommended Remediation:**
  1. Suppress or downgrade hiring/expansion buying signals to `"stale_historical_signal"` (`0` current buying-signal points) whenever `activity_status == "stale_or_dormant"`, OR whenever a matched expansion snippet references a year older than `current_year - 1` (`2024` or earlier).
  2. Require a dedicated `/careers` / `/jobs` / ATS widget OR a dated post within the last 180 days to emit `claim_kind = "verified_fact"` for active hiring/expansion; otherwise tag as `inferred_opportunity` with explicit recency caveat.

### FINDING SIG-02 (MEDIUM) — `compliance` Buying Signal Labeled `verified_fact` While Containing an Unverified Budget Inference
- **File & Function:** `backend/intelligence/signal_detector.py` (lines 180–194).
- **Evidence:** Emits `claim_kind = "verified_fact"` with explanation `"Verified enterprise security/quality standards (SOC 2) indicate B2B budget maturity."` Observing `"SOC 2"` text on a webpage is a verified fact (self-claimed compliance mention), whereas *"indicate B2B budget maturity"* is an **inference**.
- **Recommended Remediation:** Keep `"SOC 2 mention observed on public page"` strictly in `lead_evidence` (`verified_fact`), and classify the commercial interpretation (`"Enterprise Maturity & Budget Readiness"`) as `claim_kind = "inferred_opportunity"`.

