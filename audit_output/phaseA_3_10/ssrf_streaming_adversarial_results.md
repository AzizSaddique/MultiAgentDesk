# Phase A.3.10 — Adversarial SSRF, Streaming & Proxy Security Results

**Verification Script:** Isolated adversarial suite (`a310_independent_probe.py`) + `backend/tests/test_ssrf_protection.py` + `backend/tests/test_playwright_egress.py` + `backend/tests/test_lead_intelligence_remediation.py`.

---

## 1. Confirmed High-Severity Security Finding Discovered in Phase A.3.10

### FINDING A310-01 (HIGH) — 2-Lookup DNS Rebinding TOCTOU in `safe_fetch_get` & `safe_fetch_get_sync`
- **Files & Functions:**
  - `backend/security/url_validator.py::safe_fetch_get` (lines 639, 660–664)
  - `backend/security/url_validator.py::safe_fetch_get_sync` (lines 721, 742–746)
- **Root Cause:**
  1. Line 639 calls `validate_outbound_url(url, custom_dns_resolver=custom_dns_resolver)`, which resolves DNS (Lookup #1), checks every IP against `is_prohibited_ip()`, and returns `(True, current_url, "")` — **discarding the validated IP addresses**.
  2. Inside the `while True` loop at line 660, `safe_fetch_get()` calls `resolve_domain_ips(canonical_host, custom_resolver=custom_dns_resolver)` a **second time** (Lookup #2) and immediately passes `pinned_ip = str(resolved_ips[0])` to `create_pinned_transport(pinned_ip=pinned_ip, verify=True)` **without re-validating `resolved_ips` against `is_prohibited_ip()`**.
  3. Identical bug exists in `safe_fetch_get_sync()` at lines 721 and 742–746.
- **Empirical Reproduction Proof (`a310_independent_probe.py` Tests A & A2):**
  - Supplied a 2-lookup DNS rebinding resolver returning `[93.184.216.34]` on call #1 and `[127.0.0.1]` (async) / `[169.254.169.254]` (sync) on call #2.
  - **Actual Observed Result (Async):** `status = "VULNERABLE_TOCTOU_PINNED_PRIVATE_IP"`, `dns_calls = 2`, `pinned_ips_captured = ["127.0.0.1"]`.
  - **Actual Observed Result (Sync):** `status = "VULNERABLE_TOCTOU_SYNC_PINNED_METADATA_IP"`, `dns_calls = 2`, `pinned_ips_captured = ["169.254.169.254"]`.
- **Recommended Fix:** Resolve DNS **once per hop** via a unified helper (e.g., `validate_and_resolve_outbound_url()` returning `(is_valid, sanitized_url, validated_ips, err_msg)`) and pin directly to `str(validated_ips[0])` (and additionally assert `not is_prohibited_ip(pinned_ip)[0]` right before `create_pinned_transport()` as defense-in-depth). Add a 2-lookup DNS rebinding regression test for both `safe_fetch_get` and `safe_fetch_get_sync`.

---

## 2. Adversarial Security Matrix (All Independent Probes Executed)

| Adversarial Test Case | Target | Observed Result | Status |
| :--- | :--- | :--- | :---: |
| **2-Lookup DNS Rebinding (Async)** | `safe_fetch_get` (`93.184.216.34` -> `127.0.0.1`) | Pinned `127.0.0.1`! | **FAIL (A310-01)** |
| **2-Lookup DNS Rebinding (Sync)** | `safe_fetch_get_sync` (`93.184.216.34` -> `169.254.169.254`) | Pinned `169.254.169.254`! | **FAIL (A310-01)** |
| **IPv4 Loopback / Metadata / RFC1918** | `127.0.0.1`, `169.254.169.254`, `10.0.0.1`, `172.16.0.5`, `192.168.1.1` | All blocked (`SSRFSecurityError`), `0` DB rows | **PASS** |
| **IPv6 Loopback, Link-Local, IPv4-Mapped** | `[::1]`, `[fe80::1]`, `[::ffff:127.0.0.1]` | All blocked (`SSRFSecurityError`), `0` DB rows | **PASS** |
| **Alternate IP & Percent-Encoded Host** | `2130706433`, `0x7f000001`, `127.1`, `%31%32%37%2e%30%2e%30%2e%31` | All blocked (`SSRFSecurityError`), `0` DB rows | **PASS** |
| **Hostile Schemes, Creds, Ports, `.local`** | `file://`, `javascript:`, `data:`, `user:pass@`, `:8443`, `intranet.local`, whitespace | All blocked (`SSRFSecurityError`), `0` DB rows | **PASS** |
| **Redirect Chain (6 Hops > max 5)** | `https://chain.example/0 -> /1 -> ... -> /6` | Raised `SSRFRedirectError` | **PASS** |
| **Redirect to Private Metadata IP** | `302 -> http://169.254.169.254/latest/meta-data/` | Raised `SSRFSecurityError`, `0` DB rows | **PASS** |
| **Oversized Uncompressed Stream (Missing CL)** | 50 KB chunked vs 4 KB cap | `ResponseSizeLimitError`, aborted early, `closed=True` | **PASS** |
| **Misleading Small `Content-Length`** | `Content-Length: 50` streaming 40 KB vs 4 KB cap | `ResponseSizeLimitError`, `yielded <= 4`, `closed=True` | **PASS** |
| **Negative `Content-Length: -100`** | 20 KB stream vs 4 KB cap | `ResponseSizeLimitError`, `yielded=3`, `closed=True` | **PASS** |
| **Honest Oversized `Content-Length`** | `Content-Length: 99999999` vs 4 KB cap | `ResponseSizeLimitError`, `yielded=0`, `closed=True` | **PASS** |
| **Gzip Bomb (200 KB -> `< 1 KB` wire)** | `Content-Encoding: gzip`, 8 KB cap | `ResponseSizeLimitError`, `closed=True` | **PASS** |
| **Deflate Bomb (200 KB compressed)** | `Content-Encoding: deflate`, 8 KB cap | `ResponseSizeLimitError`, `closed=True` | **PASS** |
| **Mid-Stream `ReadTimeout`** | Exception on chunk 1 | `ReadTimeout` propagated, `closed=True` | **PASS** |
| **Mid-Stream `asyncio.CancelledError`** | Cancelled while streaming | `CancelledError` propagated, `closed=True` | **PASS** |
| **`SecureEgressProxy` Auth, SSRF & Fail-Closed** | Local proxy unauth / `169.254.169.254` / post-stop | Unauth `407`, metadata `403`, post-stop `FAIL_CLOSED:ConnectTimeout` | **PASS** |

---

## 3. Minor Hardening Note (FINDING A310-04 — LOW)
- **File & Function:** `backend/security/url_validator.py::_build_decompressor` (lines 83–95)
- **Observation:** Stacked/chained `Content-Encoding` headers (e.g., `gzip, gzip`) or `br` fall through to `mode == "httpx"` (`resp.aiter_bytes()`), which enforces `max_bytes` after each httpx-decoded chunk rather than C-level `max_length`.
- **Recommendation:** Reject multi-layer `Content-Encoding` headers containing commas (`"," in enc`) with `ResponseSizeLimitError` or decode layer-by-layer with bounded `max_length`.

