# -*- coding: utf-8 -*-
"""Test-only ephemeral Ed25519 signing fixture (never embedded production keys)."""
import json
import os
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from ..services.license_documents import (
    _b64url, _canonical_json, _valid_kid, public_jwk,
)

def _load_key(pem_str):
    if not pem_str or not pem_str.strip():
        raise ValueError("KORNTE_LICENSE_SIGNING_KEY is not configured.")
    key = serialization.load_pem_private_key(pem_str.encode("utf-8"), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError("Signing key must be Ed25519.")
    return key

def sign_test_lease(claims):
    kid = os.environ.get("KORNTE_LICENSE_SIGNING_KID", "").strip()
    if not _valid_kid(kid):
        raise ValueError("KORNTE_LICENSE_SIGNING_KID is invalid or missing.")
    pk = _load_key(os.environ.get("KORNTE_LICENSE_SIGNING_KEY", ""))
    hdr = _b64url(_canonical_json({"alg": "EdDSA", "typ": "KORNTE-LICENSE+JWT", "kid": kid}))
    pl = _b64url(_canonical_json(claims))
    sig = _b64url(pk.sign(f"{hdr}.{pl}".encode("ascii")))
    return f"{hdr}.{pl}.{sig}"

def build_test_jwks():
    keys = []
    seen = set()
    kid = os.environ.get("KORNTE_LICENSE_SIGNING_KID", "").strip()
    pem = os.environ.get("KORNTE_LICENSE_SIGNING_KEY", "").strip()
    if kid and pem:
        if not _valid_kid(kid):
            raise ValueError("Invalid active kid.")
        keys.append(public_jwk(_load_key(pem), kid))
        seen.add(kid)
    raw_overlap = os.environ.get("KORNTE_LICENSE_OVERLAP_JWKS", "").strip()
    if raw_overlap:
        parsed = json.loads(raw_overlap)
        items = parsed.get("keys", []) if isinstance(parsed, dict) else parsed
        for item in items:
            if not isinstance(item, dict) or "d" in item:
                raise ValueError("Overlap JWKS must contain public keys only.")
            okid = item.get("kid", "")
            if okid in seen:
                raise ValueError(f"Duplicate JWKS key id: {okid}")
            seen.add(okid)
            keys.append(item)
    return {"keys": keys}
