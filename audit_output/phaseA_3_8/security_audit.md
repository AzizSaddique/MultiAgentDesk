# Phase A.3.8 — Security Audit

**Audit Date:** 2026-11-30  
**Scope:** Authentication, SSRF, DNS rebinding, IPv6/alternate IPs, robots.txt, proxy/egress boundaries, resource limits, local file/DB isolation, CSV formula injection, and error leakage across Phase A.3.

---

## 1. Verified Security Controls (Confirmed by Code Inspection & Empirical Probes)

| Security Control | Status | Verification Evidence |
| :--- | :---: | :--- |
| **Bearer Token Authentication** | **PASS** | All 9 `/api/intelligence/*` routes sit behind `enforce_bearer_auth` (`backend/main.py:194-249`); unauthenticated requests return `401` with `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Cache-Control: no-store`. |
| **SSRF URL Validation & Connection Pinning** | **PASS** | `page_collector.py` delegates all HTTP fetches to `backend/security/url_validator.py::safe_fetch_get`, which enforces `canonicalize_host`, DNS pre-resolution, IPv4/IPv6/alternate-IP blocking, IP-pinned TCP connections, and per-hop redirect re-validation (max 5 redirects). |
| **Robots.txt Pinned Fetch** | **PASS** | `page_collector.py:68,113,138` calls `is_allowed_by_robots()`, which uses `safe_fetch_get_sync` (pinned sync transport, zero `urllib.request.urlopen`). |
| **Local File Scheme Protection** | **PASS** | Probe 11 submitted `file:///C:/Windows/win.ini` to `POST /api/intelligence/enrich`; rejected before any file or network read. |
| **CSV Formula Injection Escaping** | **PASS** | Probe 11 persisted `=CMD|' /C calc'!A0` in an isolated DB and called `GET /api/intelligence/export-csv`; output contained `'=CMD|...` (formula neutralized). |
| **No Auto-Outreach / Human Approval Gate** | **PASS** | Zero SMTP/Gmail dispatch calls in `backend/intelligence/`; `POST /api/discovery/transfer-outreach` always creates `status = "drafted"`. |

---

## 2. Confirmed Security & Hardening Findings

### FINDING SEC-01 (HIGH) — Missing Streaming Byte Cap in `safe_fetch_get` (Memory DoS Risk)
- **File & Function:** `backend/security/url_validator.py::safe_fetch_get` (lines 438–439) and `backend/intelligence/page_collector.py::_fetch_single_page` (lines 194–205).
- **Evidence:** `page_collector.py` defines `MAX_RESPONSE_BYTES = 2 * 1024 * 1024` (2 MB), **but** `safe_fetch_get()` invokes `resp = await client.get(current_url)` without streaming. A malicious or misconfigured target server serving a 500 MB binary/gzip bomb is downloaded **entirely into Python RAM** before `page_collector.py` slices `raw_content[:MAX_RESPONSE_BYTES]`.
- **Reproduction Method:** Inspect `url_validator.py:438-439`: `async with httpx.AsyncClient(...) as client: resp = await client.get(...)` has no `stream()` chunk loop or `Content-Length` pre-check.
- **Recommended Remediation:** Add an optional `max_bytes: int = 2 * 1024 * 1024` parameter to `safe_fetch_get()` using `async with client.stream("GET", current_url)` that aborts immediately if `Content-Length > max_bytes` or accumulated `aiter_bytes()` exceeds `max_bytes`, and reject non-HTML/XML `Content-Type` responses (e.g., `application/octet-stream`, `video/*`).

### FINDING SEC-02 (HIGH) — SSRF-Blocked Targets Pollute `companies` Table in SQLite
- **File & Function:** `backend/intelligence/service.py::LeadIntelligenceService.enrich_target` (lines 80–115).
- **Evidence:** When `collect_company_pages()` blocks an SSRF destination (`collection.ssrf_blocked == True`), `enrich_target()` continues to `resolve_or_create_company(conn, website_url=...)` and `persist_intelligence_bundle()`.
- **Reproduction Method:** Probe 6 called `svc.enrich_target(website_url="http://169.254.169.254/latest/meta-data/", db_path=_tmp_db)`. SQLite inspection confirmed row `('comp-c3544ca7d5f7', '169.254.169.254', 'unreachable')` was permanently inserted into `companies`!
- **Recommended Remediation:** Short-circuit immediately when `collection.ssrf_blocked` is `True` (raise `SSRFSecurityError` or return a non-persisted error result in `enrich_batch` with HTTP 400/422 on single-target validation) so blocked internal IPs/hostnames NEVER enter the `companies` table.

### FINDING SEC-03 (MEDIUM) — Raw Exception Strings Surfaced in `enrich_batch` Error Responses
- **File & Function:** `backend/intelligence/service.py::LeadIntelligenceService.enrich_batch` (line 251) and `backend/main.py::resolve_intelligence_duplicate` (line 1331).
- **Evidence:** `errors.append({"target": ..., "error": str(exc)[:180]})` returns raw Python exception strings directly to API callers. On unexpected OS, SQLite, or TLS errors, `str(exc)` can leak local filesystem paths or internal schema names.
- **Reproduction Method:** Probe 11 (`file:///C:/Windows/win.ini`) returned internal ValueError text `"Cannot resolve company identity without a valid domain: ..."`; Probe 12 would surface raw `"database is locked"` / SQLite details.
- **Recommended Remediation:** Map expected domain/validation/SSRF errors to clean, sanitized user-facing error codes/messages, log full details server-side via `sanitize_log_message()`, and return a generic `"Enrichment failed due to an internal error"` for unexpected exceptions.

### FINDING SEC-04 (MEDIUM) — `page_collector` Does Not Route Through `SecureEgressProxy` (And `use_playwright_fallback` Is Unwired)
- **File & Function:** `backend/intelligence/page_collector.py`, `backend/intelligence/models.py:210`.
- **Evidence:** `page_collector.py` exclusively uses HTTPX `safe_fetch_get` (which IS connection-pinned and SSRF-safe at the Python socket layer, so it cannot bypass SSRF guards). However, `use_playwright_fallback` is advertised in `IntelligenceEnrichRequest` without any implementation, so callers cannot inspect JS-rendered sites through `PlaywrightResearchProvider` + `SecureEgressProxy`.
- **Recommended Remediation:** Document clearly that static HTTP collection uses pinned `safe_fetch_get` (equivalent SSRF/DNS-rebinding guarantees for non-browser fetches), remove the unwired `use_playwright_fallback` field until implemented, and ensure any future Playwright fallback launches strictly through `SecureEgressProxy`.

### FINDING SEC-05 (LOW) — `export_intelligence_csv` Caps Export at 100 Companies Silently
- **File & Function:** `backend/intelligence/storage.py::export_intelligence_csv` (line 320).
- **Evidence:** Calls `query_companies_intelligence(conn, page=1, page_size=100)` — any database with `> 100` companies silently truncates exports at 100 rows.
- **Recommended Remediation:** Stream all matching rows (or paginate internally) when exporting CSV, and reject invalid/oversized `company_ids` query strings cleanly.

