# Phase A.2.8 — SecureEgressProxy Lifecycle Leak Fix Report

**Project:** AgentDesk  
**Phase:** A.2.8 — Pre-A.3 Critical Hygiene Remediation  
**Date:** 2026-11-30

---

## 1. Defects Identified

1. **`backend/providers/playwright_scraper.py` (Lines 392–404 vs 643–658):**
   `egress_proxy = SecureEgressProxy(); await egress_proxy.start()` executed *before* entering `async with async_playwright() as p:`, whereas `await egress_proxy.stop()` resided in an *inner* `finally` block inside `async with async_playwright()`. If `async_playwright().__aenter__()` raised an exception (e.g., driver initialization failure or `NotImplementedError`), `egress_proxy.stop()` was never called, leaking a listening loopback TCP server until process exit.
2. **`backend/security/egress_proxy.py` (`stop()` & `_handle_client()`):**
   `stop()` called `await self.server.wait_closed()` *before* closing `self._active_connections` and did not track/cancel active client handler tasks. On Python 3.12+/3.13, `server.wait_closed()` blocks until accepted client transports close, creating a hang/leak risk if a client socket stalls during shutdown.

---

## 2. Implemented Remediation

### 2.1 `backend/providers/playwright_scraper.py`
- Moved `await egress_proxy.stop()` into an **outer `finally` block** wrapping the entire proxy + Playwright lifecycle while keeping `context.close()` and `browser.close()` inside the inner `finally` block (so Playwright closes browsers while its driver is still alive, and `egress_proxy` always stops regardless of where an exception occurs).
- Removed unused `import urllib.request` (line 12).

### 2.2 `backend/security/egress_proxy.py`
- Added `self._active_tasks` tracking in `_handle_client()` (with explicit `asyncio.CancelledError` handling and `finally` discard).
- Reordered `SecureEgressProxy.stop()` to:
  1. Mark `self.is_running = False`, clear `self.server` / `self.actual_port`, and call `server.close()`.
  2. Close all active client streams (`self._active_connections`) **before** awaiting `wait_closed()`.
  3. Cancel and drain all pending client-handler tasks (`self._active_tasks`) with a bounded `2.0s` timeout.
  4. Await `server.wait_closed()` with a bounded `2.0s` timeout.

---

## 3. Lifecycle Failure Regression Tests (`backend/tests/test_hygiene_remediation.py`)

All four failure phases plus hung-client shutdown were empirically tested and passed:
1. `test_proxy_closed_when_async_playwright_entry_fails` — `async_playwright().__aenter__()` raises `RuntimeError` → proxy stops cleanly (`is_running=False`, `server=None`).
2. `test_proxy_closed_when_chromium_launch_fails` — `p.chromium.launch()` raises `RuntimeError` → proxy stops and loopback TCP port refuses connections.
3. `test_proxy_closed_when_page_navigation_and_shutdown_fail` — both `page.goto()` and `browser.close()` / `context.close()` raise `RuntimeError` → proxy still stops cleanly and loopback TCP port refuses connections.
4. `test_proxy_stop_closes_active_hung_client_connections` — raw TCP client held open idle during `proxy.stop()` → completes in `< 3.0s` without hanging, closes listening socket, and leaves `0` active connections and `0` active tasks.
5. Fail-closed behavior verified intact via `test_playwright_egress.py` (`13/13 passed`).

