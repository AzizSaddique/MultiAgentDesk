# Phase A.3.9 — Company Identity Resolution & Duplicate Review Report

**Affected Module:** `backend/intelligence/identity_resolver.py`

---

## 1. Remediated Defects (Phase 3J — ARCH-02, ARCH-05, ARCH-06)

### A. All-Pairs Duplicate Detection Within Groups (ARCH-02)
- **Previous Bug:** `find_probable_duplicates()` picked `primary = group[0]` and only compared `group[0]` against `group[1:]`. In a 3-company group `[Alpha Motion Inc. (USA), Alpha Motion GmbH (Germany), Alpha Motion AG (Germany)]`, the Germany–Germany duplicate pair was completely missed.
- **Fix:** Replaced single-pivot iteration with full pairwise `(i, j)` comparison (`0 <= i < j < len(group)`) across three duplicate signals:
  1. Shared extracted `registration_id` across distinct domains in a compatible country (confidence `0.92` / `0.80`).
  2. Matching `normalized_name` in a compatible country (confidence `0.88` / `0.72`).
  3. Subdomains sharing the same registrable eTLD+1 root domain via `extract_registrable_domain()` (using `MULTI_PART_TLDS`, confidence `0.82`).

### B. Country & Legal-ID Constraints + Zero Silent Auto-Merging (ARCH-06)
- **Country constraint:** Companies with known differing countries (e.g., `USA` vs. `Germany`) are never flagged as duplicates or auto-merged.
- **Conflicting legal-ID constraint:** Companies in the same country with two distinct `registration_id` values (e.g., `HRB 111111` vs. `HRB 222222`) are treated as distinct legal entities and excluded from duplicate pairing.
- **No silent auto-merge on unverified cross-domain `registration_id`:** `resolve_or_create_company()` only auto-matches by `registration_id` when `registry_verified=True` AND `LOWER(country) = LOWER(?)`. Unverified regex `registration_id` matches across different domains are preserved as separate rows and surfaced in `find_probable_duplicates()` for explicit human confirmation (`merge` or `keep_separate`).

### C. Concurrent Domain Resolution Safety (Phase 3F)
- Wrapped `INSERT INTO companies` in `try ... except sqlite3.IntegrityError:` so simultaneous workers resolving the exact same `canonical_domain` converge cleanly onto the single canonical row instead of crashing or creating duplicates.

### D. Active eTLD+1 Helper Using `MULTI_PART_TLDS` (ARCH-05)
- Implemented `extract_registrable_domain()` leveraging `MULTI_PART_TLDS` (verified: `robotics.acme.co.uk -> acme.co.uk`, `robotics.siemens.de -> siemens.de`).

---

## 2. Verification Results
- `test_duplicate_resolution_all_pairs_and_constraints`: Verified 3-company `[USA, DE, DE]` finds `{DE1, DE2}` while excluding `USA`; distinct `HRB 111111` vs `HRB 222222` excluded; shared unverified `HRB 777777` across distinct domains NOT auto-merged and queued for operator review; `extract_registrable_domain("https://robotics.acme.co.uk") == "acme.co.uk"`.
- `test_identity_resolution_dedupe_and_explicit_merge`: Existing exact-domain dedupe, redirect domain aliasing, and explicit operator merge continue passing unchanged.

