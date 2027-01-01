# SPDX-License-Identifier: LicenseRef-KPL-1
# -*- coding: utf-8 -*-
"""Authoritative Ultrademark Asset Ownership Policy, Starter Quantities & Channel Constants.

This pure-Python module has ZERO dependency on ``kornte_marketplace`` so standard
Kornte ERP installations enforce identical commercial ownership boundaries,
Starter user quantities, perpetual rules, trial periods, and offline validation
windows whether or not the optional marketplace is installed.
"""

from __future__ import annotations

import re

# ---------------------------------------------------------------------------
# Official Starter Licensing User Quantities (Addendum Section 2; 5-user tier retired for new issuance)
# ---------------------------------------------------------------------------
STARTER_USER_QUANTITIES: tuple[int, ...] = (10, 15, 20, 30, 50, 100, 150, 200, 500)
STARTER_USER_QUANTITIES_SET: frozenset[int] = frozenset(STARTER_USER_QUANTITIES)
LEGACY_STARTER_USER_QUANTITIES: tuple[int, ...] = (5,)
LEGACY_STARTER_USER_QUANTITIES_SET: frozenset[int] = frozenset(LEGACY_STARTER_USER_QUANTITIES)
ALL_VALID_STARTER_USER_QUANTITIES_SET: frozenset[int] = STARTER_USER_QUANTITIES_SET | LEGACY_STARTER_USER_QUANTITIES_SET

# ---------------------------------------------------------------------------
# Standard Policy Windows (Prompt Section 6)
# ---------------------------------------------------------------------------
TRIAL_DURATION_DAYS: int = 14
OFFLINE_RECHECK_DAYS: int = 14
CLOCK_SKEW_TOLERANCE_SECONDS: int = 300
EXPIRY_WARNING_DAYS: int = 30

# ---------------------------------------------------------------------------
# Central Licensing Product-Family Key Prefixes (Single Central Authority)
# ---------------------------------------------------------------------------
KEY_PREFIX_KORNTE: str = "KRNT"
KEY_PREFIX_ULTRADEMARK: str = "UDTL"
LEGACY_KEY_PREFIX_KORNTE: str = "KRN"
LEGACY_KEY_PREFIX_ULTRADEMARK: str = "UDL"
VALID_KORNTE_PREFIXES: frozenset[str] = frozenset({KEY_PREFIX_KORNTE, LEGACY_KEY_PREFIX_KORNTE, "KLIC"})
VALID_ULTRADEMARK_PREFIXES: frozenset[str] = frozenset({KEY_PREFIX_ULTRADEMARK, LEGACY_KEY_PREFIX_ULTRADEMARK, "UD"})


def extract_key_prefix(license_key: str | None) -> str:
    clean = (license_key or "").strip().upper()
    if "-" not in clean:
        return ""
    return re.sub(r"[^A-Z0-9]", "", clean.split("-", 1)[0])


def identify_key_family(license_key: str | None) -> str:
    prefix = extract_key_prefix(license_key)
    if prefix in VALID_KORNTE_PREFIXES:
        return "kornte"
    if prefix in VALID_ULTRADEMARK_PREFIXES:
        return "ultrademark"
    return ""


def validate_kornte_license_key(license_key: str | None) -> tuple[bool, str, str]:
    """Accept canonical KRNT-* and legacy KRN-* keys; reject UDTL-*/UDL-* cross-family keys."""
    prefix = extract_key_prefix(license_key)
    fam = identify_key_family(license_key)
    if fam == "kornte":
        return True, prefix, "ok"
    if fam == "ultrademark":
        return (
            False,
            prefix,
            f"Key prefix '{prefix}' belongs to the Ultrademark product family and cannot activate Kornte ERP (expected KRNT-).",
        )
    return (
        False,
        prefix,
        f"Unrecognized license key prefix '{prefix}'. Expected a Kornte license key starting with KRNT-.",
    )


# ---------------------------------------------------------------------------
# Authorized Commercial Channels (Single Authoritative Ultra-License Backend)
# ---------------------------------------------------------------------------
COMMERCIAL_CHANNELS: dict[str, dict[str, str]] = {
    "ultrademark_direct": {
        "label": "Ultrademark Direct (ultrademark.com)",
        "url": "https://ultrademark.com",
        "purchase_url": "https://ultrademark.com/products",
        "authority": "ultra-license",
    },
    "kornte_marketplace": {
        "label": "Kornte Marketplace (kornte.ultrademark.com)",
        "url": "https://kornte.ultrademark.com",
        "purchase_url": "https://kornte.ultrademark.com/apps",
        "manage_url": "https://kornte.ultrademark.com/account/licenses",
        "authority": "ultra-license",
    },
    "enterprise_offline": {
        "label": "Enterprise Direct / Offline Agreement",
        "url": "https://kornte.ultrademark.com",
        "purchase_url": "https://kornte.ultrademark.com/contact",
        "manage_url": "https://kornte.ultrademark.com/account/licenses",
        "authority": "ultra-license",
    },
    "migration": {
        "label": "Legacy License Migration",
        "url": "https://kornte.ultrademark.com",
        "purchase_url": "https://kornte.ultrademark.com/account/licenses",
        "manage_url": "https://kornte.ultrademark.com/account/licenses",
        "authority": "ultra-license",
    },
}

CHANNEL_SELECTION = [
    ("ultrademark_direct", "Ultrademark Website (https://ultrademark.com)"),
    ("kornte_marketplace", "Kornte Marketplace (https://kornte.ultrademark.com)"),
    ("enterprise_offline", "Enterprise Direct / Offline Agreement"),
    ("migration", "Migrated Legacy License"),
]

# ---------------------------------------------------------------------------
# Product & Asset Ownership Taxonomy (Addendum Section 4)
# ---------------------------------------------------------------------------
ASSET_OWNERSHIP_CLASSIFICATIONS = [
    ("customer_app", "Customer-Licensable Application"),
    ("customer_bundle", "Customer-Licensable Application Bundle"),
    ("internal_platform_asset", "Internal Ultrademark Platform Asset (Restricted)"),
    ("infrastructure_dependency", "Infrastructure Dependency (Internal)"),
    ("restricted_commercial_asset", "Restricted Commercial Asset (Ultrademark Only)"),
]

CUSTOMER_LICENSABLE_CLASSES: frozenset[str] = frozenset({
    "customer_app",
    "customer_bundle",
})

# Strictly Ultrademark-owned platform assets that MUST NEVER be sold as ordinary
# customer-facing products, bundled into Starter/per-app/hybrid plans, issued as
# ordinary customer entitlements, or redistributed inside customer app packages.
RESTRICTED_PLATFORM_ASSET_CANONICAL: dict[str, str] = {
    # 1. PaaS infrastructure & platform services
    "kornte_paas": "PaaS Infrastructure & Platform Services",
    "kornte.paas": "PaaS Infrastructure & Platform Services",
    "kornte-paas": "PaaS Infrastructure & Platform Services",
    "ultra_paas": "PaaS Infrastructure & Platform Services",
    "ultra-paas": "PaaS Infrastructure & Platform Services",
    "paas": "PaaS Infrastructure & Platform Services",
    "paas_platform": "PaaS Infrastructure & Platform Services",
    "paas_engine": "PaaS Infrastructure & Platform Services",
    # 2. SaaS infrastructure & platform services
    "kornte_saas": "SaaS Infrastructure & Platform Services",
    "kornte.saas": "SaaS Infrastructure & Platform Services",
    "kornte-saas": "SaaS Infrastructure & Platform Services",
    "ultra_saas": "SaaS Infrastructure & Platform Services",
    "ultra-saas": "SaaS Infrastructure & Platform Services",
    "saas": "SaaS Infrastructure & Platform Services",
    "saas_platform": "SaaS Infrastructure & Platform Services",
    "saas_control_plane": "SaaS Infrastructure & Platform Services",
    # 3. Kornte Engine
    "kornte_engine": "Kornte Engine (Ultrademark Internal Runtime)",
    "pro-engine": "Kornte Engine (Ultrademark Internal Runtime)",
    "kornte.kornte_engine": "Kornte Engine (Ultrademark Internal Runtime)",
    "kornte_kornte_engine": "Kornte Engine (Ultrademark Internal Runtime)",
    "kornte_pro": "Kornte Engine (Ultrademark Internal Runtime)",
    "ultra_kornte_engine": "Kornte Engine (Ultrademark Internal Runtime)",
    "ultra-pro-engine": "Kornte Engine (Ultrademark Internal Runtime)",
    # 4. Kornte Marketplace
    "kornte_marketplace": "Kornte Marketplace Platform",
    "kornte.marketplace": "Kornte Marketplace Platform",
    "kornte-marketplace": "Kornte Marketplace Platform",
    "ultra_marketplace": "Kornte Marketplace Platform",
    "ultra-marketplace": "Kornte Marketplace Platform",
    "marketplace": "Kornte Marketplace Platform",
    # 5. Ultra-License / Ultra-Licensing infrastructure
    "ultra_licensing": "Ultra-License Central Licensing Authority",
    "ultra-licensing": "Ultra-License Central Licensing Authority",
    "ultra.licensing": "Ultra-License Central Licensing Authority",
    "ultra_license": "Ultra-License Central Licensing Authority",
    "ultra-license": "Ultra-License Central Licensing Authority",
    "ultra.license": "Ultra-License Central Licensing Authority",
    "kornte_license": "Ultra-License / Kornte Licensing Authority",
    "kornte.license": "Ultra-License / Kornte Licensing Authority",
    "kornte_licensing": "Ultra-License / Kornte Licensing Authority",
    "kornte.licensing": "Ultra-License / Kornte Licensing Authority",
}

RESTRICTED_PLATFORM_PREFIXES: tuple[str, ...] = (
    "kornte_paas",
    "kornte.paas",
    "kornte_saas",
    "kornte.saas",
    "kornte_engine",
    "kornte.kornte_engine",
    "kornte_marketplace",
    "kornte.marketplace",
    "ultra_licens",
    "ultra-licens",
    "ultra.licens",
    "ultralicens",
    "kornte_licens",
    "kornte.licens",
    "proengine",
    "korntepaas",
    "korntesaas",
    "korntemarketplace",
)

# Default configurable user-category seat consumption rules (Prompt §4.B)
DEFAULT_USER_CATEGORY_RULES: dict[str, dict] = {
    "admin": {
        "label": "System Administrator",
        "seat_weight": 1.0,
        "counts_toward_total": True,
        "description": "Full platform administrators.",
    },
    "internal": {
        "label": "Standard Internal User",
        "seat_weight": 1.0,
        "counts_toward_total": True,
        "description": "Standard named internal ERP user.",
    },
    "clinical": {
        "label": "Clinical / KornteCare User",
        "seat_weight": 1.0,
        "counts_toward_total": True,
        "description": "Doctors, nurses, pharmacists, lab & allied clinicians.",
    },
    "employee_ess": {
        "label": "Employee Self-Service (Attendance / Leave)",
        "seat_weight": 0.0,
        "counts_toward_total": False,
        "description": "Non-ERP employees tracked under Attendance / HR employee quotas.",
    },
    "portal": {
        "label": "External / Portal User (Patient, Student, Vendor, Customer)",
        "seat_weight": 0.0,
        "counts_toward_total": False,
        "description": "Authenticated external portal users governed by separate portal entitlement.",
    },
    "public": {
        "label": "Anonymous Website Visitor",
        "seat_weight": 0.0,
        "counts_toward_total": False,
        "description": "Unauthenticated public visitors (never consume seats).",
    },
}

_NORMALIZE_RE = re.compile(r"[^a-z0-9._-]+")


def normalize_asset_identifier(code: str | None) -> str:
    if not code or not isinstance(code, str):
        return ""
    cleaned = _NORMALIZE_RE.sub("", code.strip().lower())
    return cleaned


def is_restricted_platform_asset(code: str | None) -> bool:
    """Return True if ``code`` identifies an internal Ultrademark-owned platform asset."""
    norm = normalize_asset_identifier(code)
    if not norm:
        return False
    if norm in RESTRICTED_PLATFORM_ASSET_CANONICAL:
        return True
    underscore = norm.replace("-", "_").replace(".", "_")
    if underscore in RESTRICTED_PLATFORM_ASSET_CANONICAL:
        return True
    for prefix in RESTRICTED_PLATFORM_PREFIXES:
        if norm == prefix or norm.startswith(prefix):
            if prefix in ("ultra_licens", "ultra-licens", "ultra.licens", "ultralicens", "kornte_licens", "kornte.licens"):
                return True
            if norm == prefix or norm.startswith(prefix + ".") or norm.startswith(prefix + "_") or norm.startswith(prefix + "-"):
                return True
    return False


def restricted_asset_reason(code: str | None) -> str:
    norm = normalize_asset_identifier(code)
    label = (
        RESTRICTED_PLATFORM_ASSET_CANONICAL.get(norm)
        or RESTRICTED_PLATFORM_ASSET_CANONICAL.get(norm.replace("-", "_").replace(".", "_"))
        or "Ultrademark Internal Platform Asset"
    )
    return (
        f"'{code}' belongs to {label}, which is an internal Ultrademark-owned platform asset "
        "and cannot be sold, listed, bundled, licensed, or redistributed as a customer-facing application."
    )


def assert_customer_licensable(code: str | None, context: str = "licensing") -> None:
    """Raise ValueError when ``code`` is a restricted Ultrademark internal asset."""
    if is_restricted_platform_asset(code):
        raise ValueError(f"[{context}] {restricted_asset_reason(code)}")


def filter_customer_licensable(codes) -> list[str]:
    """Return only identifiers eligible for customer-facing catalogs/entitlements."""
    return [c for c in (codes or []) if c and not is_restricted_platform_asset(c)]


def classify_asset_ownership(code: str | None, is_bundle: bool = False, is_core_infra: bool = False) -> str:
    """Return canonical commercial ownership classification for an asset code."""
    if is_restricted_platform_asset(code):
        return "internal_platform_asset"
    if is_core_infra:
        return "infrastructure_dependency"
    if is_bundle:
        return "customer_bundle"
    return "customer_app"


def is_valid_starter_quantity(qty, *, allow_legacy: bool = False) -> bool:
    if isinstance(qty, bool):
        return False
    allowed = ALL_VALID_STARTER_USER_QUANTITIES_SET if allow_legacy else STARTER_USER_QUANTITIES_SET
    try:
        return int(qty) in allowed and int(qty) == qty
    except (TypeError, ValueError):
        return False
