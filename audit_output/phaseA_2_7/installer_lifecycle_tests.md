# Phase A.2.7 — Installer Security Lifecycle Scenarios Analysis

**Project:** AgentDesk  
**Phase:** A.2.7 — Installer Security & Final Independent Verification  
**Audit Date:** 2026-11-30  
**Methodology:** Design analysis & isolated behavioral verification. Per mandatory safety boundaries, no live elevated installation, uninstallation, firewall mutation, or machine reboot was performed.

---

## 1. Evaluation of All 14 Security Lifecycle Scenarios

| # | Lifecycle Scenario | Evaluation Method | Current / A.2.6 Template Behavior | Security Risk & Verdict |
| :---: | :--- | :--- | :--- | :--- |
| **1** | **Fresh installation** | Design Analysis | No MSI/NSIS installer exists (`tauri.conf.json: bundle.active = false`). In the A.2.6 template, if Playwright Chromium is not yet downloaded prior to running the script, line 85 prints a warning and exits `0` (silent success with zero firewall rules). | **HIGH RISK — FAIL** (Silent bypass of host firewall installation on fresh setup where Playwright browser downloads post-install). |
| **2** | **Reinstallation** | Design Analysis | A.2.6 lines 95–96 delete existing rules before creating new ones, opening a race window where Chromium is briefly unblocked. Re-running lacks transactional state checks. | **MEDIUM RISK — PARTIAL** (Not safely idempotent; temporary drop of protection during re-registration). |
| **3** | **Upgrade** | Design Analysis | A.2.6 line 81 uses `Resolve-Path "$env:LOCALAPPDATA\ms-playwright\chromium-*\..." | Select-Object -First 1`. If an upgrade installs `chromium-1260` alongside `chromium-1248`, `-First 1` binds the rule to the old `chromium-1248` binary, leaving the active `chromium-1260` **completely unblocked**. | **HIGH RISK — FAIL** (Silent loss of firewall protection after Playwright upgrade). |
| **4** | **Downgrade** | Design Analysis | Conversely, if an older version is reinstalled while a newer version's directory remains, stale paths or mismatched rule targets persist without version reconciliation. | **MEDIUM RISK — FAIL** (No version/path reconciliation on downgrade). |
| **5** | **Interrupted installation** | Design Analysis | Missing `$ErrorActionPreference = 'Stop'` and no `try/catch` rollback. Interruption after IPv4 rule creation (line 106) and before IPv6 rule creation (line 123) leaves half-applied policy (IPv6 unblocked). | **MEDIUM RISK — FAIL** (Non-atomic; partial state left on disk/WFP store). |
| **6** | **Interrupted uninstallation** | Design Analysis | Uninstaller (`Remove-NetFirewallRule -Group "AgentDesk Security" -ErrorAction SilentlyContinue`) suppresses all errors. If aborted mid-run or run without elevation, orphaned firewall rules remain active silently. | **MEDIUM RISK — FAIL** (Silent failure with orphaned persistent rules). |
| **7** | **Application crash** | Runtime Inspection (`playwright_scraper.py`) | If FastAPI/AgentDesk crashes mid-crawl, `SecureEgressProxy` terminates with the Python process. Any lingering Chromium child process configured with `--proxy-server` immediately fails closed (`net::ERR_PROXY_CONNECTION_FAILED`). *Note:* If `async_playwright()` fails on `__aenter__` before entering inner `try`, `egress_proxy.stop()` at line 656 is skipped (proxy resource leak until process exit). | **LOW/MEDIUM RISK — PARTIAL** (Fail-closed browser verified; minor proxy cleanup bug at `playwright_scraper.py:392-404,654-658`). |
| **8** | **Proxy process crash** | Empirically Tested (A.2.5 / A.2.6 / A.2.7) | Stopping `SecureEgressProxy` mid-session causes Chromium navigation to immediately abort with `net::ERR_PROXY_CONNECTION_FAILED` with `0` direct fallback packets. | **VERIFIED — PASS** (Fail-closed behavior empirically confirmed). |
| **9** | **Windows reboot** | Design Analysis (Unverified Live) | Persistent Windows Firewall rules (`PersistentStore`) survive reboots. On reboot, AgentDesk backend starts fresh, loads or validates `storage/.session_token`, and binds a new ephemeral `SecureEgressProxy` port. Any orphaned firewall rules also persist across reboots indefinitely. | **UNVERIFIED LIVE — MEDIUM** (Static vs ephemeral port mismatch between A.2.6 design `58399` and runtime `port=0`). |
| **10** | **Multiple Windows users** | Design Analysis | A.2.6 line 76 uses `$env:LOCALAPPDATA\ms-playwright\...`. Each Windows user has a separate `%LOCALAPPDATA%` path. One rule only covers one user's `chrome.exe`; other users' Chromium binaries have zero firewall coverage. | **HIGH RISK — FAIL** (Single-path per-user design breaks under multi-user Windows). |
| **11** | **Standard-user installation** | Empirically Verified Privilege Check | Standard user (`DESKTOP-BP78RO7\azize`, `IsInRole(Administrator) = False`) receives `Access is denied.` (Win32 Error 5) when calling `New-NetFirewallRule`. Standard users can install/run app-level proxy isolation, **cannot** install host firewall rules. | **DOCUMENTED LIMITATION** (Expected Windows security boundary; installer must degrade explicitly or require admin). |
| **12** | **Administrator-assisted installation** | Design Analysis | When an admin elevates the installer via UAC Over-the-Shoulder for a standard user, `$env:LOCALAPPDATA` resolves to the **Administrator's** profile (`C:\Users\Admin\AppData\Local`), NOT the standard user's profile — causing rule registration to miss the standard user's Chromium binary completely. | **HIGH RISK — FAIL** (Classic UAC elevation context bug). |
| **13** | **Uninstall after firewall configuration** | Design Analysis | A.2.6 rollback script runs `Remove-NetFirewallRule -Group "AgentDesk Security" -ErrorAction SilentlyContinue`. Requires admin rights; does not verify zero remaining rules; does not guard against unprivileged silent no-op. | **MEDIUM RISK — PARTIAL** (Scoped safely to group, but lacks elevation guard and post-verification). |
| **14** | **Stale or orphaned firewall rules** | Design Analysis | Zero startup health check or installer audit exists to detect `AgentDesk_*` firewall rules pointing to deleted/upgraded `chrome.exe` paths or leftover rules after manual directory deletion. | **MEDIUM RISK — FAIL** (No stale-rule detection mechanism). |

---

## 2. Lifecycle Audit Summary

- **Runtime Application-Level Resilience (Scenarios 7–8):** Strong — proxy crash and browser isolation fail closed cleanly, with one minor cleanup ordering defect in `playwright_scraper.py:392-404`.
- **Installer & Host-Level Lifecycle (Scenarios 1–6, 9–14):** **Not production-ready.** The Phase A.2.6 script template fails 9 of 12 installer/host lifecycle scenarios due to per-user `%LOCALAPPDATA%` path assumptions, wildcard `-First 1` upgrade blindness, non-atomic error handling, and silent failure modes.

