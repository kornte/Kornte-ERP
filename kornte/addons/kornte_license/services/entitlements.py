# -*- coding: utf-8 -*-
"""Pure helpers for interpreting verified Kornte entitlement claims (v1 & KRNL2)."""

from datetime import date
import math
import time


# Open-source SPDX / Odoo manifest license tags exempt from KPL-1 runtime checks.
OPEN_SOURCE_MODULE_LICENSES = frozenset({
    "LGPL-3", "LGPL-2.1", "LGPL-2",
    "GPL-2", "GPL-2+", "GPL-2.0", "GPL-2.0-or-later",
    "GPL-3", "GPL-3+", "GPL-3.0", "GPL-3.0-or-later",
    "AGPL-3", "AGPL-3+", "AGPL-3.0", "AGPL-3.0-or-later",
    "MIT", "BSD", "BSD-2-Clause", "BSD-3-Clause", "ISC",
    "Apache-2", "Apache-2.0", "MPL-2.0", "Other OSI approved licence",
})


def is_open_source_license_tag(license_tag):
    """Return True when an Odoo/Kornte module manifest ``license`` tag is open-source."""
    tag = (license_tag or "").strip()
    if not tag:
        return False
    if tag in OPEN_SOURCE_MODULE_LICENSES:
        return True
    upper = tag.upper()
    return upper.startswith(("LGPL-", "GPL-", "AGPL-", "BSD-", "APACHE-", "MPL-")) or upper == "MIT"


def entitlement_enabled(value):
    """Return whether a verified entitlement value grants access.

    Boolean enablement must be explicitly true. Numeric entitlements grant
    access only for finite, positive quantities; Python booleans are excluded
    from the numeric case despite being integer subclasses.
    """
    if value is True:
        return True
    if isinstance(value, dict):
        if value.get("enabled") is True:
            return True
        if value.get("state") in ("active", "trial", "grace_period"):
            return True
        value = value.get("quantity")
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return value > 0
    return isinstance(value, float) and math.isfinite(value) and value > 0


def _krnl2_app_entry_active(entry, now_ts):
    if entry is True:
        return True
    if not isinstance(entry, dict):
        return entitlement_enabled(entry)
    state = entry.get("state")
    if state is not None and state not in ("active", "trial", "grace_period"):
        return False
    ownership = (entry.get("ownership") or "").lower()
    # Perpetual ownership keeps runtime authorized even after update_until expires (AC-14).
    if ownership == "perpetual":
        return True if state in (None, "active", "grace_period") else False
    # Term / subscription / trial check per-app exp when present.
    app_exp = entry.get("exp")
    if isinstance(app_exp, int) and not isinstance(app_exp, bool) and app_exp <= now_ts:
        return False
    if state is not None:
        return True
    return entitlement_enabled(entry)


def app_entitlement_enabled(claims, technical_name, now=None):
    """Evaluate whether signed v1 or KRNL2 lease claims authorize ``technical_name``."""
    if not isinstance(claims, dict) or not isinstance(technical_name, str) or not technical_name:
        return False
    now_ts = int(time.time() if now is None else now)

    # KRNL2 top-level apps map: {"kornte_engine": {"tier": "KPL-1", "ownership": "perpetual", ...}}
    top_apps = claims.get("apps")
    if isinstance(top_apps, dict) and technical_name in top_apps:
        return _krnl2_app_entry_active(top_apps[technical_name], now_ts)

    entitlements = claims.get("entitlements")
    if not isinstance(entitlements, dict):
        # Also allow KRNL2 features fallback only for explicit feature codes
        return False
    # v1 direct apps map: {"apps": {"kornte_insurance": {"enabled": true, "max_users": 10}}}
    apps_map = entitlements.get("_apps") or entitlements.get("apps")
    if isinstance(apps_map, dict) and technical_name in apps_map:
        return _krnl2_app_entry_active(apps_map[technical_name], now_ts)
    # Prefixed flat key: "app.<technical_name>"
    prefixed = entitlements.get(f"app.{technical_name}")
    if prefixed is not None:
        return entitlement_enabled(prefixed)
    # Explicit modules list
    modules = entitlements.get("_modules")
    if isinstance(modules, list) and technical_name in modules:
        return True
    # Direct entitlement code match
    if technical_name in entitlements:
        return entitlement_enabled(entitlements[technical_name])
    return False


def app_update_eligible(claims, technical_name, release_date=None):
    """Return True if a perpetual/term app in KRNL2 claims is eligible for a version released on ``release_date``.

    Expiring optional maintenance (``update_until``) on a perpetual license returns
    ``False`` for releases dated *after* ``update_until``, while keeping local runtime
    ``app_entitlement_enabled() == True`` (Spec AC-14).
    """
    if not app_entitlement_enabled(claims, technical_name):
        return False
    top_apps = claims.get("apps")
    if not isinstance(top_apps, dict) or technical_name not in top_apps:
        return True
    entry = top_apps[technical_name]
    if not isinstance(entry, dict):
        return True
    update_until = entry.get("update_until")
    if not update_until:
        return True
    try:
        cutoff = date.fromisoformat(str(update_until)[:10])
    except ValueError:
        return False
    if release_date is None:
        check_date = date.today()
    elif isinstance(release_date, date):
        check_date = release_date
    else:
        check_date = date.fromisoformat(str(release_date)[:10])
    return check_date <= cutoff


def cloud_addon_enabled(claims, addon_code, now=None):
    """Evaluate whether a hybrid cloud add-on is active without affecting local ERP apps (AC-15)."""
    if not isinstance(claims, dict) or not isinstance(addon_code, str) or not addon_code.strip():
        return False
    code = addon_code.strip()
    now_ts = int(time.time() if now is None else now)
    addons = claims.get("cloud_addons")
    if isinstance(addons, list):
        return code in addons
    if isinstance(addons, dict) and code in addons:
        entry = addons[code]
        if entry is True:
            return True
        if isinstance(entry, dict):
            state = entry.get("state", "active")
            if state not in ("active", "trial", "grace_period"):
                return False
            exp = entry.get("exp")
            if isinstance(exp, int) and not isinstance(exp, bool) and exp <= now_ts:
                return False
            return True
    return False
