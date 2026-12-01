# Phase A.3.8 — Prioritized Remediation Backlog

**Audit Date:** 2026-11-30  
**Total Granular Findings:** `0 Critical` · `11 High` · `18 Medium` · `5 Low` (`34` granular findings tracked below across all 11 audit dimensions; grouped into `9 High`, `7 Medium`, and `3 Low` root-cause themes in `executive_audit.md`).

---

## Priority Tier 0 — Mandatory Pre-Pilot Blockers (Must Fix Before 5-Company Pilot)

| Priority | ID | Severity | File & Function | Evidence / Reproduction | Recommended Remediation |
| :---: | :---: | :---: | :--- | :--- | :--- |
| **P0** | **ARCH-01** | **HIGH** | `backend/intelligence/service.py::enrich_target` (L98–197) | Probe 12: 4 concurrent enrichments with 350ms MX I/O crashed **3/4** with `sqlite3.OperationalError: database is locked`. | Commit/close SQLite before `await extract_public_contacts()`, or move all async I/O before opening the write transaction. |
| **P0** | **SEC-01** | **HIGH** | `backend/security/url_validator.py::safe_fetch_get` (L438–439) | Non-streaming `client.get()` buffers full response in RAM before `page_collector.py` slices 2 MB. | Stream via `client.stream("GET", ...)` with `max_bytes=2*1024*1024`, aborting on `Content-Length` or chunk overflow and non-HTML/XML `Content-Type`. |
| **P0** | **SEC-02** | **HIGH** | `backend/intelligence/service.py::enrich_target` (L80–115) | Probe 6: `http://169.254.169.254/...` persisted junk row `('comp-...', '169.254.169.254', 'unreachable')` into SQLite `companies`. | Abort immediately when `collection.ssrf_blocked` is `True` without creating/persisting a `companies` row. |
| **P0** | **LEG-01** | **HIGH** | `backend/intelligence/legitimacy_checker.py::analyze_site_legitimacy_and_activity` (L291–299) | Probe 1: 2-page hobby blog (`random-blog.org`) marked `legitimacy_status = "verified"` with null `registration_id` and null `legal_name`. | Replace `len(pages) >= 2 -> "verified"` with honest tiers (`registry_verified`, `legal_notice_present`, `website_accessible_only`, `parked`, `unreachable`, `unverified`). |
| **P0** | **LEG-02** | **HIGH** | `backend/intelligence/scoring_engine.py:251`, `markets.py:136–184` | Regex-extracted `HRB`/`ABN`/`Company No.` labeled `"Legal registry ID verified"` despite zero official registry lookup. | Relabel to `"Self-published registration ID pattern extracted (unverified against official registry)"` and cap points until official API lookup exists. |
| **P0** | **CNT-01** | **HIGH** | `backend/intelligence/contact_extractor.py::extract_public_contacts` (L294–318) | Probe 2: Australian ABN `51 824 753 556` extracted as phone `824 753 556` (`+61824753556`). | Require `tel:` link or explicit phone prefix (`Tel`/`Phone`/`+`) and mask `ABN`/`ACN`/`HRB`/`VAT`/`Company No.` spans before phone regex. |
| **P0** | **CNT-02** | **HIGH** | `backend/intelligence/contact_extractor.py::extract_public_contacts` (L246–272) | Probe 10: ASCII regex missed `Jürgen Müller` & `Stefan Schröder` while extracting `"San Francisco"` as `"Founder"`. | Use Unicode Latin letters (`ÄÖÜäöüß...`), reject city/country/UI stoplist terms, and prefer DOM `.team` card structure. |
| **P0** | **SIG-01** | **HIGH** | `backend/intelligence/signal_detector.py::detect_pain_points_and_buying_signals` (L89–196) | Probe 3: Dormant 2019 site emitted `"Active Technical Hiring"` + `"Commercial Expansion"` (`12/15` pts). | Suppress/downgrade hiring & expansion signals when `activity_status == "stale_or_dormant"` or matched text cites a year `<= current_year - 2`. |
| **P0** | **BIZ-01** | **HIGH** | `backend/intelligence/business_classifier.py::classify_business_model_and_service_fit` (L48–52, 85–105) | Probe 4: Robotics buyer stating `"Previously we hired a digital agency"` flagged `is_competitor = True` (`-25` penalty). | Require `>= 2` agency cues or primary `<title>`/`<h1>` positioning + negative-context filtering (`"hired a"`, `"worked with"`, `"not an agency"`). |
| **P0** | **TECH-01** | **HIGH** | `backend/intelligence/tech_detector.py::detect_tech_stack` (L17–120) | Probe 5: Prose `"tailwindcss"` (`0.88`), 3rd-party `partner.example/developers` (`0.90`), and `apps.apple.com/.../authy` (`0.96`) falsely reported. | Scope tech checks to DOM `<script src>`, `<link href>`, `<meta>`, HTTP headers, and same-domain links; add confidence/strength tiers. |
| **P0** | **ARCH-02** | **HIGH** | `backend/intelligence/identity_resolver.py::find_probable_duplicates` (L234–273) | Probe 8: 3-company group `[USA, DE, DE]` returned `[]`, missing the DE–DE duplicate pair. | Compare all pairwise `(i, j)` pairs within normalized-name groups (partitioned by country / unknown country). |
| **P0** | **CNT-03** | **MEDIUM** | `contact_extractor.py:114–121, 160–170`, `scoring_engine.py:217` | `mx_verified_public` overstates domain MX as mailbox verification; `dnspython` is missing from active Python env; `_classify_email_contact_type` returns `"functional"` in both branches. | Rename to `domain_mx_valid_mailbox_unverified`, install `dnspython` in venv, and fix `_classify_email_contact_type` branches. |
| **P0** | **UI-01** | **MEDIUM** | `src/components/LeadIntelligencePanel.tsx` (L639–797) | `activeReport.verified_buying_signals` is never rendered in any visual dossier tab (only in raw Markdown). | Render observed buying signals with recency, explanation, and clickable `source_url` in the dossier UI. |
| **P0** | **UI-02** | **MEDIUM** | `src/components/LeadDiscovery.tsx` (L123, 604–608, 1193) | `pendingEnrichLeadIds` is never cleared, causing tab switching to re-trigger live network enrichment automatically. | Add `onPendingEnrichConsumed` callback to clear `pendingEnrichLeadIds` immediately upon consumption. |

---

## Priority Tier 1 — High-Value Post-Pilot Hardening (Before Broader Production Rollout)

| Priority | ID | Severity | File & Function | Evidence / Summary | Recommended Remediation |
| :---: | :---: | :---: | :--- | :--- | :--- |
| **P1** | **ARCH-03** | **MEDIUM** | `models.py:141`, `storage.py:176–186`, `report_builder.py` | `evidence_ids` are not checked for referential existence or `claim_kind == 'verified_fact'` at report/persistence time. | Enforce subset validation against `verified_facts` for the same `company_id` in `build_lead_intelligence_report` and `persist_intelligence_bundle`. |
| **P1** | **ARCH-04** | **MEDIUM** | `storage.py::persist_intelligence_bundle` (L106–125), `query_companies_intelligence` (L277) | Probe 7: Re-enriching grew `lead_evidence` count from `4` to `8` without run scoping. | Scope `lead_evidence` by `run_id` / `report_id` and compute `evidence_count` from the latest run. |
| **P1** | **ARCH-05** | **MEDIUM** | `backend/models.py:192`, `intelligence/models.py:210`, `identity_resolver.py:22` | Dead/unwired parameters (`enable_intelligence_enrichment`, `use_playwright_fallback`) and unused `MULTI_PART_TLDS` (Probe 9). | Remove or wire dead schema parameters; implement eTLD+1 extraction using `MULTI_PART_TLDS` / Public Suffix List with subdomain aliasing. |
| **P1** | **ARCH-06** | **MEDIUM** | `identity_resolver.py::resolve_or_create_company` (L130–136) | Matches existing companies on `registration_id` alone without checking `country` or format reliability. | Require `(registration_id, country)` match on high-confidence formats or route differing-domain matches to duplicate review. |
| **P1** | **SEC-03** | **MEDIUM** | `service.py:251`, `main.py:1366` | Raw `str(exc)` returned in API error payloads (`file://` ValueError leaked internal message). | Map expected errors to sanitized error codes; log details via `sanitize_log_message()`. |
| **P1** | **SEC-04** | **MEDIUM** | `page_collector.py`, `models.py:210` | `use_playwright_fallback` advertised but unwired; static fetches use pinned `safe_fetch_get`. | Remove unwired field until Playwright fallback via `SecureEgressProxy` is implemented and tested. |
| **P1** | **LEG-03** | **MEDIUM** | `legitimacy_checker.py` (L317–325) | `tls_valid` assumed from HTTP 200 over HTTPS; `tls_issuer`/`tls_expires_at` always `None`. | Inspect peer TLS cert via pinned socket or mark fields explicitly as `"not_inspected"`. |
| **P1** | **LEG-04** | **MEDIUM** | `legitimacy_checker.py` (L25–37) | Parked check misses German parking phrases and default nginx/Apache/IIS placeholder pages. | Add international parking + default server signatures and flag `< 120`-char placeholder sites. |
| **P1** | **TECH-02** | **MEDIUM** | `models.py::TechStackDetection`, `tech_detector.py` | No distinction between confirmed HTTP headers and weak filename cues. | Add `evidence_strength: Literal["confirmed", "fingerprint", "weak_cue"]`. |
| **P1** | **BIZ-02** | **MEDIUM** | `markets.py::TARGET_SERVICES`, `business_classifier.py` (L136–198) | Generic overlap words (`"ai"`, `"api"`, `"cloud"`) fire across boilerplate/cookie banners. | Strip nav/footer/cookie boilerplate and require stronger phrase/page-type weighting. |
| **P1** | **SIG-02** | **MEDIUM** | `signal_detector.py` (L180–194) | `compliance` signal mixes observed `"SOC 2"` fact with unverified `"indicate B2B budget maturity"` inference under `verified_fact`. | Keep `"SOC 2 mention observed"` in `lead_evidence` (`verified_fact`) and move budget inference to `inferred_opportunity`. |
| **P1** | **SCR-01** | **MEDIUM** | `scoring_engine.py` (L285–315) | Zero contradiction detection (e.g. `.de` TLD vs. US ZIP, stale site vs. active hiring). | Add contradiction detector deducting `-0.15` from `confidence_score` with explicit notes. |
| **P1** | **SCR-02** | **MEDIUM** | `scoring_engine.py` (L306–312) | `tier_1` reachable with `0` public contacts (unreachable company). | Require `>= 1` verified public reach channel, `activity_status == "active"`, and `is_competitor == False` for `tier_1`. |
| **P1** | **TST-01** | **MEDIUM** | `backend/tests/test_lead_intelligence.py` (L409–428) | Test named `..._and_export_escapes_formulas` never tests CSV formula escaping! | Add authenticated CSV formula-escaping regression test. |
| **P1** | **TST-02** | **MEDIUM** | `backend/tests/test_lead_intelligence.py` | 8 of 9 `/api/intelligence/*` routes lack authenticated `TestClient` E2E tests. | Add full authenticated + `401` API contract tests for all 9 routes. |

---

## Priority Tier 2 — Quality, UX & Coverage Improvements

| Priority | ID | Severity | File & Function | Evidence / Summary | Recommended Remediation |
| :---: | :---: | :---: | :--- | :--- | :--- |
| **P2** | **SEC-05** | **LOW** | `storage.py::export_intelligence_csv` (L320) | Silently truncates CSV export at 100 companies. | Paginate/stream all matching rows cleanly. |
| **P2** | **SCR-03** | **LOW** | `report_builder.py`, `LeadIntelligencePanel.tsx` | `"Confidence 85%"` lacks tooltip clarifying evidence coverage vs. factual certainty. | Add short helper caption in UI & Markdown header. |
| **P2** | **UI-03** | **LOW** | `LeadIntelligencePanel.tsx` (L94–95, 237–247, 714–727) | Hardcoded `page: 1, page_size: 50` (no pagination UI); contact cards omit `source_url` links; backend `?format=markdown` route unused by `api.ts`. | Add pagination controls, clickable contact `source_url` links, and align Markdown download helper. |
| **P2** | **UI-04** | **LOW** | `LeadIntelligencePanel.tsx` (L293–325) | Top market/service chips only apply to new enrichments, not the table filter below. | Clarify section heading as `"Enrichment Scope (Applied to New URL / Lead Analysis)"`. |
| **P2** | **TST-03** | **LOW** | `backend/tests/test_lead_intelligence.py` | 5 tests monkeypatch `validate_outbound_url`; no regression tests for adversarial edge cases or SSRF redirects/IPv6/alternate IPs. | Add `test_lead_intelligence_adversarial.py` covering all 12 probes and SSRF bypass variants. |
