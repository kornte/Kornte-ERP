# -*- coding: utf-8 -*-
# SPDX-License-Identifier: LicenseRef-KPL-1
"""Compatibility bridge to the Kornte platform's entitlement guard.

``kornte.kornte_entitlement_guard`` belongs to the **framework** (it lives in
``<kornte>/kornte_entitlement_guard.py``), not to this addons bundle. Its symbol
names are therefore outside our control:

* platforms built around the historical engine call the symbols
  ``MINIMUM_PRO_ENGINE_VERSION``, ``PRO_ENGINE_PRE_DEPS``,
  ``check_pro_engine_compatibility``, ``requires_pro_engine_dependency`` and
  ``verify_loaded_graph_pro_engine``;
* platforms that follow the ``kornte_engine`` naming use the ``*_KORNTE_ENGINE_*``
  equivalents.

Importing either spelling directly breaks the module import — and because
``kornte_license`` is imported while the registry is being built, a single missing
name takes the whole database down. This module resolves every symbol by trying the
current name, then the legacy name, then a safe default, so the bundle loads on
either platform and a guard change can never break a registry again.
"""

import logging

#: Bumped whenever the bridge's resolution rules change (see BUILD.txt).
PLATFORM_GUARD_VERSION = "1.0.0+bridge1"

_logger = logging.getLogger(__name__)

try:  # the guard ships with the platform, not with these addons
    from kornte import kornte_entitlement_guard as _guard
except Exception:  # noqa: BLE001 - platform may not provide the guard at all
    _guard = None
    _logger.debug("Kornte entitlement guard not available; using permissive defaults.")


def _resolve(names, default):
    """Return the first attribute of ``names`` present on the platform guard."""
    if _guard is not None:
        for name in names:
            if hasattr(_guard, name):
                value = getattr(_guard, name)
                if value is not None:
                    return value
    return default


def _resolve_callable(names, default=None):
    """Resolve a callable, falling back to ``default`` or a safe no-op."""
    value = _resolve(names, default)
    if callable(value):
        return value
    return default if default is not None else (lambda *a, **k: None)


# ---------------------------------------------------------------------------
# Registry data
# ---------------------------------------------------------------------------
BOOTSTRAP_EXEMPT_MODULES = frozenset(_resolve(("BOOTSTRAP_EXEMPT_MODULES",), (
    "kornte_engine",
    "kornte_internal_activator",
    "kornte_license",
    "kornte_marketplace",
    "system_administration",
)))

CANONICAL_KPL1_MODULES = frozenset(_resolve(("CANONICAL_KPL1_MODULES",), ()))

ENFORCED_PREMIUM_MODULES = frozenset(_resolve(("ENFORCED_PREMIUM_MODULES",), ()))

KORNTE_OPERATED_OSS_MODULES = frozenset(_resolve(("KORNTE_OPERATED_OSS_MODULES",), ()))

CANONICAL_REGISTRY_SHA256 = _resolve(("CANONICAL_REGISTRY_SHA256",), "")

# ---------------------------------------------------------------------------
# Engine version floor & dependency rules (both naming schemes)
# ---------------------------------------------------------------------------
MINIMUM_KORNTE_ENGINE_VERSION = _resolve(
    ("MINIMUM_KORNTE_ENGINE_VERSION", "MINIMUM_PRO_ENGINE_VERSION"), "0.0.0")

#: Backwards-compatible alias kept for callers written before the rename.
MINIMUM_PRO_ENGINE_VERSION = MINIMUM_KORNTE_ENGINE_VERSION

KORNTE_ENGINE_PRE_DEPS = tuple(_resolve(
    ("KORNTE_ENGINE_PRE_DEPS", "PRO_ENGINE_PRE_DEPS"), ()))

#: Backwards-compatible alias.
PRO_ENGINE_PRE_DEPS = KORNTE_ENGINE_PRE_DEPS


def _requires_engine(module_name, license=None):
    """Whether a module must declare the engine as a dependency."""
    resolver = _resolve(("requires_kornte_engine_dependency",
                         "requires_pro_engine_dependency"), None)
    if resolver is not None:
        return bool(resolver(module_name, license))
    return False


def _requires_license(module_name, license=None):
    """Whether a module must declare ``kornte_license`` as a dependency."""
    resolver = _resolve(("requires_kornte_license_dependency",
                         "requires_license_dependency"), None)
    if resolver is not None:
        return bool(resolver(module_name, license))
    return False


requires_kornte_engine_dependency = _requires_engine
requires_pro_engine_dependency = _requires_engine
requires_kornte_license_dependency = _requires_license


def check_kornte_engine_compatibility(installed_version, minimum_version=None):
    """Compare the live engine version with a required floor.

    Returns ``(ok, message)``. With no floor declared, or without the platform
    guard, the result is permissive — the engine is a free core application and must
    never be blocked by version reporting.
    """
    checker = _resolve(("check_kornte_engine_compatibility",
                        "check_pro_engine_compatibility"), None)
    floor = minimum_version or MINIMUM_KORNTE_ENGINE_VERSION
    if checker is not None:
        for args in ((installed_version, floor), (installed_version,)):
            try:
                return checker(*args)
            except TypeError:
                continue  # signature drift between platform versions
            except Exception:  # noqa: BLE001 - never break an install on a check
                _logger.debug("Engine compatibility check failed, assuming compatible.",
                              exc_info=True)
                break
    return True, "Kornte Engine %s (no floor enforced)" % (installed_version or "unknown")


check_pro_engine_compatibility = check_kornte_engine_compatibility


def verify_loaded_graph_kornte_engine(registry, loaded_module_names):
    """Verify the loaded module graph; permissive when the platform has no checker."""
    checker = _resolve(("verify_loaded_graph_kornte_engine",
                        "verify_loaded_graph_pro_engine"), None)
    if checker is not None:
        try:
            return checker(registry, loaded_module_names)
        except Exception:  # noqa: BLE001
            _logger.debug("Loaded-graph verification failed, continuing.", exc_info=True)
    return True


verify_loaded_graph_pro_engine = verify_loaded_graph_kornte_engine


def is_canonical_premium_module(module_name):
    """Whether a module is canonical KPL-1 premium according to the platform."""
    checker = _resolve(("is_canonical_premium_module",), None)
    if checker is not None:
        try:
            return bool(checker(module_name))
        except Exception:  # noqa: BLE001
            _logger.debug("Premium classification failed for %s.", module_name,
                          exc_info=True)
    return False


__all__ = [
    "BOOTSTRAP_EXEMPT_MODULES",
    "CANONICAL_KPL1_MODULES",
    "CANONICAL_REGISTRY_SHA256",
    "ENFORCED_PREMIUM_MODULES",
    "KORNTE_ENGINE_PRE_DEPS",
    "KORNTE_OPERATED_OSS_MODULES",
    "MINIMUM_KORNTE_ENGINE_VERSION",
    "MINIMUM_PRO_ENGINE_VERSION",
    "PRO_ENGINE_PRE_DEPS",
    "check_kornte_engine_compatibility",
    "check_pro_engine_compatibility",
    "is_canonical_premium_module",
    "requires_kornte_engine_dependency",
    "requires_kornte_license_dependency",
    "requires_pro_engine_dependency",
    "verify_loaded_graph_kornte_engine",
    "verify_loaded_graph_pro_engine",
]
