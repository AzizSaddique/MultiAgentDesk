# Phase A.3.11 — Task 2: React Enrichment Lifecycle Fix (`A310-02`)

**Modified Files:**
- `src/components/LeadIntelligencePanel.tsx`
- `src/components/LeadDiscovery.tsx`

---

## 1. Root Cause Recap
In Phase A.3.9, `LeadIntelligencePanel.tsx` called `onPendingEnrichConsumed?.()` synchronously inside `useEffect(..., [initialLeadIdsToEnrich])`, which caused parent `LeadDiscovery.tsx` to set `pendingEnrichLeadIds = []` while `enrichLeadsIntelligence()` was still in flight. React immediately ran the effect cleanup (`cancelled = true`), aborting `.then()`, `.catch()`, and `.finally()` — permanently locking `isEnriching = true` (infinite spinner) and dropping completed enrichment results.

---

## 2. Implemented Fix

### A. Decoupled Lifecycle & Mount Tracking (`src/components/LeadIntelligencePanel.tsx`)
1. **Dedicated Mount Ref (`isMountedRef`):**
   - Maintained strictly in a mount-only effect (`useEffect(() => { isMountedRef.current = true; return () => { isMountedRef.current = false; }; }, [])`).
   - Guards all async state updates (`loadCompanies`, `loadDuplicates`, `fetchIntelligenceTaxonomy`, pending lead enrichment, `handleEnrichUrls`) so actual component unmounts never update state on an unmounted component.
2. **Duplicate-Consumption Prevention Without Request Cancellation (`inFlightBatchKeyRef` & `lastConsumedBatchKeyRef`):**
   - Deduplicates and normalizes `initialLeadIdsToEnrich` into `leadIdsBatch` and computes `batchKey = leadIdsBatch.join(',')`.
   - If `batchKey` matches `inFlightBatchKeyRef.current` or `lastConsumedBatchKeyRef.current`, clears parent pending IDs without starting a duplicate API call.
   - Otherwise records both refs and notifies `onPendingEnrichConsumedRef.current?.()` to clear parent state **without attaching a prop-change cleanup that cancels the started request**.
3. **Eliminated Stale Closures:**
   - Stored latest `selectedMarkets`, `selectedServices`, `loadCompanies`, `loadDuplicates`, and `onPendingEnrichConsumed` in render-updated refs.
4. **Reliable Spinner Cleanup & Partial Failure Visibility:**
   - `.finally()` unconditionally clears `inFlightBatchKeyRef.current = ''` and sets `setIsEnriching(false)` whenever `isMountedRef.current` is `true` (covering success, partial success, and API failure).
   - Added `formatEnrichmentBanner()` surfacing partial failure counts AND exact failed target error messages, and kept failed targets in `urlInput` during URL batch runs for easy recovery.

### B. Tab-Switch State Preservation (`src/components/LeadDiscovery.tsx`)
- Added `hasOpenedIntelligence` state and stable `handlePendingEnrichConsumed = useCallback(() => setPendingEnrichLeadIds([]), [])`.
- Once Lead Intelligence is opened (via tab click or `Enrich Selected`), `<LeadIntelligencePanel />` stays mounted inside a visibility-toggled container (`display: workspaceMode === 'intelligence' ? 'block' : 'none'`) so switching between `Lead Discovery Pipeline` and `Lead Intelligence Engine` never loses completed results, active dossiers, or in-flight enrichment progress.

