# Phase A.2.7 — Executive Security Verdict

**Project:** AgentDesk  
**Target Path:** `C:\Users\azize\source\AgentDesk`  
**Phase:** A.2.7 — Installer Security & Final Independent Verification  
**Audit Date:** 2026-11-30  
**Auditor:** Independent Security Verification Audit  
**Mode:** Read-Only Audit & Verification (Zero persistent OS, firewall, Git, or production DB mutations)

---

## 1. Final Verdict

### **CONDITIONAL — Application-level security verified, but host-level enforcement or other controls remain unverified.**

> [!IMPORTANT]
> **Verdict Justification:**
> AgentDesk's **application-level security foundation** (local Bearer authentication, NTFS token ACL hardening, SSRF URL canonicalization, multi-record DNS rebinding prevention, socket-pinned HTTPX transport, `SecureEgressProxy` loopback authentication & dual-stack filtering, sanitized `robots.txt` retrieval, and Playwright Chromium proxy confinement) is independently verified and functioning as designed.
>
> However, **actual kernel-level host egress enforcement remains unverified and unimplemented**:
> 1. No production Windows installer (WiX, NSIS, or Tauri bundle) currently exists in the repository (`src-tauri/tauri.conf.json` has `"bundle": { "active": false }`).
> 2. Zero Windows Defender Firewall outbound block rules exist on the host, and no live kernel packet-drop test has been executed (administrative elevation was strictly excluded per audit safety rules).
> 3. Independent audit of the Phase A.2.6 proposed PowerShell installer script (`audit_output/phaseA_2_6/host_level_enforcement_implementation.md`) revealed **multiple High and Medium design defects** (IPv4 `0.0.0.0/8` and `127.0.0.0` omissions, unused `$ProxyPort` leaving all loopback ports open, `$env:LOCALAPPDATA` multi-user/elevation path mismatch, user-writable `chrome.exe` binary path bypass, `Select-Object -First 1` upgrade stale-rule bug, non-atomic rule replacement without rollback, and silent `exit 0` on missing binary).
> 4. Independent regression & database integrity inspection uncovered an **unreported test-isolation defect** in `backend/main.py:114-123` (`_persist_draft()`), where pytest runs leak synthetic outreach drafts into the production SQLite table `draft_records`, alongside the `backend/main.py:14-19` import-time `WindowsSelectorEventLoopPolicy` side effect that causes 2 browser tests to fail in unified pytest execution (`219 passed, 2 failed, 0 skipped` of `221 collected`).

---

## 2. Explicit Protection Classification

### A. Verified Protections (Empirically Confirmed)
1. **Local FastAPI Bearer Authentication (`backend/security/auth.py`, `backend/main.py`):** 31/31 tests pass; all protected API routes return `401 Unauthorized` without valid Bearer token; timing-safe comparison enforced.
2. **Session Token NTFS ACL Hardening (`storage/.session_token`):** Verified via `icacls` — strictly restricted to `NT AUTHORITY\SYSTEM:(F)` and `DESKTOP-BP78RO7\azize:(R,W)` with inheritance disabled.
3. **SSRF Validation & Alternate IP Canonicalization (`backend/security/url_validator.py`):** 59/59 tests pass; blocks IPv4/IPv6 loopback, RFC 1918, RFC 4193 ULA, link-local, cloud metadata (`169.254.169.254`), CGNAT, multicast, broadcast, integer/hex/octal/shortened IPs, and IPv4-mapped IPv6 (`::ffff:127.0.0.1`).
4. **HTTPX Connection Pinning & Redirect Validation (`backend/security/url_validator.py`):** Pinned transport connects directly to validated IP, preserves Host/TLS SNI, and re-validates every redirect hop.
5. **Robots.txt Safe Egress (`backend/providers/playwright_scraper.py:53-93`):** Uses `safe_fetch_get_sync` with zero `urllib.request.urlopen` invocations.
6. **Application-Level Playwright Proxy Containment (`backend/security/egress_proxy.py`, `backend/providers/playwright_scraper.py`):** 13/13 standalone egress tests pass; proxy enforces 192-bit Basic auth, loopback-only listener, dual-stack destination validation, socket pinning, non-MITM TLS tunneling, and Chromium fail-closed behavior (`net::ERR_PROXY_CONNECTION_FAILED`).
7. **Core Production Data Preservation (`storage/dispatches.db`):** `discovered_leads` (149), `discovery_jobs` (6), `dispatched_records` (0), historical FK rows 124–125 (`job-phase3-live-expansion`), and `PRAGMA integrity_check` (`ok`) remain intact; Phase 6.3 import remains staging-only.

### B. Unverified / Unimplemented Protections
1. **Actual Kernel-Level Outbound Packet Filtering (Category C):** Zero Windows Defender Firewall or WFP rules exist on the host; packet-level blocking (`WSAEACCES 10013`) has never been empirically demonstrated.
2. **Production Windows Installer & Uninstaller Lifecycle:** No `.wxs`, `.nsi`, or executable installer `.ps1` artifacts exist in the codebase (`tauri.conf.json` has `bundle.active = false`).
3. **Host-Level Loopback Port Isolation:** Windows Defender Firewall's built-in loopback handling does not reliably block intra-host `127.0.0.1`/`::1` traffic across non-proxy ports without WFP or AppContainer rules.
4. **Reboot Persistence & Multi-User Elevated Provisioning:** Untested and unverified due to administrative boundary restrictions and absence of packaged installer artifacts.
5. **Chromium Renderer Sandboxing:** `backend/providers/playwright_scraper.py:397` passes `--no-sandbox`, disabling Chromium's OS-level renderer sandbox.
6. **Tauri WebView CSP & FastAPI Security Headers:** `src-tauri/tauri.conf.json:26` specifies `"csp": null`; FastAPI lacks OWASP hardening headers.

---

## 3. Risk Register Summary

| Severity | Count | Key Findings |
| :--- | :---: | :--- |
| **Critical** | **0** | No actively exploitable critical runtime vulnerability or live unsafe installer deployed. |
| **High** | **4** | (1) Unverified kernel-level egress enforcement combined with Chromium `--no-sandbox` (`playwright_scraper.py:397`); (2) Proposed A.2.6 installer script uses user-writable `$env:LOCALAPPDATA` path (elevation mismatch + trivial binary-copy bypass); (3) Proposed A.2.6 installer leaves all 65,535 ports on `127.0.0.1` and `::1` unblocked (unused `$ProxyPort`) and WFAS loopback semantics cannot block lateral localhost access; (4) Proposed A.2.6 IPv4 block range omits `0.0.0.0/8` and `127.0.0.0`. |
| **Medium** | **6** | (1) `backend/main.py:114-123` (`_persist_draft`) hardcodes `storage/dispatches.db`, leaking synthetic test drafts into production `draft_records` during pytest runs; (2) Proposed installer uses `Select-Object -First 1` wildcard resolution (stale rules on Playwright upgrade) without signature/hash checks; (3) Proposed installer lacks atomic rollback, `$ErrorActionPreference = 'Stop'`, and silently exits `0` when Chromium is missing; (4) `tauri.conf.json:26` sets `"csp": null` and `bundle.active: false`; (5) `playwright_scraper.py:392-404` leaks `SecureEgressProxy` if `async_playwright()` fails on entry; (6) `storage/dispatches.db` unencrypted at rest. |
| **Low** | **3** | (1) `backend/main.py:14-19` import-time `WindowsSelectorEventLoopPolicy` mutation causes 2/221 unified pytest failures; (2) Unused `import urllib.request` in `playwright_scraper.py:12`; (3) Dev launcher scripts (`start-backend.ps1`) use `--reload` and lack production separation. |

---

## 4. Required Remediation & Phase A.3 Readiness Decision

- **Is Phase A.3 safe to begin?** **YES — CONDITIONALLY (for application-layer development only), AFTER two small pre-A.3 hygiene fixes are approved and applied:**
  1. Fix `_persist_draft()` in `backend/main.py:108-125` so it uses `global_dispatch_tracker.db_path` (or respects test isolation) instead of hardcoding `storage/dispatches.db`.
  2. Scope `backend/main.py:14-19` event-loop policy configuration to runtime startup (`if __name__ == "__main__":`) or add a `conftest.py` Proactor isolation fixture so unified `pytest backend/tests` achieves `221/221 passed`.
- **Release Gate (Before Any Windows Installer / Production Distribution):**
  - Do NOT package or ship the Phase A.2.6 PowerShell script as-is.
  - Relocate managed Chromium to an admin-protected read-only path (`Program Files`), remediate all IPv4/IPv6/rollback/multi-user defects, evaluate removing `--no-sandbox`, enable Tauri CSP, and empirically verify kernel-level packet drops in an isolated elevated Windows test VM.

*Per Phase A.2.7 rules, execution has stopped here. Phase A.3 has NOT been started.*

