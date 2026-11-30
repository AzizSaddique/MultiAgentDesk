# Phase A.2.7 — Database Integrity Report

**Project:** AgentDesk  
**Target Database:** `storage/dispatches.db`  
**Phase:** A.2.7 — Installer Security & Final Independent Verification  
**Audit Date:** 2026-11-30  
**Access Mode:** Strictly Read-Only SQLite URI (`?mode=ro`)

---

## 1. Executive Summary

Independent read-only inspection of `storage/dispatches.db` confirms that all core production business records, historical audit records, and SQLite structural integrity match the exact baseline:
- **Leads (`discovered_leads`):** `149` (Exact baseline match)
- **Discovery Jobs (`discovery_jobs`):** `6` (Exact baseline match)
- **Dispatched Outreach (`dispatched_records`):** `0` (Exact baseline match)
- **Outreach Drafts (`outreach_drafts`):** `2` (Exact baseline match)
- **SQLite `PRAGMA integrity_check`:** `ok`
- **Historical FK Violations (Rows 124 & 125):** Preserved unaltered (`job-phase3-live-expansion`)
- **Phase 6.3 Production Import Status:** Confirmed **staging-only** (`0` Phase 6 / Phase 6.3 records in `discovered_leads`)
- **Database Backups (`storage/dispatches.db.backup_*`):** All `7` historical backups preserved untouched.

> [!WARNING]
> **Independent Audit Finding — Legacy `draft_records` Test-Pollution Leak:**
> Running the regression command `pytest backend/tests` during Phase A.2.7 caused `draft_records` to increase from `342` to `378` rows (+36 synthetic test drafts, e.g., `draft-lead-history-1-1794330715` / `Apex Robotics Corp`, timestamp `2026-11-10T17:11:55Z`).
> **Root Cause:** `backend/main.py:114-123` (`_persist_draft()`) hardcodes `storage/dispatches.db` instead of reading `global_dispatch_tracker.db_path`, bypassing `test_outreach_history.py`'s `tmp_path` isolation fixture.
> No manual cleanup or database repair was performed during Phase A.2.7 per strict read-only rules; fixing `_persist_draft()` is flagged as a mandatory pre-A.3 hygiene fix.

---

## 2. Exact Read-Only Verification Results

```
leads (discovered_leads):  149
jobs (discovery_jobs):     6
dispatched_records:        0
outreach_drafts:           2
outreach_history:          3
draft_records (legacy):    378  (was 342 prior to pytest backend/tests run; +36 test drafts from _persist_draft leak)
PRAGMA integrity_check:    [('ok',)]
PRAGMA foreign_key_check:  [('discovered_leads', 124, 'discovery_jobs', 0), ('discovered_leads', 125, 'discovery_jobs', 0)]
```

### Preserved Historical Foreign-Key Rows (124 & 125)
| `rowid` | `id` | `job_id` (Missing Parent) | `company_name` | Status |
| :---: | :--- | :--- | :--- | :---: |
| `124` | `lead-p3-multiline-001` | `job-phase3-live-expansion` | Multiline Engineering Co. | **PRESERVED** |
| `125` | `lead-p3-wattey-001` | `job-phase3-live-expansion` | Wattey Energy | **PRESERVED** |

---

## 3. Phase 6.3 Staging-Only Confirmation

Breakdown of all `149` rows in `discovered_leads` by `discovery_source`:

| `discovery_source` | Row Count |
| :--- | :---: |
| `Predefined Seed Dataset (DHA & PPIB Audit Roster)` | 70 |
| `Phase 4 Live Corporate & Registry Verification` | 24 |
| `Public Business Directory` | 20 |
| `DuckDuckGo Live Search` | 19 |
| `Live Web Discovery (Verified Evidence & Registry)` | 14 |
| `Phase 3 Live Search & Corporate Verification` | 1 |
| `Phase 3 Live Search & Regional Contractors` | 1 |
| **Total (`discovered_leads`)** | **149** |

**Verified:** Zero Phase 6 or Phase 6.3 rows exist in `storage/dispatches.db`. Phase 6.3 remains strictly confined to CSV/markdown staging files in `audit_output/phase6_3_*`.

---

## 4. Backup Inventory & Git Integrity

All 7 backups in `storage/` remain intact with their original historical timestamps (`10/27/2026` – `11/02/2026`). `git status` confirms `On branch main` with zero tracked file modifications (only untracked `audit_output/phaseA_2_7/`).

