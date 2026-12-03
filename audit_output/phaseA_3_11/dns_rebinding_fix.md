# Phase A.3.11 — Task 1: DNS Rebinding TOCTOU Remediation (`A310-01`)

**Modified File:** `backend/security/url_validator.py`

---

## 1. Root Cause Recap
Previously, `safe_fetch_get()` and `safe_fetch_get_sync()` called `validate_outbound_url()`, which resolved DNS (Lookup #1) and discarded the resolved IPs, and then called `resolve_domain_ips()` a **second time** (Lookup #2) immediately before `create_pinned_transport()` without checking `is_prohibited_ip()`. A 2-lookup DNS rebinding server returning `93.184.216.34` on call #1 and `127.0.0.1` / `169.254.169.254` on call #2 caused `safe_fetch_get` / `safe_fetch_get_sync` to pin directly to loopback or cloud metadata.

---

## 2. Implemented Changes

1. **Unified Single-Lookup Helper (`validate_and_resolve_outbound_url`):**
   - Validates scheme (`http`/`https`), zero embedded credentials, standard ports (`80`/`443`), canonicalized host, and prohibited suffixes.
   - For IP literals: validates via `is_prohibited_ip()` and returns `(True, cleaned, [ip_obj], "")`.
   - For domain names: invokes `resolve_domain_ips()` **exactly once**, fails closed on empty answers or exceptions, validates **every** returned IPv4/IPv6 record against `is_prohibited_ip()`, and returns `(True, cleaned, validated_ips, "")`.
   - `validate_target_url(..., resolve_dns=True)` and `validate_outbound_url()` delegate directly to `validate_and_resolve_outbound_url()` for full backward compatibility.

2. **Defense-in-Depth Pin Guard (`_assert_safe_pinned_ip`):**
   - Explicitly parses and checks `is_prohibited_ip(ip_obj)` immediately before transport creation AND inside both `create_pinned_transport()` and `create_pinned_sync_transport()`. Any attempt to create a pinned transport to a prohibited IP raises `SSRFSecurityError`.

3. **Single-Lookup Pinning Across Initial & Redirect Hops (`safe_fetch_get` & `safe_fetch_get_sync`):**
   - Initial hop resolves once via `validate_and_resolve_outbound_url()` and stores `validated_ips`.
   - Loop pins directly to `_assert_safe_pinned_ip(str(validated_ips[0]))` — **zero second DNS lookup** for the same hop and zero fallback resolution.
   - Every `3xx` redirect hop re-validates via its own single `validate_and_resolve_outbound_url(next_url)` and updates `validated_ips = next_ips`.
   - Original hostname in `current_url` is preserved intact for HTTP `Host` header and TLS SNI/certificate validation (`verify=True`).
   - Preserves all IPv4/IPv6 blocks, streaming compressed/decompressed caps, stream closure on timeout/cancellation, and proxy fail-closed controls.

