# Phase A.2.7 — Privilege and Multi-User Security Audit

**Project:** AgentDesk  
**Phase:** A.2.7 — Installer Security & Final Independent Verification  
**Audit Date:** 2026-11-30

---

## 1. Live Host Privilege Verification

Read-only inspection of the active desktop session on `2026-11-10`:

```powershell
([System.Security.Principal.WindowsPrincipal][System.Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([System.Security.Principal.WindowsBuiltInRole]::Administrator)
```
- **Identity:** `DESKTOP-BP78RO7\azize` (`CloudAP`)
- **Is Administrator:** `False` (Medium Mandatory Level; `BUILTIN\Administrators` token present as deny-only)
- **Active Group:** `BUILTIN\Users`
- **Privileges:** Standard user only (`SeChangeNotifyPrivilege` enabled; no `SeTcbPrivilege`, no `SeSecurityPrivilege`, no `SeDebugPrivilege`).

---

## 2. File System ACL & Tamper-Resistance Audit

### 2.1 Session Token (`storage/.session_token`) — PASS
Executed `icacls storage\.session_token`:
```
storage\.session_token NT AUTHORITY\SYSTEM:(F)
                       DESKTOP-BP78RO7\azize:(R,W)
```
- Inheritance disabled; `BUILTIN\Users` and `Everyone` have zero access.
- Other local Windows user accounts on the same workstation **cannot** read `azize`'s FastAPI Bearer token.

### 2.2 Playwright Chromium Binary (`chrome.exe`) — HIGH RISK FOR HOST FIREWALL
Verified in A.2.6 via `icacls`:
```
C:\Users\azize\AppData\Local\ms-playwright\chromium-1248\chrome-win64\chrome.exe
    NT AUTHORITY\SYSTEM:(I)(F)
    BUILTIN\Administrators:(I)(F)
    DESKTOP-BP78RO7\azize:(I)(F)
```
- **Security Implication:** Because `chrome.exe` resides in a user-writable directory with Full Control `(F)` for the standard user, **any compromised process running as `azize` can copy `chrome.exe` (or execute another binary) from `%TEMP%`**, completely bypassing any Windows Defender Firewall `-Program` rule bound to the original path.
- **Remediation Requirement:** To make path-based host firewall rules tamper-resistant against non-elevated attackers, the managed Chromium binary must be installed under an administrator-owned, standard-user **read-only** directory (e.g., `C:\Program Files\AgentDesk\runtime\chromium\chrome.exe` with `BUILTIN\Users:(RX)`).

---

## 3. Multi-User & UAC Elevation Analysis

### Defect 1: UAC Over-the-Shoulder Elevation (`$env:LOCALAPPDATA` Mismatch)
When a standard user (`UserA`) runs an MSI/NSIS installer and enters credentials for a separate administrator account (`AdminB`), or when MSI runs a deferred custom action as `NT AUTHORITY\SYSTEM`:
- `$env:LOCALAPPDATA` resolves to `C:\Users\AdminB\AppData\Local` or `C:\Windows\System32\config\systemprofile\AppData\Local`.
- The Phase A.2.6 script (`$ChromiumPath = "$env:LOCALAPPDATA\ms-playwright\..."`) will **fail to locate `UserA`'s Playwright installation** and silently exit `0`.

### Defect 2: Multi-User Shared Workstation Isolation
On a Windows workstation with two users (`UserA` and `UserB`):
1. **Per-User Storage Requirement:** `storage/dispatches.db` and `storage/.session_token` are currently stored relative to the repository/app root (`src-tauri/src/lib.rs:20-23`, `backend/main.py:115-117`). In a machine-wide `C:\Program Files\AgentDesk\` installation, standard users cannot write to `Program Files`, and sharing one `storage/` directory across users would leak leads, drafts, and session tokens between Windows accounts.
2. **Per-User Ephemeral Ports vs Static Port Collision:** If `UserA` and `UserB` both run AgentDesk via Fast User Switching / Remote Desktop simultaneously, a hardcoded static proxy port (`58399`) or hardcoded FastAPI port (`8000`) will collide (`WSAEADDRINUSE`), causing the second user's session to fail or attempt connecting to the first user's localhost service! (Currently FastAPI Bearer token auth blocks cross-user API access, and `SecureEgressProxy` uses ephemeral `port=0` with per-instance 192-bit auth, which safely prevents cross-user proxy hijacking.)

---

## 4. Privilege Separation Architecture Verdict

| Component | Recommended Privilege Level | Multi-User Isolation Status |
| :--- | :--- | :--- |
| **AgentDesk Desktop UI (Tauri)** | Standard User (Medium Integrity) | Needs per-user `%LOCALAPPDATA%\AgentDesk` data path before bundling |
| **FastAPI Local Backend** | Standard User (Medium Integrity) | Auth token ACL is per-user hardened; needs per-user DB path & dynamic port handling for multi-user |
| **SecureEgressProxy** | Standard User (Medium Integrity) | Ephemeral port + 192-bit dynamic auth safely isolates per-session |
| **Windows Installer & Firewall Provisioning** | Elevated (`Administrator` / `SYSTEM` during setup only) | Must install Chromium in machine-wide read-only `Program Files` path; cannot rely on `$env:LOCALAPPDATA` |

