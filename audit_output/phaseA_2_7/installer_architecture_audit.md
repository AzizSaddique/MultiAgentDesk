# Phase A.2.7 — Installer Architecture Audit

**Project:** AgentDesk  
**Target Path:** `C:\Users\azize\source\AgentDesk`  
**Phase:** A.2.7 — Installer Security & Final Independent Verification  
**Audit Date:** 2026-11-30

---

## 1. Inventory of Installer & Packaging Artifacts

An exhaustive scan of the repository (`*.ps1`, `*.wxs`, `*.wix`, `*.nsi`, `*.nsis`, `src-tauri/`) established the exact state of installation and packaging artifacts:

| Artifact Category | Files Found in Repository | Status |
| :--- | :--- | :--- |
| **WiX / MSI Config (`*.wxs`, `*.wix`)** | None (`0` files) | **Absent** |
| **NSIS Config (`*.nsi`, `*.nsis`)** | None (`0` files) | **Absent** |
| **Executable Installer / Uninstaller `.ps1`** | None (`0` files) | **Absent** (Design template only in `audit_output/phaseA_2_6/host_level_enforcement_implementation.md:64-150`) |
| **Tauri Config** | `src-tauri/tauri.conf.json` | Present — `"bundle": { "active": false, "targets": "all" }`, `"security": { "csp": null }` |
| **Tauri Capabilities** | `src-tauri/capabilities/default.json` | Present — `core:default`, `opener:default` |
| **Tauri Rust Entry** | `src-tauri/src/lib.rs` | Present — exposes `get_agentdesk_status` and `get_session_token` |
| **Development Launchers** | `start-backend.ps1`, `backend/start-backend.ps1` | Present — launches `uvicorn ... --reload --loop none`; loads `.env` |
| **Browser Binary Path** | `C:\Users\azize\AppData\Local\ms-playwright\chromium-1248\chrome-win64\chrome.exe` | Per-user Playwright install; user-writable (`DESKTOP-BP78RO7\azize:(I)(F)`) |

**Primary Architectural Conclusion:** AgentDesk does **not** yet possess a production Windows installer, uninstaller, or lifecycle hook implementation. The only installer/rollback scripts are unexecuted markdown templates in Phase A.2.6.

---

## 2. Independent Audit of Proposed Phase A.2.6 Installer & Rollback Scripts

The proposed scripts in `audit_output/phaseA_2_6/host_level_enforcement_implementation.md` (lines 64–150) were audited against all 13 Phase A.2.7 verification criteria:

| # | Audit Criterion | Assessment | Specific Evidence & Findings |
| :---: | :--- | :---: | :--- |
| 1 | **Least-privilege behavior** | **PARTIAL / DEFECT** | Runtime proxy operates at Medium Integrity (good). However, installer script runs elevated yet targets `$env:LOCALAPPDATA` (user-writable profile folder) instead of an admin-protected read-only install directory. |
| 2 | **Executable identity & path validation** | **FAIL** | Line 81 resolves a wildcard (`chromium-*`) with `Resolve-Path` and `Test-Path` only. Performs zero Authenticode signature verification, zero SHA-256 hash check, zero canonical path prefix validation, and zero reparse-point/symlink checks. |
| 3 | **Safe PowerShell argument quoting** | **PARTIAL** | Parameters are typed (`[string]`, `[int]`) and passed to cmdlets (avoiding `Invoke-Expression`). However, `-Path $ChromiumPath` accepts wildcard/glob characters, and no `[ValidateScript()]` / `[ValidateRange(1024, 65535)]` constraints are enforced. |
| 4 | **Protection against path manipulation** | **FAIL** | An untrusted `$ChromiumPath` containing `..\`, UNC paths (`\\attacker\share\chrome.exe`), or junction points inside user-writable `%LOCALAPPDATA%` is accepted without canonicalization or root-directory anchoring. |
| 5 | **Idempotent installation & uninstallation** | **FAIL** | Lines 95–96 delete existing rules before adding new ones (`Remove-NetFirewallRule` then `New-NetFirewallRule`), creating a brief unprotected gap on every reinstall. Uninstall script (`Remove-NetFirewallRule -Group "AgentDesk Security"`) silently ignores errors (`-ErrorAction SilentlyContinue`) and returns exit code `0` even if unprivileged and zero rules were removed. |
| 6 | **Handling of partial installation failures** | **FAIL** | Missing `$ErrorActionPreference = 'Stop'` and missing `try/catch`. If IPv4 rule creation succeeds (line 106) and IPv6 rule creation fails (line 123), the script leaves half-applied firewall state with no error propagation. |
| 7 | **Rollback after interrupted installation** | **FAIL** | No transactional staging, state marker, or `finally`/catch cleanup exists. An interruption between lines 95–133 leaves either zero rules (unprotected) or only IPv4 rules (IPv6 exposed). |
| 8 | **Upgrade and downgrade behavior** | **FAIL** | `Select-Object -ExpandProperty Path -First 1` (line 81) selects only the first alphabetical match among `chromium-*` directories. After a Playwright upgrade (e.g., `chromium-1248` → `chromium-1260`), `-First 1` continues binding the firewall rule to `chromium-1248` while the active `chromium-1260` binary has **zero** firewall rules. |
| 9 | **Stale firewall rule detection** | **FAIL** | No audit or reconciliation logic checks whether existing `AgentDesk_*` rules point to nonexistent or superseded `chrome.exe` paths. |
| 10 | **Multi-user Windows behavior** | **FAIL** | Line 76 defaults to `$env:LOCALAPPDATA\ms-playwright\...`. Under UAC Over-the-Shoulder elevation or `NT AUTHORITY\SYSTEM` MSI execution, `$env:LOCALAPPDATA` resolves to the **Admin/SYSTEM profile**, NOT the target user's profile. Furthermore, per-user binaries in `%LOCALAPPDATA%` cannot be cleanly covered by single-path machine-wide firewall rules across multiple users. |
| 11 | **Reboot persistence assumptions** | **UNVERIFIED** | Persistent Windows Defender Firewall rules survive reboots by default (`-PolicyStore PersistentStore`), which also means orphaned rules persist indefinitely across reboots if uninstall fails or is interrupted. |
| 12 | **Safe uninstall behavior** | **PARTIAL** | Uninstaller uses `-Group "AgentDesk Security"`. While scoped to a group, it does not verify administrator rights, does not log removed rule names, and does not verify post-removal absence. |
| 13 | **No accidental removal of unrelated rules** | **PASS (Design)** | Rules are uniquely named (`AgentDesk_Chromium_Outbound_Block_IPv4/IPv6`) and grouped under `"AgentDesk Security"`, avoiding broad wildcards. However, using explicit `-Name` lists in addition to `-Group` validation is safer than `-Group` alone. |

---

## 3. Additional Architecture Findings in Existing Codebase

### 3.1 Tauri Configuration (`src-tauri/tauri.conf.json`)
- **Line 26 (`"csp": null`):** Content Security Policy is explicitly disabled for the Tauri WebView. Before production bundling, a strict CSP restricting `default-src 'self'` and `connect-src http://127.0.0.1:8000` should be enabled.
- **Line 30 (`"active": false`):** Tauri bundler is disabled. No MSI/NSIS custom actions or code-signing configurations are defined.
- **Tauri `get_session_token` (`src-tauri/src/lib.rs:20-23`):** Reads `storage/.session_token` from relative working-directory paths (`storage/.session_token`, `../storage/.session_token`). In a packaged `Program Files` installation, the installation directory is read-only for standard users; token and SQLite storage must migrate to `%LOCALAPPDATA%\AgentDesk\` with per-user ACLs.

### 3.2 Development Launcher Scripts (`start-backend.ps1`, `backend/start-backend.ps1`)
- Both scripts invoke `python -m uvicorn ... --reload --loop none`.
- `--reload` is a development-only file watcher and must never be used in a packaged production service.
- `.env` parsing loads arbitrary key-value pairs into process environment variables without an allowlist of expected variable names.

### 3.3 Unused Parameter & Runtime Port Mismatch
- The Phase A.2.6 installer template declares `[int]$ProxyPort = 58399` (line 77), **never references `$ProxyPort` anywhere in the script body**, while the actual production runtime (`backend/security/egress_proxy.py:41` and `backend/providers/playwright_scraper.py:392`) binds to ephemeral port `0` (`127.0.0.1:<random>`).

### 3.4 Chromium Sandbox Disabled (`backend/providers/playwright_scraper.py:397`)
- Line 397 launches Chromium with `"--no-sandbox"`. On Windows, Chromium supports native AppContainer/Job-Object sandboxing without `--no-sandbox`. Disabling Chromium's renderer sandbox drastically lowers the bar for a malicious website exploit to achieve arbitrary local execution and bypass proxy flags.

---

## 4. Recommendations for Production Installer Design

1. **Relocate Managed Browser Binary:** Ship or install Playwright's Chromium into an admin-owned, standard-user read-only directory (e.g., `C:\Program Files\AgentDesk\runtime\chromium\chrome.exe`) so firewall `-Program` paths are identical across all users and cannot be modified or bypassed by replacing binaries inside user-writable directories.
2. **Harden Installer Script Semantics:** Add `#Requires -RunAsAdministrator`, `$ErrorActionPreference = 'Stop'`, canonical path + Authenticode signature validation, non-zero exit codes on missing binaries, explicit enumeration/cleanup of superseded rules, and transactional `try/catch` rollback.
3. **Separate Production Data Directory:** Store `dispatches.db` and `.session_token` under `%LOCALAPPDATA%\AgentDesk\` (per-user ACLs) rather than relative to the executable install folder.
4. **Enable Tauri CSP and Remove `--no-sandbox`:** Configure strict CSP in `tauri.conf.json` and evaluate removing `--no-sandbox` in `playwright_scraper.py`.

