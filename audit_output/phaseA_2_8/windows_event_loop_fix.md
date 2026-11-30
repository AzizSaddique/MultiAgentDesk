# Phase A.2.8 — Windows Event Loop Configuration Fix Report

**Project:** AgentDesk  
**Phase:** A.2.8 — Pre-A.3 Critical Hygiene Remediation  
**Date:** 2026-11-30

---

## 1. Root Cause Analysis

`backend/main.py` lines 13–19 previously executed an unconditional module import-time side effect:
```python
if sys.platform == "win32":
    try:
        if not isinstance(asyncio.get_event_loop_policy(), asyncio.WindowsSelectorEventLoopPolicy):
            asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    except Exception:
        pass
```
On Windows (Python 3.13.5), the native default policy is `WindowsProactorEventLoopPolicy`, which supports both network sockets and `asyncio.create_subprocess_exec()` (required by Playwright). Mutating the process-global policy to `WindowsSelectorEventLoopPolicy` on import broke any subsequent Playwright subprocess call running directly on the active asyncio loop — causing 2 browser tests in `backend/tests/test_playwright_egress.py` to fail with `NotImplementedError` during unified `pytest backend/tests` execution.

---

## 2. Implemented Remediation

- **Removed import-time global policy mutation** from `backend/main.py:13-19`.
- **Preserved production Playwright resilience:** `PlaywrightResearchProvider.search()` in `backend/providers/playwright_scraper.py:311-344` retains its `_is_selector_loop(loop)` detection and dedicated `ProactorEventLoop` worker-thread delegation, so production scraping works reliably under **both** `ProactorEventLoop` and any external `SelectorEventLoop` server runner.
- **Zero tests skipped or weakened:** All 13 egress tests in `test_playwright_egress.py` and all 14 provider tests in `test_playwright_provider.py` run with their original assertions completely intact.

---

## 3. Regression Verification

- Added `test_importing_backend_main_preserves_windows_proactor_policy` in `backend/tests/test_hygiene_remediation.py`.
- Unified full suite execution (`pytest backend/tests -q`):
  - **Collected:** `229` (`221` original + `8` new A.2.8 tests)
  - **Passed:** `229` (`100%`)
  - **Failed:** `0`
  - **Skipped:** `0`
  - **Previously failing tests now passing in unified run:**
    - `backend/tests/test_playwright_egress.py::test_browser_fails_closed_when_proxy_unavailable[asyncio]` — **PASSED**
    - `backend/tests/test_playwright_egress.py::test_browser_loopback_and_metadata_blocked_by_proxy[asyncio]` — **PASSED**

