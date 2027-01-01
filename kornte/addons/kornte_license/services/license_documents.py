# -*- coding: utf-8 -*-
"""Verify-only Ed25519 License Lease Document Helpers (kornte_engine).

SECURITY INVARIANT: ``kornte_engine`` is a runtime enforcement & verification module.
It NEVER holds, embeds, or loads authority private signing keys, and NEVER signs
or issues licenses. Central signing lives exclusively in ``kornte_marketplace``.
"""

import base64
import hashlib
import json
import os
import stat
import time

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey


MAX_LEASE_SECONDS = 72 * 60 * 60
DEFAULT_LEASE_SECONDS = 24 * 60 * 60

# KRNL2 (krn-lease+jwt) bounds — supports 14–30d online leases, up to 365d
# air-gapped offline leases, and up to +30d post-expiry offline outage grace.
MAX_ONLINE_LEASE_V2_SECONDS = 30 * 24 * 60 * 60
MAX_OFFLINE_LEASE_V2_SECONDS = 365 * 24 * 60 * 60
DEFAULT_OFFLINE_GRACE_V2_SECONDS = 14 * 24 * 60 * 60
MAX_OFFLINE_GRACE_V2_SECONDS = 30 * 24 * 60 * 60
KRNL2_DELIVERY_MODELS = (
    "on_premise",
    "kornte_erp",
    "saas",
    "paas",
    "hybrid",
    "marketplace_addon",
    "wordpress",
)


def _b64url(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(value):
    if not isinstance(value, str) or not value or any(ch not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_" for ch in value):
        raise ValueError("Invalid base64url value")
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _canonical_json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def _valid_kid(kid):
    return isinstance(kid, str) and 1 <= len(kid) <= 80 and all(
        ch.isascii() and (ch.isalnum() or ch in "._-") for ch in kid
    )


def lease_seconds():
    raw = os.environ.get("KORNTE_LICENSE_LEASE_SECONDS", str(DEFAULT_LEASE_SECONDS))
    try:
        value = int(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError("Kornte license lease duration must be an integer") from exc
    if value < 300 or value > MAX_LEASE_SECONDS:
        raise ValueError("Kornte license lease duration must be between 300 seconds and 72 hours")
    return value


def public_jwk(private_key, kid):
    raw = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return {"kty": "OKP", "crv": "Ed25519", "use": "sig", "alg": "EdDSA", "kid": kid, "x": _b64url(raw)}


def public_key_thumbprint(raw_public_key):
    if not isinstance(raw_public_key, bytes) or len(raw_public_key) != 32:
        raise ValueError("An Ed25519 public key must be 32 bytes")
    jwk = {"crv": "Ed25519", "kty": "OKP", "x": _b64url(raw_public_key)}
    return _b64url(hashlib.sha256(_canonical_json(jwk)).digest())


def parse_instance_public_key(value):
    """Parse an Ed25519 public key sent by an installer as unpadded base64url."""
    raw = _b64url_decode(value)
    if len(raw) != 32:
        raise ValueError("Instance public key must be a 32-byte Ed25519 key")
    return raw


def instance_public_key_from_private_file(path):
    """Derive the local public identity from a host-protected Ed25519 private key.

    The private key must be a regular file with no group/world permissions. It is
    never returned or stored in the license records.
    """
    if os.name == "nt":
        try:
            if stat.S_ISLNK(os.lstat(path).st_mode):
                raise ValueError("Local license instance key must not be a symbolic link")
        except OSError as exc:
            raise ValueError("Cannot open the local license instance key") from exc
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(path, flags)
    except OSError as exc:
        raise ValueError("Cannot open the local license instance key") from exc
    try:
        file_stat = os.fstat(descriptor)
        if not stat.S_ISREG(file_stat.st_mode):
            raise ValueError("Local license instance key must be a regular file")
        if os.name != "nt" and stat.S_IMODE(file_stat.st_mode) & 0o077:
            raise ValueError("Local license instance key must be a regular file with mode 0600 or stricter")
        with os.fdopen(descriptor, "rb", closefd=True) as key_file:
            descriptor = -1
            pem = key_file.read(16384)
    finally:
        if descriptor >= 0:
            os.close(descriptor)
    if not pem or len(pem) >= 16384:
        raise ValueError("Local license instance key file is empty or too large")
    try:
        private_key = serialization.load_pem_private_key(pem, password=None)
    except (TypeError, ValueError, UnsupportedAlgorithm) as exc:
        raise ValueError("Local license instance key is invalid") from exc
    if not isinstance(private_key, Ed25519PrivateKey):
        raise ValueError("Local license instance key must be Ed25519")
    return private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )


def _lookup_jwk(public_jwks, kid):
    if isinstance(public_jwks, dict) and isinstance(public_jwks.get("keys"), list):
        return next((item for item in public_jwks["keys"] if isinstance(item, dict) and item.get("kid") == kid), None)
    if isinstance(public_jwks, dict):
        return public_jwks.get(kid)
    return None


def _issuer_matches(claim_iss, expected_issuer, allowed_issuers=None):
    if not isinstance(claim_iss, str) or not claim_iss:
        return False
    norm = claim_iss.rstrip("/")
    if allowed_issuers is not None:
        return norm in {str(item).rstrip("/") for item in allowed_issuers if item}
    if expected_issuer is not None:
        exp_norm = str(expected_issuer).rstrip("/")
        if norm == exp_norm:
            return True
        # Backward-compatible transition: accept legacy license.kornte.com when
        # expecting canonical licensing.kornte.com (and vice versa).
        compat = {"https://licensing.kornte.com", "https://license.kornte.com"}
        return exp_norm in compat and norm in compat
    return True


def verify_lease_v2(
    token,
    public_jwks,
    expected_deployment_uuid,
    expected_instance_public_key,
    expected_issuer=None,
    allowed_issuers=None,
    now=None,
    clock_skew_seconds=60,
    expected_delivery_model=None,
    allow_offline_grace=True,
    allow_offline_duration=True,
):
    """Verify a signed ``KRNL2`` (``typ: krn-lease+jwt``) runtime lease.

    When ``now`` falls between ``exp`` and ``offline_grace_until`` (and
    ``allow_offline_grace=True``), verification succeeds with
    ``claims["_in_offline_grace"] = True`` so ordinary local ERP operations are
    not disrupted during transient ``licensing.kornte.com`` or internet outages.
    """
    if not isinstance(token, str) or len(token) > 16384:
        raise ValueError("Invalid KRNL2 license lease")
    parts = token.split(".")
    if len(parts) != 3:
        raise ValueError("Invalid KRNL2 license lease format")
    try:
        header = json.loads(_b64url_decode(parts[0]))
        claims = json.loads(_b64url_decode(parts[1]))
        signature = _b64url_decode(parts[2])
    except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("Invalid KRNL2 license lease encoding") from exc
    if not isinstance(header, dict) or header.get("alg") != "EdDSA" or header.get("typ") != "krn-lease+jwt":
        raise ValueError("Unsupported KRNL2 license lease header")
    jwk = _lookup_jwk(public_jwks, header.get("kid"))
    if not isinstance(jwk, dict) or jwk.get("kty") != "OKP" or jwk.get("crv") != "Ed25519" or jwk.get("alg") != "EdDSA":
        raise ValueError("Unknown license signing key")
    try:
        public_key = Ed25519PublicKey.from_public_bytes(_b64url_decode(jwk.get("x")))
        public_key.verify(signature, (parts[0] + "." + parts[1]).encode("ascii"))
    except (ValueError, InvalidSignature) as exc:
        raise ValueError("License lease signature verification failed") from exc
    if not isinstance(claims, dict):
        raise ValueError("Invalid KRNL2 license lease claims")

    required = ("iss", "sub", "jti", "delivery_model", "cnf", "seq", "iat", "nbf", "exp", "apps")
    if any(key not in claims for key in required):
        raise ValueError("KRNL2 license lease is missing required claims")
    if not _issuer_matches(claims["iss"], expected_issuer, allowed_issuers=allowed_issuers):
        raise ValueError("License lease issuer mismatch")

    subject_uuid = claims.get("deployment_uuid") or claims.get("sub")
    if subject_uuid != expected_deployment_uuid:
        raise ValueError("License lease deployment mismatch")

    delivery_model = claims["delivery_model"]
    if delivery_model not in KRNL2_DELIVERY_MODELS:
        raise ValueError("Unsupported KRNL2 delivery_model")
    if expected_delivery_model is not None and delivery_model != expected_delivery_model:
        raise ValueError("License lease delivery_model mismatch")

    current_time = int(time.time() if now is None else now)
    iat, nbf, exp = claims["iat"], claims["nbf"], claims["exp"]
    grace_until = claims.get("offline_grace_until", exp)
    if any(not isinstance(v, int) or isinstance(v, bool) for v in (iat, nbf, exp, grace_until)):
        raise ValueError("License lease timestamps are invalid")
    if exp <= iat or nbf < iat - clock_skew_seconds:
        raise ValueError("License lease duration is invalid")
    max_dur = MAX_OFFLINE_LEASE_V2_SECONDS if allow_offline_duration else MAX_ONLINE_LEASE_V2_SECONDS
    if exp - iat > max_dur:
        raise ValueError("License lease duration exceeds maximum allowed TTL")
    if grace_until < exp or grace_until - exp > MAX_OFFLINE_GRACE_V2_SECONDS:
        raise ValueError("License lease offline_grace_until window is invalid")
    if nbf > current_time + clock_skew_seconds or iat > current_time + clock_skew_seconds:
        raise ValueError("License lease is not currently valid")

    in_offline_grace = False
    if exp <= current_time:
        if allow_offline_grace and current_time < grace_until:
            in_offline_grace = True
        else:
            raise ValueError("License lease is not currently valid")

    if (
        not isinstance(claims["seq"], int)
        or isinstance(claims["seq"], bool)
        or claims["seq"] < 1
        or claims["cnf"] != {"jkt": public_key_thumbprint(expected_instance_public_key)}
    ):
        raise ValueError("License lease is not bound to this instance")

    if not isinstance(claims["apps"], dict):
        raise ValueError("KRNL2 apps claim must be a dictionary")
    if "seats" in claims and not isinstance(claims["seats"], dict):
        raise ValueError("KRNL2 seats claim must be a dictionary")
    if "features" in claims and not isinstance(claims["features"], dict):
        raise ValueError("KRNL2 features claim must be a dictionary")

    result = dict(claims)
    result["_lease_version"] = 2
    result["_in_offline_grace"] = in_offline_grace
    result["_offline_grace_until"] = grace_until
    return result


def verify_lease(token, public_jwks, expected_deployment_uuid, expected_instance_public_key,
                 expected_issuer=None, now=None, clock_skew_seconds=60, expected_deployment_type=None,
                 allow_offline_grace=True):
    """Verify an offline lease (v1 ``KORNTE-LICENSE+JWT`` or ``KRNL2`` ``krn-lease+jwt``)
    and bind it to this installation's Ed25519 key and UUID.
    """
    if not isinstance(token, str) or len(token) > 16384:
        raise ValueError("Invalid license lease")
    parts = token.split(".")
    if len(parts) != 3:
        raise ValueError("Invalid license lease format")
    try:
        header = json.loads(_b64url_decode(parts[0]))
        claims = json.loads(_b64url_decode(parts[1]))
        signature = _b64url_decode(parts[2])
    except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("Invalid license lease encoding") from exc
    if isinstance(header, dict) and header.get("typ") == "krn-lease+jwt":
        return verify_lease_v2(
            token,
            public_jwks,
            expected_deployment_uuid,
            expected_instance_public_key,
            expected_issuer=expected_issuer,
            now=now,
            clock_skew_seconds=clock_skew_seconds,
            allow_offline_grace=allow_offline_grace,
        )
    if not isinstance(header, dict) or header.get("alg") != "EdDSA" or header.get("typ") != "KORNTE-LICENSE+JWT":
        raise ValueError("Unsupported license lease header")
    jwk = _lookup_jwk(public_jwks, header.get("kid"))
    if not isinstance(jwk, dict) or jwk.get("kty") != "OKP" or jwk.get("crv") != "Ed25519" or jwk.get("alg") != "EdDSA":
        raise ValueError("Unknown license signing key")
    try:
        public_key = Ed25519PublicKey.from_public_bytes(_b64url_decode(jwk.get("x")))
        public_key.verify(signature, (parts[0] + "." + parts[1]).encode("ascii"))
    except (ValueError, InvalidSignature) as exc:
        raise ValueError("License lease signature verification failed") from exc
    if not isinstance(claims, dict):
        raise ValueError("Invalid license lease claims")
    current_time = int(time.time() if now is None else now)
    required = ("iss", "aud", "sub", "deployment_uuid", "deployment_type", "iat", "nbf", "exp", "seq", "cnf")
    if any(key not in claims for key in required):
        raise ValueError("License lease is missing required claims")
    if not isinstance(claims["iss"], str) or not claims["iss"] or (expected_issuer is not None and claims["iss"] != expected_issuer):
        raise ValueError("License lease issuer mismatch")
    if claims["aud"] != "kornte-runtime" or claims["deployment_uuid"] != expected_deployment_uuid:
        raise ValueError("License lease audience or deployment mismatch")
    timestamps = (claims["iat"], claims["nbf"], claims["exp"])
    if any(not isinstance(value, int) or isinstance(value, bool) for value in timestamps):
        raise ValueError("License lease timestamps are invalid")
    if (claims["nbf"] > current_time + clock_skew_seconds or claims["iat"] > current_time + clock_skew_seconds
            or claims["exp"] <= current_time):
        raise ValueError("License lease is not currently valid")
    if (claims["exp"] <= claims["iat"] or claims["exp"] - claims["iat"] > MAX_LEASE_SECONDS
            or claims["nbf"] < claims["iat"] - clock_skew_seconds):
        raise ValueError("License lease duration is invalid")
    if (not isinstance(claims["seq"], int) or isinstance(claims["seq"], bool) or claims["seq"] < 1
            or claims["deployment_type"] not in ("hosted", "local")
            or (expected_deployment_type is not None and claims["deployment_type"] != expected_deployment_type)
            or claims.get("instance_public_key") != _b64url(expected_instance_public_key)
            or claims["cnf"] != {"jkt": public_key_thumbprint(expected_instance_public_key)}):
        raise ValueError("License lease is not bound to this instance")
    if not isinstance(claims["entitlements"], dict):
        raise ValueError("License entitlements are invalid")
    return claims


# Fail-closed guards: signing belongs exclusively to kornte_marketplace.
def sign_lease(*args, **kwargs):
    raise RuntimeError(
        'kornte_engine is verify-only and cannot sign licenses. '
        'Use kornte_marketplace.services.license_documents.sign_lease.'
    )

def sign_lease_v2(*args, **kwargs):
    raise RuntimeError(
        'kornte_engine is verify-only and cannot sign licenses. '
        'Use kornte_marketplace.services.license_documents.sign_lease_v2.'
    )
