# Phase A.3.10 — Technology Detection & Competitor Classification Accuracy Audit

**Inspected Modules:** `backend/intelligence/tech_detector.py`, `backend/intelligence/business_classifier.py`.

---

## 1. Competitor & Entity Classification Verification

| Independent Fixture | `entity_classification` | `is_competitor` | `-25` Penalty | Verdict |
| :--- | :---: | :---: | :---: | :---: |
| **Buyer Mentioning Digital Agency Historically** (`"Previously we hired a digital agency for our brochure site, now we build ROS2 autonomous robotics..."`) | `"technology_vendor"` | `False` | None | **PASS** |
| **Genuine Competing Software Agency** (`<h1>Software Development Agency</h1>`, `"staff augmentation"`, `"dedicated development team"`) | `"agency"` | `True` | `-25` (`COMPETITOR_AGENCY`) | **PASS** |
| **IT Consultancy** (`<h1>IT Consultancy & Technology Advisory Services</h1>`) | `"consultancy"` | `False` | None | **PASS** |
| **Generic / Hobby Site** | `"unknown"` | `False` | None | **PASS** |

- Confirmed `NEGATIVE_AGENCY_CONTEXT_RE` and `_match_non_negated()` accurately exclude buyer mentions preceded by `"previously"`, `"formerly"`, `"we hired"`, `"hired a"`, `"worked with a"`, `"replacing our"`, `"not an agency"`, and `"no agencies"`.
- Confirmed `is_competitor = True` requires affirmative primary positioning (`<title>`/`<h1>`/`<meta description>`) OR `>= 2` non-negated service-selling cues not outweighed by a buyer/technology-vendor archetype.

---

## 2. DOM-Scoped Technology Detection Verification

| Independent Surface / Fixture | Observed Result | Verdict |
| :--- | :--- | :---: |
| **Prose mentioning `"tailwindcss vs bootstrap"` & `"react"`** | `[]` (ignored completely) | **PASS** |
| **Third-party `<a href="https://partner.example/developers">`** | Excluded (`_is_same_organization_host` returned `False`) | **PASS** |
| **Third-party utility App Store link (`apps.apple.com/us/app/authy/...`)** | Excluded (`KNOWN_THIRD_PARTY_UTILITY_APPS` + brand check) | **PASS** |
| **HTTP Header (`Server: nginx/1.25.0`)** | `Nginx 1.25.0`, `detection_method="http_header"`, `context="first_party"`, `evidence_strength="confirmed"` | **PASS** |
| **`<link rel="stylesheet" href="/static/tailwind.min.css">`** | `Tailwind CSS`, `detection_method="link_href"`, `context="first_party"`, `evidence_strength="fingerprint"` | **PASS** |
| **`<script src="https://cdn.segment.com/analytics.js">`** | `Segment`, `detection_method="script_src"`, `context="third_party_integration"`, `evidence_strength="fingerprint"` | **PASS** |
| **Same-domain `<a href="/developers">`** | `Public API / Swagger Docs`, `detection_method="first_party_link"`, `context="first_party"`, `evidence_strength="fingerprint"` | **PASS** |
| **Third-party ATS (`jobs.personio.de`, `boards.greenhouse.io`)** | `detection_method="third_party_link"`, `context="third_party_integration"`, `evidence_strength="fingerprint"` | **PASS** |

