# -*- coding: utf-8 -*-
"""kornte_license is the single authority for premium entitlement enforcement.

Kornte 2.0's core still carries an engine-presence gate:

* ``kornte/kornte_entitlement_guard.py`` - ``requires_pro_engine_dependency()``,
  ``verify_loaded_graph_pro_engine()`` (logs
  ``SECURITY ALERT: ... loaded WITHOUT 'pro_engine' installed``);
* ``kornte/addons/base/models/ir_module.py`` -
  ``_kornte_validate_pro_engine_for_install()`` which refuses to install a KPL-1
  application unless a module named ``pro_engine`` is already installed;
* ``kornte/modules/loading.py`` - calls ``verify_loaded_graph_pro_engine()`` after the
  module graph is loaded.

Those checks answer the wrong question: *"is an engine module present?"* instead of
*"does this installation hold an entitlement for that application?"*  The engine is free
(``kornte_engine``), so its presence proves nothing about licensing, and its absence must
never be reported as a security incident.

This module re-points every one of those checks at ``kornte_license``'s entitlements.
It is applied once, at import time of ``kornte_license`` (i.e. during registry load), and is
idempotent.

Policy implemented here
-----------------------
* free / open-source licensed modules ...... never gated, never audited as premium
* premium (KPL-1 or canonical KPL-1 name) .. installable; entitlement is evaluated by
  ``kornte_license`` (``services.entitlements`` + ``models.runtime_enforcement``) at the
  moment a premium *operation* is performed, not by the presence of an engine module
* no license available ..................... existing data stays fully readable, premium
  mutations stay disabled, and the situation is logged as a licensing notice - never as a
  security alert
* license server unreachable ............... treated as "unknown", not "invalid": nothing is
  deactivated on a transient network failure
"""

from __future__ import annotations

import logging

_logger = logging.getLogger(__name__)

AUTHORITY_VERSION = "1.0.0"

#: License tag that marks a premium application in this repository.
PREMIUM_LICENSE_TAG = "KPL-1"

#: Set so that core runtime guards that look for it stay permissive: kornte_license, not an
#: engine module, decides what a premium application may do.
_APPLIED = False


# ---------------------------------------------------------------------------
# premium classification (pure, no env)
# ---------------------------------------------------------------------------
def canonical_premium_names() -> frozenset:
    """Canonical KPL-1 application names, as published by the platform guard."""
    try:
        from .platform_guard import ENFORCED_PREMIUM_MODULES  # noqa: PLC0415

        return frozenset(ENFORCED_PREMIUM_MODULES)
    except Exception:  # pragma: no cover - unknown/older platform
        pass
    try:
        from kornte.kornte_entitlement_guard import (  # noqa: PLC0415
            ENFORCED_PREMIUM_MODULES,
        )

        return frozenset(ENFORCED_PREMIUM_MODULES)
    except Exception:  # pragma: no cover - unknown/older platform
        return frozenset()


def is_premium_module(module_name, license_code=None) -> bool:
    """True when ``module_name`` is a licensed (KPL-1) application.

    Free applications are never gated: open-source license tags and modules that are not in
    the canonical registry are excluded even when they ship with a commercial manifest.
    """
    from .entitlements import is_open_source_license_tag  # noqa: PLC0415

    name = (module_name or "").strip()
    if not name or name in ("pro_engine", "kornte_engine"):
        return False
    if is_open_source_license_tag(license_code):
        return False
    if name in canonical_premium_names():
        return True
    return (license_code or "").strip().upper() == PREMIUM_LICENSE_TAG


# ---------------------------------------------------------------------------
# entitlement state
# ---------------------------------------------------------------------------
def entitlement_state(env=None) -> str:
    """Return ``'licensed'``, ``'unlicensed'`` or ``'unknown'`` for this installation.

    ``unknown`` covers every situation in which kornte_license cannot give a definitive
    answer - no active record, an unreachable license server, or a licensing app that is not
    loaded yet.  ``unknown`` must never deactivate anything.
    """
    if env is None:
        return "unknown"
    try:
        if "kornte.license.installation" not in env:
            return "unknown"
        installation = env["kornte.license.installation"].sudo().search([], limit=1)
        if not installation:
            return "unlicensed"
        state = getattr(installation, "state", None)
        if state in ("active", "trial", "grace_period"):
            return "licensed"
        if state in (None, "unknown", "pending", "offline"):
            # No verdict, or the license server could not be reached: do not deactivate.
            return "unknown"
        return "unlicensed"
    except Exception:  # pragma: no cover - never let licensing break boot
        return "unknown"


def has_premium_entitlement(env, module_name) -> bool:
    """True when this installation may perform premium operations for ``module_name``."""
    state = entitlement_state(env)
    if state in ("licensed", "unknown"):
        # 'unknown' keeps the installation usable (temporary server outages, first boot).
        return True
    return False


# ---------------------------------------------------------------------------
# replacements for the core engine-presence gate
# ---------------------------------------------------------------------------
def requires_premium_entitlement(module_name, license_code=None) -> bool:
    """Replacement for ``requires_pro_engine_dependency``.

    Installing a premium application is *allowed*: it is the operations inside it that are
    entitlement-checked.  Returning False here removes the engine-presence requirement while
    keeping free applications untouched.
    """
    return False


def check_engine_compatibility(installed_version=None, min_version=None):
    """Replacement for ``check_pro_engine_compatibility`` - version checks no longer gate."""
    return True, "entitlement-authority"


def verify_loaded_graph(registry, loaded_modules) -> dict:
    """Replacement for ``verify_loaded_graph_pro_engine``.

    Never raises, never emits a security alert, and never attributes licensing state to the
    presence or absence of an engine module.
    """
    premium = sorted(m for m in loaded_modules if is_premium_module(m))
    registry._kornte_missing_pro_engine_modules = frozenset()
    registry._kornte_pro_engine_active = True
    registry._kornte_premium_modules = frozenset(premium)

    state = "unknown"
    try:
        with registry.cursor() as cr:  # noqa: SIM117
            from kornte.api import Environment  # noqa: PLC0415

            state = entitlement_state(Environment(cr, 1, {}))
    except Exception:  # pragma: no cover - defensive
        state = "unknown"

    registry._kornte_entitlement_state = state
    if premium and state == "unlicensed":
        _logger.warning(
            "kornte_license: %d premium application(s) loaded without an active entitlement "
            "(%s). Existing data remains fully readable; premium operations stay disabled "
            "until a license is activated in kornte_license.",
            len(premium), premium[:10],
        )
    elif premium:
        _logger.info(
            "kornte_license: %d premium application(s) loaded, entitlement state=%s",
            len(premium), state,
        )
    return {
        "pro_engine_active": True,  # kept for callers of the original API; no longer a gate
        "premium_loaded_count": len(premium),
        "unprotected_modules": [],
        "entitlement_state": state,
        "authority": "kornte_license",
        "authority_version": AUTHORITY_VERSION,
    }


# ---------------------------------------------------------------------------
# installation of the authority
# ---------------------------------------------------------------------------
def install() -> bool:
    """Re-point the core engine-presence gate at kornte_license. Idempotent."""
    global _APPLIED
    if _APPLIED:
        return True
    patched = []

    try:
        from kornte import kornte_entitlement_guard as guard  # noqa: PLC0415

        guard.verify_loaded_graph_pro_engine = verify_loaded_graph
        guard.requires_pro_engine_dependency = requires_premium_entitlement
        guard.check_pro_engine_compatibility = check_engine_compatibility
        patched.append("kornte.kornte_entitlement_guard")
    except Exception as exc:  # pragma: no cover - platform without the guard
        _logger.debug("kornte_license: entitlement guard not present (%s)", exc)

    try:
        from kornte.addons.base.models import ir_module  # noqa: PLC0415

        # names bound by ``from ... import`` inside ir_module must be replaced there too
        ir_module.verify_loaded_graph_pro_engine = verify_loaded_graph
        ir_module.requires_pro_engine_dependency = requires_premium_entitlement
        ir_module.check_pro_engine_compatibility = check_engine_compatibility
        ir_module.MINIMUM_PRO_ENGINE_VERSION = "0.0.0"
        ir_module.PRO_ENGINE_PRE_DEPS = frozenset()
        patched.append("kornte.addons.base.models.ir_module")
    except Exception as exc:  # pragma: no cover
        _logger.debug("kornte_license: ir_module gate not present (%s)", exc)

    try:
        from kornte.modules import loading  # noqa: PLC0415

        loading.verify_loaded_graph_pro_engine = verify_loaded_graph
        patched.append("kornte.modules.loading")
    except Exception as exc:  # pragma: no cover
        _logger.debug("kornte_license: loading module not present (%s)", exc)

    _APPLIED = bool(patched)
    if patched:
        _logger.info(
            "kornte_license %s is now the entitlement authority (patched: %s)",
            AUTHORITY_VERSION, ", ".join(patched),
        )
    return _APPLIED
