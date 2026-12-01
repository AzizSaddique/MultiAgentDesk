# Phase A.3.9 — Business Classification & Technology Detection Accuracy Report

**Affected Modules:**
- `backend/intelligence/business_classifier.py`
- `backend/intelligence/tech_detector.py`
- `backend/intelligence/models.py`

---

## 1. Business & Competitor Classification (Phase 3H — BIZ-01)

### Root Cause Previously Found
A single mention of `"digital agency"` anywhere across 15,000 characters of page text set `is_competitor = True` and applied a `-25` penalty, misclassifying buyers who stated `"Previously we hired a digital agency..."`.

### Implemented Fix
- Added explicit `entity_classification: Literal["buyer", "agency", "technology_vendor", "consultancy", "unknown"]` to `CompanyEntity`.
- Separated `"IT / Technology Consultancy"` (`consultancy`), `"Software Agency / Consultancy (Potential Competitor)"` (`agency`), `"B2B SaaS / Robotics / IoT"` (`technology_vendor`), `"Industrial / Manufacturing / Energy / E-Commerce"` (`buyer`), and `"Unknown / Needs Review"` (`unknown`).
- Added `NEGATIVE_AGENCY_CONTEXT_RE` + `_match_non_negated()` ignoring historical/buyer mentions (`"previously"`, `"formerly"`, `"we hired"`, `"hired a"`, `"worked with a"`, `"replacing our"`, `"not an agency"`, `"no agencies"`).
- Required affirmative service-selling evidence (`AGENCY_PRIMARY_RE` in `<title>` / `<h1>` / `<meta name="description">`, OR `>= 2` non-negated service-selling cues not outweighed by a buyer/technology-vendor archetype) before setting `is_competitor = True`.

### Verification Results
- Buyer mentioning `"Previously we hired a digital agency for our brochure site, now we build ROS2 autonomous robotics..."` → `is_competitor = False`, `entity_classification = "technology_vendor"`, zero `-25` penalty.
- Actual software development agency (`<h1>Software Development Agency</h1>`, `"staff augmentation"`, `"dedicated development team"`) → `is_competitor = True`, `entity_classification = "agency"`, `-25` penalty applied.
- IT consultancy (`"IT Consultancy & Technology Advisory Services"`) → `entity_classification = "consultancy"`, `is_competitor = False`.

---

## 2. DOM-Scoped Technology Stack Detection (Phase 3I — TECH-01 / TECH-02)

### Root Cause Previously Found
`detect_tech_stack()` scanned raw HTML strings with loose regexes, inferring `"Tailwind CSS"` (`0.88`) from blog prose, `"Public API / Swagger Docs"` (`0.90`) from third-party `partner.example/developers` links, and `"Apple App Store App"` (`0.96`) from unrelated `apps.apple.com/.../authy` links.

### Implemented Fix
- Added `detection_method`, `context` (`first_party | third_party_integration | third_party_link`), and `evidence_strength` (`confirmed | fingerprint | weak_cue`) to `TechStackDetection`.
- Replaced raw-HTML regex scanning with BeautifulSoup DOM-scoped inspection across 5 explicit surfaces:
  1. **HTTP Response Headers** (`http_header`, `first_party`, `confirmed`): Nginx, Apache, IIS, PHP, ASP.NET, Express.js, Cloudflare, AWS CloudFront, Vercel, Netlify, Azure Front Door, Fastly.
  2. **`<meta name="generator">`** (`html_meta`, `first_party`, `confirmed`): WordPress, TYPO3, Drupal, Webflow, Wix.
  3. **`<script src>` / `<link href>` Assets** (`script_src` / `link_href`, `first_party` or `third_party_integration`, `fingerprint`): Tailwind CSS only via stylesheet/CDN asset URLs (never prose!), Next.js, Nuxt.js, React, Vue, jQuery, Bootstrap, Segment, GA4/GTM, Intercom, Stripe, etc.
  4. **DOM Structural Attributes & Inline `<script>` Runtime Markers** (`dom_attribute`, `fingerprint`): `__NEXT_DATA__`, `data-reactroot`, `data-wf-site`, `ng-version`, `Shopify.theme`, `__NUXT__`, `mixpanel.init`.
  5. **Scoped `<a href>` Links**:
     - `/api-docs`, `/developers`, `swagger`, `redoc` ONLY matched on **same-organization hostnames** (`first_party_link`).
     - ATS links (`Greenhouse`, `Lever`, `Personio`, `Workable`, `Ashby`, `Workday`) tagged `third_party_integration`.
     - App Store / Google Play links exclude known third-party utility apps (`authy`, `authenticator`, `whatsapp`, `zoom`, `slack`, etc.) and require brand alignment.

### Verification Results
- Probe 5 (prose `"tailwindcss vs bootstrap"` + `https://partner.example/developers` + `https://apps.apple.com/us/app/authy/id494168017`) → **`[]` (zero false positives!)**.
- Real asset `<link rel="stylesheet" href="/static/tailwind.min.css">`, same-domain `<a href="/developers">`, `Server: nginx/1.25.0`, and `<script src="https://cdn.segment.com/analytics.js">` → accurately detected with exact `detection_method`, `context`, and `evidence_strength`.

