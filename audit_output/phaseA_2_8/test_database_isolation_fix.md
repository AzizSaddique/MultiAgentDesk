# Phase A.2.8 — Test Database Isolation Fix Report

**Project:** AgentDesk  
**Phase:** A.2.8 — Pre-A.3 Critical Hygiene Remediation  
**Date:** 2026-11-30

---

## 1. Root Cause Summary

Two structural flaws permitted automated tests to write to `storage/dispatches.db`:
1. `backend/main.py:85,117` (`_init_draft_storage()` and `_persist_draft()`) hardcoded `os.path.join(storage_dir, "dispatches.db")` instead of using `global_dispatch_tracker.db_path`. Even when tests monkeypatched `global_dispatch_tracker` to an isolated `tmp_path` SQLite file, `_persist_draft()` still opened and wrote to production `storage/dispatches.db`.
2. `backend/tests/conftest.py` did not isolate `AGENTDESK_DB_PATH` prior to backend module import, nor did it block direct read-write `sqlite3.connect()` calls targeting `storage/dispatches.db` during test execution.

---

## 2. Implemented Remediation

### 2.1 `backend/dispatch_tracker.py`
- Added `get_production_db_path()`, `is_production_db_path(path)`, and `assert_not_blocked_production_db(path)` helpers.
- Updated `_get_default_db_path()` to honor `AGENTDESK_DB_PATH` when configured, falling back to `storage/dispatches.db` for normal production operation.
- Enforced `assert_not_blocked_production_db(resolved_path)` inside `DispatchTracker.__init__()` so test mode (`AGENTDESK_BLOCK_PROD_DB=1`) fails fast with `RuntimeError` if anything targets production storage.
- Exposed public `@property def db_path(self) -> Optional[str]` on `DispatchTracker`.

### 2.2 `backend/main.py`
- Added `_resolve_draft_db_path()` which resolves the database path exclusively from `global_dispatch_tracker.db_path` (or `AGENTDESK_DB_PATH`) and checks `assert_not_blocked_production_db()`.
- Refactored `_init_draft_storage()` and `_persist_draft()` to use `_resolve_draft_db_path()`.
- Production application behavior is 100% preserved (in production, `global_dispatch_tracker.db_path` resolves to `storage/dispatches.db`).

### 2.3 `backend/tests/conftest.py`
- Configured a session-scoped temporary directory (`tempfile.mkdtemp(prefix="agentdesk_pytest_db_")`, cleaned up via `atexit`) **before** any `backend.*` imports.
- Set `AGENTDESK_DB_PATH` to the temp session database and `AGENTDESK_BLOCK_PROD_DB=1`.
- Installed a strict `_guarded_sqlite_connect()` wrapper around `sqlite3.connect` that raises `PermissionError` if any automated test attempts to open the canonical production `storage/dispatches.db` without explicit read-only URI mode (`uri=True` + `mode=ro`).

---

## 3. Regression Tests Added (`backend/tests/test_hygiene_remediation.py`)

1. `test_production_db_direct_write_blocked_during_tests`: Confirms both `sqlite3.connect(prod_db)` (`PermissionError`) and `DispatchTracker(db_path=prod_db)` (`RuntimeError`) are strictly blocked during tests.
2. `test_persist_draft_writes_only_to_isolated_db_not_production`: Persists drafts via both `_persist_draft()` and `POST /api/outreach/draft`, asserting drafts land in the isolated `tmp_path` SQLite file and `storage/dispatches.db` remains byte-for-byte identical (SHA-256 unchanged).

---

## 4. Empirical Verification

- Pre-test `storage/dispatches.db` SHA-256: `00d57835a22450734d74693b9ac662acbfcf72313a1b1dc4b4d06f6960afc6c9`
- Post-test `storage/dispatches.db` SHA-256 (after running all 229 tests + targeted suites): `00d57835a22450734d74693b9ac662acbfcf72313a1b1dc4b4d06f6960afc6c9` (**EXACT MATCH — 0 bytes modified**).

