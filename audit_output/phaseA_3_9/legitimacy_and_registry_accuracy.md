# Phase A.3.9 — Legitimacy Verification & Legal Registration Accuracy Report

**Affected Modules:**
- `backend/intelligence/models.py`
- `backend/intelligence/markets.py`
- `backend/intelligence/legitimacy_checker.py`
- `backend/intelligence/scoring_engine.py`
- `backend/intelligence/report_builder.py`

---

## 1. Separated Company Legitimacy Signals (Phase 2C)

Previously, `legitimacy_checker.py` marked any reachable 2-page website (`extracted_name and len(pages) >= 2`) as `legitimacy_status = "verified"`, causing a 2-page hobby blog (`random-blog.org`) with zero legal markers to appear as a verified company.

### New Explicit Separation on `CompanyEntity`
| Field | Type | Semantics |
| :--- | :---: | :--- |
| `website_accessible` | `bool` | `True` only when HTTP 200 non-parked HTML was fetched. Never independently implies company legitimacy. |
| `business_presence_observed` | `bool` | `True` only when non-hobby corporate/business signals (legal page, org JSON-LD, legal entity name, business product/careers/contact structure) are observed. |
| `legal_identity_extracted` | `bool` | `True` only when self-published registration pattern or legal entity name + legal page / geographic address was extracted. |
| `registry_verified` | `bool` | Strictly `False` unless an authoritative external corporate registry API confirms the entity. Never fabricated. |
| `legitimacy_status` | Enum | `parked` \| `registry_verified` \| `legal_identity_extracted` \| `business_presence_observed` \| `website_accessible_only` \| `unknown` \| `unverified` |

### Verified Behavior
- **2-Page Hobby Blog (`random-blog.org`):** `website_accessible = True`, `business_presence_observed = False`, `legal_identity_extracted = False`, `registry_verified = False`, `legitimacy_status = "unknown"`.
- **Parked Domain (English & German):** `legitimacy_status = "parked"`, score hard-capped `<= 15` (`tier_3`).
- **Company with `/impressum` + `GmbH` + `HRB 248910` (`robowork.de`):** `website_accessible = True`, `business_presence_observed = True`, `legal_identity_extracted = True`, `registry_verified = False`, `legitimacy_status = "legal_identity_extracted"`.

---

## 2. Honest Legal Registration ID Handling (Phase 2D)

Previously, regex-extracted `HRB`, `UK-CO-*`, `ABN`, and `ACN` values were labeled `"Legal registry ID verified (+4)"` despite zero lookup against German Handelsregister, UK Companies House, or the Australian Business Register.

### Implemented Fix
- Added `UNVERIFIED_REGISTRY_NOTICE = "Registration identifier extracted from website; official registry verification not performed."` in `backend/intelligence/markets.py`.
- Every extracted registration identifier is tagged:
  - `CompanyEntity.registration_id_status = "extracted_unverified"`
  - `CompanyEntity.registry_verified = False`
  - `EvidenceItem.claim_key = "registration_id_extracted_unverified"` with verbatim page snippet, `source_url`, and `UNVERIFIED_REGISTRY_NOTICE`.
- **Zero Registry-Verification Points from Regex Alone:** `scoring_engine.py` awards `+4` registry verification points **exclusively** when `company.registry_verified is True`. Verified by `test_registration_id_extracted_unverified_earns_zero_registry_points` showing identical Dimension 6 score with vs. without a regex-only `HRB 248910` string.
- **Explicit Report & UI Disclosure:** Both `report_builder.py` Markdown reports and `LeadIntelligencePanel.tsx` Dossier overview explicitly display `"Registration identifier extracted from website; official registry verification not performed."` whenever `registration_id` is present and `registry_verified` is `False`.

