# -*- coding: utf-8 -*-
"""Asymmetric Ed25519 Offline License Signing & Verification Engine.

Architecture:
- Ultra-Demark holds the Ed25519 private signing key in a protected internal
  environment (environment variable ``KORNTE_LICENSE_SIGNING_KEY_PEM`` or
  external keyfile ``KORNTE_LICENSE_PRIVATE_KEY_PATH`` / config
  ``kornte_license_private_key_path``). It is NEVER stored in customer-accessible
  database records, source code, or ordinary config files.
- Customer installations hold only the corresponding Ed25519 public verification
  key(s), supporting key rotation via ``kid``.
- License tokens use the ``KRNL3.<payload_b64>.<sig_b64>`` format.
- Revocation records use ``KRNREV1.<payload_b64>.<sig_b64>``.
"""

import base64
import hashlib
import json
import os
import secrets
import uuid
from datetime import datetime, timezone

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

TOKEN_PREFIX_V3 = "KRNL3."
REVOCATION_PREFIX_V1 = "KRNREV1."

# Default public verification key(s) for Ultra-Demark official releases.
# Additional / rotated public keys can be registered in the public keyring.
# Private signing key is NEVER included in customer code or database records.
DEFAULT_PUBLIC_KEYRING = {
    "kid-7f5995343a76": (
        "-----BEGIN PUBLIC KEY-----\n"
        "MCowBQYDK2VwAyEAytrOjV/x/Pu8wOWSLpfTymgGY5fNn+NVS0h6NC+FhrU=\n"
        "-----END PUBLIC KEY-----\n"
    ),
}


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    padded = text.strip()
    rem = len(padded) % 4
    if rem:
        padded += "=" * (4 - rem)
    return base64.urlsafe_b64decode(padded.encode("ascii"))


def canonical_json_bytes(payload: dict) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def hash_secret(secret_value: str) -> str:
    """Return SHA-256 hex digest of a license secret/token (never store plaintext)."""
    return hashlib.sha256((secret_value or "").strip().encode("utf-8")).hexdigest()


def generate_ed25519_keypair() -> tuple[bytes, bytes, str]:
    """Generate a fresh Ed25519 (private_pem, public_pem, kid) tuple."""
    priv = Ed25519PrivateKey.generate()
    pub = priv.public_key()
    priv_pem = priv.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    pub_pem = pub.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    kid = "kid-" + hashlib.sha256(pub_pem).hexdigest()[:12]
    return priv_pem, pub_pem, kid


def compute_key_id(public_pem: bytes | str) -> str:
    raw = public_pem.encode("utf-8") if isinstance(public_pem, str) else public_pem
    return "kid-" + hashlib.sha256(raw.strip()).hexdigest()[:12]


def load_private_signing_key(pem_bytes: bytes | str | None = None) -> tuple[Ed25519PrivateKey, str]:
    """Load the internal Ed25519 private signing key from protected env or keyfile.

    Never reads from customer database records.
    """
    raw_pem = None
    if pem_bytes:
        raw_pem = pem_bytes.encode("utf-8") if isinstance(pem_bytes, str) else pem_bytes
    elif os.environ.get("KORNTE_LICENSE_SIGNING_KEY_PEM"):
        raw_pem = os.environ["KORNTE_LICENSE_SIGNING_KEY_PEM"].replace("\\n", "\n").encode("utf-8")
    else:
        key_path = os.environ.get("KORNTE_LICENSE_PRIVATE_KEY_PATH")
        if not key_path:
            try:
                from kornte.tools import config as kornte_config
                key_path = kornte_config.get("kornte_license_private_key_path")
            except Exception:
                key_path = None
        if key_path and os.path.isfile(key_path):
            with open(key_path, "rb") as fh:
                raw_pem = fh.read()

    if not raw_pem:
        raise RuntimeError(
            "Internal Ed25519 signing key is not configured in the protected environment "
            "(set KORNTE_LICENSE_SIGNING_KEY_PEM or KORNTE_LICENSE_PRIVATE_KEY_PATH)."
        )

    priv = serialization.load_pem_private_key(raw_pem, password=None)
    if not isinstance(priv, Ed25519PrivateKey):
        raise ValueError("Configured signing key is not an Ed25519 private key.")
    pub_pem = priv.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return priv, compute_key_id(pub_pem)


def load_public_key(public_pem: bytes | str) -> Ed25519PublicKey:
    raw = public_pem.encode("utf-8") if isinstance(public_pem, str) else public_pem
    pub = serialization.load_pem_public_key(raw)
    if not isinstance(pub, Ed25519PublicKey):
        raise ValueError("Public key is not an Ed25519 public key.")
    return pub


def build_license_payload(
    *,
    licensed_apps: list[str],
    user_limit: int | None,
    unlimited_users: bool = False,
    classification: str = "enterprise",
    customer_id: str = "",
    activation_policy: str = "offline_perpetual",
    expires_at: str | None = None,
    installation_entitlement: str = "single",
    domain_binding: str = "",
    batch_ref: str = "",
    license_id: str | None = None,
    key_ref: str | None = None,
    kid: str = "",
) -> dict:
    """Build a canonical KRNL3 license payload."""
    lic_id = license_id or str(uuid.uuid4())
    ref = key_ref or f"KRN-{secrets.token_hex(2).upper()}-{secrets.token_hex(2).upper()}-{secrets.token_hex(2).upper()}"
    now_iso = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    apps_clean = sorted({str(a).strip() for a in (licensed_apps or []) if str(a).strip()})
    payload = {
        "ver": 3,
        "license_id": lic_id,
        "key_ref": ref,
        "kid": kid or "",
        "customer": (customer_id or "").strip(),
        "apps": apps_clean,
        "unlimited_users": bool(unlimited_users),
        "user_limit": None if unlimited_users else int(user_limit or 10),
        "classification": (classification or "enterprise").strip(),
        "issued_at": now_iso,
        "activation_policy": (activation_policy or "offline_perpetual").strip(),
        "expires_at": expires_at or None,
        "installation_entitlement": (installation_entitlement or "single").strip(),
        "domain_binding": (domain_binding or "").strip(),
        "batch_ref": (batch_ref or "").strip(),
    }
    return payload


def sign_license_payload(payload: dict, private_key_pem: bytes | str | None = None) -> str:
    """Sign a KRNL3 license payload with Ed25519 and return ``KRNL3.<b64>.<sig>``."""
    priv, kid = load_private_signing_key(private_key_pem)
    signed_payload = dict(payload)
    signed_payload["kid"] = signed_payload.get("kid") or kid
    raw_msg = canonical_json_bytes(signed_payload)
    sig = priv.sign(raw_msg)
    return f"{TOKEN_PREFIX_V3}{_b64url_encode(raw_msg)}.{_b64url_encode(sig)}"


def verify_license_token(
    token: str,
    public_keyring: dict[str, bytes | str] | None = None,
    now_dt: datetime | None = None,
) -> tuple[bool, dict, str]:
    """Verify a signed KRNL3 license token locally without any network call.

    Returns ``(is_valid, payload_dict, reason)``.
    """
    raw = (token or "").strip()
    if not raw.startswith(TOKEN_PREFIX_V3):
        return False, {}, "Unsupported or malformed license token format (expected KRNL3)."

    body = raw[len(TOKEN_PREFIX_V3):]
    parts = body.split(".")
    if len(parts) != 2:
        return False, {}, "Malformed KRNL3 token structure."

    payload_b64, sig_b64 = parts
    try:
        raw_msg = _b64url_decode(payload_b64)
        sig = _b64url_decode(sig_b64)
        payload = json.loads(raw_msg.decode("utf-8"))
    except Exception as exc:
        return False, {}, f"Failed to decode license payload: {exc}"

    if not isinstance(payload, dict):
        return False, {}, "Decoded license payload is not a JSON object."

    ring = dict(DEFAULT_PUBLIC_KEYRING)
    if public_keyring:
        ring.update(public_keyring)

    if not ring:
        return False, payload, "No public verification keys configured on this installation."

    kid = payload.get("kid") or ""
    candidate_pems = [ring[kid]] if kid and kid in ring else list(ring.values())

    verified = False
    for pem in candidate_pems:
        try:
            pub = load_public_key(pem)
            pub.verify(sig, raw_msg)
            verified = True
            break
        except InvalidSignature:
            continue
        except Exception:
            continue

    if not verified:
        return False, payload, "Invalid cryptographic signature — license rejected."

    # Check expiry if non-perpetual
    expires_at = payload.get("expires_at")
    if expires_at:
        try:
            exp_dt = datetime.fromisoformat(expires_at.replace("Z", "+00:00"))
            if exp_dt.tzinfo is None:
                exp_dt = exp_dt.replace(tzinfo=timezone.utc)
            ref_now = now_dt or datetime.now(timezone.utc)
            if ref_now > exp_dt:
                return False, payload, f"License expired at {expires_at}."
        except Exception:
            return False, payload, "Invalid expiration timestamp in license payload."

    return True, payload, "ok"


def sign_revocation_record(
    license_id: str,
    reason: str = "revoked",
    private_key_pem: bytes | str | None = None,
) -> str:
    """Create a signed offline revocation record ``KRNREV1.<b64>.<sig>``."""
    priv, kid = load_private_signing_key(private_key_pem)
    payload = {
        "ver": 1,
        "kid": kid,
        "license_id": str(license_id).strip(),
        "reason": (reason or "revoked").strip(),
        "revoked_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
    }
    raw_msg = canonical_json_bytes(payload)
    sig = priv.sign(raw_msg)
    return f"{REVOCATION_PREFIX_V1}{_b64url_encode(raw_msg)}.{_b64url_encode(sig)}"


def verify_revocation_record(
    record_token: str,
    public_keyring: dict[str, bytes | str] | None = None,
) -> tuple[bool, dict, str]:
    raw = (record_token or "").strip()
    if not raw.startswith(REVOCATION_PREFIX_V1):
        return False, {}, "Malformed revocation record."
    parts = raw[len(REVOCATION_PREFIX_V1):].split(".")
    if len(parts) != 2:
        return False, {}, "Malformed revocation structure."
    try:
        raw_msg = _b64url_decode(parts[0])
        sig = _b64url_decode(parts[1])
        payload = json.loads(raw_msg.decode("utf-8"))
    except Exception as exc:
        return False, {}, f"Invalid revocation payload: {exc}"

    ring = dict(DEFAULT_PUBLIC_KEYRING)
    if public_keyring:
        ring.update(public_keyring)
    kid = payload.get("kid") or ""
    candidate_pems = [ring[kid]] if kid and kid in ring else list(ring.values())
    for pem in candidate_pems:
        try:
            pub = load_public_key(pem)
            pub.verify(sig, raw_msg)
            return True, payload, "ok"
        except Exception:
            continue
    return False, payload, "Invalid revocation signature."
