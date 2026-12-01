# Phase A.3.8 — API & UI Integration Audit

**Audit Date:** 2026-11-30  
**Scope:** `backend/main.py` (all 9 `/api/intelligence/*` routes + `/api/discovery/transfer-outreach`), `src/services/api.ts`, `src/components/LeadDiscovery.tsx`, `src/components/LeadIntelligencePanel.tsx`, and TypeScript/Rust build checks.

---

## 1. Backend API Route Inventory & End-to-End Audit

All 9 Phase A.3 endpoints in `backend/main.py` (lines 1265–1380) sit behind `enforce_bearer_auth` (`backend/main.py:194-249`):

| Route | Method | Auth Enforced | Frontend Client Wired (`src/services/api.ts`) | E2E Probe Status | Notes |
| :--- | :---: | :---: | :---: | :---: | :--- |
| `/api/intelligence/taxonomy` | `GET` | Yes (`401`) | `fetchIntelligenceTaxonomy()` (L899) | **PASS** | Returns 5 target markets & 6 services. |
| `/api/intelligence/enrich` | `POST` | Yes (`401`) | `enrichLeadsIntelligence()` (L910) | **PASS (with caveats)** | Returns `422` when both `lead_ids` and `urls` are empty; Probe 11 confirmed `file://` rejected, but raw `ValueError` leaked in `errors[]` (Finding SEC-03) and SSRF-blocked HTTP IPs persist junk company rows (Finding SEC-02). |
| `/api/intelligence/companies` | `GET` | Yes (`401`) | `fetchIntelligenceCompanies()` (L947) | **PASS** | Supports filtering by `country`, `tier`, `min_score`, `service`, `tech`, `activity_status`, `exclude_competitors`, `has_decision_maker`, `search`, `page`, `page_size`. |
| `/api/intelligence/companies/{id}` | `GET` | Yes (`401`) | `fetchCompanyIntelligenceReport()` (L973) | **PASS** | Returns full `LeadIntelligenceReport` JSON or `404`. |
| `/api/intelligence/companies/{id}/report` | `GET` | Yes (`401`) | **Not wired in `api.ts`** | **PASS** | Probe 11 verified `?format=markdown` returns `200`, `text/markdown`, `Content-Disposition: attachment`. UI downloads `.md` client-side instead (Finding UI-03). |
| `/api/intelligence/companies/{id}/re-enrich` | `POST` | Yes (`401`) | `reEnrichCompanyIntelligence()` (L984) | **PASS (caveat)** | Appends duplicate `lead_evidence` rows across runs (Finding ARCH-04). |
| `/api/intelligence/duplicates` | `GET` | Yes (`401`) | `fetchIntelligenceDuplicates()` (L995) | **PASS (caveat)** | Misses same-country duplicate pair inside 3-company groups (Finding ARCH-02). |
| `/api/intelligence/duplicates/resolve` | `POST` | Yes (`401`) | `resolveIntelligenceDuplicate()` (L1006) | **PASS** | Requires explicit `merge` or `keep_separate` action — zero silent auto-merging of uncertain pairs. |
| `/api/intelligence/export-csv` | `GET` | Yes (`401`) | `downloadIntelligenceCsv()` (L1029) | **PASS (caveat)** | Probe 11 confirmed `=CMD|' /C calc'!A0` escaped as `'=CMD|...`; silently truncates at 100 rows (Finding SEC-05). |

---

## 2. Frontend Architecture, Epistemic Separation & Outreach Safety Check

### Verified Controls
- **TypeScript & Production Bundle (`npm run build`):** Passed with **0 errors** (`41 modules transformed`, built in `802ms`).
- **Tauri Rust Desktop Shell (`cargo check`):** Passed with **0 errors** (`0.46s`).
- **Epistemic Labeling:** `LeadIntelligencePanel.tsx` separates `Verified Facts` (L648–653, L703–765) from `Inferred Opportunities` (L655–660, L767–792) with explicit epistemic banners (`L705–707`, `L769–771`).
- **Human Confirmation for Duplicates:** Duplicate queue (`L368–404`) requires explicit `Merge Canonical` or `Keep Separate` button clicks.
- **Human Approval Gate Preserved:** No automatic email dispatch button exists anywhere in `LeadIntelligencePanel.tsx`. The `Review Outreach Gate` button (`L621–632`) only navigates to the Outreach approval view; `POST /api/discovery/transfer-outreach` always creates `status = "drafted"`.
- **Markdown & CSV Exports:** Markdown report (`report_builder.py`) includes full source URLs and timestamps; CSV export includes canonical domain, score breakdown columns, and RFC 4180 formula neutralization.

---

## 3. Confirmed API & UI Findings

### FINDING UI-01 (MEDIUM) — `verified_buying_signals` Is Never Rendered in Any Visual Dossier Tab
- **File & Function:** `src/components/LeadIntelligencePanel.tsx` (lines 639–797).
- **Evidence:** The backend populates `activeReport.verified_buying_signals` (`LeadSignal[]` for hiring, expansion, compliance, ATS signals) and counts it in the table (`item.buying_signal_count`, line 563). However, inspecting the entire `LeadIntelligencePanel.tsx` component confirms `activeReport.verified_buying_signals` is **never referenced or rendered** in the `overview`, `facts`, or `opportunities` tabs! An operator sees `"2 buying"` in the ranked table, clicks `Dossier`, checks `Verified Facts` and `Inferred Opportunities`, and finds **zero buying signals** unless they switch to the raw `Markdown Report` `<pre>` tab.
- **Reproduction Method:** Search `src/components/LeadIntelligencePanel.tsx` for `verified_buying_signals` → `0` matches.
- **Recommended Remediation:** Render a dedicated **"Observed Buying & Momentum Signals"** section in the `facts` tab (or a dedicated badge + section in `overview`) displaying each signal's title, recency/status, explanation, cited `source_url`, and timestamp.

### FINDING UI-02 (MEDIUM) — `pendingEnrichLeadIds` Is Never Cleared, Re-Triggering Enrichment on Tab Switch
- **File & Function:** `src/components/LeadDiscovery.tsx` (lines 123, 604–608, 1192–1195) and `src/components/LeadIntelligencePanel.tsx` (lines 128–155).
- **Evidence:** Clicking `Enrich Selected` in `LeadDiscovery.tsx:1193` calls `setPendingEnrichLeadIds(Array.from(selectedLeadIds))` and switches `workspaceMode` to `'intelligence'`. Neither `LeadDiscovery.tsx` nor `LeadIntelligencePanel.tsx` ever clears `pendingEnrichLeadIds` after the batch finishes. Because `workspaceMode === 'discovery'` unmounts `<LeadIntelligencePanel />`, switching back to `Lead Intelligence Engine` re-mounts the component with the stale `initialLeadIdsToEnrich` array and **automatically re-runs live network enrichment** against the exact same leads without user confirmation!
- **Reproduction Method:** Select leads in Discovery → click `Enrich Selected` → wait for completion → click `Lead Discovery Pipeline` tab → click `Lead Intelligence Engine` tab → `useEffect` at `LeadIntelligencePanel.tsx:128` fires `enrichLeadsIntelligence()` a second time!
- **Recommended Remediation:** Pass an `onPendingEnrichConsumed={() => setPendingEnrichLeadIds([])}` callback prop from `LeadDiscovery.tsx` and invoke it immediately when `LeadIntelligencePanel.tsx` consumes `initialLeadIdsToEnrich`.

### FINDING UI-03 (LOW) — Missing Pagination UI, Missing Contact `source_url` Links, and Unused Backend Markdown Route
- **File & Function:** `src/components/LeadIntelligencePanel.tsx` (lines 94–95, 237–247, 714–727) and `src/services/api.ts`.
- **Evidence:**
  1. `loadCompanies()` hardcodes `page: 1, page_size: 50` (L94–95) with no Next/Previous pagination UI, making companies beyond rank 50 unreachable in the UI.
  2. Contact cards in the `facts` tab (`L714–727`) omit clickable `c.source_url` links (unlike `verified_facts` at L756), hindering quick human verification of where an email/executive was found.
  3. `GET /api/intelligence/companies/{company_id}/report?format=markdown` (`backend/main.py:1330`) has no client wrapper in `src/services/api.ts`; `handleDownloadMarkdown()` (`L237–247`) builds a client-side Blob from `report.markdown_report` instead.
- **Recommended Remediation:** Add table pagination controls driven by `res.total` / `page_size`, render clickable `c.source_url` links on every contact card, and either wire the backend Markdown endpoint in `api.ts` or document it as an API-only export endpoint.

### FINDING UI-04 (LOW) — Header Market & Service Chips Only Affect New Enrichments, Not the Table Below
- **File & Function:** `src/components/LeadIntelligencePanel.tsx` (lines 293–325 vs. 448–467).
- **Evidence:** The prominent `Target Markets` and `Agency Service Alignment Focus` chip bars at the top of `LeadIntelligencePanel.tsx` only populate `selectedMarkets`/`selectedServices` for `handleEnrichUrls()`, while the companies table below uses separate dropdown filters (`filterCountry`, `filterService`). Operators clicking the top chips expecting the table to filter see no table change.
- **Recommended Remediation:** Label the top chip section explicitly as `"Enrichment Scope (Applied to New URL / Lead Analysis)"` or place it inside the URL analyzer card so its scope is unambiguous.

