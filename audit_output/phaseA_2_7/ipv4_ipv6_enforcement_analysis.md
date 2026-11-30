# Phase A.2.7 — IPv4 and IPv6 Enforcement Analysis

**Project:** AgentDesk  
**Phase:** A.2.7 — Installer Security & Final Independent Verification  
**Audit Date:** 2026-11-30

---

## 1. Dual-Stack Evaluation Across All Three Control Layers

| Control Layer | IPv4 Coverage | IPv6 Coverage | Consistency Verdict |
| :--- | :--- | :--- | :--- |
| **Layer A1: `url_validator.py` (`validate_outbound_url`, `canonicalize_host`, `is_prohibited_ip`)** | Blocks `0.0.0.0/8`, `127.0.0.0/8`, `10/8`, `172.16/12`, `192.168/16`, `169.254/16` (metadata), `100.64/10` (CGNAT), `224/4` (multicast), `240/4`, `255.255.255.255`, plus decimal/hex/octal/shortened/percent-encoded IPs. | Blocks `::/128`, `::1/128`, `fc00::/7` (ULA), `fe80::/10` (link-local), `ff00::/8` (multicast), `2001:db8::/32`, `2002::/16` (6to4), `2001::/32` (Teredo), and unwraps IPv4-mapped IPv6 (`::ffff:127.0.0.1`, `::ffff:169.254.169.254`). | **CONSISTENT & VERIFIED** (59/59 SSRF tests pass + live dual-stack probes confirmed) |
| **Layer A2: `SecureEgressProxy` (`egress_proxy.py`)** | Listens strictly on `127.0.0.1:<ephemeral>`. Blocks all prohibited IPv4 HTTP & CONNECT targets with `403`. | Blocks all prohibited IPv6 targets (`[::1]`, `[fc00::1]`, `[fe80::1]`, `[::ffff:127.0.0.1]`) with `403`. Does **not** bind an IPv6 listener. | **CONSISTENT & VERIFIED** (13/13 standalone egress tests pass) |
| **Layer B: Phase A.2.6 Proposed Firewall Rules** | **HAS GAPS** — Omits `0.0.0.0-0.255.255.255` and `127.0.0.0`; leaves all 65,535 ports on `127.0.0.1` excluded. | **HAS GAPS / SYNTAX ISSUES** — Uses redundant `::-::0` range and unnecessarily exempts `::1` even though proxy only binds IPv4 `127.0.0.1`. | **INCONSISTENT — REQUIRES FIX** |
| **Layer C: Active Kernel Packet Filtering** | None active on host. | None active on host. | **UNVERIFIED / ABSENT** |

---

## 2. Mathematical Verification of Phase A.2.6 Proposed IP Ranges

An isolated Python `ipaddress` range-membership audit was executed against the exact strings defined in `audit_output/phaseA_2_6/host_level_enforcement_implementation.md:100-121`:

### 2.1 Phase A.2.6 IPv4 Ranges (`1.0.0.0-126.255.255.255`, `127.0.0.2-127.255.255.255`, `128.0.0.0-255.255.255.255`)

| Test IPv4 Address | Category | Covered by A.2.6 Block Range? | Audit Finding |
| :--- | :--- | :---: | :--- |
| `0.0.0.0` | Unspecified / Current Network | **NO (`False`)** | **DEFECT (High):** Entire `0.0.0.0/8` block omitted! |
| `0.0.0.1` – `0.255.255.255` | RFC 1122 "This Host" (`0.0.0.0/8`) | **NO (`False`)** | **DEFECT (High):** Omitted from block range. |
| `127.0.0.0` | Loopback Network Base | **NO (`False`)** | **DEFECT (Medium):** Omitted (`126.255.255.255` jumps to `127.0.0.2`). |
| `127.0.0.1` | IPv4 Loopback (All 65,535 ports) | **NO (`False`)** | Exempted for proxy, but leaves non-proxy ports open (`$ProxyPort` unused). |
| `127.0.0.2` – `127.255.255.255` | Alternate Loopback Addresses | Yes (`True`) | Covered (subject to WFAS loopback semantics). |
| `10.0.0.1`, `172.16.0.1`, `192.168.1.1` | RFC 1918 Private | Yes (`True`) | Covered. |
| `169.254.169.254` | Cloud Metadata / Link-Local | Yes (`True`) | Covered. |
| `93.184.216.34`, `255.255.255.255` | Public / Broadcast | Yes (`True`) | Covered. |

### 2.2 Phase A.2.6 IPv6 Ranges (`::-::0`, `::2-ffff:ffff:ffff:ffff:ffff:ffff:ffff:ffff`)

| Test IPv6 Address | Category | Covered by A.2.6 Block Range? | Audit Finding |
| :--- | :--- | :---: | :--- |
| `::` (`::0`) | Unspecified | Yes (`True`) | `::-::0` is a degenerate start==end range (`::` equals `::0`); should be written as single IP `::/128` or collapsed if `::1` is also blocked. |
| `::1` | IPv6 Loopback | **NO (`False`)** | **DEFECT (Medium):** Unnecessarily exempted! `SecureEgressProxy` binds strictly to IPv4 `127.0.0.1` (`egress_proxy.py:40`). Exempting `::1` exposes IPv6 localhost services needlessly. |
| `::2` | Reserved | Yes (`True`) | Covered. |
| `::ffff:127.0.0.1` | IPv4-Mapped IPv6 Loopback | Yes (`True`) | Covered by range, though Windows dual-stack sockets often classify IPv4-mapped connections under IPv4 ALE layers. |
| `::ffff:169.254.169.254` | IPv4-Mapped IPv6 Metadata | Yes (`True`) | Covered. |
| `fc00::1`, `fe80::1`, `2606:4700:4700::1111` | ULA / Link-Local / Global | Yes (`True`) | Covered. |

---

## 3. Corrected Dual-Stack Firewall Range Specification (For Future Installer)

If Windows Defender Firewall rules are later implemented in a hardened installer:
1. **IPv4 Outbound Block Rule (`-Protocol Any -LocalAddress Any`):**
   - `0.0.0.0-126.255.255.255`
   - `127.0.0.0`
   - `127.0.0.2-255.255.255.255`
   *(Covers 100% of IPv4 space except `127.0.0.1`.)*
2. **IPv6 Outbound Block Rule (`-Protocol Any -LocalAddress Any`):**
   - `::/0` (or `::-ffff:ffff:ffff:ffff:ffff:ffff:ffff:ffff`) — blocks **100% of IPv6 space** including `::1`, because `SecureEgressProxy` communicates exclusively over IPv4 `127.0.0.1`.
3. **Important Caveat:** Because WFAS does not reliably enforce port-level restrictions on `127.0.0.1`, protecting other local services on `127.0.0.1` from a compromised browser requires authentication on local services (already enforced via Bearer tokens on FastAPI `127.0.0.1:8000`), removing `--no-sandbox`, and/or direct WFP/AppContainer enforcement.

---

## 4. Live Application-Layer Dual-Stack Verification Output

Re-verified on `2026-11-10` against `backend/security/url_validator.py`:
```
IPv4 Loopback -> False / Internal / private network URLs are restricted: Loopback address '127.0.0.1' is restricted.
IPv6 Loopback -> False / Internal / private network URLs are restricted: Loopback address '::1' is restricted.
RFC1918       -> False / Internal / private network URLs are restricted: Private network address '10.0.0.1' is restricted.
IPv6 ULA      -> False / Internal / private network URLs are restricted: Private network address 'fc00::1' is restricted.
IPv4-mapped   -> False / Internal / private network URLs are restricted: Loopback address '127.0.0.1' is restricted.
Metadata      -> False / Internal / private network URLs are restricted: Cloud metadata endpoint '169.254.169.254' is restricted.
```
Application-layer dual-stack enforcement is **VERIFIED**. Kernel-layer dual-stack enforcement remains **UNVERIFIED**.

