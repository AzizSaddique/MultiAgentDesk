# Phase A.2.7 — Test Harness Root Cause Investigation

**Project:** AgentDesk  
**Phase:** A.2.7 — Installer Security & Final Independent Verification  
**Audit Date:** 2026-11-30

---

## 1. Executive Classification

Investigation of the Phase A.2.5 / A.2.6 Windows event-loop test failures (`219 passed, 2 failed` out of `221 collected`) yields a precise classification:

> **Classification:** **Combination of an Import-Time Side Effect (`backend/main.py:14-19`) AND a Test Harness Isolation Problem (`backend/tests/test_playwright_egress.py:222,256` + `anyio`).**  
> **Is it a Production Runtime Problem for `PlaywrightResearchProvider.search()`?** **NO** — production code in `backend/providers/playwright_scraper.py:311-344` explicitly detects `SelectorEventLoop` and delegates Playwright execution to a dedicated worker thread running `asyncio.ProactorEventLoop()`. However, it **IS** a latent architectural hazard for any future FastAPI endpoint or utility that calls `async_playwright()` or `asyncio.create_subprocess_exec()` directly on the main loop.

Additionally, this independent audit discovered a **second, previously unreported test-harness isolation defect**: `backend/main.py:114-123` (`_persist_draft()`) hardcodes the production SQLite path (`storage/dispatches.db`), causing pytest runs to leak synthetic test drafts into production `draft_records`.

---

## 2. Empirical Evidence for Issue 1: Windows Event-Loop Side Effect

### 2.1 Step-by-Step Policy Mutation Trace (Executed Live on Python 3.13.5 / Windows)
```powershell
python -c "import sys; sys.path.insert(0,'.'); import asyncio; print('1-Default:', type(asyncio.get_event_loop_policy()).__name__); from starlette.testclient import TestClient; print('2-After starlette:', type(asyncio.get_event_loop_policy()).__name__); from backend.main import app; print('3-After main:', type(asyncio.get_event_loop_policy()).__name__); from playwright.async_api import async_playwright; print('4-After playwright import:', type(asyncio.get_event_loop_policy()).__name__)"
```
**Actual Output:**
```
1-Default: WindowsProactorEventLoopPolicy
2-After starlette: WindowsProactorEventLoopPolicy
3-After main: WindowsSelectorEventLoopPolicy
4-After playwright import: WindowsSelectorEventLoopPolicy
```
And importing `backend/tests/test_playwright_egress.py` alone:
```
1-Default: WindowsProactorEventLoopPolicy
2-After egress import: WindowsProactorEventLoopPolicy
```

### 2.2 Exact Source Lines Responsible
1. **Import-Time Side Effect (`backend/main.py:13-19`):**
   ```python
   # On Windows, configure default policy to WindowsSelectorEventLoopPolicy to prevent WinError 87 socket crash
   if sys.platform == "win32":
       try:
           if not isinstance(asyncio.get_event_loop_policy(), asyncio.WindowsSelectorEventLoopPolicy):
               asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
       except Exception:
           pass
   ```
2. **Production Mitigation Already Present (`backend/providers/playwright_scraper.py:311-344`):**
   `PlaywrightResearchProvider.search()` checks `_is_selector_loop(loop)` (line 322) and spawns `asyncio.to_thread(_thread_worker)` with an explicit `asyncio.ProactorEventLoop()` (line 327). Thus production `/api/research/leads` live scraping does **not** crash under `WindowsSelectorEventLoopPolicy`.
3. **Direct Browser Invocation in Egress Tests (`backend/tests/test_playwright_egress.py:222-294`):**
   - `test_browser_fails_closed_when_proxy_unavailable` (line 223)
   - `test_browser_loopback_and_metadata_blocked_by_proxy` (line 257)
   Both tests invoke `async with async_playwright() as p:` directly inside `@pytest.mark.anyio`. When pytest collects earlier test modules (e.g., `test_authentication.py`, `test_lead_quality.py`) that import `backend.main`, the process-global policy switches to `WindowsSelectorEventLoopPolicy`. `anyio` inherits that policy and creates a `SelectorEventLoop`, whose `_make_subprocess_transport()` raises `NotImplementedError` on Windows when Playwright spawns `chrome.exe`.

### 2.3 Exact Observed Test Results (Reproduced in Phase A.2.7)
- **Standalone execution (`pytest backend/tests/test_playwright_egress.py -v`):** `13 passed, 0 failed` in `4.48s`.
- **Combined security suite (`pytest test_ssrf_protection.py test_authentication.py test_playwright_provider.py test_playwright_egress.py`):** `115 passed, 2 failed` in `3.33s`.
- **Unified full backend suite (`pytest backend/tests -q`):** `219 passed, 2 failed, 0 skipped` out of `221 collected` in `27.07s`.
  - Failed 1: `backend/tests/test_playwright_egress.py::test_browser_fails_closed_when_proxy_unavailable[asyncio]`
  - Failed 2: `backend/tests/test_playwright_egress.py::test_browser_loopback_and_metadata_blocked_by_proxy[asyncio]`

### 2.4 Proposed Fix (Documented Only — Not Applied During Audit)
1. **Preferred Clean Fix:** Move `asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())` in `backend/main.py:13-19` inside the `if __name__ == "__main__":` startup block (or Uvicorn entrypoint) so importing `backend.main` has zero global event-loop side effects.
2. **Defense-in-Depth Test Fixture:** In `backend/tests/conftest.py` (or `test_playwright_egress.py`), add a fixture or dedicated Proactor helper for Playwright browser tests that preserves all security assertions identically without skipping or weakening any test.

---

## 3. Newly Discovered Issue 2: Production SQLite Write Leak in `_persist_draft()`

During Phase A.2.7 database verification after running `pytest backend/tests`, `storage/dispatches.db` showed a new modification timestamp (`11/10/2026 10:11:55 PM`) and `draft_records` increased from `342` to `378` rows (+36 synthetic test drafts such as `draft-lead-history-1-1794330715` / `Apex Robotics Corp`).

### Root Cause (`backend/main.py:108-125`)
```python
def _persist_draft(draft):
    try:
        global_dispatch_tracker.save_draft(draft)
    except Exception:
        pass
    try:
        backend_dir = os.path.dirname(os.path.abspath(__file__))
        storage_dir = os.path.normpath(os.path.join(backend_dir, "..", "storage"))
        db_path = os.path.join(storage_dir, "dispatches.db")
        with sqlite3.connect(db_path, timeout=5.0) as conn:
            conn.execute(
                "INSERT OR REPLACE INTO draft_records (id, raw_json) VALUES (?, ?)",
                (draft.id, draft.model_dump_json())
            )
            conn.commit()
    except Exception:
        pass
```
Even though `test_outreach_history.py` and `test_outreach.py` monkeypatch `global_dispatch_tracker` to use an isolated `tmp_path` SQLite file, `_persist_draft()` bypasses `global_dispatch_tracker.db_path` and writes directly to the hardcoded production path `storage/dispatches.db`!

### Proposed Fix (Documented Only — Must Be Approved Before Applying)
Update `_init_draft_storage()` and `_persist_draft()` in `backend/main.py` to resolve `db_path = global_dispatch_tracker.db_path` (or remove the redundant direct `draft_records` write once consolidated into `DispatchTracker`) so test suites are 100% hermetically isolated from `storage/dispatches.db`.

