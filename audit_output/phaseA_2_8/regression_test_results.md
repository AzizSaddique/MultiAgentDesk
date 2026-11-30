# Phase A.2.8 — Regression Test Results

**Project:** AgentDesk  
**Phase:** A.2.8 — Pre-A.3 Critical Hygiene Remediation  
**Date:** 2026-11-30  
**Environment:** Windows 11 x64 (`win32`), Python `3.13.5`, `pytest 9.1.1`, `anyio 4.15.1`, Vite `6.4.4`, Rust/Cargo  
**Database Mode During Tests:** 100% Isolated Temporary SQLite (`AGENTDESK_BLOCK_PROD_DB=1`)

---

## 1. Complete Verification Summary

| Verification Suite / Build | Command | Collected | Passed | Failed | Skipped | Duration | Exit Code |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Full Backend Test Suite** | `pytest backend/tests -q` | **229** | **229** | **0** | **0** | `29.89s` | **`0`** |
| **SSRF Protection Suite** | `pytest backend/tests/test_ssrf_protection.py -q` | 59 | 59 | 0 | 0 | `0.38s` | `0` |
| **Authentication Suite** | `pytest backend/tests/test_authentication.py -q` | 31 | 31 | 0 | 0 | `0.53s` | `0` |
| **Egress Proxy & Browser Suite** | `pytest backend/tests/test_playwright_egress.py -q` | 13 | 13 | 0 | 0 | `1.58s` | `0` |
| **Draft Persistence & A.2.8 Hygiene** | `pytest backend/tests/test_outreach_history.py backend/tests/test_hygiene_remediation.py -q` | 20 | 20 | 0 | 0 | `3.46s` | `0` |
| **Frontend Production Build** | `npm run build` (`tsc && vite build`) | — | 40 modules | 0 errors | — | `1.00s` | `0` |
| **Tauri Rust Core Check** | `cargo check --manifest-path src-tauri/Cargo.toml` | — | Clean | 0 errors | — | `1.15s` | `0` |

---

## 2. Test Inventory Breakdown (229 Total = 221 Original + 8 New A.2.8 Tests)

- **Original 221 Tests:** **221/221 PASSED (`100%`)** in unified single-command execution — zero skipped, zero weakened assertions.
- **New Phase A.2.8 Tests (`backend/tests/test_hygiene_remediation.py`):** **8/8 PASSED (`100%`)**:
  1. `test_production_db_direct_write_blocked_during_tests`
  2. `test_persist_draft_writes_only_to_isolated_db_not_production`
  3. `test_importing_backend_main_preserves_windows_proactor_policy`
  4. `test_proxy_closed_when_async_playwright_entry_fails[asyncio]`
  5. `test_proxy_closed_when_chromium_launch_fails[asyncio]`
  6. `test_proxy_closed_when_page_navigation_and_shutdown_fail[asyncio]`
  7. `test_proxy_stop_closes_active_hung_client_connections[asyncio]`
  8. `test_fastapi_owasp_security_headers_present`

---

## 3. Build Outputs

### Frontend (`npm run build`)
```
vite v6.4.4 building for production...
✓ 40 modules transformed.
dist/index.html                   0.73 kB │ gzip:  0.41 kB
dist/assets/index-CBUL0mRH.css   20.51 kB │ gzip:  4.38 kB
dist/assets/core-BUhCcD2K.js      2.70 kB │ gzip:  1.11 kB
dist/assets/index-DYi4MXCM.js   319.80 kB │ gzip: 83.71 kB
✓ built in 1.00s
```

### Tauri Rust (`cargo check --manifest-path src-tauri/Cargo.toml`)
```
    Finished `dev` profile [unoptimized + debuginfo] target(s) in 1.15s
```

