# Phase A.2.7 — Phase A.3 Readiness Assessment

**Project:** AgentDesk  
**Phase:** A.2.7 — Installer Security & Final Independent Verification  
**Audit Date:** 2026-11-30

---

## 1. Readiness Decision

### **SAFE TO BEGIN PHASE A.3 (APPLICATION DEVELOPMENT) — CONDITIONALLY**
### **NOT READY FOR PRODUCTION WINDOWS INSTALLER RELEASE**

---

## 2. Rationale

### Why Phase A.3 Application Development Can Proceed
The core application-level security foundation established across Phases A.2 – A.2.6 is independently verified and strong:
- All API routes enforce timing-safe Bearer token authentication (`31/31` passing) with NTFS ACL-hardened token storage (`storage/.session_token`).
- Outbound HTTP/HTTPS requests use canonicalized URL validation, multi-record DNS rebinding rejection, and socket-pinned HTTPX transports (`59/59` passing).
- Playwright scraping enforces authenticated loopback `SecureEgressProxy` isolation, dual-stack IPv4/IPv6 filtering, safe `robots.txt` retrieval, and fail-closed behavior (`13/13` passing standalone).
- Core production database tables (`149` leads, `6` jobs, `0` dispatched records, `integrity_check = ok`, historical FK rows 124–125) and Phase 6.3 staging boundaries remain intact.
- Frontend (`npm run build`) and Rust/Tauri (`cargo check`) compile cleanly with zero errors.

### Mandatory Pre-A.3 Hygiene Gate (2 Small Fixes Recommended Before Starting A.3 Feature Work)
Before running new Phase A.3 feature test suites against this workspace, two small, tightly scoped hygiene fixes should be explicitly authorized and applied:
1. **Fix `_persist_draft()` Production DB Leak (`backend/main.py:108-125`):** Stop hardcoding `storage/dispatches.db` so pytest runs no longer append synthetic test drafts into production `draft_records`.
2. **Fix Import-Time Event Loop Side Effect (`backend/main.py:13-19` + `conftest.py`):** Restore clean `221/221 passed` unified `pytest backend/tests` execution without weakening or skipping any Playwright egress assertions.

*(Optionally bundle two trivial safety improvements in the same hygiene commit: wrap `egress_proxy` cleanup in `playwright_scraper.py:392-404` and remove unused `import urllib.request` at line 12.)*

### Release Gate (Deferred to Packaging / Pre-Release Phase — Must Complete Before Shipping Windows Installer)
Do **not** ship a Windows desktop installer or claim host-level kernel egress enforcement until all of the following are implemented and empirically verified inside an isolated elevated Windows test VM:
1. Package managed Chromium into an admin-owned, read-only directory (`C:\Program Files\AgentDesk\runtime\chromium\chrome.exe`) and migrate runtime storage (`dispatches.db`, `.session_token`) to per-user `%LOCALAPPDATA%\AgentDesk\`.
2. Replace the Phase A.2.6 PowerShell script template with a hardened, signed WiX/MSI installer custom action (paired with native MSI rollback) fixing:
   - IPv4 `0.0.0.0/8` & `127.0.0.0` range omissions and IPv6 `::/0` full block.
   - Multi-user/UAC elevation path handling, Authenticode/hash validation, upgrade reconciliation, and stale-rule cleanup.
3. Empirically prove kernel-level outbound packet drops (`WSAEACCES 10013`) in an isolated test VM and evaluate removing `--no-sandbox` in `playwright_scraper.py:397` + enabling strict CSP in `src-tauri/tauri.conf.json:26`.

---

## 3. Execution Boundary

In strict compliance with Phase A.2.7 instructions:
- **Zero production source code, database records, backups, firewall rules, or Git history were modified.**
- **Phase A.3 has NOT been started.**
- Execution is paused pending user review and authorization.

