# Phase A.3.8 — Scoring Engine Validation Audit

**Audit Date:** 2026-11-30  
**Scope:** `backend/intelligence/scoring_engine.py::compute_explainable_lead_score` (all 6 dimensions, penalties, caps, confidence score, and Tier 1/2/3 boundaries).

---

## 1. Dimension Weight & Behavior Verification

| Dimension | Max Pts | Zero-Evidence Behavior | Audited Deficiencies |
| :--- | :---: | :---: | :--- |
| **1. Market & ICP Fit** | 25 | `0` pts when unconfirmed (**PASS**) | Awards `+7` on `pages_inspected >= 2` and `activity_status == "active"`, which relies partly on copyright year alone. |
| **2. Agency Service Alignment** | 20 | `0` pts when unmatched (**PASS**) | Depends on `business_classifier.py` service signals (affected by Finding BIZ-02 generic keywords). |
| **3. Technical Need / Modernization Gap** | 20 | `0` pts when no tech/gaps (**PASS**) | Awards `5 pts` for `"No Visible Self-Service Portal or Automated Scheduling"` on almost every active B2B site (including sites that intentionally sell via enterprise consultative sales!), giving a near-automatic +5 floor. |
| **4. Buying Signals & Momentum** | 15 | `0` pts when none observed (**PASS**) | **FAIL on stale sites:** Awards up to `12/15` pts on `stale_or_dormant` 2019 sites (Finding SIG-01). |
| **5. Contact & Decision-Maker Reach** | 10 | `0` pts when none observed (**PASS**) | Awards `+4` for false-positive `"San Francisco — Founder"` (CNT-02), `+2` for ABN-as-phone (CNT-01), and labels domain MX as `"MX-verified"` (CNT-03). |
| **6. Legitimacy & Evidence Depth** | 10 | `0` pts when unverified (**PASS**) | **Overclaim:** Labels regex-extracted IDs `"Legal registry ID verified (+4)"` without official registry lookup (Finding LEG-02). |
| **Total** | **100** | — | — |

---

## 2. Confirmed Scoring Findings

### FINDING SCR-01 (MEDIUM) — Zero Contradiction Detection in Confidence or Scoring
- **File & Function:** `backend/intelligence/scoring_engine.py::compute_explainable_lead_score` (lines 285–315).
- **Evidence:** The approved A.3 architecture specifies that Confidence (`0.00–1.00`) accounts for evidence contradictions, and Section 4F requires testing conflicting evidence. However, `scoring_engine.py` performs **zero contradiction checks** (e.g., `.de` TLD paired with US ZIP code, or `stale_or_dormant` copyright paired with active hiring claims, or brand name completely unrelated to domain).
- **Recommended Remediation:** Add a lightweight contradiction detector checking (a) multi-country conflict between TLD/registration ID/address, (b) stale activity vs. buying-signal claims, and (c) parked/thin page vs. high metadata claims — deducting `-0.15` from `confidence_score` and recording a `contradiction_note` per conflict.

### FINDING SCR-02 (MEDIUM) — Tier 1 Threshold Can Be Reached Without Any Public Contact or Official Registry Verification
- **File & Function:** `backend/intelligence/scoring_engine.py` (lines 306–312).
- **Evidence:** `tier_1` requires `total_score >= 75 and confidence_score >= 0.65`. Because Dimensions 1–4 + 6 sum to `90` points, a company with **zero** public emails, **zero** decision-makers, and **zero** contact forms (`0/10` on Dimension 5) can still score `80/100` (`confidence = 0.85`) and be classified as **`tier_1` ("High-Priority Qualified Lead ready for outreach")** even though it is completely unreachable!
- **Recommended Remediation:** Make `tier_1` more conservative: require `total_score >= 75`, `confidence_score >= 0.70`, `activity_status == "active"`, `is_competitor == False`, **AND at least one verified public reach channel** (public email, phone, or contact form) so unreachable companies cap at `tier_2` ("Manual Enrichment Needed").

### FINDING SCR-03 (LOW) — Confidence Display Framing
- **File & Function:** `backend/intelligence/report_builder.py` and `src/components/LeadIntelligencePanel.tsx`.
- **Evidence:** Confidence is computed cleanly as an independent `0.00–1.00` metric (good!), not conflated with Fit Score. However, displaying `"Confidence 85%"` without a tooltip/subtitle clarifying *"Evidence coverage & corroboration score — not factual certainty"* could be misread by operators.
- **Recommended Remediation:** Add an explicit short helper caption in reports and UI: `"Evidence Coverage Confidence (measures source depth & corroboration, not guaranteed accuracy)"`.

