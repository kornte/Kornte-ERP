# -*- coding: utf-8 -*-
"""Canonical KPL-1 Registry & Kornte Engine Self-Integrity Verification."""

from __future__ import annotations

import hashlib
from pathlib import Path

from .platform_guard import (
    BOOTSTRAP_EXEMPT_MODULES,
    CANONICAL_KPL1_MODULES,
    CANONICAL_REGISTRY_SHA256,
    ENFORCED_PREMIUM_MODULES,
    KORNTE_OPERATED_OSS_MODULES,
    is_canonical_premium_module,
)

KORNTE_ENGINE_ROOT = Path(__file__).resolve().parent.parent

CRITICAL_INTEGRITY_FILES = (
    "models/runtime_enforcement.py",
    "models/runtime_trial.py",
    "models/license_local.py",
    "models/app_ownership.py",
    "models/ir_http.py",
    "services/entitlements.py",
    "services/anti_rollback.py",
    "services/license_documents.py",
    "services/canonical_registry.py",
)


def compute_integrity_manifest() -> dict:
    """Compute SHA-256 hashes of all critical Kornte Engine enforcement files."""
    files = {}
    missing = []
    combined = hashlib.sha256()
    for rel in CRITICAL_INTEGRITY_FILES:
        fp = KORNTE_ENGINE_ROOT / rel
        if not fp.is_file():
            missing.append(rel)
            continue
        digest = hashlib.sha256(fp.read_bytes()).hexdigest()
        files[rel] = digest
        combined.update(f"{rel}:{digest}\n".encode("utf-8"))
    return {
        "bundle_sha256": combined.hexdigest(),
        "registry_sha256": CANONICAL_REGISTRY_SHA256,
        "file_count": len(files),
        "missing_files": missing,
        "files": files,
    }


__all__ = [
    "BOOTSTRAP_EXEMPT_MODULES",
    "CANONICAL_KPL1_MODULES",
    "CANONICAL_REGISTRY_SHA256",
    "CRITICAL_INTEGRITY_FILES",
    "ENFORCED_PREMIUM_MODULES",
    "KORNTE_OPERATED_OSS_MODULES",
    "compute_integrity_manifest",
    "is_canonical_premium_module",
]
