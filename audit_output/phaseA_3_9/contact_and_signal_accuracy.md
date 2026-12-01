# Phase A.3.9 — Contact Extraction & Buying-Signal Accuracy Report

**Affected Modules:**
- `backend/intelligence/contact_extractor.py`
- `backend/intelligence/signal_detector.py`
- `backend/intelligence/scoring_engine.py`
- `backend/intelligence/report_builder.py`
- `backend/main.py`

---

## 1. Contact Extraction Remediations (Phase 3G)

| Defect | Implemented Fix | Verified Outcome |
| :--- | :--- | :--- |
| **ABN / ACN parsed as phone (`CNT-01`)** | Added `_mask_registration_spans()` masking `ABN`, `ACN`, `HRB`, `HRA`, `USt-IdNr`, `VAT`, `Company No.`, `ISO`, and ISO dates before free-text phone scanning. Required either `<a href="tel:">` OR an explicit telephone prefix (`Tel`, `Telefon`, `Phone`, `Ph`, `Fon`, `Call`, `Mobile`, `T:`) / international `+` prefix. Enforced NANP 10/11-digit checks for USA/Canada E.164 previews. | Probe 2 (`ABN 51 824 753 556`, `ACN 123 456 789`): `0` false phones extracted; prefixed `+49 89 55501920` cleanly extracted. |
| **German umlauts missed & `"San Francisco"` extracted as Founder (`CNT-02`)** | Preserved HTML block boundaries with `soup.get_text("\n", strip=True)`, switched team regex to horizontal whitespace `[ \t]+` with Unicode Latin support (`[A-ZÄÖÜÀ-ÖØ-Þ][a-zäöüßà-öø-ÿ\-]+`), and added `_is_plausible_person_name()` rejecting all target-market cities, countries, regions, and UI/section headings (`Team`, `Leadership`, `San Francisco`, `New York`, `About Us`, etc.). | Probe 10: extracted `["Jürgen Müller", "Stefan Schröder"]` and rejected `"San Francisco"` and `"New York"`. |
| **Executive vs. Employee vs. Functional classification** | Fixed `_classify_email_contact_type()` so role inboxes (`info@`, `kontakt@`, `sales@`) map to `"functional"`, named emails matching an observed executive map to `"decision_maker"`, and other named individual emails map to `"employee"`. Zero email guessing. | `info@umlaut-team.de` → `functional`; `klaus.meier@umlaut-team.de` → `employee`; `anna@kukabot.de` (matching `Anna Becker`) → `decision_maker`. |
| **Domain MX vs. Syntax vs. Mailbox Verification + missing `dnspython` (`CNT-03`)** | Added explicit `email_syntax_valid`, `domain_mx_exists`, `mailbox_verified = False` (never claimed from MX), and `mx_lookup_note`. Status values: `domain_mx_valid`, `syntax_valid_no_mx`, `syntax_valid_mx_unchecked`, `needs_review`. Missing `dnspython` explicitly returns `(None, "dnspython unavailable; domain MX check not performed (mailbox unverified)")`. | Verified with simulated missing `dnspython` (`sys.modules["dns"] = None`) and mocked MX resolver; `mailbox_verified` is strictly `False` in all paths. |

---

## 2. Buying-Signal Freshness Remediations (Phase 2E)

| Rule | Implementation (`signal_detector.py`, `scoring_engine.py`, `report_builder.py`) |
| :--- | :--- |
| **Four explicit freshness classes** | Every signal records `freshness_status: "current" | "stale" | "historical" | "undated"` and `evidence_date: Optional[str]`. |
| **Historical year override** | Any match window citing a year `<= current_year - 2` (e.g., `"In 2019 we raised $5M Series A"`) is classified `"historical"`. |
| **Dormant / parked site gating** | Any site with `is_parked` or `activity_status == "stale_or_dormant"` (e.g., `© 2019`) classifies hiring/expansion as `"stale"` (or `"historical"`). |
| **Undated evidence never promoted** | Pages lacking any date/year are strictly `"undated"` and NEVER treated as current. |
| **Specific expansion evidence** | Removed vague `"strategic partnership"` trigger; commercial expansion requires explicit funding round/amount or geographic/facility expansion plus current date evidence. |
| **Scoring & report separation** | `scoring_engine.py` awards `0` buying-signal points to non-`current` signals; `report_builder.py` includes only `freshness_status == "current"` in `verified_buying_signals` while preserving stale/historical references in a dedicated Historical Markdown section. |
| **Compliance epistemic separation (`SIG-02`)** | Raw `SOC 2` / `ISO 27001` text stays in `lead_evidence` (`verified_fact`), while the commercial maturity interpretation is emitted as `claim_kind = "inferred_opportunity"`. |

