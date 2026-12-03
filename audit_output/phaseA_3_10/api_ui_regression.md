# Phase A.3.10 — API & UI Regression Verification

**Inspected Files:** `backend/main.py`, `src/services/api.ts`, `src/types/agent.ts`, `src/components/LeadDiscovery.tsx`, `src/components/LeadIntelligencePanel.tsx`.

---

## 1. Confirmed High-Severity UI Runtime Regression Found in Phase A.3.10

### FINDING A310-02 (HIGH) — `LeadIntelligencePanel` `useEffect` Cleanup Race Permanently Locks `isEnriching` Spinner & Drops Results
- **Files & Functions:**
  - `src/components/LeadIntelligencePanel.tsx` (lines 130–175)
  - `src/components/LeadDiscovery.tsx` (lines 123, 604–608, 1192–1195)
- **Exact Code-Level Reproduction Trace:**
  ```tsx
  // LeadIntelligencePanel.tsx:130-175
  useEffect(() => {
    if (!initialLeadIdsToEnrich || initialLeadIdsToEnrich.length === 0) {
      return;
    }
    const leadIdsBatch = [...initialLeadIdsToEnrich];
    let cancelled = false;
    // BUG: Calling this synchronously mutates parent pendingEnrichLeadIds -> []
    onPendingEnrichConsumed?.();

    setIsEnriching(true);
    enrichLeadsIntelligence({ lead_ids: leadIdsBatch, ... })
      .then((res) => {
        if (cancelled) return; // <-- ALWAYS TRUE!
        setActiveReport(res.reports[0]);
        loadCompanies();
      })
      .finally(() => {
        if (!cancelled) setIsEnriching(false); // <-- NEVER RUNS!
      });

    return () => {
      cancelled = true; // <-- TRIGGERED IMMEDIATELY WHEN initialLeadIdsToEnrich BECOMES []!
      onPendingEnrichConsumed?.();
    };
  }, [initialLeadIdsToEnrich]);
  ```
- **Runtime Impact:** Clicking `Enrich Selected` in `LeadDiscovery` mounts `<LeadIntelligencePanel initialLeadIdsToEnrich={[...]} />`. Line 137 synchronously calls `setPendingEnrichLeadIds([])` in the parent, causing React to re-render `LeadIntelligencePanel` with `initialLeadIdsToEnrich = []` on the very next tick **while the HTTP request is still in flight**. Because `initialLeadIdsToEnrich` is the `useEffect` dependency, React immediately runs the cleanup function (line 171: `cancelled = true`). When the backend responds, `.then()`, `.catch()`, and `.finally()` all short-circuit on `cancelled === true` — **leaving `isEnriching` stuck at `true` forever (infinite spinner) and never displaying the enriched dossier or refreshing the companies list!**
- **Why `tsc` & `npm run build` Missed It:** This is a React lifecycle state-machine bug, syntactically and type-wise valid.
- **Recommended Fix:** Separate mount-lifecycle tracking from prop-consumption tracking:
  1. Track unmount with `const isMountedRef = useRef(true)` cleaned up strictly in `useEffect(() => () => { isMountedRef.current = false; }, [])`.
  2. Call `onPendingEnrichConsumed?.()` to clear parent state without setting `cancelled = true` on prop change (use `isMountedRef.current` inside `.then()`/`.catch()`/`.finally()` instead, and guard against duplicate triggers with a `lastConsumedKeyRef`).
  3. Always call `setIsEnriching(false)` in `.finally()` whenever `isMountedRef.current` is `true`.

---

## 2. Backend API & UI Feature Verification Matrix

| Control / Feature | Observed Result | Verdict |
| :--- | :--- | :---: |
| **Bearer Auth on All 9 `/api/intelligence/*` Routes** | Missing token, invalid Bearer token, and malformed `Basic` header all return `401` + `X-Content-Type-Options: nosniff` across all 9 routes | **PASS** |
| **Authenticated E2E Behavior Across All 9 Routes** | `taxonomy`, `enrich` (`422` & `200`), `companies`, `companies/{id}` (`200` & `404`), `report?format=markdown`, `re-enrich`, `duplicates`, `duplicates/resolve`, `export-csv` all pass | **PASS** |
| **CSV Formula Safety & Full Record Export** | Escapes `=`, `+`, `-`, `@` formulas AND exports all `105` rows (no 100-row cap) | **PASS** |
| **UI Epistemic Separation & Buying Signals Rendering** | `LeadIntelligencePanel.tsx` separates `Verified Facts` vs `Inferred Opportunities`, renders `verified_buying_signals` in `overview` & `facts` tabs with freshness/dates/source URLs, shows unverified registration notice & `score.contradictions` | **PASS** |
| **Duplicate Resolution Operator Approval** | Explicit `Merge Canonical` / `Keep Separate` controls; zero auto-merge | **PASS** |
| **Pending Enrichment Lifecycle (`Enrich Selected`)** | **Broken by `useEffect` cleanup race (`cancelled = true` fired mid-flight)** | **FAIL (A310-02)** |
| **TypeScript & Vite Production Build** | `npx tsc --noEmit` (Exit `0`), `npm run build` (`41 modules`, `2.87s`, Exit `0`) | **PASS** |

