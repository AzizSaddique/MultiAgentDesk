# Phase A.3.11 — Historical Signal Regression & Independent Probe Results

## 1. Implementation Regression Tests (`backend/tests/test_phase_a3_11_remediation.py::test_a310_03_all_six_historical_and_footer_signal_scenarios`)

| # | Required Scenario | Observed Result | Verdict |
| :---: | :--- | :--- | :---: |
| **1** | Historical funding sentence (`"In 2019 we raised $5M Series A."`) + `<footer>© 2026</footer>` | `verified_buying_signals == []`, `d4_pts == 0`, `[HISTORICAL]` recorded in Markdown report | **PASS** |
| **2** | Current funding sentence (`<time datetime='2026-09-10'>` + `"In 2026 we raised $14M Series A"`) + `<footer>© 2026</footer>` | `expansion` signal with `freshness_status == "current"`, `d4_pts >= 5` | **PASS** |
| **3** | Historical hiring statement (`"In 2020 we had open positions for Senior AI Engineer."`) + `<footer>© 2026</footer>` | `verified_buying_signals == []`, `d4_pts == 0`, `[HISTORICAL]` recorded in Markdown report | **PASS** |
| **4** | Undated signal (`"We raised $8M Series A and we are hiring Senior AI Engineer."`, no dates anywhere) | `verified_buying_signals == []`, `d4_pts == 0`, `[UNDATED]` recorded in Markdown report | **PASS** |
| **5** | Footer-only funding & hiring language (`<footer>© 2026 ... Raised $20M Series B in 2026 · We are hiring Senior AI Engineer</footer>`) | `verified_buying_signals == []`, `d4_pts == 0`, zero buying signals created (neither current nor historical) | **PASS** |
| **6** | Separate current evidence on same page (`<p>In 2019 we raised $5M Series A.</p><p>In 2026 we opened a new office in Berlin and we are hiring Senior AI Engineer.</p><footer>© 2026</footer>`) | 2019 Series A preserved as `[HISTORICAL]` (`0` pts); 2026 office expansion & hiring detected as `current` (`d4_pts == 12`) | **PASS** |

---

## 2. Independent Reproduction Proof (Unmodified `a310_independent_probe.py`)

Re-executed the unmodified Phase A.3.10 independent probe (`D1_compact_2019_with_2026_footer`):
- **Before Phase A.3.11:** `verified_buying_signals = ["Commercial Expansion / Funding Momentum"]`, `d4_pts = 5` (**FAIL**)
- **After Phase A.3.11:** `verified_buying_signals = []`, `d4_pts = 0` (**PASS**)

