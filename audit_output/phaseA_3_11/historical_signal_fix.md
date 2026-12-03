# Phase A.3.11 — Task 3: Historical Funding Signal Leakage Remediation (`A310-03`)

**Modified File:** `backend/intelligence/signal_detector.py`

---

## 1. Root Cause Recap
On compact active pages (e.g., `<p>In 2019 we raised $5M Series A.</p><footer>© 2026 CompactCo Inc.</footer>`), the ±120-character window around `"Series A"` included the adjacent `<footer>© 2026</footer>` text. `local_years` contained `[2019, 2026]`, skipping the `max_local_year <= current_year - 2` check and falling through to `snapshot.copyright_year == 2026`, which misclassified the 2019 Series A as `"current"` (`5/15` pts). Additionally, footer-only funding text could trigger buying signals, and combining all match windows into one string could let a historical paragraph and a current paragraph on the same page interfere with each other.

---

## 2. Implemented Changes

1. **Footer & Copyright Exclusion (`_extract_buying_signal_text`):**
   - Extracts page-level `<time>` / JSON-LD dates from the full document first, then decomposes `<footer>`, `[role="contentinfo"]`, `<script>`, `<style>`, and `<noscript>` elements before extracting buying-signal search text.
   - Strips inline copyright clauses (`INLINE_COPYRIGHT_RE`) from non-footer lines as well, preserving HTML block boundaries via `get_text("\n", strip=True)`.
   - Result: footer-only funding/hiring language NEVER creates a buying signal, and footer copyright years NEVER contaminate body clauses.

2. **Exact Per-Match Clause Extraction (`_extract_match_clause`):**
   - Extracts only the enclosing sentence/line around each regex match (bounded by `\n`, `.`, `!`, `?`, `;`), preventing unrelated paragraphs from bleeding years into the match's freshness context.

3. **Clause-Level Freshness Precedence (`_classify_evidence_freshness`):**
   - Strips any remaining copyright string from `snippet_window`.
   - Evaluates explicit years in the matched clause (selecting the year nearest to the match offset when multiple years appear in one sentence).
   - If the clause cites a historical year (`<= current_year - 2`), returns **`("historical", best_str)` immediately** — never overridden by a modern page footer or copyright year.
   - Preserves `current`, `stale`, `historical`, and `undated` statuses, evidence traceability, and confidence scoring without rejecting a page merely because its footer has a year.

4. **Freshness-Bucketed Signal Emission:**
   - Buckets hiring and expansion matches separately by `freshness_status` (`current`, `historical`, `stale`, `undated`) so separate current evidence and historical evidence on the same page are BOTH accurately preserved without overriding each other.

