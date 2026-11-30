# Phase A.2.7 — Regression Test Results

**Project:** AgentDesk  
**Phase:** A.2.7 — Installer Security & Final Independent Verification  
**Audit Date:** 2026-11-30  
**Environment:** Windows 11 x64 (`win32`), Python `3.13.5`, `pytest 9.1.1`, `anyio 4.15.1`, Node/Vite `6.4.4`, Rust/Cargo

---

## 1. Exact Test Suite Summary (Do Not Claim All Pass)

> [!WARNING]
> **Full Backend Suite Outcome:** Out of **221 collected tests**, **219 passed**, **2 failed**, and **0 skipped** in unified execution (`exit code 1`). All 13 egress proxy tests pass (`13 passed, 0 failed`) when executed standalone before `backend.main` mutates the Windows asyncio event loop policy.

| Metric | Unified Full Suite (`pytest backend/tests`) | Standalone Egress Run | Combined Security Suites (4 files) |
| :--- | :---: | :---: | :---: |
| **Total Collected** | **221** | 13 | 117 |
| **Passed** | **219** | 13 | 115 |
| **Failed** | **2** | 0 | 2 |
| **Skipped** | **0** | 0 | 0 |
| **Warnings** | 1 (`StarletteDeprecationWarning`) | 1 | 1 |
| **Exit Code** | `1` | `0` | `1` |
| **Duration** | `27.07s` | `4.48s` | `3.33s` |

---

## 2. Exact Per-File Test Inventory (`pytest backend/tests --collect-only -q`)

| Test Module | Collected | Unified Result | Standalone Result | Notes |
| :--- | :---: | :---: | :---: | :--- |
| `backend/tests/test_authentication.py` | 31 | 31 passed | 31 passed | Bearer token, 401 enforcement, ACL hardening |
| `backend/tests/test_ssrf_protection.py` | 59 | 59 passed | 59 passed | IPv4/IPv6 SSRF, alternate IPs, DNS rebinding, pinned HTTPX |
| `backend/tests/test_playwright_provider.py` | 14 | 14 passed | 14 passed | HTML extraction, robots.txt, SelectorLoop diagnostic |
| `backend/tests/test_playwright_egress.py` | 13 | **11 passed, 2 failed** | **13 passed** | 2 Playwright browser subprocess tests fail after `backend.main` import |
| `backend/tests/test_lead_discovery.py` | 25 | 25 passed | — | Discovery planning, providers, deduplication |
| `backend/tests/test_lead_quality.py` | 10 | 10 passed | — | Industry classification, phone/email validation, offline fixtures |
| `backend/tests/test_lead_transfer_workflow.py` | 13 | 13 passed | — | Lead-to-outreach draft transfer workflow |
| `backend/tests/test_live_solar_discovery.py` | 5 | 5 passed | — | Solar discovery pipeline fixtures |
| `backend/tests/test_outreach.py` | 29 | 29 passed | — | Outreach drafting, approval gates, safety controls |
| `backend/tests/test_outreach_history.py` | 12 | 12 passed | — | Audit history, export, redaction *(note: triggers `_persist_draft` DB leak)* |
| `backend/tests/test_research_api.py` | 10 | 10 passed | — | Research API endpoints |
| **TOTAL** | **221** | **219 passed, 2 failed, 0 skipped** | — | — |

---

## 3. Exact Failing Tests in Unified Execution

1. `backend/tests/test_playwright_egress.py::test_browser_fails_closed_when_proxy_unavailable[asyncio]`  
   - Exception: `NotImplementedError` in `asyncio/base_events.py:539` (`_make_subprocess_transport`) caused by `backend/main.py:14-19` switching global policy to `WindowsSelectorEventLoopPolicy`.
2. `backend/tests/test_playwright_egress.py::test_browser_loopback_and_metadata_blocked_by_proxy[asyncio]`  
   - Exception: `NotImplementedError` in `asyncio/base_events.py:539` (`_make_subprocess_transport`), identical root cause.

*(Full forensic trace documented in `test_harness_root_cause.md`.)*

---

## 4. Build & Compilation Verification

### 4.1 Frontend Build (`npm run build`)
- **Command:** `npm run build` (`tsc && vite build`)
- **Exit Code:** `0`
- **Output:**
  ```
  vite v6.4.4 building for production...
  ✓ 40 modules transformed.
  dist/index.html                   0.73 kB │ gzip:  0.41 kB
  dist/assets/index-CBUL0mRH.css   20.51 kB │ gzip:  4.38 kB
  dist/assets/core-BUhCcD2K.js      2.70 kB │ gzip:  1.11 kB
  dist/assets/index-DYi4MXCM.js   319.80 kB │ gzip: 83.71 kB
  ✓ built in 1.41s
  ```
- **Result:** **PASS**

### 4.2 Tauri Rust Core (`cargo check`)
- **Command:** `cargo check --manifest-path src-tauri/Cargo.toml`
- **Exit Code:** `0`
- **Output:** `Finished 'dev' profile [unoptimized + debuginfo] target(s) in 20.22s`
- **Result:** **PASS**

