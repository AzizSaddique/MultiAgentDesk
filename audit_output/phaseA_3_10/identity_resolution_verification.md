# Phase A.3.10 — Company Identity Resolution & Duplicate Handling Verification

**Inspected Module:** `backend/intelligence/identity_resolver.py` (lines 1–460).

---

## 1. Independent Verification Matrix

| Scenario | Expected Behavior | Observed Result | Verdict |
| :--- | :--- | :--- | :---: |
| **3-Company Normalized-Name Group** (`Alpha Motion Inc. USA`, `Alpha Motion GmbH Germany`, `Alpha Motion AG Germany`) | Pairwise comparison finds `{DE1, DE2}` while excluding `USA` | `{DE1, DE2}` returned (`P8_3co_de_pair_found = True`); `USA` excluded | **PASS** |
| **Distinct Legal Registration IDs in Same Country** (`HRB 111111` vs `HRB 222222` on `Beta Corp GmbH` / `Beta Corp AG`) | Treated as distinct legal entities; NOT flagged as duplicate | Excluded by `_conflicting_reg_ids()` | **PASS** |
| **Shared Unverified Registration ID Across Distinct Domains** (`HRB 777777` on `gamma-one.de` & `gamma-two.de`) | Must NOT silently auto-merge; must queue for operator review | Two separate `companies` rows created (`existed_sh2 == False`) AND pair surfaced in `find_probable_duplicates()` | **PASS** |
| **Exact Domain & Redirect Aliasing** (`www.ApexRobotics.de`, `apexrobotics.de/about`, `old-apex.de -> apexrobotics.de`) | Deterministic single canonical company + `redirect_domain` alias | Single canonical `company.id` returned | **PASS** |
| **Registrable eTLD+1 Extraction (`MULTI_PART_TLDS`)** | `robotics.acme.co.uk -> acme.co.uk`; `robotics.siemens.de -> siemens.de` | Verified both return exact eTLD+1 roots and surface subdomain pairs | **PASS** |
| **Operator Approval Required for Resolution** | `POST /api/intelligence/duplicates/resolve` requires explicit `merge` or `keep_separate`; recorded in `company_duplicate_decisions` | Verified via E2E API test; zero automatic merging of ambiguous pairs | **PASS** |

