# Phase A.3.8 — Technology Detection Accuracy Audit

**Audit Date:** 2026-11-30  
**Scope:** `backend/intelligence/tech_detector.py` and `backend/intelligence/business_classifier.py` (competitor & 6-service mapping).

---

## 1. Confirmed Findings — Technology Detection

### FINDING TECH-01 (HIGH) — Weak Raw-HTML Regexes Produce High-Confidence False Positives From Prose & Third-Party Links
- **File & Function:** `backend/intelligence/tech_detector.py::detect_tech_stack` (lines 17–120).
- **Evidence:** `detect_tech_stack()` runs regexes across the entire raw HTML string (`page.html[:500_000]`) without scoping to `<script src>`, `<link href>`, or `<meta>` tags, and assigns `0.88–0.96` confidence indiscriminately:
  - Line 39: `("Tailwind CSS", ..., r"tailwindcss|tailwind(?:\.min)?\.css")` matches plain English prose mentioning `"tailwindcss"`.
  - Line 67: `("Public API / Swagger Docs", ..., r"swagger-ui|redoc\.standalone|/api-docs|/developers")` matches a third-party link `https://partner.example/developers`.
  - Line 65: `("Apple App Store App", ..., r"apps\.apple\.com/[a-z]{2}/app/")` matches an outbound link to *any* App Store app (e.g., Authy or a partner app), not necessarily the target company's app.
- **Reproduction Method:** Probe 5 fed `"<p>Our blog discusses tailwindcss vs bootstrap and links to <a href='https://partner.example/developers'>partner developers</a> and <a href='https://apps.apple.com/us/app/authy/id494168017'>Authy</a>.</p>"` into `enrich_target()`. **Actual output:**
  `[{"tech": "Tailwind CSS", "confidence": 0.88}, {"tech": "Apple App Store App", "confidence": 0.96}, {"tech": "Public API / Swagger Docs", "confidence": 0.9}]` — three fabricated production technology claims!
- **Recommended Remediation:**
  1. Parse DOM with BeautifulSoup and scope asset signatures strictly to `<script src>`, `<link rel="stylesheet" href>`, `<meta name="generator">`, and HTTP response headers — never raw prose text.
  2. Scope `/developers` and `/api-docs` strictly to **same-domain** `<a href>` links.
  3. Introduce explicit evidence strength tiers (`confirmed_header_or_meta`, `asset_script_fingerprint`, `weak_dom_cue`) with calibrated confidence (`0.95` vs `0.75` vs `0.50`) so weak cues are never presented as confirmed production stack.

### FINDING TECH-02 (MEDIUM) — `TechStackDetection` Lacks Evidence Strength Tier
- **File & Function:** `backend/intelligence/models.py::TechStackDetection` (lines 94–103) and `tech_detector.py`.
- **Evidence:** Both an authoritative HTTP header (`Server: nginx/1.24.0` or `CF-Ray`) and a generic script filename (`jquery.js`) are stored identically without an `evidence_strength` indicator (`confirmed` vs. `fingerprint`).
- **Recommended Remediation:** Add `evidence_strength: Literal["confirmed", "fingerprint", "weak_cue"]` to `TechStackDetection` and display it in the dossier UI and Markdown report.

---

## 2. Confirmed Findings — Business Classification & Competitor Detection

### FINDING BIZ-01 (HIGH) — Single-Mention Competitor Trigger Misclassifies Legitimate Buyers as Competitors (`-25` Penalty)
- **File & Function:** `backend/intelligence/business_classifier.py::classify_business_model_and_service_fit` (lines 48–52, 85–105).
- **Evidence:** Line 96 sets `is_competitor = True` on `len(hits) >= 1` against patterns including `\bdigital\s+agency\b` and `\bstaff\s+augmentation\b` across all 15,000 characters of every page!
- **Reproduction Method:** Probe 4 enriched a legitimate industrial robotics buyer (`TrueBuyer Manufacturing Inc.`) whose page stated `"Previously we hired a digital agency for our brochure site, now we need custom embedded IoT software and ROS2 engineers."` **Actual output:** `is_competitor = True`, `COMPETITOR_AGENCY` penalty `-25`, slashing total score to `31` (`tier_3`) despite `business_model = "Robotics / Automation OEM or Integrator"`!
- **Recommended Remediation:**
  1. Require `>= 2` independent agency cues OR a primary-positioning match in `<title>` / `<h1>` / `<meta name="description">` to set `is_competitor = True`.
  2. Apply negative-context filtering (ignore matches preceded by `"hired a"`, `"worked with a"`, `"no recruiters"`, `"no agencies"`, `"not an agency"`).
  3. If a non-agency archetype (`Robotics`, `IoT`, `Industrial`) has stronger signal density than agency cues, do NOT auto-apply `-25`; at most attach a low-confidence `"review_for_partner_or_competitor"` note.

### FINDING BIZ-02 (MEDIUM) — Service-Fit Keyword Threshold Fires on Generic Overlap Terms
- **File & Function:** `backend/intelligence/markets.py::TARGET_SERVICES` and `business_classifier.py` (lines 136–198).
- **Evidence:** Generic keywords like `"ai"`, `"api"`, `"cloud"`, `"dashboard"`, `"responsive"`, `"saas"` trigger `service_fit` whenever any 2 appear anywhere across 5 pages (e.g., a cookie banner mentioning `"cloud"` and a careers page mentioning `"api"`).
- **Recommended Remediation:** Weight domain-specific service cues higher on homepage / `/solutions` / `/products` pages, require contextual phrase matches for generic terms, and exclude boilerplate nav/footer/cookie text from service-fit classification.

