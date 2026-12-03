# Phase A.3.11 — DNS Rebinding Adversarial & Regression Test Results

## 1. Implementation Regression Tests (`backend/tests/test_phase_a3_11_remediation.py`)

| Required Test Scenario | Async (`safe_fetch_get`) | Sync (`safe_fetch_get_sync`) | Observed Proof |
| :--- | :---: | :---: | :--- |
| **1. First DNS public, second DNS loopback (`127.0.0.1`)** | **PASS** | **PASS** | Single hop: `dns_calls == 1` (second lookup NEVER occurred), pinned strictly to `93.184.216.34`. Redirect hop 2 returning `127.0.0.1`: failed with `SSRFSecurityError`, `127.0.0.1` never pinned. |
| **2. First DNS public, second DNS metadata (`169.254.169.254`)** | **PASS** | **PASS** | Single hop: `dns_calls == 1` (second lookup NEVER occurred), pinned strictly to `93.184.216.34`. Redirect hop 2 returning `169.254.169.254`: failed with `SSRFSecurityError`, metadata IP never pinned. |
| **3. IPv4 & IPv6 prohibited addresses + empty/error DNS fail closed** | **PASS** | **PASS** | `127.0.0.1`, `169.254.169.254`, `10.0.0.1`, `::1`, `fe80::1`, `::ffff:127.0.0.1`, empty DNS `[]`, and `OSError` DNS failures all raise `SSRFSecurityError`. Direct `create_pinned_transport` / `create_pinned_sync_transport` refuse all prohibited IPs. |
| **4. Valid public IPv4 & IPv6 pinned without second lookup** | **PASS** | **PASS** | `93.184.216.34` and `2606:4700:4700::1111` validated and pinned in `1` lookup (`dns_calls == 1`). |
| **5. Redirect to prohibited address blocked** | **PASS** | **PASS** | Blocked with `SSRFSecurityError` before creating transport for hop 2. |
| **6. Host header and TLS hostname preserved** | **PASS** | **PASS** | `request.url.host == "public-rebind.example"` / `"sync-rebind.example"`, `verify=True`, backend `pinned_ip == "93.184.216.34"`. |
| **7. Async & sync behavioral parity** | **PASS** | **PASS** | Both enforce identical single-lookup pinning, fail-closed DNS, redirect validation, and streaming caps. |

---

## 2. Independent Reproduction Proof (Unmodified `a310_independent_probe.py`)

Re-executed the unmodified Phase A.3.10 independent adversarial probe script (`a310_independent_probe.py` Tests `A` & `A2`):
- **Before Phase A.3.11:**
  - Async: `dns_calls = 2`, `pinned_ips_captured = ["127.0.0.1"]` (**VULNERABLE**)
  - Sync: `dns_calls = 2`, `pinned_ips_captured = ["169.254.169.254"]` (**VULNERABLE**)
- **After Phase A.3.11:**
  - Async: `dns_calls = 1`, `pinned_ips_captured = ["93.184.216.34"]` (**FIXED — second lookup never occurred; private IP never pinned**)
  - Sync: `dns_calls = 1`, `pinned_ips_captured = ["93.184.216.34"]` (**FIXED — second lookup never occurred; metadata IP never pinned**)
- **Existing SSRF Suite (`backend/tests/test_ssrf_protection.py`):** All `59` existing tests pass untouched.

