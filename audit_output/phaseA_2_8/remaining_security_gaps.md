# Phase A.2.8 — Remaining Security Gaps

**Project:** AgentDesk  
**Phase:** A.2.8 — Pre-A.3 Critical Hygiene Remediation  
**Date:** 2026-11-30

---

## 1. Closed in Phase A.2.8

- **CLOSED (`GAP-27-05`):** Production SQLite write leak in `_persist_draft()` (`backend/main.py`) + hard `conftest.py` production DB write block during tests.
- **CLOSED (`GAP-27-10`):** Import-time `WindowsSelectorEventLoopPolicy` mutation in `backend/main.py` — unified suite now achieves `229/229 passed`.
- **CLOSED (`GAP-27-08`):** `SecureEgressProxy` lifecycle leak on `async_playwright()` entry failure + hung-client shutdown hardening in `egress_proxy.py`.
- **CLOSED (`GAP-27-02`):** Removed `--no-sandbox` from Playwright Chromium launch arguments; native Windows Chromium sandbox restored.
- **CLOSED (`GAP-27-11`):** Removed unused `import urllib.request` from `playwright_scraper.py`.
- **CLOSED (Partial `GAP-27-07`):** Added OWASP security response headers middleware to FastAPI (`backend/main.py`).

---

## 2. Remaining Open Gaps (Deferred to Packaging / Future Phases)

| Gap ID | Severity | Area | Summary | Planned Target |
| :--- | :---: | :--- | :--- | :--- |
| **GAP-28-01** | **HIGH** | Host OS / Installer | Kernel-level Windows Firewall / WFP outbound enforcement not yet packaged (`tauri.conf.json: bundle.active = false`) or verified in an elevated test VM. Installer must relocate Chromium to admin-owned read-only `Program Files` and fix A.2.6 script range/upgrade/rollback defects. | Pre-Release / Installer Packaging |
| **GAP-28-02** | **MEDIUM** | Frontend / Tauri CSP | `src-tauri/tauri.conf.json` has `"csp": null`. Requires bundling local fonts (`Plus Jakarta Sans`, `JetBrains Mono`) and migrating inline `style={{}}` in 7 React components before enabling a strict, non-`'unsafe-inline'` CSP. | Phase A.3 / UI Hardening |
| **GAP-28-03** | **MEDIUM** | Data at Rest / Multi-User | `storage/dispatches.db` is plaintext SQLite relative to repo root. Needs `%LOCALAPPDATA%\AgentDesk` migration for packaged installs and optional encryption at rest (SQLCipher) for enterprise deployments. | Pre-Release / Enterprise |
| **GAP-28-04** | **LOW** | Production Cleanup (Approval Pending) | `draft_records` contains 376 historical synthetic pytest rows (including 36 from A.2.6/A.2.7). Cleanup SQL is drafted in `production_database_contamination_analysis.md` awaiting explicit user approval. | Upon User Approval |
| **GAP-28-05** | **LOW** | Dev Launchers | `start-backend.ps1` and `backend/start-backend.ps1` are dev launchers using `--reload`; packaged distribution needs a dedicated production sidecar entrypoint. | Pre-Release / Installer Packaging |

