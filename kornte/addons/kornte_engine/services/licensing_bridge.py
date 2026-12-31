# -*- coding: utf-8 -*-
"""Optional, never-blocking bridge to the Kornte licensing authority.

``kornte_engine`` is a **free core application**: it installs, upgrades and runs
without ``kornte_license``, without activation, and without any connection to a
licence server.  Nothing in the engine may refuse to work because a licence is
absent, expired or unreachable.

Odoo installations that *do* ship ``kornte_license`` still get the richer update
metadata it publishes (seat capacity, entitlement status).  That is read through
this module, which degrades to a neutral "free / unlimited / never blocked"
snapshot whenever the licensing module or its model is unavailable.
"""

import logging

_logger = logging.getLogger(__name__)

LICENSE_MODEL = "kornte.local.license"

FREE_POLICY = {
    "available": False,
    "status": "free",
    "capacity": -1,
    "used": 0,
    "blocked": False,
    "updates_eligible": True,
}


def license_record(env):
    """Return the licensing singleton, or ``None`` when licensing is not installed."""
    if LICENSE_MODEL not in env.registry.models:
        return None
    try:
        return env[LICENSE_MODEL].sudo().search([], limit=1) or None
    except Exception:  # noqa: BLE001 - a licensing hiccup must never break the engine
        _logger.debug("Kornte Engine: licensing record unavailable.", exc_info=True)
        return None


def license_policy(env):
    """Return a seat/entitlement snapshot that never blocks the free engine."""
    record = license_record(env)
    if record is None:
        return dict(FREE_POLICY)
    policy = dict(FREE_POLICY)
    try:
        seat = record._seat_policy() or {}
        policy.update({
            "available": True,
            "status": seat.get("status") or "active",
            "capacity": seat.get("capacity", -1),
            "blocked": bool(seat.get("blocked")),
            "updates_eligible": bool(getattr(record, "updates_eligible", True)),
        })
        policy["used"] = record._seat_count() if hasattr(record, "_seat_count") else 0
    except Exception:  # noqa: BLE001
        _logger.debug("Kornte Engine: falling back to free licensing policy.", exc_info=True)
    return policy
