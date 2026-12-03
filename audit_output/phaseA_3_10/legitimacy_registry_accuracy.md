# Phase A.3.10 — Legitimacy & Legal Registration Accuracy Audit

**Inspected Modules:** `backend/intelligence/legitimacy_checker.py`, `backend/intelligence/markets.py`, `backend/intelligence/scoring_engine.py`, `backend/intelligence/report_builder.py`, `backend/intelligence/models.py`.

---

## 1. Independent Fixture Verification Matrix

| Independent Fixture | `website_accessible` | `business_presence_observed` | `legal_identity_extracted` | `registry_verified` | `legitimacy_status` | Verdict |
| :--- | :---: | :---: | :---: | :---: | :--- | :---: |
| **2-Page Hobby Blog** (`random-blog.org`) | `True` | `False` | `False` | `False` | `"unknown"` | **PASS** |
| **Personal Portfolio** (`janedoe-design.me`, even with `<form>`) | `True` | `False` | `False` | `False` | `"unknown"` | **PASS** |
| **Parked Domain (EN & DE)** | `False` | `False` | `False` | `False` | `"parked"` | **PASS** |
| **Unreachable Site (HTTP 503)** (`down-site.de`) | `False` | `False` | `False` | `False` | `"unverified"` | **PASS** |
| **Minimal 1-Page Generic Site** (`bare-minimal.org`) | `True` | `False` | `False` | `False` | `"unknown"` | **PASS** |
| **Operating German GmbH w/ `/impressum` + `HRB 248910`** (`robowork.de`) | `True` | `True` | `True` | `False` | `"legal_identity_extracted"` | **PASS** |
| **Operating UK Ltd w/ `Company No. 09123456`** (`britannia-ai.co.uk`) | `True` | `True` | `True` | `False` | `"legal_identity_extracted"` | **PASS** |
| **Operating AU Pty Ltd w/ ATO-Valid `ABN 51 824 753 556`** (`solisgrid.com.au`) | `True` | `True` | `True` | `False` | `"legal_identity_extracted"` | **PASS** |

---

## 2. Authoritative Registry Integrity Check

- **Does an authoritative registry lookup exist?** Inspected the entire `backend/intelligence/` package: **NO** external API lookup against UK Companies House, German Handelsregister, Australian Business Register, Corporations Canada, or US Secretary of State exists.
- **Is `registry_verified` ever fabricated?** Verified in `legitimacy_checker.py:368`: `registry_verified = False` unconditionally; never promoted from website text.
- **Are extracted IDs honestly labelled?**
  - `CompanyEntity.registration_id_status = "extracted_unverified"`
  - `EvidenceItem.claim_key = "registration_id_extracted_unverified"`, retaining exact `source_url` and verbatim snippet plus `"Registration identifier extracted from website; official registry verification not performed."`
  - `report_builder.py` Markdown report and `LeadIntelligencePanel.tsx` Dossier overview both explicitly surface the exact non-verification notice.
- **Are zero registry-verification points awarded from regex alone?** Verified: `with-reg.de` (`HRB 248910`) and `without-reg.de` (identical site without `HRB`) received the exact same Dimension 6 score, and `"Legal registry ID verified"` no longer appears anywhere in the codebase.

