# -*- coding: utf-8 -*-
"""Installation and migration hooks for kornte_license."""

import json
import logging

_logger = logging.getLogger(__name__)


def post_init_hook(env):
    """Seed the premium app registry and absorb every legacy licensing record."""
    # Take ownership of the licensing xmlids, models and data that used to live
    # in kornte_engine, plus everything owned by the retired internal activator.
    try:
        from .tools.migrate_ownership import run as run_ownership_migration
        env.cr.execute("SAVEPOINT kornte_ownership")
        stats = run_ownership_migration(env.cr, verbose=True)
        env.cr.execute("RELEASE SAVEPOINT kornte_ownership")
        _logger.info("kornte_license took ownership of licensing: %s", stats)
    except Exception:  # pragma: no cover - never block installation
        env.cr.execute("ROLLBACK TO SAVEPOINT kornte_ownership")
        _logger.exception("Ownership migration failed; continuing with a clean install")

    env["kornte.license.app.registry"].sudo().seed_default_apps()
    inst = env["kornte.license.installation"].sudo()._get_or_create_singleton()
    ICP = env["ir.config_parameter"].sudo()

    migrated_notes = []

    # 1. Migrate legacy kornte_internal_activator parameters if present
    if (ICP.get_param("kornte_internal_activator.enabled") == "1"
            or ICP.get_param("kornte.internal.activator.enabled") in ("1", "True")):
        inst.sudo().write({
            "state": "licensed",
            "internal_unlimited_mode": True,
            "unlimited_users": True,
            "classification": "enterprise",
            "activation_policy": "offline_perpetual",
            "licensed_apps_json": json.dumps(["*"]),
            "status_message": "Migrated from legacy internal activator.",
        })
        migrated_notes.append("kornte.internal.activator.enabled")

    # 2. Migrate legacy kornte.local.license records if table exists
    env.cr.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_name = 'kornte_local_license'"
    )
    cols = {r[0] for r in env.cr.fetchall()}
    if cols and inst.state == "unlicensed":
        state_col = "validation_state" if "validation_state" in cols else ("state" if "state" in cols else None)
        users_col = "licensed_total_users" if "licensed_total_users" in cols else ("max_users" if "max_users" in cols else None)
        edition_col = "licensed_edition" if "licensed_edition" in cols else ("edition" if "edition" in cols else None)
        key_col = "license_key_masked" if "license_key_masked" in cols else ("license_key" if "license_key" in cols else None)
        select_cols = [
            state_col or "NULL AS state",
            users_col or "0 AS max_users",
            edition_col or "NULL AS edition",
            key_col or "NULL AS license_key",
        ]
        env.cr.execute(f"SELECT {', '.join(select_cols)} FROM kornte_local_license ORDER BY id ASC LIMIT 1")
        row = env.cr.fetchone()
        if row:
            old_state, old_max_users, old_edition, old_key = row
            mapped_state = "licensed" if old_state in ("valid", "active", "licensed", "grace") else (
                "trial" if old_state == "trial" else "unlicensed"
            )
            inst.sudo().write({
                "state": mapped_state,
                "user_limit": int(old_max_users or 0),
                "unlimited_users": bool(not old_max_users or int(old_max_users or 0) <= 0),
                "classification": old_edition or "enterprise",
                "active_key_ref": (old_key or "")[:32] if old_key else False,
                "status_message": f"Migrated from legacy local license (state={old_state}).",
            })
            migrated_notes.append(f"kornte_local_license({old_state})")

    # 3. Retire legacy kornte_internal_activator module entry if installed
    old_mod = env["ir.module.module"].sudo().search([("name", "=", "kornte_internal_activator")], limit=1)
    if old_mod and old_mod.state == "installed":
        migrated_notes.append("kornte_internal_activator_module")

    if migrated_notes:
        env["kornte.license.audit"].sudo().log_event(
            event_type="migration",
            summary="Migrated legacy licensing metadata: " + ", ".join(migrated_notes),
        )
        _logger.info("kornte_license post_init_hook migrated: %s", ", ".join(migrated_notes))


def uninstall_hook(env):
    """Safety check on uninstall (actual block is enforced by ir.module.module)."""
    _logger.info("kornte_license uninstall_hook executed.")
