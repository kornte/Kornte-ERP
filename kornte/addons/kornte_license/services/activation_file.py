# SPDX-License-Identifier: LicenseRef-KPL-1
# -*- coding: utf-8 -*-
"""Verify-Only Versioned Activation File (``.klic`` / ``KRN-ACT`` v3.0) Engine (kornte_engine).

SECURITY INVARIANT:
- ``kornte_engine`` is STRICTLY a verify-only client. It NEVER signs or issues ``.klic``
  customer activation files and NEVER accepts/stores authority private signing keys.
- Only ``.kreq`` (offline installation binding request) and ``.kdeact`` (installation
  deactivation transfer proof) are signed with the local host's own Ed25519 identity
  keypair inside the hidden vault.

Envelope wire format (``KRN-ACT`` v3.0):
    {
        "format": "KRN-ACT",
        "schema_version": "3.0",
        "alg": "EdDSA",
        "kid": "<authority_key_id>",
        "payload_b64": "<unpadded base64url canonical JSON>",
        "signature_b64": "<unpadded base64url Ed25519 signature over b'KRN-ACT:3.0:' + payload_b64>",
        "sha256": "<hex sha256 of payload_b64>"
    }

Forward-compatible: Unknown top-level or nested fields inside ``payload`` are safely
preserved/ignored so future 3.x licensing features do not break older installations.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
import time
from datetime import date, datetime, timezone

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .asset_ownership_policy import (
    DEFAULT_USER_CATEGORY_RULES,
    identify_key_family,
    extract_key_prefix,
    OFFLINE_RECHECK_DAYS,
    ALL_VALID_STARTER_USER_QUANTITIES_SET,
    STARTER_USER_QUANTITIES_SET,
    is_restricted_platform_asset,
)

FORMAT_ACTIVATION = "KRN-ACT"
FORMAT_REQUEST = "KRN-REQ"
FORMAT_DEACTIVATION = "KRN-DEACT"
CURRENT_SCHEMA_VERSION = "3.0"
SUPPORTED_MAJOR_VERSIONS = frozenset({"3"})
MAX_ACTIVATION_FILE_BYTES = 256 * 1024  # 256 KiB

REQUIRED_PAYLOAD_FIELDS: tuple[str, ...] = (
    "license_id",
    "license_key",
    "owner",
    "product_id",
    "edition",
    "licensed_applications",
    "application_entitlements",
    "user_limits",
    "user_categories",
    "hybrid_entitlements",
    "installation_allowance",
    "license_type",
    "billing_model",
    "is_perpetual",
    "start_date",
    "expires_at",
    "trial",
    "update_entitlement",
    "support_entitlement",
    "restrictions",
    "issuing_authority",
    "installation_binding",
    "license_version",
    "jti",
)

# Patterns that must NEVER appear inside any activation file
_FORBIDDEN_SECRET_PATTERNS = (
    re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----"),
    re.compile(r"\b(sk_live_|rk_live_|kpa_secret_|klk_priv_|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})\b"),
    re.compile(r'"(?:private_key|signing_key|api_secret|client_secret|db_password|private_pem)"\s*:\s*"[^"]+"', re.I),
)


def b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64url_decode(val: str) -> bytes:
    if not isinstance(val, str) or not val:
        raise ValueError("Empty base64url string")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", val):
        raise ValueError("Invalid base64url characters")
    return base64.urlsafe_b64decode(val + "=" * (-len(val) % 4))


def canonical_json_bytes(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def signing_input(fmt: str, schema_version: str, payload_b64: str) -> bytes:
    return f"{fmt}:{schema_version}:{payload_b64}".encode("ascii")


def parse_iso_utc(value: str | None) -> int | None:
    """Parse an ISO-8601 UTC date/datetime string into integer UNIX timestamp."""
    if value is None or value == "" or value is False:
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return int(value)
    if not isinstance(value, str):
        raise ValueError(f"Invalid timestamp value: {value!r}")
    s = value.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    if len(s) == 10 and s[4] == "-" and s[7] == "-":
        dt = datetime.fromisoformat(s + "T23:59:59+00:00")
    else:
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp())


def contains_embedded_secrets(raw_text: str) -> str | None:
    """Return a description if ``raw_text`` contains embedded private keys or secrets."""
    for pat in _FORBIDDEN_SECRET_PATTERNS:
        m = pat.search(raw_text)
        if m:
            return f"Forbidden secret pattern detected ({m.group(0)[:28]}...)"
    return None


def _fail(code: str, message: str, details: dict | None = None, payload: dict | None = None) -> dict:
    return {
        "valid": False,
        "error_code": code,
        "message": message,
        "details": details or {},
        "warnings": [],
        "payload": payload,
        "summary": summarize_payload(payload) if isinstance(payload, dict) else None,
    }


def _find_ed25519_pubkey(trusted_jwks: dict, kid: str) -> Ed25519PublicKey | None:
    keys = (trusted_jwks or {}).get("keys") or []
    wildcard_candidate = None
    for k in keys:
        if not isinstance(k, dict):
            continue
        if k.get("kty") != "OKP" or k.get("crv") != "Ed25519":
            continue
        if "d" in k:
            raise ValueError("SECURITY: Private key material found in public JWKS")
        entry_kid = str(k.get("kid") or "")
        if entry_kid == str(kid):
            raw = b64url_decode(k["x"])
            if len(raw) != 32:
                continue
            return Ed25519PublicKey.from_public_bytes(raw)
        if entry_kid == "*" and k.get("_single_pinned_key") is True:
            wildcard_candidate = k
    if wildcard_candidate is not None:
        raw = b64url_decode(wildcard_candidate["x"])
        if len(raw) == 32:
            return Ed25519PublicKey.from_public_bytes(raw)
    return None


def summarize_payload(payload: dict) -> dict:
    """Build a sanitized, UI-safe summary of a parsed ``.klic`` payload (zero secrets)."""
    if not isinstance(payload, dict):
        return {}
    owner = payload.get("owner") or {}
    user_limits = payload.get("user_limits") or {}
    inst_allow = payload.get("installation_allowance") or {}
    inst_bind = payload.get("installation_binding") or {}
    upd = payload.get("update_entitlement") or {}
    sup = payload.get("support_entitlement") or {}
    trial = payload.get("trial") or {}
    auth = payload.get("issuing_authority") or {}
    apps = list(payload.get("licensed_applications") or [])
    hybrid = payload.get("hybrid_entitlements") or {}
    return {
        "license_id": payload.get("license_id"),
        "license_key": payload.get("license_key"),
        "license_version": payload.get("license_version"),
        "organization_name": owner.get("organization_name"),
        "organization_id": owner.get("organization_id"),
        "holder_email": owner.get("holder_email"),
        "product_id": payload.get("product_id"),
        "edition": payload.get("edition"),
        "license_type": payload.get("license_type"),
        "billing_model": payload.get("billing_model"),
        "is_perpetual": bool(payload.get("is_perpetual")),
        "starter_quantity": user_limits.get("starter_quantity"),
        "total_users": user_limits.get("total_users"),
        "named_users": user_limits.get("named_users"),
        "concurrent_users": user_limits.get("concurrent_users"),
        "admin_users": user_limits.get("admin_users"),
        "portal_users": user_limits.get("portal_users"),
        "licensed_applications": apps,
        "licensed_app_count": len(apps),
        "hybrid_app_limits": (hybrid.get("per_app_user_limits") or {}),
        "max_installations": inst_allow.get("max_installations", 1),
        "is_agency": bool(inst_allow.get("is_agency")),
        "non_prod_slots": inst_allow.get("non_prod_slots", 0),
        "binding_mode": inst_bind.get("mode", "bound"),
        "bound_installation_id": inst_bind.get("installation_id"),
        "bound_sites_count": len(inst_bind.get("bound_sites") or []),
        "start_date": payload.get("start_date"),
        "expires_at": payload.get("expires_at"),
        "is_trial": bool(trial.get("is_trial")),
        "trial_days": trial.get("duration_days", 0),
        "update_enabled": bool(upd.get("enabled")),
        "update_until": upd.get("active_until"),
        "security_updates_until": upd.get("security_updates_until"),
        "support_enabled": bool(sup.get("enabled")),
        "support_tier": sup.get("tier"),
        "support_until": sup.get("active_until"),
        "issuing_authority": auth.get("authority", "ultra-license"),
        "issuer_url": auth.get("issuer_url"),
        "purchase_channel": auth.get("purchase_channel"),
        "channel_url": auth.get("channel_url"),
        "source_order_ref": auth.get("source_order_ref"),
        "offline_recheck_days": (payload.get("restrictions") or {}).get("offline_recheck_days", OFFLINE_RECHECK_DAYS),
    }


def verify_activation_file(
    raw_bytes: bytes | str,
    trusted_jwks: dict,
    local_binding: dict,
    *,
    current_license_uuid: str | None = None,
    current_license_version: int = 0,
    hwm_state: dict | None = None,
    expected_product_id: str | None = "kornte.erp",
    allow_same_version_revalidate: bool = False,
    now_ts: int | None = None,
) -> dict:
    """Strictly verify a ``.klic`` (``KRN-ACT`` v3.0) activation file server-side.

    Checks all required conditions and returns distinct structured error codes:
      - ``INVALID_FILE_FORMAT``
      - ``SECRET_LEAK_DETECTED``
      - ``UNSUPPORTED_LICENSE_VERSION``
      - ``INVALID_SIGNATURE``
      - ``PRODUCT_MISMATCH``
      - ``UNSUPPORTED_OR_RESTRICTED_APP``
      - ``REVOKED_LICENSE``
      - ``CLOCK_ROLLBACK_DETECTED``
      - ``EXPIRED_LICENSE``
      - ``STALE_LICENSE_VERSION``
      - ``INSTALLATION_LIMIT_EXCEEDED``
      - ``UNAUTHORIZED_TRANSFER``
    """
    now = int(time.time() if now_ts is None else now_ts)

    if isinstance(raw_bytes, str):
        raw_bytes = raw_bytes.encode("utf-8", errors="strict")
    if not isinstance(raw_bytes, (bytes, bytearray)) or not raw_bytes:
        return _fail("INVALID_FILE_FORMAT", "Activation file is empty.")
    if len(raw_bytes) > MAX_ACTIVATION_FILE_BYTES:
        return _fail("INVALID_FILE_FORMAT", f"Activation file exceeds maximum allowed size ({MAX_ACTIVATION_FILE_BYTES} bytes).")

    try:
        # Accept optional UTF-8 BOM added by Windows Notepad / PowerShell exports
        raw_text = bytes(raw_bytes).decode("utf-8-sig")
    except UnicodeDecodeError:
        return _fail("INVALID_FILE_FORMAT", "Activation file must be UTF-8 encoded JSON (.klic).")

    leak = contains_embedded_secrets(raw_text)
    if leak:
        return _fail("SECRET_LEAK_DETECTED", f"Activation file rejected for security reasons: {leak}")

    try:
        env = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        return _fail("INVALID_FILE_FORMAT", f"Activation file is not valid JSON: {exc.msg}")

    if not isinstance(env, dict) or env.get("format") != FORMAT_ACTIVATION:
        return _fail("INVALID_FILE_FORMAT", "Unsupported file format. Expected a signed Kornte KRN-ACT (.klic) activation file.")

    schema_ver = str(env.get("schema_version") or "").strip()
    major = schema_ver.split(".", 1)[0] if schema_ver else ""
    if major not in SUPPORTED_MAJOR_VERSIONS:
        return _fail(
            "UNSUPPORTED_LICENSE_VERSION",
            f"Unsupported activation file schema version '{schema_ver}'. Supported major versions: {sorted(SUPPORTED_MAJOR_VERSIONS)}.",
            {"schema_version": schema_ver},
        )

    if env.get("alg") != "EdDSA":
        return _fail("INVALID_SIGNATURE", f"Unsupported signature algorithm '{env.get('alg')}'. Required: EdDSA (Ed25519).")

    kid = env.get("kid")
    payload_b64 = env.get("payload_b64")
    sig_b64 = env.get("signature_b64")
    if not isinstance(kid, str) or not kid or not isinstance(payload_b64, str) or not isinstance(sig_b64, str):
        return _fail("INVALID_FILE_FORMAT", "Activation file envelope is missing required signature fields (kid, payload_b64, signature_b64).")

    declared_sha = env.get("sha256")
    actual_sha = hashlib.sha256(payload_b64.encode("ascii")).hexdigest()
    if declared_sha and declared_sha != actual_sha:
        return _fail("INVALID_SIGNATURE", "Activation file integrity hash mismatch (file was modified after signing).")

    # Decode payload bytes & verify Ed25519 signature BEFORE trusting ANY claim
    try:
        payload_bytes = b64url_decode(payload_b64)
        sig_bytes = b64url_decode(sig_b64)
    except ValueError as exc:
        return _fail("INVALID_FILE_FORMAT", f"Malformed base64url encoding inside activation file: {exc}")

    if len(sig_bytes) != 64:
        return _fail("INVALID_SIGNATURE", "Invalid Ed25519 signature length.")

    payload_text = payload_bytes.decode("utf-8", errors="replace")
    payload_leak = contains_embedded_secrets(payload_text)
    if payload_leak:
        return _fail("SECRET_LEAK_DETECTED", f"Activation payload rejected: {payload_leak}")

    try:
        payload = json.loads(payload_bytes.decode("utf-8"))
    except Exception:
        return _fail("INVALID_FILE_FORMAT", "Activation payload is not valid UTF-8 JSON.")
    if not isinstance(payload, dict):
        return _fail("INVALID_FILE_FORMAT", "Activation payload must be a JSON object.")

    try:
        pubkey = _find_ed25519_pubkey(trusted_jwks, kid)
    except ValueError as exc:
        return _fail("INVALID_SIGNATURE", str(exc))
    if pubkey is None:
        trusted_kids = sorted({
            str(k.get("kid")) for k in ((trusted_jwks or {}).get("keys") or [])
            if isinstance(k, dict) and k.get("kid")
        })
        trusted_desc = ", ".join(trusted_kids) if trusted_kids else "none configured"
        return _fail(
            "INVALID_SIGNATURE",
            f"Signing key '{kid}' is not in this installation's trusted Ultra-License verification keyset "
            f"(currently trusted: {trusted_desc}). Click 'Fetch Public Keys from Authority' in the activation popup, "
            f"or paste the verify-only Public JWKS JSON from WordPress Admin → Ultra Licensing → Settings & Cryptographic Keys "
            f"→ Copy Public JWKS JSON (also reachable via /index.php?rest_route=/ultra-licensing/v2/jwks — "
            f"'wp-json' is a virtual WordPress route, not a folder on disk).",
            {"kid": kid, "trusted_kids": trusted_kids},
        )

    try:
        pubkey.verify(sig_bytes, signing_input(FORMAT_ACTIVATION, schema_ver, payload_b64))
    except InvalidSignature:
        return _fail(
            "INVALID_SIGNATURE",
            "Digital signature verification failed. This activation file has been modified, corrupted, or signed by an untrusted key.",
            {"kid": kid},
        )

    # Signature is cryptographically authentic! Now validate schema & policy invariants.
    missing = [k for k in REQUIRED_PAYLOAD_FIELDS if k not in payload]
    if missing:
        return _fail(
            "INVALID_FILE_FORMAT",
            f"Activation payload is missing required fields: {', '.join(missing)}.",
            {"missing_fields": missing},
            payload=payload,
        )

    # Product-family key prefix check (accept canonical KRNT- and legacy KRN-; reject UDTL-/UDL-)
    lkey_val = str(payload.get("license_key") or "").strip()
    if lkey_val:
        lkey_fam = identify_key_family(lkey_val)
        lkey_pfx = extract_key_prefix(lkey_val)
        if lkey_fam == "ultrademark":
            return _fail(
                "PRODUCT_MISMATCH",
                f"License key prefix '{lkey_pfx}' belongs to Ultrademark products and cannot activate Kornte ERP (expected KRNT).",
                {"key_prefix": lkey_pfx, "key_family": lkey_fam},
                payload=payload,
            )

    # Product identifier check
    prod_id = str(payload.get("product_id") or "").strip()
    if expected_product_id and prod_id and prod_id != expected_product_id and not prod_id.startswith(expected_product_id + "."):
        return _fail(
            "PRODUCT_MISMATCH",
            f"Activation file is issued for product '{prod_id}', but this installation runs '{expected_product_id}'.",
            {"expected": expected_product_id, "actual": prod_id},
            payload=payload,
        )

    # Addendum §4: Strictly reject Ultrademark internal platform assets in customer entitlements
    if is_restricted_platform_asset(prod_id):
        return _fail(
            "UNSUPPORTED_OR_RESTRICTED_APP",
            f"Product '{prod_id}' is an internal Ultrademark platform asset and cannot be activated via a customer activation file.",
            {"restricted_assets": [prod_id]},
            payload=payload,
        )

    licensed_apps = payload.get("licensed_applications")
    app_ents = payload.get("application_entitlements")
    if not isinstance(licensed_apps, list) or not isinstance(app_ents, dict):
        return _fail("INVALID_FILE_FORMAT", "Application entitlements must be structured lists/maps.", payload=payload)

    restricted_found = sorted({
        str(a) for a in (list(licensed_apps) + list(app_ents.keys()))
        if is_restricted_platform_asset(str(a))
    })
    if restricted_found:
        return _fail(
            "UNSUPPORTED_OR_RESTRICTED_APP",
            "Activation file references internal Ultrademark-owned platform asset(s) that are prohibited as "
            f"customer-facing entitlements: {', '.join(restricted_found)}.",
            {"restricted_assets": restricted_found},
            payload=payload,
        )

    # Validate Starter quantity when edition/type is starter (accept retired legacy 5-user tier on verification)
    user_limits = payload.get("user_limits") or {}
    starter_qty = user_limits.get("starter_quantity")
    if starter_qty is not None and starter_qty != 0:
        if isinstance(starter_qty, bool) or int(starter_qty) not in ALL_VALID_STARTER_USER_QUANTITIES_SET:
            return _fail(
                "INVALID_FILE_FORMAT",
                f"Invalid Starter license user quantity '{starter_qty}'. Allowed: {sorted(ALL_VALID_STARTER_USER_QUANTITIES_SET)}.",
                {"starter_quantity": starter_qty},
                payload=payload,
            )

    # Clock rollback check against host high-water mark
    if hwm_state:
        prev_seen = int(hwm_state.get("last_seen_utc") or 0)
        if prev_seen and now < prev_seen - 300:
            return _fail(
                "CLOCK_ROLLBACK_DETECTED",
                "Local system clock moved backwards past the 5-minute tolerance. Synchronize NTP time before activating.",
                {"skew_seconds": prev_seen - now},
                payload=payload,
            )
        if payload.get("jti") in (hwm_state.get("revoked_jtis") or []):
            return _fail(
                "REVOKED_LICENSE",
                "This activation file (JTI) has already been revoked or superseded on this installation.",
                {"jti": payload.get("jti")},
                payload=payload,
            )

    # License revocation / status claim inside payload
    if payload.get("status") in ("revoked", "cancelled", "suspended"):
        return _fail(
            "REVOKED_LICENSE",
            f"License status is '{payload.get('status')}' and cannot be activated.",
            {"status": payload.get("status")},
            payload=payload,
        )

    # Start / Expiration check (Perpetual licenses have NO recurring expiry!)
    is_perpetual = bool(payload.get("is_perpetual"))
    warnings: list[str] = []

    try:
        start_ts = parse_iso_utc(payload.get("start_date"))
        exp_ts = parse_iso_utc(payload.get("expires_at"))
    except ValueError as exc:
        return _fail("INVALID_FILE_FORMAT", f"Invalid license date format: {exc}", payload=payload)

    if start_ts and now < start_ts - 3600:
        warnings.append(f"License start date ({payload.get('start_date')}) is in the future.")

    if not is_perpetual:
        if exp_ts is not None and exp_ts <= now:
            return _fail(
                "EXPIRED_LICENSE",
                f"This license expired on {payload.get('expires_at')}. Please renew via {((payload.get('issuing_authority') or {}).get('channel_url') or 'https://ultrademark.com')}. Existing customer data remains preserved.",
                {"expires_at": payload.get("expires_at")},
                payload=payload,
            )
        if exp_ts is not None and (exp_ts - now) <= 30 * 86400:
            days_left = max(0, int((exp_ts - now) // 86400))
            warnings.append(f"License expires in {days_left} day(s) ({payload.get('expires_at')}).")
    else:
        # Perpetual license: verify independent update/support entitlements for warnings ONLY (NEVER expires runtime!)
        upd = payload.get("update_entitlement") or {}
        upd_ts = parse_iso_utc(upd.get("active_until"))
        if upd_ts is not None and upd_ts <= now:
            warnings.append(
                f"Perpetual usage right remains ACTIVE indefinitely; optional software update entitlement ended on {upd.get('active_until')}."
            )
        sup = payload.get("support_entitlement") or {}
        sup_ts = parse_iso_utc(sup.get("active_until"))
        if sup_ts is not None and sup_ts <= now:
            warnings.append(
                f"Optional technical support entitlement ended on {sup.get('active_until')}."
            )

    # Version anti-downgrade protection (Prompt §7 & Addendum §1)
    lic_uuid = str(payload.get("license_id") or "")
    lic_ver = payload.get("license_version")
    if isinstance(lic_ver, bool) or not isinstance(lic_ver, int) or lic_ver < 1:
        return _fail("INVALID_FILE_FORMAT", "license_version must be a positive integer.", payload=payload)

    prev_ver = 0
    if current_license_uuid and current_license_uuid == lic_uuid:
        prev_ver = max(prev_ver, int(current_license_version or 0))
    if hwm_state:
        prev_ver = max(prev_ver, int((hwm_state.get("highest_versions") or {}).get(lic_uuid) or 0))

    if prev_ver > 0:
        if lic_ver < prev_ver or (lic_ver == prev_ver and not allow_same_version_revalidate):
            return _fail(
                "STALE_LICENSE_VERSION",
                f"Activation file version v{lic_ver} is older than or already superseded by installed version v{prev_ver}. "
                "Import a newer activation file to prevent silently downgrading entitlements.",
                {"file_version": lic_ver, "installed_version": prev_ver},
                payload=payload,
            )

    # Installation binding & single-install / agency enforcement (Prompt §5)
    inst_allow = payload.get("installation_allowance") or {}
    max_installs = int(inst_allow.get("max_installations") or 1)
    is_agency = bool(inst_allow.get("is_agency"))
    binding = payload.get("installation_binding") or {}
    mode = binding.get("mode") or "bound"

    local_inst_id = (local_binding or {}).get("installation_id") or ""
    local_tp = (local_binding or {}).get("instance_pubkey_thumbprint") or ""
    local_hw = (local_binding or {}).get("hardware_fingerprint_hash") or ""
    local_db = (local_binding or {}).get("db_uuid_hash") or ""

    bound_sites = binding.get("bound_sites") or []

    def _matches_entry(entry: dict) -> bool:
        if not isinstance(entry, dict):
            return False
        checks = []
        if entry.get("installation_id"):
            checks.append(entry["installation_id"] == local_inst_id)
        if entry.get("instance_pubkey_thumbprint"):
            checks.append(entry["instance_pubkey_thumbprint"] == local_tp)
        if entry.get("hardware_fingerprint_hash"):
            checks.append(entry["hardware_fingerprint_hash"] == local_hw)
        if entry.get("db_uuid_hash"):
            checks.append(entry["db_uuid_hash"] == local_db)
        return bool(checks) and all(checks)

    if mode == "bound":
        has_explicit_target = any(binding.get(k) for k in ("installation_id", "instance_pubkey_thumbprint", "hardware_fingerprint_hash", "db_uuid_hash"))
        if has_explicit_target and not _matches_entry(binding):
            # For agency licenses, also check bound_sites roster
            if is_agency and any(_matches_entry(s) for s in bound_sites):
                pass
            elif is_agency and len(bound_sites) >= max_installs:
                return _fail(
                    "INSTALLATION_LIMIT_EXCEEDED",
                    f"Agency license site allocation is exhausted ({len(bound_sites)}/{max_installs} installations active).",
                    {"active_sites": len(bound_sites), "max_installations": max_installs},
                    payload=payload,
                )
            elif not is_agency and max_installs <= 1:
                return _fail(
                    "UNAUTHORIZED_TRANSFER",
                    f"This single-installation license is cryptographically bound to installation "
                    f"'{binding.get('installation_id') or 'another host'}'. Deactivate it on the original "
                    "installation first to obtain a signed deactivation receipt, then issue a transferred activation file.",
                    {"bound_installation_id": binding.get("installation_id"), "local_installation_id": local_inst_id},
                    payload=payload,
                )
            else:
                return _fail(
                    "UNAUTHORIZED_TRANSFER",
                    "This activation file is bound to a different installation identity.",
                    {"bound_installation_id": binding.get("installation_id"), "local_installation_id": local_inst_id},
                    payload=payload,
                )
    elif mode == "agency_pool":
        matched = any(_matches_entry(s) for s in bound_sites)
        if not matched and len(bound_sites) >= max_installs:
            return _fail(
                "INSTALLATION_LIMIT_EXCEEDED",
                f"All {max_installs} installation slots on this agency license are already allocated.",
                {"active_sites": len(bound_sites), "max_installations": max_installs},
                payload=payload,
            )
    elif mode == "unbound_first_claim":
        active_count = int(binding.get("active_installations_count") or 0)
        if active_count >= max_installs:
            return _fail(
                "INSTALLATION_LIMIT_EXCEEDED",
                f"Installation allowance reached ({active_count}/{max_installs}). Deactivate an existing installation first.",
                {"active_installations_count": active_count, "max_installations": max_installs},
                payload=payload,
            )
        warnings.append("Unbound first-claim activation file — will be sealed exclusively to this installation's encrypted vault upon confirmation.")

    return {
        "valid": True,
        "error_code": None,
        "message": "Activation file signature, integrity, ownership policy, version, and installation binding verified.",
        "details": {"kid": kid, "schema_version": schema_ver, "sha256": actual_sha},
        "warnings": warnings,
        "payload": payload,
        "summary": summarize_payload(payload),
    }


def evaluate_update_eligibility(payload: dict, release_date: date | str | None = None, is_security_patch: bool = False) -> tuple[bool, str]:
    """Evaluate software update eligibility strictly independently of perpetual usage rights."""
    if not isinstance(payload, dict):
        return False, "No active verified license."
    upd = payload.get("update_entitlement") or {}
    if not upd.get("enabled"):
        if is_security_patch and upd.get("security_updates_until"):
            sec_ts = parse_iso_utc(upd.get("security_updates_until"))
            ref_ts = _ref_date_ts(release_date)
            if sec_ts and ref_ts <= sec_ts:
                return True, f"Eligible for security patch (covered until {upd.get('security_updates_until')})."
        return False, "Software update entitlement is not enabled on this license (existing installed version remains usable)."

    until_str = upd.get("security_updates_until") if (is_security_patch and upd.get("security_updates_until")) else upd.get("active_until")
    if not until_str:
        return True, "Update entitlement active (no fixed end date)."
    until_ts = parse_iso_utc(until_str)
    ref_ts = _ref_date_ts(release_date)
    if until_ts is not None and ref_ts <= until_ts:
        return True, f"Update eligible (covered until {until_str})."
    return False, (
        f"Update entitlement expired on {until_str}; release requires maintenance renewal. "
        "Your already-licensed perpetual version remains fully operational."
    )


def _ref_date_ts(release_date: date | str | None) -> int:
    if release_date is None:
        return int(time.time())
    if isinstance(release_date, datetime):
        dt = release_date if release_date.tzinfo else release_date.replace(tzinfo=timezone.utc)
        return int(dt.timestamp())
    if isinstance(release_date, date):
        return int(datetime(release_date.year, release_date.month, release_date.day, tzinfo=timezone.utc).timestamp())
    parsed = parse_iso_utc(str(release_date))
    return parsed if parsed is not None else int(time.time())


def get_effective_category_rules(payload: dict | None) -> dict[str, dict]:
    """Merge default user-category seat weights with license-specific overrides."""
    rules = {k: dict(v) for k, v in DEFAULT_USER_CATEGORY_RULES.items()}
    custom = (payload or {}).get("user_categories") or {}
    if isinstance(custom, dict):
        for cat, cfg in custom.items():
            if isinstance(cfg, dict):
                merged = dict(rules.get(cat, {"label": cat.title(), "seat_weight": 1.0, "counts_toward_total": True}))
                merged.update(cfg)
                rules[cat] = merged
    return rules


def build_signed_installation_request(private_key, local_binding: dict, db_name: str, base_url: str = "", product_id: str = "kornte.erp") -> bytes:
    """Create a host-signed ``.kreq`` (``KRN-REQ`` v3.0) offline installation binding request."""
    payload = {
        "request_id": f"KREQ-{secrets.token_hex(8).upper()}",
        "issued_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "product_id": product_id,
        "installation_id": local_binding["installation_id"],
        "instance_pubkey_b64": local_binding["instance_pubkey_b64"],
        "instance_pubkey_thumbprint": local_binding["instance_pubkey_thumbprint"],
        "hardware_fingerprint_hash": local_binding["hardware_fingerprint_hash"],
        "db_uuid_hash": local_binding["db_uuid_hash"],
        "db_label": db_name,
        "base_url": base_url,
    }
    pb64 = b64url_encode(canonical_json_bytes(payload))
    sig = private_key.sign(signing_input(FORMAT_REQUEST, CURRENT_SCHEMA_VERSION, pb64))
    env = {
        "format": FORMAT_REQUEST,
        "schema_version": CURRENT_SCHEMA_VERSION,
        "alg": "EdDSA",
        "pubkey_b64": local_binding["instance_pubkey_b64"],
        "payload_b64": pb64,
        "signature_b64": b64url_encode(sig),
        "sha256": hashlib.sha256(pb64.encode("ascii")).hexdigest(),
    }
    return json.dumps(env, indent=2, sort_keys=True).encode("utf-8")


def build_signed_deactivation_proof(
    private_key,
    local_binding: dict,
    license_uuid: str,
    license_key: str,
    license_version: int,
    reason: str = "Authorized installation transfer",
) -> bytes:
    """Create a host-signed ``.kdeact`` (``KRN-DEACT`` v3.0) proof of deactivation for single-install transfers."""
    payload = {
        "proof_id": f"KDEACT-{secrets.token_hex(8).upper()}",
        "deactivated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "license_id": license_uuid,
        "license_key": license_key,
        "license_version": int(license_version or 1),
        "installation_id": local_binding["installation_id"],
        "instance_pubkey_thumbprint": local_binding["instance_pubkey_thumbprint"],
        "hardware_fingerprint_hash": local_binding["hardware_fingerprint_hash"],
        "db_uuid_hash": local_binding["db_uuid_hash"],
        "reason": reason[:240],
        "nonce": secrets.token_hex(16),
    }
    pb64 = b64url_encode(canonical_json_bytes(payload))
    sig = private_key.sign(signing_input(FORMAT_DEACTIVATION, CURRENT_SCHEMA_VERSION, pb64))
    env = {
        "format": FORMAT_DEACTIVATION,
        "schema_version": CURRENT_SCHEMA_VERSION,
        "alg": "EdDSA",
        "pubkey_b64": local_binding["instance_pubkey_b64"],
        "payload_b64": pb64,
        "signature_b64": b64url_encode(sig),
        "sha256": hashlib.sha256(pb64.encode("ascii")).hexdigest(),
    }
    return json.dumps(env, indent=2, sort_keys=True).encode("utf-8")


def verify_signed_deactivation_proof(raw_bytes: bytes | str, expected_license_uuid: str | None = None, expected_installation_id: str | None = None, expected_pubkey_thumbprint: str | None = None) -> dict:
    """Verify a host-signed ``.kdeact`` transfer proof."""
    if isinstance(raw_bytes, bytes):
        raw_text = raw_bytes.decode("utf-8")
    else:
        raw_text = str(raw_bytes or "")
    env = json.loads(raw_text)
    if not isinstance(env, dict) or env.get("format") != FORMAT_DEACTIVATION:
        raise ValueError("Invalid deactivation proof format (expected KRN-DEACT).")
    ver = str(env.get("schema_version") or "")
    if ver.split(".", 1)[0] not in SUPPORTED_MAJOR_VERSIONS:
        raise ValueError(f"Unsupported deactivation proof version '{ver}'.")
    pub_raw = b64url_decode(env["pubkey_b64"])
    if len(pub_raw) != 32:
        raise ValueError("Invalid Ed25519 public key inside deactivation proof.")
    jwk_canon = json.dumps(
        {"crv": "Ed25519", "kty": "OKP", "x": b64url_encode(pub_raw)},
        sort_keys=True, separators=(",", ":"), ensure_ascii=True,
    ).encode("ascii")
    tp = b64url_encode(hashlib.sha256(jwk_canon).digest())
    if expected_pubkey_thumbprint and tp != expected_pubkey_thumbprint:
        raise ValueError("Deactivation proof public key thumbprint does not match the bound installation.")
    pb64 = env["payload_b64"]
    sig = b64url_decode(env["signature_b64"])
    Ed25519PublicKey.from_public_bytes(pub_raw).verify(sig, signing_input(FORMAT_DEACTIVATION, ver, pb64))
    payload = json.loads(b64url_decode(pb64).decode("utf-8"))
    if expected_license_uuid and payload.get("license_id") != expected_license_uuid:
        raise ValueError("Deactivation proof belongs to a different license.")
    if expected_installation_id and payload.get("installation_id") != expected_installation_id:
        raise ValueError("Deactivation proof belongs to a different installation.")
    if payload.get("instance_pubkey_thumbprint") != tp:
        raise ValueError("Deactivation proof payload thumbprint mismatch.")
    return payload


def verify_deactivation_proof(raw_bytes: bytes | str, expected_license_uuid: str | None = None, expected_installation_id: str | None = None, expected_pubkey_thumbprint: str | None = None) -> dict:
    """Structured-dict wrapper around ``verify_signed_deactivation_proof``."""
    try:
        payload = verify_signed_deactivation_proof(
            raw_bytes,
            expected_license_uuid=expected_license_uuid,
            expected_installation_id=expected_installation_id,
            expected_pubkey_thumbprint=expected_pubkey_thumbprint,
        )
        return {"valid": True, "payload": payload, "message": "Deactivation proof verified."}
    except Exception as exc:
        return {"valid": False, "payload": None, "message": str(exc)}


def verify_installation_request(raw_bytes: bytes | str) -> dict:
    """Verify a host-signed ``.kreq`` (``KRN-REQ`` v3.0) offline installation binding request."""
    try:
        raw_text = raw_bytes.decode("utf-8") if isinstance(raw_bytes, (bytes, bytearray)) else str(raw_bytes or "")
        env = json.loads(raw_text)
        if not isinstance(env, dict) or env.get("format") != FORMAT_REQUEST:
            raise ValueError("Invalid installation request format (expected KRN-REQ).")
        ver = str(env.get("schema_version") or "")
        if ver.split(".", 1)[0] not in SUPPORTED_MAJOR_VERSIONS:
            raise ValueError(f"Unsupported installation request version '{ver}'.")
        pub_raw = b64url_decode(env["pubkey_b64"])
        if len(pub_raw) != 32:
            raise ValueError("Invalid Ed25519 public key inside installation request.")
        jwk_canon = json.dumps(
            {"crv": "Ed25519", "kty": "OKP", "x": b64url_encode(pub_raw)},
            sort_keys=True, separators=(",", ":"), ensure_ascii=True,
        ).encode("ascii")
        tp = b64url_encode(hashlib.sha256(jwk_canon).digest())
        pb64 = env["payload_b64"]
        sig = b64url_decode(env["signature_b64"])
        Ed25519PublicKey.from_public_bytes(pub_raw).verify(sig, signing_input(FORMAT_REQUEST, ver, pb64))
        payload = json.loads(b64url_decode(pb64).decode("utf-8"))
        if payload.get("instance_pubkey_thumbprint") and payload["instance_pubkey_thumbprint"] != tp:
            raise ValueError("Installation request public key thumbprint mismatch.")
        payload.setdefault("instance_public_key_b64", env["pubkey_b64"])
        payload.setdefault("instance_pubkey_thumbprint", tp)
        return {"valid": True, "payload": payload, "message": "Installation request verified."}
    except Exception as exc:
        return {"valid": False, "payload": None, "message": str(exc)}
