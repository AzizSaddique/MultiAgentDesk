# Phase A.3.9 — UI & API Regression Report

**Affected Files:**
- `src/types/agent.ts`
- `src/components/LeadIntelligencePanel.tsx`
- `src/components/LeadDiscovery.tsx`
- `backend/main.py`
- `backend/tests/test_lead_intelligence.py`
- `backend/tests/test_lead_intelligence_remediation.py`

---

## 1. Frontend UI Remediations (UI-01, UI-02, TypeScript Sync)

### A. Render `verified_buying_signals` in Dossier UI (UI-01)
- Updated `src/components/LeadIntelligencePanel.tsx` to render `activeReport.verified_buying_signals` prominently in **both** the `overview` tab and the `facts` tab, displaying signal category, freshness badge (`current`), `evidence_date`, confidence percentage, explanation, and clickable `source_url` links resolved from cited `verified_facts`.

### B. Clear `pendingEnrichLeadIds` Safely Across All Lifecycle Paths (UI-02)
- Added `onPendingEnrichConsumed?: () => void` prop on `LeadIntelligencePanel` wired in `LeadDiscovery.tsx` as `onPendingEnrichConsumed={() => setPendingEnrichLeadIds([])}`.
- Invoked `onPendingEnrichConsumed?.()` upon starting batch consumption, inside `.finally()` (covering both completion and failure), AND inside the `useEffect` cleanup function (`cancelled = true`, covering cancellation/tab-switch unmount). Switching between `Lead Discovery Pipeline` and `Lead Intelligence Engine` can no longer re-trigger live network enrichment.

### C. Epistemic Honesty & Source Traceability Upgrades in Dossier UI
- Added explicit unverified-registration disclosure banner in `overview` tab whenever `company.registration_id && !company.registry_verified`.
- Added `score.contradictions` alert box in `overview` tab.
- Added clickable `source_url` links and explicit `mailbox_verified: false` clarity on every contact card in `facts` tab.
- Added `evidence_strength` and `context` metadata on detected tech-stack pills.
- Synchronized `src/types/agent.ts` interfaces cleanly (`npx tsc --noEmit` and `npm run build` pass with 0 errors).

---

## 2. Backend API & Authorization Regression Coverage (TST-01, TST-02)

All 9 `/api/intelligence/*` endpoints are now covered by both **negative authorization tests** (missing token, wrong Bearer token, malformed `Basic` header -> `401` + `X-Content-Type-Options: nosniff`) AND **authenticated E2E route tests**:

| Endpoint | Negative Auth (`401` x3) | Authenticated E2E Test |
| :--- | :---: | :---: |
| `GET /api/intelligence/taxonomy` | PASS | PASS (`200`, 5 markets, 6 services) |
| `POST /api/intelligence/enrich` | PASS | PASS (`422` empty, `200` mocked URLs) |
| `GET /api/intelligence/companies` | PASS | PASS (`200`, total & filtering) |
| `GET /api/intelligence/companies/{company_id}` | PASS | PASS (`200` report, `404` missing) |
| `GET /api/intelligence/companies/{company_id}/report?format=markdown` | PASS | PASS (`200`, `text/markdown`, Markdown body) |
| `POST /api/intelligence/companies/{company_id}/re-enrich` | PASS | PASS (`200`, updated report) |
| `GET /api/intelligence/duplicates` | PASS | PASS (`200`, probable duplicate list) |
| `POST /api/intelligence/duplicates/resolve` | PASS | PASS (`200`, `keep_separate` action) |
| `GET /api/intelligence/export-csv` | PASS | PASS (`200`, escapes `=`, `+`, `-`, `@` formulas) |

### Grounded Outreach Handoff Compatibility (`backend/main.py`)
- Updated `VALID_DISCOVERED_EMAIL_STATUSES` and the grounded intelligence handoff in `/api/discovery/transfer-outreach` (`backend/main.py:939-977`) to recognize `"domain_mx_valid"` and `"syntax_valid_mx_unchecked"` while strictly preserving `status = "drafted"` (human approval gate intact).

