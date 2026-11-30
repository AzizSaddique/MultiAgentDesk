# Phase A.2.7 — Windows Firewall Semantics Verification

**Project:** AgentDesk  
**Phase:** A.2.7 — Installer Security & Final Independent Verification  
**Audit Date:** 2026-11-30  
**Scope:** Independent verification of Windows Defender Firewall (WFAS) and Windows Filtering Platform (WFP) semantics using authoritative Microsoft documentation and read-only host inspection.

---

## 1. Strict Three-Tier Distinction (Mandatory Separation)

Per Phase A.2.7 audit requirements, the three layers of network control are strictly separated and must never be conflated:

| Layer | Description | Current Status in AgentDesk | Verified? |
| :--- | :--- | :--- | :---: |
| **A. Application-Level Proxy Isolation** | Playwright Chromium launched with `--proxy-server`, `--proxy-bypass-list=<-loopback>`, `--disable-webrtc`, plus `page.route("**/*")` SSRF filter and authenticated `SecureEgressProxy`. | Implemented and running in `playwright_scraper.py` + `egress_proxy.py`. | **VERIFIED** (13/13 standalone egress tests + empirical IPv4/IPv6 browser tests) |
| **B. Windows Firewall Configuration Design** | Conceptual PowerShell Inverted IP Range Block rules documented in `audit_output/phaseA_2_6/host_level_enforcement_implementation.md`. | Draft template only — NOT packaged into an installer, contains IPv4/IPv6/loopback/multi-user design defects. | **AUDITED — DEFECTS IDENTIFIED** |
| **C. Actual Kernel-Level Outbound Enforcement** | Active WFP/WFAS kernel packet drops (`WSAEACCES 10013`) verified by live packet tests against Chromium and child processes. | **NOT IMPLEMENTED AND NOT TESTED** (0 outbound block rules on host; elevation excluded by safety rules). | **UNVERIFIED / ABSENT** |

---

## 2. Live Host Firewall State (Read-Only Inspection)

Executed on `2026-11-10` under standard user account `DESKTOP-BP78RO7\azize` (`IsInRole(Administrator) = False`):

```powershell
Get-NetFirewallProfile | Select-Object Name, Enabled, DefaultOutboundAction, DefaultInboundAction | Format-Table
```
**Actual Output:**
```
Name    Enabled DefaultOutboundAction DefaultInboundAction
----    ------- --------------------- --------------------
Domain     True         NotConfigured        NotConfigured
Private    True         NotConfigured        NotConfigured
Public     True         NotConfigured        NotConfigured
```
*(Per Microsoft Windows Defender Firewall documentation, `DefaultOutboundAction = NotConfigured` defaults to **Allow**, and `DefaultInboundAction = NotConfigured` defaults to **Block**.)*

```powershell
Get-NetFirewallRule -Direction Outbound -Action Block -ErrorAction SilentlyContinue
Get-NetFirewallRule -Direction Outbound | Where-Object { $_.DisplayName -like "*AgentDesk*" }
```
**Actual Output:** `No outbound block rules found.` and `0` AgentDesk rules exist.

---

## 3. Independent Verification of Core Windows Firewall Semantics

### 3.1 Do Explicit Block Rules Override Allow Rules?
- **Answer: YES (Confirmed via Authoritative Microsoft Learn Documentation).**
- In Windows Defender Firewall with Advanced Security (WFAS), rules are **not** evaluated in top-to-bottom list order. Instead, WFP arbitrates matching filters by priority class:
  1. Authenticated Bypass rules (`Allow if secure` using IPsec authentication — inapplicable to standard non-IPsec localhost proxy traffic).
  2. **Explicit Block rules (highest precedence for standard traffic).**
  3. Explicit Allow rules.
  4. Profile default action (`Allow` for outbound).
- **Consequence:** Creating an outbound `Action=Block, Program=chrome.exe, RemoteAddress=Any` rule alongside an `Action=Allow, Program=chrome.exe, RemoteAddress=127.0.0.1` rule will **NOT** allow loopback through the block rule — the explicit Block rule wins unconditionally for all traffic it filters. Phase A.2.6's rejection of the naive "Block All + Allow Localhost" pattern is **confirmed accurate**.

### 3.2 Critical Nuance Missed by Phase A.2.6: WFAS Loopback Filtering Semantics
- **Authoritative Microsoft WFP/WFAS Behavior:**
  - Windows Filtering Platform evaluates loopback traffic with the kernel condition flag `FWP_CONDITION_FLAG_IS_LOOPBACK` (`0x00000001`).
  - Standard Windows Defender Firewall (WFAS) injects built-in loopback exemptions for regular Win32 desktop processes (whereas AppContainer/UWP processes have explicit loopback-blocking WFP filters managed via `CheckNetIsolation.exe`).
  - **Two critical implications:**
    1. **Cannot rely on WFAS to block lateral localhost access:** Even if an installer added a `New-NetFirewallRule -Action Block -RemoteAddress 127.0.0.1 -RemotePort 8000` rule to stop a compromised Chromium process from reaching AgentDesk's FastAPI backend (`127.0.0.1:8000`) or other local services, standard WFAS rules frequently fail to block loopback traffic due to built-in WFP loopback handling.
    2. **Kernel-level localhost port isolation requires WFP API or AppContainer:** True kernel enforcement that permits `chrome.exe -> 127.0.0.1:<proxy_port>` while blocking `chrome.exe -> 127.0.0.1:<all_other_ports>` requires either custom WFP ALE Connect filters (`FWPM_LAYER_ALE_AUTH_CONNECT_V4/V6`) in a privileged service or AppContainer isolation with tightly scoped exemptions.

### 3.3 Can an Inverted IP Range Safely Represent Outbound Blocking?
- **Partially — for Non-Loopback External/LAN Traffic ONLY, IF Ranges Are Complete:**
  - Microsoft Learn confirms `New-NetFirewallRule -RemoteAddress` accepts hyphen-separated IP ranges (`StartIP-EndIP`) and CIDR blocks for both IPv4 and IPv6.
  - **HOWEVER, the Phase A.2.6 proposed ranges contain concrete gaps** (see `ipv4_ipv6_enforcement_analysis.md`):
    - IPv4 omitted `0.0.0.0-0.255.255.255` and `127.0.0.0`.
    - IPv6 left `::1` open even though `SecureEgressProxy` binds only to IPv4 `127.0.0.1`.
    - Neither rule restricts `LocalAddress`, `RemotePort`, or explicitly declares `-Protocol Any`.
- **Bypass Risk (Path-Based Filtering):**
  - WFAS `-Program` filtering matches the NT image file path of the process. It does **NOT** restrict child processes spawned by a compromised browser (e.g., `cmd.exe`, `powershell.exe`, or a copied binary `chrome_copy.exe`). Because `%LOCALAPPDATA%\ms-playwright` is user-writable, path-based WFAS rules provide defense-in-depth against unmodified Chromium network bugs, **not** full containment against RCE sandbox escapes.

### 3.4 Rule Filter Completeness Audit (A.2.6 Proposed Rules)

| Filter Dimension | A.2.6 Proposed Setting | Audit Evaluation |
| :--- | :--- | :--- |
| **Direction** | `-Direction Outbound` | Correct for egress control. |
| **Profile** | `-Profile Any` | Correct (covers Domain, Private, Public). |
| **Protocol** | *(Omitted — defaults to `Any`)* | Implicitly covers TCP, UDP (QUIC/DNS/WebRTC), ICMP. Should be **explicitly** set to `-Protocol Any` to prevent ambiguity. |
| **LocalAddress** | *(Omitted — defaults to `Any`)* | Appropriate so multi-homed / VPN interfaces are covered; should be explicitly declared. |
| **RemoteAddress** | IPv4/IPv6 range arrays | **Defective** — IPv4 misses `0.0.0.0/8` & `127.0.0.0`; IPv6 uses redundant `::-::0` and needlessly exempts `::1`. |
| **RemotePort** | *(Omitted — defaults to `Any`)* | Blocks all ports on matched remote IPs, but `$ProxyPort` parameter is unused so all loopback ports remain open. |
| **Program** | `$resolvedPath` (per-user `%LOCALAPPDATA%`) | **Defective** — fails under elevated/multi-user installs and points to user-writable storage. |

### 3.5 Can the Proposed Design Accidentally Block Unrelated Applications?
- **No (for correctly resolved `chrome.exe` paths), YES (if `$ChromiumPath` is manipulated):**
  - Because `-Program $resolvedPath` scopes the Block rule strictly to one executable path, unrelated applications (system browsers, Git, IDE, FastAPI backend, Windows Update) retain normal network access **provided** `$resolvedPath` strictly points to AgentDesk's dedicated Playwright `chrome.exe`.
  - **Risk:** If `$ChromiumPath` is tampered with or accidentally passed as a system binary path (e.g., system Chrome `C:\Program Files\Google\Chrome\Application\chrome.exe`), the script would silently block the user's primary web browser because it performs zero path-anchoring validation.

### 3.6 Can Standard Users Install or Remove Required Rules?
- **Answer: NO (Empirically Confirmed).**
- Verified on this host: `DESKTOP-BP78RO7\azize` is in `BUILTIN\Users` (`IsInRole(Administrator) = False`, Medium Mandatory Level). Invoking `New-NetFirewallRule` fails with `Access is denied.` (Win32 Error 5). Both installation and removal of Windows Defender Firewall rules strictly require Administrator elevation (High Mandatory Level / UAC or `NT AUTHORITY\SYSTEM`).

---

## 4. Verification Conclusion

Windows Defender Firewall rule precedence (Block overrides Allow) is confirmed. However, **Category C (Actual Kernel-Level Outbound Enforcement) is UNVERIFIED**, and the Phase A.2.6 firewall design requires remediation of its IPv4/IPv6 ranges, binary path security, and explicit acknowledgment that WFAS alone cannot enforce port-level isolation on loopback (`127.0.0.1`/`::1`).

