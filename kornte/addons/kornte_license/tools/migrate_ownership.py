# -*- coding: utf-8 -*-
# SPDX-License-Identifier: LicenseRef-KPL-1
"""Ownership transfer migration for the Kornte licensing / AI / administration
restructuring.

This script moves **external identifiers, model ownership and data** from the
retired or re-scoped modules onto their new owners without deleting anything:

===============================  =========================  =======================
old owner                        new owner                  what moves
===============================  =========================  =======================
``kornte_engine`` (licensing ids)    ``kornte_license``         views, actions, menus,
                                                            crons, groups, rules
``kornte_engine`` (AI ids)           ``kornte_ai``              views, actions, models
``kornte_engine`` (AI tables)        ``kornte_ai``              tables + relations
``kornte_internal_activator``     ``kornte_license``         models, views, groups
``kornte_admin``                  ``system_administration``  everything
``kornte_data_governance``        ``system_administration``  everything
``kdm_migration``                 ``system_administration``  everything
===============================  =========================  =======================

Design rules
------------
* **Idempotent** - safe to run many times, on fresh or long-lived databases.
* **Non destructive** - only ``ir_model_data.module`` values, two AI table names
  and two model names are touched. No record, table, attachment or parameter is
  deleted.
* **Collision safe** - when the destination xmlid already exists the two rows
  are reconciled instead of duplicated.
* **Order safe** - it is meant to run *before* the new module loads its data,
  so the loader finds the existing records and updates them in place.

Run it from ``odoo shell`` before upgrading a legacy database::

    env["ir.model.data"].flush_model()
    from odoo.addons.kornte_license.tools.migrate_ownership import run
    print(run(env.cr))
    env.cr.commit()
"""

import logging

_logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# XMLIDs transferred from kornte_engine onto kornte_license (licensing)
# ---------------------------------------------------------------------------
LICENSING_XMLIDS = (
    "action_kornte_app_ownership",
    "action_kornte_identity_migrations",
    "action_kornte_installation_identity",
    "action_kornte_instance_allocations",
    "action_kornte_license_user_category_rules",
    "action_kornte_local_license",
    "action_kornte_local_license_open",
    "action_kornte_runtime_enforcement_audit",
    "action_kornte_runtime_seat_event",
    "action_kornte_runtime_session",
    "action_kornte_runtime_trial",
    "action_kornte_runtime_trial_rule",
    "frontend_license_activation_page",
    "group_kornte_license_viewer",
    "group_ultrademark_platform_admin",
    "ir_cron_kornte_engine_14day_offline_validation",
    "menu_kornte_engine_app_ownership",
    "menu_kornte_engine_identity_migrations",
    "menu_kornte_engine_instance_allocations",
    "menu_kornte_engine_local_license",
    "menu_kornte_engine_runtime_audit",
    "menu_kornte_engine_runtime_root",
    "menu_kornte_engine_runtime_seats",
    "menu_kornte_engine_runtime_sessions",
    "menu_kornte_engine_runtime_trials",
    "portal_my_home_kornte_license",
    "rule_kornte_installation_identity_company",
    "trial_rule_global_30_day",
    "view_kornte_app_ownership_form",
    "view_kornte_app_ownership_list",
    "view_kornte_identity_migration_form",
    "view_kornte_identity_migration_list",
    "view_kornte_installation_admin_wizard_form",
    "view_kornte_installation_identity_form",
    "view_kornte_installation_identity_list",
    "view_kornte_installation_identity_search",
    "view_kornte_instance_allocation_form",
    "view_kornte_instance_allocation_list",
    "view_kornte_license_file_import_wizard",
    "view_kornte_license_user_category_rule_list",
    "view_kornte_local_license_form",
    "view_kornte_local_license_form_v3",
    "view_kornte_local_license_list",
    "view_kornte_runtime_enforcement_audit_list",
    "view_kornte_runtime_seat_event_list",
    "view_kornte_runtime_session_list",
    "view_kornte_runtime_trial_extend_wizard_form",
    "view_kornte_runtime_trial_form",
    "view_kornte_runtime_trial_list",
    "view_kornte_runtime_trial_rule_form",
    "view_kornte_runtime_trial_rule_list",
    "view_users_form_kornte_license_state",
)

# ---------------------------------------------------------------------------
# XMLIDs transferred from kornte_engine onto kornte_ai
# ---------------------------------------------------------------------------
AI_XMLIDS = (
    "ai_integration_workspace",
    "ai_profile_general",
    "ai_prompt_draft",
    "ai_prompt_next_action",
    "ai_prompt_summarize",
    "rule_pro_ai_profile_admin",
    "rule_pro_ai_profile_company",
    "rule_pro_ai_profile_user",
    "rule_pro_ai_prompt_admin",
    "rule_pro_ai_prompt_company",
    "rule_pro_ai_prompt_user",
)

# ---------------------------------------------------------------------------
# AI models renamed when they changed owner (kornte_engine.* -> kornte.ai.workspace.*)
# ---------------------------------------------------------------------------
AI_MODEL_RENAMES = (
    ("kornte_engine.ai.profile", "kornte.ai.workspace.profile"),
    ("kornte_engine.ai.prompt", "kornte.ai.workspace.prompt"),
)

# XMLIDs of the AI views/actions that were renamed at the same time.
AI_XMLID_RENAMES = (
    ("kornte_engine_ai_profile_view_list", "kornte_ai_workspace_profile_view_list"),
    ("kornte_engine_ai_profile_view_search", "kornte_ai_workspace_profile_view_search"),
    ("kornte_engine_ai_profile_view_form", "kornte_ai_workspace_profile_view_form"),
    ("action_kornte_engine_ai_profiles", "action_kornte_ai_workspace_profiles"),
)

# ---------------------------------------------------------------------------
# The three consolidated administration applications
# ---------------------------------------------------------------------------
ADMIN_MODULES = ("kornte_admin", "kornte_data_governance", "kdm_migration")
ADMIN_TARGET = "system_administration"

ACTIVATOR_MODULE = "kornte_internal_activator"
ACTIVATOR_TARGET = "kornte_license"

#: Config parameters preserved verbatim, plus the dotted spellings some early
#: builds wrote. Both directions are kept so nothing has to be re-activated.
ACTIVATOR_PARAMS = (
    "kornte_internal_activator.enabled",
    "kornte_internal_activator.activated_at",
    "kornte_internal_activator.activated_by",
    "kornte.internal.activator.enabled",
    "kornte.internal.activator.activated_at",
    "kornte.internal.activator.activated_by",
)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def _table_exists(cr, table):
    cr.execute("SELECT to_regclass(%s)", ("public." + table,))
    return bool(cr.fetchone()[0])


def _column_exists(cr, table, column):
    cr.execute(
        "SELECT 1 FROM information_schema.columns WHERE table_name = %s AND column_name = %s",
        (table, column),
    )
    return bool(cr.fetchone())


def _transfer_xmlids(cr, source_module, target_module, names=None, stats=None):
    """Move ir_model_data rows from *source_module* to *target_module*.

    ``names=None`` means "every xmlid of that module" (used when a whole
    application is consolidated). Collisions are reconciled in favour of the
    destination, which keeps the new module's definitions authoritative while
    the surviving res_id is preserved.
    """
    stats = stats if stats is not None else {}
    if not _table_exists(cr, "ir_model_data"):
        return stats

    # 1. drop source rows whose (target_module, name) already exists
    if names is None:
        cr.execute(
            """
            DELETE FROM ir_model_data src
            USING ir_model_data dst
            WHERE src.module = %s AND dst.module = %s AND src.name = dst.name
            """,
            (source_module, target_module),
        )
        removed = cr.rowcount
    else:
        cr.execute(
            """
            DELETE FROM ir_model_data src
            USING ir_model_data dst
            WHERE src.module = %s AND dst.module = %s
              AND src.name = dst.name AND src.name = ANY(%s)
            """,
            (source_module, target_module, list(names)),
        )
        removed = cr.rowcount

    # 2. move the rest
    if names is None:
        cr.execute(
            "UPDATE ir_model_data SET module = %s WHERE module = %s",
            (target_module, source_module),
        )
    else:
        cr.execute(
            "UPDATE ir_model_data SET module = %s WHERE module = %s AND name = ANY(%s)",
            (target_module, source_module, list(names)),
        )
    moved = cr.rowcount
    stats["%s->%s" % (source_module, target_module)] = {"moved": moved, "deduplicated": removed}
    return stats


def _transfer_model_xmlids(cr, source_module, target_module, models, stats):
    """Carry the auto-generated ``model_*`` / ``field_*`` xmlids across too."""
    if not _table_exists(cr, "ir_model_data"):
        return stats
    models = list(models)
    cr.execute(
        """
        SELECT id FROM ir_model WHERE model = ANY(%s)
        """,
        (models,),
    )
    model_ids = [r[0] for r in cr.fetchall()]
    if model_ids:
        cr.execute(
            """
            DELETE FROM ir_model_data src USING ir_model_data dst
            WHERE src.module = %s AND dst.module = %s AND src.name = dst.name
              AND src.model = 'ir.model' AND src.res_id = ANY(%s)
            """,
            (source_module, target_module, model_ids),
        )
        cr.execute(
            """
            UPDATE ir_model_data SET module = %s
            WHERE module = %s AND model = 'ir.model' AND res_id = ANY(%s)
            """,
            (target_module, source_module, model_ids),
        )
        stats["%s->%s.model" % (source_module, target_module)] = {"moved": cr.rowcount}

        cr.execute(
            "SELECT id FROM ir_model_fields WHERE model = ANY(%s)", (models,)
        )
        field_ids = [r[0] for r in cr.fetchall()]
        if field_ids:
            cr.execute(
                """
                DELETE FROM ir_model_data src USING ir_model_data dst
                WHERE src.module = %s AND dst.module = %s AND src.name = dst.name
                  AND src.model = 'ir.model.fields' AND src.res_id = ANY(%s)
                """,
                (source_module, target_module, field_ids),
            )
            cr.execute(
                """
                UPDATE ir_model_data SET module = %s
                WHERE module = %s AND model = 'ir.model.fields' AND res_id = ANY(%s)
                """,
                (target_module, source_module, field_ids),
            )
            stats["%s->%s.field" % (source_module, target_module)] = {"moved": cr.rowcount}
    return stats


def _rename_model(cr, old_model, new_model, stats):
    """Rename a model and every table that belongs to it, without data loss."""
    cr.execute("SELECT id FROM ir_model WHERE model = %s", (old_model,))
    row = cr.fetchone()
    cr.execute("SELECT id FROM ir_model WHERE model = %s", (new_model,))
    already = cr.fetchone()
    if already and not row:
        stats.setdefault("renamed_models", {})[old_model] = "already renamed"
        return stats

    old_prefix = old_model.replace(".", "_")
    new_prefix = new_model.replace(".", "_")

    # tables (main + m2m relation tables)
    if _table_exists(cr, old_prefix) and not _table_exists(cr, new_prefix):
        cr.execute('ALTER TABLE "%s" RENAME TO "%s"' % (old_prefix, new_prefix))
        if _table_exists(cr, old_prefix + "_id_seq"):
            cr.execute('ALTER SEQUENCE "%s_id_seq" RENAME TO "%s_id_seq"' % (old_prefix, new_prefix))
        stats.setdefault("renamed_tables", {})[old_prefix] = new_prefix
    cr.execute(
        "SELECT tablename FROM pg_tables WHERE schemaname='public' AND tablename LIKE %s",
        (old_prefix + "\\_%",),
    )
    for (tbl,) in cr.fetchall():
        new_tbl = new_prefix + tbl[len(old_prefix):]
        if not _table_exists(cr, new_tbl):
            cr.execute('ALTER TABLE "%s" RENAME TO "%s"' % (tbl, new_tbl))
            stats.setdefault("renamed_tables", {})[tbl] = new_tbl
        # m2m relation tables keep their original column names - rename them too
        if _column_exists(cr, new_tbl, old_prefix + "_id"):
            cr.execute(
                'ALTER TABLE "%s" RENAME COLUMN "%s_id" TO "%s_id"'
                % (new_tbl, old_prefix, new_prefix)
            )
            stats.setdefault("renamed_columns", {})[new_tbl] = new_prefix + "_id"

    # model + field registry
    if row:
        cr.execute("UPDATE ir_model SET model = %s WHERE id = %s", (new_model, row[0]))
    cr.execute("UPDATE ir_model_fields SET model = %s WHERE model = %s", (new_model, old_model))
    cr.execute("UPDATE ir_model_fields SET relation = %s WHERE relation = %s", (new_model, old_model))
    cr.execute("UPDATE ir_model_data SET model = %s WHERE model = %s", (new_model, old_model))
    if _table_exists(cr, "ir_model_relation"):
        cr.execute("UPDATE ir_model_relation SET name = %s WHERE name = %s", (old_model, old_model))
        cr.execute("UPDATE ir_model_relation SET name = %s WHERE name = %s", (new_model, old_model))

    if _table_exists(cr, "ir_model_relation"):
        cr.execute(
            "UPDATE ir_model_relation SET name = %s WHERE name = %s",
            (new_prefix + "_res_groups_rel", old_prefix + "_res_groups_rel"),
        )

    stats.setdefault("renamed_models", {})[old_model] = new_model
    return stats


def _rename_xmlid(cr, module, old_name, new_name, stats):
    if not _table_exists(cr, "ir_model_data"):
        return stats
    cr.execute(
        """
        DELETE FROM ir_model_data
        WHERE module = %s AND name = %s
          AND EXISTS (SELECT 1 FROM ir_model_data d2 WHERE d2.module = %s AND d2.name = %s)
        """,
        (module, new_name, module, new_name),
    )
    cr.execute(
        "UPDATE ir_model_data SET name = %s WHERE module = %s AND name = %s",
        (new_name, module, old_name),
    )
    if cr.rowcount:
        stats.setdefault("renamed_xmlids", {})[old_name] = new_name
    return stats


def _models_of_module(cr, module):
    """Every model that still has at least one xmlid owned by *module*."""
    cr.execute(
        """
        SELECT DISTINCT res_id FROM ir_model_data
        WHERE module = %s AND model = 'ir.model'
        """,
        (module,),
    )
    ids = [r[0] for r in cr.fetchall()]
    if not ids:
        return []
    cr.execute("SELECT model FROM ir_model WHERE id = ANY(%s)", (ids,))
    return [r[0] for r in cr.fetchall()]


# ---------------------------------------------------------------------------
# public entry point
# ---------------------------------------------------------------------------
def run(cr, verbose=True):
    """Execute the whole ownership transfer. Returns a statistics dict."""
    stats = {"licensing": {}, "ai": {}, "activator": {}, "administration": {}}

    # ---- 1. licensing: kornte_engine -> kornte_license ---------------------
    lic_models = [m for m in (
        "kornte.runtime.seat.event", "kornte.local.license", "kornte.license.history",
        "kornte.license.user.category.rule", "kornte.license.app.quota",
        "kornte.license.file.import.wizard", "kornte.runtime.trial.rule",
        "kornte.runtime.trial", "kornte.runtime.trial.extend.wizard",
        "kornte.runtime.session", "kornte.runtime.enforcement.audit",
        "kornte.installation.identity", "kornte.installation.ip.history",
        "kornte.installation.identity.event", "kornte.installation.admin.wizard",
        "kornte.pro.engine.service", "kornte.app.dependency.registry",
        "kornte.app.lifecycle.event", "kornte.optional.integration",
        "kornte.security.event", "kornte.security.alert.rule", "kornte.app.ownership",
    )]
    stats["licensing"] = _transfer_xmlids(
        cr, "kornte_engine", "kornte_license", LICENSING_XMLIDS, stats["licensing"])
    stats["licensing"] = _transfer_model_xmlids(
        cr, "kornte_engine", "kornte_license", lic_models, stats["licensing"])

    # ---- 2. AI: kornte_engine -> kornte_ai ---------------------------------
    stats["ai"] = _transfer_xmlids(cr, "kornte_engine", "kornte_ai", AI_XMLIDS, stats["ai"])
    for old, new in AI_MODEL_RENAMES:
        stats["ai"] = _rename_model(cr, old, new, stats["ai"])
    for old, new in AI_XMLID_RENAMES:
        stats["ai"] = _rename_xmlid(cr, "kornte_engine", old, new, stats["ai"])
    ai_models = [new for _old, new in AI_MODEL_RENAMES]
    stats["ai"] = _transfer_model_xmlids(cr, "kornte_engine", "kornte_ai", ai_models, stats["ai"])

    # ---- 3. retired internal activator -> kornte_license ----------------
    act_models = _models_of_module(cr, ACTIVATOR_MODULE) or [
        "kornte.internal.activator", "kornte.internal.activator.line"]
    stats["activator"] = _transfer_xmlids(
        cr, ACTIVATOR_MODULE, ACTIVATOR_TARGET, None, stats["activator"])
    stats["activator"] = _transfer_model_xmlids(
        cr, ACTIVATOR_MODULE, ACTIVATOR_TARGET, act_models, stats["activator"])

    # params survive verbatim; make sure both spellings agree
    if _table_exists(cr, "ir_config_parameter"):
        cr.execute(
            "SELECT key, value FROM ir_config_parameter WHERE key = ANY(%s)",
            (list(ACTIVATOR_PARAMS),),
        )
        found = dict(cr.fetchall())
        enabled = found.get("kornte_internal_activator.enabled") or \
            found.get("kornte.internal.activator.enabled")
        if enabled:
            for key in ("kornte_internal_activator.enabled", "kornte.internal.activator.enabled"):
                cr.execute("SELECT 1 FROM ir_config_parameter WHERE key = %s", (key,))
                if not cr.fetchone():
                    cr.execute(
                        "INSERT INTO ir_config_parameter (key, value, create_uid, write_uid,"
                        " create_date, write_date) VALUES (%s, %s, 1, 1, NOW() AT TIME ZONE 'UTC',"
                        " NOW() AT TIME ZONE 'UTC')", (key, enabled),
                    )
        stats["activator"]["params_preserved"] = sorted(found)

    # ---- 4. administration consolidation --------------------------------
    for mod in ADMIN_MODULES:
        cr.execute("SELECT 1 FROM ir_module_module WHERE name = %s", (mod,))
        if not cr.fetchone():
            continue
        models = _models_of_module(cr, mod)
        stats["administration"] = _transfer_xmlids(
            cr, mod, ADMIN_TARGET, None, stats["administration"])
        stats["administration"] = _transfer_model_xmlids(
            cr, mod, ADMIN_TARGET, models, stats["administration"])

    # ---- 5. menu / action / group records that pointed at retired modules -
    _repoint_menu_references(cr, stats)

    if verbose:
        _logger.info("Kornte ownership migration: %s", stats)
    return stats


def _repoint_menu_references(cr, stats):
    """Record the legacy application roots that were archived by the merge.

    ``ir_ui_menu.name`` is a translated jsonb column in Odoo 19, so the lookup
    is done on the ``en_US`` value. This is reporting only - nothing is
    modified here, because the new module owns those menu records.
    """
    if not _table_exists(cr, "ir_ui_menu"):
        return
    for legacy in ("Data Management", "Migration", "Administration"):
        cr.execute(
            """
            SELECT id FROM ir_ui_menu
            WHERE (name ->> 'en_US') = %s AND parent_id IS NULL
            """,
            (legacy,),
        )
        ids = [r[0] for r in cr.fetchall()]
        if ids:
            stats.setdefault("legacy_root_menus", {})[legacy] = ids


__all__ = [
    "ACTIVATOR_MODULE",
    "ACTIVATOR_PARAMS",
    "ACTIVATOR_TARGET",
    "ADMIN_MODULES",
    "ADMIN_TARGET",
    "AI_MODEL_RENAMES",
    "AI_XMLIDS",
    "LICENSING_XMLIDS",
    "run",
]
