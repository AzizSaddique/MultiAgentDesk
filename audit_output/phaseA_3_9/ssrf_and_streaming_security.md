# Phase A.3.9 — SSRF Zero-Write & Streaming Response Security Report

**Affected Modules:**
- `backend/security/url_validator.py`
- `backend/intelligence/page_collector.py`
- `backend/intelligence/service.py`

---

## 1. SSRF Zero-Database-Write Invariant (Phase 2A)

### Root Cause Previously Found (SEC-02)
1. `service.py::enrich_target()` did not abort when `collection.ssrf_blocked` was `True`, continuing into `resolve_or_create_company()` and persisting blocked IPs (e.g., `169.254.169.254`) into `companies`.
2. `page_collector.py::_fetch_single_page()` swallowed `SSRFSecurityError` on homepage redirects, leaving `collection.ssrf_blocked = False`.

### Implemented Fix
- `service.py::_normalize_target_url()` validates scheme (`http`/`https` only) and non-empty URL before any collection or DB call.
- `page_collector.py::collect_company_pages()` passes `raise_on_ssrf=True` for the homepage fetch so redirect-based SSRF blocks and DNS rebinding blocks propagate immediately into `result.ssrf_blocked = True` and `result.ssrf_reason`.
- `service.py::enrich_target()` checks `if collection.ssrf_blocked: raise SSRFSecurityError(...)` **before opening any SQLite connection**, guaranteeing zero writes to `companies`, `company_aliases`, `lead_evidence`, `website_snapshots`, `tech_stack_detections`, `company_contacts`, `lead_signals`, `lead_intelligence_scores`, and `lead_intelligence_reports`.
- `service.py::enrich_batch()` catches `SSRFSecurityError` and returns a sanitized rejection payload without leaking internal paths or stack traces.

### Adversarial Vectors Verified (All 0 DB Writes)
- Loopback IPv4: `http://127.0.0.1/admin`
- Cloud metadata: `http://169.254.169.254/latest/meta-data/`
- RFC1918 IPv4: `10.0.0.1`, `172.16.0.5`, `192.168.1.1`
- IPv6 loopback & link-local: `http://[::1]/loopback`, `http://[fe80::1]/link-local`
- Alternate IP notations: `http://2130706433/`, `http://0x7f000001/`, `http://127.1/`
- Local file scheme: `file:///C:/Windows/win.ini`
- 302 redirect from public host to `http://169.254.169.254/latest/meta-data/`
- Multi-record DNS rebinding resolving public + private IP (`93.184.216.34` + `10.0.0.1`)

---

## 2. Streaming Response Limits & Stream Closure (Phase 2B)

### Root Cause Previously Found (SEC-01)
`safe_fetch_get()` and `safe_fetch_get_sync()` called non-streaming `client.get()`, buffering arbitrarily large or gzip-compressed responses in RAM before `page_collector.py` sliced `MAX_RESPONSE_BYTES`.

### Implemented Fix
- Added `ResponseSizeLimitError` and `DEFAULT_MAX_RESPONSE_BYTES = 2 * 1024 * 1024` in `backend/security/url_validator.py`.
- Refactored both `safe_fetch_get` and `safe_fetch_get_sync` to use `client.stream("GET", ...)` with explicit `max_bytes` and `max_compressed_bytes` caps while preserving pinned-IP transports (`PinnedAsyncNetworkBackend` / `PinnedSyncNetworkBackend`), TLS verification (`verify=True`), and per-hop redirect validation.
- **Pre-download `Content-Length` rejection:** Oversized valid `Content-Length` aborts immediately with `0` body chunks read.
- **Unbuffered wire streaming (`resp.aiter_raw()` / `resp.iter_raw()`):** Immediately aborts when raw wire bytes exceed `max_compressed_bytes`, even when `Content-Length` is missing or misleadingly small.
- **C-level bounded decompression:** Uses `zlib.decompressobj(...).decompress(chunk, max_length=remaining + 1)` and `flush(remaining + 1)` for `gzip`/`x-gzip`/`deflate` so gzip bombs cannot allocate unbounded RAM during decompression.
- **Guaranteed stream closure:** `try ... finally: await resp.aclose()` (and `resp.close()` for sync) executes on success, `ResponseSizeLimitError`, `SSRFSecurityError`, timeout, and `asyncio.CancelledError`.
- `page_collector.py::_fetch_single_page()` passes `max_bytes=MAX_RESPONSE_BYTES`, rejects binary/non-text `Content-Type` (`application/octet-stream`, `video/*`, `image/*`, `audio/*`, `application/pdf`, `application/zip`), and records clean `response_too_large` diagnostics.

