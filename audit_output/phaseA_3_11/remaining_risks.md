# Phase A.3.11 — Remaining Non-Blocking Risks & Pilot Readiness Note

With **A310-01** (2-lookup DNS rebinding TOCTOU), **A310-02** (React `useEffect` enrichment lifecycle cleanup race), and **A310-03** (compact-page historical funding signal leakage) all remediated and verified by both implementation tests and independent adversarial probes, **zero High-severity or blocking Medium-severity defects remain**.

---

## Remaining Low-Severity / Operational Notes (Non-Blocking for Controlled 5-Company Pilot)

| ID | Severity | Location | Summary & Optional Follow-Up |
| :---: | :---: | :--- | :--- |
| **A310-04** | **LOW** | `backend/security/url_validator.py::_build_decompressor` | Single-layer `gzip`/`x-gzip`/`deflate` use C-level `zlib.decompressobj(max_length=...)`; stacked `Content-Encoding` headers (e.g., `gzip, gzip`) or `br` fall through to `resp.aiter_bytes()`. Optionally reject multi-layer `Content-Encoding` headers containing commas in a future hardening pass. |
| **A310-05** | **LOW (Ops)** | Host Python venv (`contact_extractor.py::_default_mx_lookup_sync`) | `dnspython` is listed in `backend/requirements.txt` but not installed in the host venv. Handled safely and explicitly (`syntax_valid_mx_unchecked`, `mailbox_verified=False`). Optionally run `pip install dnspython` prior to the pilot if live domain MX validation is desired. |
| **A310-06** | **LOW** | `backend/intelligence/storage.py::query_companies_intelligence` | Queries `discovered_leads` assuming `DispatchTracker` initialized the DB (true in all runtime/API paths). Optionally guard with a table-existence check for standalone DB usage. |
| **UI-03 / UI-04** | **LOW** | `src/components/LeadIntelligencePanel.tsx` | Companies table requests `page: 1, page_size: 50` without pagination UI controls (sufficient for 5-company pilot; add pagination once company count exceeds 50). |
| **REG-API** | **INFO** | `backend/intelligence/legitimacy_checker.py` | Authoritative external corporate registry lookups (Companies House / Handelsregister / ABR) are not yet integrated; `registry_verified` remains strictly `False` and all website-extracted IDs carry the verbatim non-verification disclosure. |

---

## Pilot Stop Rule Confirmation
Per Phase A.3.11 instructions, **the controlled 5-company pilot has NOT been started**, no outreach has been performed, and no Git commit/push has been executed.

