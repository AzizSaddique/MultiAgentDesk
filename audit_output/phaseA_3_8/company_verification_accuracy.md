# Phase A.3.8 — Company Verification & Legitimacy Accuracy Audit

**Audit Date:** 2026-11-30  
**Scope:** `backend/intelligence/legitimacy_checker.py`, `backend/intelligence/markets.py`, `backend/intelligence/scoring_engine.py`.

---

## 1. Accuracy Assessment

### What Works Well
- Parked-domain signatures (`"this domain is for sale"`, `"sedo domain parking"`, `"godaddy.com/domainsearch"`, etc.) accurately classify parked sites as `legitimacy_status = "parked"`, `activity_status = "stale_or_dormant"`, and cap their score at `<= 15` (`tier_3`).
- Unreachable sites are marked `activity_status = "unreachable"`, `legitimacy_status = "unverified"`, and capped at `<= 35`.
- Australian ABN extraction validates the official 11-digit ATO modulus-89 checksum (`markets.py::validate_australian_abn`).
- HTTPS enforcement, mobile viewport, copyright year, and `sitemap.xml` `<lastmod>` extraction produce traceable `EvidenceItem` records.

---

## 2. Confirmed Accuracy & Epistemic Defects

### FINDING LEG-01 (HIGH) — Accessible 2-Page Website Falsely Marked `legitimacy_status = "verified"`
- **File & Function:** `backend/intelligence/legitimacy_checker.py::analyze_site_legitimacy_and_activity` (lines 291–299).
- **Evidence:**
  ```python
  elif collection.http_status == 200 and (
      registration_id
      or (legal_name and has_legal_page)
      or (extracted_name and len(collection.pages) >= 2)
  ):
      legitimacy_status = "verified"
  ```
  The third clause `(extracted_name and len(collection.pages) >= 2)` elevates **any** 2-page accessible website with a `<title>` tag — even a personal hobby blog, shell site, or unverified brochure page with zero legal entity, zero legal page, and zero registration ID — to **`legitimacy_status = "verified"`**!
- **Reproduction Method:** Probe 1 enriched `random-blog.org` (homepage `<title>Random Blog</title>` + `/about` saying `"Just a personal hobby page."`). **Actual output:** `legitimacy_status = "verified"`, `registration_id = null`, `legal_name = null`.
- **Recommended Remediation:** Separate accessibility from company legitimacy using honest status tiers:
  - `registry_verified` — reserved **exclusively** for companies confirmed via an authoritative external corporate registry API (e.g., Companies House / ABR / Handelsregister lookup).
  - `legal_notice_present` (or `self_declared_corporate`) — website publishes legal entity name + legal page (`/impressum`, `/legal`, `/privacy`) + extracted registration-number pattern or physical address.
  - `website_accessible_only` — reachable multi-page website without corporate legal identity markers.
  - `parked` / `unreachable` / `unverified`.

### FINDING LEG-02 (HIGH) — Extracted Registration Strings Mislabeled as `"Legal registry ID verified"`
- **File & Function:** `backend/intelligence/scoring_engine.py::compute_explainable_lead_score` (line 251) and `backend/intelligence/markets.py::extract_market_registration_ids` (lines 136–184).
- **Evidence:** `markets.py` only performs regex extraction from self-published website text (`HRB 248910`, `Company No. 09123456`, `ABN 51 824 753 556`). No external lookup against UK Companies House, German Handelsregister, or Australian Business Register occurs. Yet `scoring_engine.py:251` reports `"Legal registry ID verified (HRB 248910) (+4)"`.
- **Reproduction Method:** Enrich any mock HTML page containing `"HRB 999999"` → scoring rationale prints `"Legal registry ID verified (HRB 999999) (+4)"` despite zero registry lookup.
- **Recommended Remediation:** Rename all labels, evidence keys, and scoring rationales to `"Self-published registration ID pattern extracted (unverified against official registry)"` (e.g., `extracted_registration_pattern`), awarding at most `+2` until an authoritative registry lookup is implemented.

### FINDING LEG-03 (MEDIUM) — `tls_valid` Assumed True Solely From HTTPS + HTTP 200 Without Inspecting Certificate Metadata
- **File & Function:** `backend/intelligence/legitimacy_checker.py::analyze_site_legitimacy_and_activity` (lines 317–325).
- **Evidence:** `WebsiteSnapshot` defines `tls_issuer` and `tls_expires_at`, which are **always `None`**, while `tls_valid` is simply inferred as `True if collection.https_enforced and collection.http_status == 200 else None`. Certificate expiry (e.g., expiring in 3 days) is never actually inspected.
- **Recommended Remediation:** Either capture actual peer certificate `issuer` and `notAfter` via a pinned `ssl` check (or mark `tls_issuer`/`tls_expires_at` explicitly as `"not_inspected"` rather than implying full TLS cert telemetry).

### FINDING LEG-04 (MEDIUM) — Parked-Domain Check Uses Limited Substring List & Misses Redirect/Minimal Placeholder Pages
- **File & Function:** `backend/intelligence/legitimacy_checker.py` (lines 25–37).
- **Evidence:** Only checks 11 English phrases (`"this domain is for sale"`, etc.). Misses German parking notices (`"diese domain steht zum verkauf"`, `"domain zu verkaufen"`), HTTP 200 empty/under-construction pages (< 150 chars of body text), and default server pages (`"Welcome to nginx!"`, `"Apache2 Ubuntu Default Page"`).
- **Recommended Remediation:** Add German/international parking phrases and default web-server placeholder signatures (`"welcome to nginx"`, `"apache2 ubuntu default page"`, `"iis windows server"`, `"account suspended"`), and classify ultra-thin (`< 120` chars) single-page sites as `suspicious` / `placeholder`.

