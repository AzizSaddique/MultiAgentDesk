# Phase A.2.7 — Rollback and Recovery Analysis

**Project:** AgentDesk  
**Phase:** A.2.7 — Installer Security & Final Independent Verification  
**Audit Date:** 2026-11-30

---

## 1. Rollback Audit of Proposed Phase A.2.6 Scripts

The proposed rollback script in `audit_output/phaseA_2_6/host_level_enforcement_implementation.md:143-150` consists of:
```powershell
Remove-NetFirewallRule -Group "AgentDesk Security" -ErrorAction SilentlyContinue
Write-Host "AgentDesk firewall rules cleanly removed."
```

### Critical Gaps Identified in Rollback & Recovery Design

1. **Silent Failure Under Missing Elevation (False Confirmation):**
   - Because `-ErrorAction SilentlyContinue` suppresses `Access is denied.`, running the uninstaller without elevation prints `"AgentDesk firewall rules cleanly removed."` and exits `0` while **leaving all persistent firewall rules untouched**.
2. **No Post-Removal Verification:**
   - The script never executes `Get-NetFirewallRule -Group "AgentDesk Security"` afterward to verify that zero rules remain.
3. **No Transactional Install Rollback:**
   - During installation (`host_level_enforcement_implementation.md:95-134`), deleting old rules before adding new ones and omitting `try/catch` means a mid-install failure leaves either zero rules (fail-open at OS layer) or only IPv4 rules (asymmetric dual-stack state).
   - A safe installer must:
     1. Require `#Requires -RunAsAdministrator` and `$ErrorActionPreference = 'Stop'`.
     2. Snapshot existing `AgentDesk_*` rule metadata before mutation.
     3. Create/update rules using deterministic, versioned names (or create-then-swap) inside a `try/catch` block.
     4. On any exception in `catch`, roll back newly added partial rules (or restore prior snapshot) and return a non-zero exit code so MSI/WiX triggers its native rollback sequence.
4. **Broad `-Group` Cleanup Risk in Side-by-Side Installs:**
   - Using `-Group "AgentDesk Security"` alone will remove rules for *all* versions if a side-by-side install or upgrade overlaps. Uninstall should target explicit rule `-Name` identifiers verified to belong to the uninstalled product instance (while providing a separate explicit `--PurgeAll` recovery mode for stale rule cleanup).
5. **Unrelated Rule Safety Check:**
   - Confirmed: The proposed rollback script does NOT touch built-in Windows rules, does NOT modify `DefaultOutboundAction`, and does NOT disable Windows Defender Firewall. Its blast radius is bounded to `-Group "AgentDesk Security"`.

---

## 2. Application Runtime Recovery & Cleanup Analysis

Inspected `backend/providers/playwright_scraper.py` (lines 385–660) and `backend/security/egress_proxy.py`:

### Finding: `egress_proxy.stop()` Leak Path on Playwright Init Failure
In `backend/providers/playwright_scraper.py`:
- Lines 392–393 start `egress_proxy = SecureEgressProxy(); await egress_proxy.start()` **outside** the inner `try/finally` block (which starts at line 404 inside `async with async_playwright() as p:`).
- Lines 654–658 call `await egress_proxy.stop()` inside the inner `finally` block.
- **Recovery Consequence:** If `async_playwright().__aenter__()` raises an exception (e.g., missing browser binary, corrupted Playwright driver, or `NotImplementedError`), the inner `finally` block is **never entered**, leaving `egress_proxy` bound and listening on `127.0.0.1:<ephemeral>` until the backend process terminates.
- **Recommended Fix (for future remediation):** Move `egress_proxy.stop()` to an outer `finally` block wrapping line 392, or use `async with SecureEgressProxy() as egress_proxy:`.

### Database Recovery & Backup Preservation
Verified `storage/` contains 7 historical SQLite backups (all untouched during A.2.7):
- `dispatches.db.backup_1793120548`
- `dispatches.db.backup_audit_start`
- `dispatches.db.backup_phase1_start`
- `dispatches.db.backup_phase3_preexec_20261028_152157`
- `dispatches.db.backup_phase3_start`
- `dispatches.db.backup_phase5_preimport_20261102_230811`
- `dispatches.db.backup_seed_demarcation`

None of these backups were modified or overwritten.

---

## 3. Required MSI / WiX Native Rollback Integration

For any future production Windows installer (WiX v4 / MSI):
- Firewall provisioning MUST be implemented as paired **Deferred Custom Actions** (`Impersonate="no"`, running as `LocalSystem`) with a corresponding **Rollback Custom Action** (`Execute="rollback"`) scheduled immediately prior.
- If installation fails or is canceled by the user at any subsequent step, Windows Installer automatically invokes the rollback custom action to remove any firewall rules registered during the aborted transaction.

