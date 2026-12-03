# Phase A.3.10 — Buying-Signal & Scoring Accuracy Verification

**Inspected Modules:** `backend/intelligence/signal_detector.py`, `backend/intelligence/scoring_engine.py`, `backend/intelligence/report_builder.py`.

---

## 1. Buying-Signal Freshness Verification

| Independent Fixture | Expected Behavior | Observed Result | Verdict |
| :--- | :--- | :--- | :---: |
| **Dormant 2019 Site (`© 2019` + 2019 Series A + hiring)** | `0` current buying signals, `0/15` pts, historical notes preserved | `verified_buying_signals = []`, `d4_pts = 0`, Historical Markdown section present | **PASS** |
| **Undated Hiring & Expansion Site (no dates anywhere)** | `freshness_status = "undated"`, `0/15` pts | `verified_buying_signals = []`, `d4_pts = 0` | **PASS** |
| **Active 2026 Site w/ `<time datetime='2026-10-15'>`** | `freshness_status = "current"`, earns buying-signal pts | `len(verified_buying_signals) >= 2`, `d4_pts >= 12` | **PASS** |
| **Compact Active 2026 Page w/ 2019 Expansion (`D1_compact_2019_with_2026_footer`)** | Historical `2019` Series A must NOT count as current (`0` pts) | **Emitted `"Commercial Expansion / Funding Momentum"` as `"current"`, awarded `5/15` pts!** | **FAIL (A310-03)** |

### FINDING A310-03 (MEDIUM) — Footer Copyright Year Inside ±120-Char Window Masks Historical Expansion Year
- **File & Function:** `backend/intelligence/signal_detector.py::_classify_evidence_freshness` (lines 107–120) and `detect_pain_points_and_buying_signals` (lines 210–233).
- **Evidence:** On a compact page `<p>In 2019 we raised $5M Series A.</p><footer>© 2026 CompactCo Inc.</footer>`, `txt` includes the `<footer>` text right next to the paragraph, so `local_years = [2019, 2026]`. Because `max_local_year == 2026`, line 114 (`if max_local_year <= current_year - 2:`) is `False`; because `min_local_year == 2019`, line 119 (`min_local_year >= current_year - 1`) is also `False`. Execution falls through to line 146 (`snapshot.copyright_year == 2026`) and wrongly returns `"current"`.
- **Recommended Fix:** Decompose `<footer>` tags (and strip `© 20xx` copyright clauses) before extracting buying-signal search text/windows, and when a sentence/window directly pairs an expansion/hiring verb with an older year (`min_local_year <= current_year - 2`), classify as `"historical"` rather than falling through to site copyright year.

---

## 2. Scoring, Contradiction Detection & Qualification Tier Verification

| Scoring Invariant | Independent Verification Result | Verdict |
| :--- | :--- | :---: |
| **Zero points for missing evidence** | Minimal page receives `0` on Buying Signals, `0` on Contact Reach, `tier_3` | **PASS** |
| **Zero registry-verification pts from regex alone** | Identical German site with vs. without `HRB 248910` receives identical Dimension 6 score | **PASS** |
| **Parked domain cap (`<= 15`, `tier_3`)** | Verified (`total_score <= 15`, `tier_3`) | **PASS** |
| **Unreachable site (`HTTP 503`, `down-site.de`)** | `activity_status = "unreachable"`, `total_score = 11` (`<= 35`), `tier_3` | **PASS** |
| **Unreachable reach channel (`0` public contacts/forms)** | High-scoring (`>= 70`) company with `0` contacts capped at `tier_2` (cannot receive `tier_1`) | **PASS** |
| **Contradiction detection (`_detect_evidence_contradictions`)** | `.de` TLD + Australian ABN/country triggered `EVIDENCE_CONTRADICTION`, deducted `-0.15` confidence per conflict, populated `score.contradictions` | **PASS** |
| **Compliance epistemic separation** | `SOC 2` / `ISO 27001` text stored as `verified_fact` in `lead_evidence`; maturity interpretation emitted as `inferred_opportunity` | **PASS** |

