# Phase A.2.8 — Production Database Contamination Analysis & Proposed Cleanup Plan

**Project:** AgentDesk  
**Target Database:** `storage/dispatches.db` (Read-Only Analysis via `?mode=ro`)  
**Phase:** A.2.8 — Pre-A.3 Critical Hygiene Remediation  
**Date:** 2026-11-30

---

## 1. Executive Summary

Phase A.2.7 identified that the legacy `draft_records` table in `storage/dispatches.db` grew from **342** rows to **378** rows (**+36 rows**) across Phases A.2.6 and A.2.7.

A strictly read-only forensic inspection of all 378 rows established:
1. **Exact 36 Additional Records Identified:** Rowids `687`–`759` comprise **20 rows** inserted on `2026-11-09` (Phase A.2.6 pytest runs) and **16 rows** inserted on `2026-11-10` (Phase A.2.7 pytest run).
2. **100% Synthetic Test Data:** Every single one of the 36 additional records was created by automated pytest suites invoking `_persist_draft()` in `backend/main.py` before its hardcoded path was fixed. **Zero legitimate user records are among the 36 records.**
3. **Broader Historical Discovery:** Across all **378** rows in `draft_records`, **376 rows** are synthetic pytest artifacts accumulated since `2026-10-27`, and **exactly 2 rows** (`rowid 141` Arbisoft and `rowid 143` Ascent Solar Technologies, created `2026-10-28`) correspond to the 2 legitimate user drafts in `outreach_drafts`.
4. **Zero Mutations to Any Other Production Table:** `discovered_leads` (`149`), `discovery_jobs` (`6`), `dispatched_records` (`0`), `outreach_drafts` (`2`), and `outreach_history` (`3`) were completely unaffected.
5. **No Records Deleted:** Per Phase A.2.8 rules, zero records were deleted or modified. Section 5 contains the proposed cleanup plan requiring separate explicit approval.

---

## 2. Exact Breakdown of the 36 Additional Records (`342` → `378`)

### 2.1 By Date & Phase
| Batch | UTC Timestamp Window | Rowid Range | Row Count | Triggering Event |
| :--- | :--- | :---: | :---: | :--- |
| Batch A | `2026-11-09T14:46:14Z` – `2026-11-09T15:10:51Z` | `687` – `723` | **20** | Phase A.2.6 pytest runs (`test_lead_quality.py` + `pytest backend/tests`) |
| Batch B | `2026-11-10T17:11:43Z` – `2026-11-10T17:11:55Z` | `725` – `759` | **16** | Phase A.2.7 pytest run (`pytest backend/tests`) |
| **Total** | — | **`687` – `759`** | **36** | **All 36 created by automated tests** |

### 2.2 Attribution to Exact Source Test Modules
| Test Module | Synthetic Fixture `lead_id` / `company_name` | Email / Source URL Marker | Count in 36 Rows |
| :--- | :--- | :--- | :---: |
| `backend/tests/test_lead_discovery.py` | `disc-lead-transfer-u` (Anonymous Solar), `disc-lead-transfer-v` (Solar Masters) | `anonymoussolar.pk`, `info@solarmasters.pk` | 4 |
| `backend/tests/test_lead_quality.py` | `disc-lead-truthful-transfer` (Reon Energy Limited) | `info@reonenergy.com` (`lead-truthful-transfer` fixture) | 3 |
| `backend/tests/test_lead_transfer_workflow.py` | `disc-lead-rich-1` (Acme Health Platforms), `disc-lead-sparse-2` (Quantum Holdings), `disc-lead-unverified-3` (LogiRoute Logistics) | `*.example.com` | 14 |
| `backend/tests/test_outreach.py` | `live-lead-acme` (Acme Grid Solutions), `live-lead-minimal` (Minimal Tech Works), `lead-sparse` (Sparse Corp) | `*.test` | 10 |
| `backend/tests/test_outreach_history.py` | `lead-history-1` (Apex Robotics Corp), `lead-history-2` (Helios Clean Energy) | `apexrobotics.test`, `heliosenergy.test` | 5 |
| **Total** | — | — | **36** |

### 2.3 Complete Listing of All 36 Additional Records
- **2026-11-09 (20 rows):**
  `rowid 687` (`draft-disc-lead-truthful-transfer-1794235574`), `689` (`draft-disc-lead-transfer-u-1794237028`), `690` (`draft-disc-lead-transfer-v-1794237028`), `691` (`draft-disc-lead-truthful-transfer-1794237037`), `694` (`draft-disc-lead-sparse-2-1794237038`), `695` (`draft-disc-lead-unverified-3-1794237038`), `697` (`draft-disc-lead-rich-1-1794237038`), `698` (`draft-disc-lead-sparse-2-1794237039`), `699` (`draft-disc-lead-unverified-3-1794237039`), `700` (`draft-disc-lead-rich-1-1794237039`), `703` (`draft-disc-lead-unverified-3-1794237040`), `707` (`draft-disc-lead-rich-1-1794237040`), `712` (`draft-disc-lead-rich-1-1794237041`), `713` (`draft-live-lead-acme-1794237042`), `714` (`draft-live-lead-minimal-1794237042`), `715` (`draft-lead-sparse-1794237042`), `716` (`draft-live-lead-minimal-1794237049`), `718` (`draft-live-lead-acme-1794237050`), `721` (`draft-lead-history-2-1794237051`), `723` (`draft-lead-history-1-1794237051`).
- **2026-11-10 (16 rows):**
  `rowid 725` (`draft-disc-lead-transfer-u-1794330703`), `726` (`draft-disc-lead-transfer-v-1794330703`), `727` (`draft-disc-lead-truthful-transfer-1794330708`), `734` (`draft-disc-lead-sparse-2-1794330708`), `735` (`draft-disc-lead-unverified-3-1794330708`), `736` (`draft-disc-lead-rich-1-1794330708`), `739` (`draft-disc-lead-unverified-3-1794330709`), `748` (`draft-disc-lead-rich-1-1794330709`), `749` (`draft-live-lead-acme-1794330710`), `750` (`draft-live-lead-minimal-1794330710`), `751` (`draft-lead-sparse-1794330710`), `752` (`draft-live-lead-minimal-1794330714`), `754` (`draft-live-lead-acme-1794330714`), `756` (`draft-lead-history-1-1794330714`), `757` (`draft-lead-history-2-1794330715`), `759` (`draft-lead-history-1-1794330715`).

---

## 3. Historical Context Across All 378 `draft_records`

| Classification | Row Count | Companies / IDs |
| :--- | :---: | :--- |
| **Legitimate User Drafts** | **2** | `rowid 141` (`draft-disc-lead-bcc57118b5-1793202017`, Arbisoft) and `rowid 143` (`draft-disc-lead-d6ccd2482f-1793203022`, Ascent Solar Technologies) — matching the exact 2 rows in `outreach_drafts`. |
| **Historical Synthetic Test Drafts (`2026-10-27` – `2026-11-06`)** | **340** | Accumulated from prior pytest runs before Phase A.2.6. |
| **Recent Synthetic Test Drafts (`2026-11-09` – `2026-11-10`)** | **36** | The exact 36 rows added during Phase A.2.6 and A.2.7 pytest runs. |
| **Total** | **378** | — |

---

## 4. Check for Other Production Database Mutations

| Table | Pre-A.2.8 Baseline | Current Count | Mutation Detected? |
| :--- | :---: | :---: | :---: |
| `discovered_leads` | 149 | 149 | **No** |
| `discovery_jobs` | 6 | 6 | **No** |
| `dispatched_records` | 0 | 0 | **No** |
| `outreach_drafts` | 2 | 2 | **No** |
| `outreach_history` | 3 | 3 | **No** *(Note: 1 historical test row `hist_500434891772` dates from `2026-10-27`)* |
| `draft_records` | 342 (pre-A.2.6) / 378 (post-A.2.7) | 378 | **Yes (36 test rows from A.2.6/A.2.7; 0 new rows in A.2.8)** |

---

## 5. Proposed Cleanup Plan (REQUIRES EXPLICIT USER APPROVAL — NOT EXECUTED)

No cleanup has been executed. Upon separate explicit authorization from the user:
1. Create a timestamped pre-cleanup backup copy: `storage/dispatches.db.backup_pre_draft_cleanup_<timestamp>`.
2. Choose one of two explicit cleanup scopes:
   - **Option A (Minimal — Remove Only the 36 A.2.6/A.2.7 Rows):**
     ```sql
     DELETE FROM draft_records WHERE rowid >= 687;
     ```
     Restores `draft_records` from `378` back to `342`.
   - **Option B (Complete Hygiene — Preserve Only the 2 Legitimate User Drafts):**
     ```sql
     DELETE FROM draft_records
     WHERE id NOT IN (SELECT id FROM outreach_drafts);
     ```
     Removes all `376` synthetic test artifacts while preserving the exact `2` legitimate user drafts (`Arbisoft`, `Ascent Solar Technologies`).
3. Re-run `PRAGMA integrity_check` and verify `discovered_leads = 149`, `discovery_jobs = 6`, `outreach_drafts = 2`, and historical FK rows `124` & `125` untouched.

