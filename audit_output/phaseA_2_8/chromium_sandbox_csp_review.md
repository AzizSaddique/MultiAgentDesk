# Phase A.2.8 — Chromium Sandbox, Tauri CSP, and FastAPI Security Headers Review

**Project:** AgentDesk  
**Phase:** A.2.8 — Pre-A.3 Critical Hygiene Remediation  
**Date:** 2026-11-30

---

## 1. Playwright Chromium `--no-sandbox` Review (SAFE FIX IMPLEMENTED)

### Investigation
- `backend/providers/playwright_scraper.py:397` and `backend/tests/test_playwright_egress.py:232,266` passed `"--no-sandbox"` to headless Chromium, disabling Chromium's native Windows AppContainer/Job-Object renderer sandbox.
- **Empirical Verification on Windows 11:** Launched Playwright Chromium **without** `--no-sandbox` routed through `SecureEgressProxy`: Chromium initialized cleanly, blocked loopback (`HTTP 403`), and passed all `13/13` egress tests + `test_playwright_provider.py` (`14/14`).

### Change Applied
- Removed `"--no-sandbox"` from `backend/providers/playwright_scraper.py` (also removed duplicate `"--disable-webrtc"` since `SecureEgressProxy.get_chromium_launch_args()` already supplies `--disable-webrtc`) and from `backend/tests/test_playwright_egress.py`.
- Added regression assertion in `test_hygiene_remediation.py` verifying `"--no-sandbox" not in launch_args` while proxy/WebRTC hardening flags remain present.

---

## 2. FastAPI OWASP Security Headers Review (SAFE FIX IMPLEMENTED)

### Investigation
- FastAPI responses in `backend/main.py` previously lacked OWASP defensive headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`, `Content-Security-Policy`, `Cache-Control`).

### Change Applied
- Added `_apply_security_headers(response, path)` in `backend/main.py` applied across all responses (public `/health`, authenticated `/api/*`, `OPTIONS`, and unauthenticated `401` responses):
  - `X-Content-Type-Options: nosniff`
  - `X-Frame-Options: DENY`
  - `Referrer-Policy: no-referrer`
  - `Permissions-Policy: geolocation=(), microphone=(), camera=()`
  - `Content-Security-Policy: default-src 'none'; frame-ancestors 'none'` (applied on all routes except `/docs`, `/redoc`, `/openapi.json`)
  - `Cache-Control: no-store` on `/api/*` routes (via `setdefault`, preserving explicit export headers).
- Verified via `test_fastapi_owasp_security_headers_present` and full `229/229` regression suite + CORS compatibility.

---

## 3. Tauri WebView CSP Review (`src-tauri/tauri.conf.json:26`) — DOCUMENTED FOR ARCHITECTURAL REFACTOR

### Investigation
Inspecting `index.html` and `src/` revealed two concrete frontend architectural dependencies:
1. **External Font CDN (`index.html:7-9`):** Loads `Plus Jakarta Sans` and `JetBrains Mono` stylesheets and font binaries from `https://fonts.googleapis.com` and `https://fonts.gstatic.com`.
2. **Inline React Style Attributes (7 UI components):** `AgentDetail.tsx`, `EnvironmentStatus.tsx`, `Header.tsx`, `LeadDiscovery.tsx`, `OutreachConsole.tsx`, `OutreachHistory.tsx`, and `Sidebar.tsx` use React `style={{ ... }}` inline style attributes.

### Decision (Strict Compliance with Phase A.2.8 Rules)
- Enforcing a strict Tauri CSP without `'unsafe-inline'` today would break inline UI layout across 7 components, and omitting Google Fonts origins would break typography.
- Conversely, adding `'unsafe-inline'` or external third-party origins to CSP would introduce unsafe CSP exceptions (explicitly prohibited by Phase A.2.8).
- Therefore, `src-tauri/tauri.conf.json` was **not modified** in Phase A.2.8.
- **Recommended Architectural Remediation (Phase A.3 / Packaging):**
  1. Self-host `Plus Jakarta Sans` and `JetBrains Mono` as local bundled Vite assets (eliminating external font network requests).
  2. Migrate inline `style={{ ... }}` properties in the 7 React components to static CSS classes.
  3. Enable a strict, exception-free Tauri CSP in `src-tauri/tauri.conf.json`:
     `default-src 'self'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self' data:; connect-src 'self' http://127.0.0.1:8000 http://localhost:8000`

