# Phase A.3.9 — Remaining Non-Blocking Risks & Follow-Up Items

All **11 High-severity defects** and all **Phase 4 targeted Medium-severity defects** are closed. The following low-risk/operational items remain out of scope for Phase A.3.9 and are explicitly documented for transparency before or after the 5-company controlled pilot:

---

## Remaining Open Items (Non-Blocking for Controlled 5-Company Pilot)

| ID | Severity | File & Function | Evidence / Observation | Recommended Fix |
| :---: | :---: | :--- | :--- | :--- |
| **OP-01 (Env)** | **MEDIUM (Ops)** | Runtime Python Environment (`backend/intelligence/contact_extractor.py::_default_mx_lookup_sync`) | `dnspython` is listed in `backend/requirements.txt` but not currently installed in the host Python environment (`importlib.util.find_spec('dns') is None`). Code now handles this safely and explicitly (`email_verification_status = "syntax_valid_mx_unchecked"` with `mx_lookup_note = "dnspython unavailable; domain MX check not performed"`), so it never crashes or misleads — however live domain MX checks will remain skipped during a pilot until `dnspython` is installed. | Install `dnspython` (`pip install dnspython`) in the backend virtual environment prior to live pilot execution if domain MX checks are desired. |
| **LEG-03** | **LOW / MED** | `backend/intelligence/legitimacy_checker.py` (L344) | `WebsiteSnapshot.tls_issuer` and `tls_expires_at` remain `None` (`tls_valid` reflects HTTPS + HTTP 200 through verified TLS transport, without extracting peer certificate expiry dates). | Optionally capture peer cert `issuer` and `notAfter` metadata in a future telemetry enhancement. |
| **BIZ-02** | **LOW / MED** | `backend/intelligence/business_classifier.py` (L247–310), `markets.py::TARGET_SERVICES` | Broad single-token service keywords (`"ai"`, `"api"`, `"cloud"`, `"dashboard"`) still participate in the `>= 2` keyword threshold across full body text (excluding `<script>`/`<style>`). | Weight core product/solutions page headings higher than nav/footer/cookie text after observing real-world pilot precision. |
| **UI-03** | **LOW** | `src/components/LeadIntelligencePanel.tsx` (L94–95, L237–247), `src/services/api.ts` | Companies table requests `page: 1, page_size: 50` without UI pagination buttons (sufficient for a 5-company pilot, limiting above 50 companies); `GET /api/intelligence/companies/{id}/report?format=markdown` is tested and working on the backend while the UI downloads Markdown via client-side Blob. | Add Next/Previous pagination controls when company counts exceed 50. |
| **UI-04** | **LOW** | `src/components/LeadIntelligencePanel.tsx` (L293–325) | Top market/service selection chips govern new enrichment runs while table filter dropdowns govern the table below. | Add an explicit section subtitle clarifying `"Enrichment Scope (Applied to New URL / Lead Analysis)"`. |
| **REG-API** | **INFO** | `backend/intelligence/legitimacy_checker.py` | No external authoritative corporate registry API integration (UK Companies House, German Handelsregister, Australian ABR) exists yet; `registry_verified` is strictly `False` and all website-extracted registration IDs are transparently labeled `extracted_unverified`. | Optional future phase: add API-key-gated official registry lookup connectors behind a feature flag. |

---

## Pilot Gate Readiness Note

With **0 Critical** and **0 High** defects remaining and `272 passed, 0 failed, 0 skipped` tests, the codebase satisfies the technical preconditions in `audit_output/phaseA_3_8/pilot_readiness.md` (with optional `pip install dnspython` if live domain MX checking is wanted during the pilot). Per Phase A.3.9 instructions, **the 5-company pilot has NOT been started**.

