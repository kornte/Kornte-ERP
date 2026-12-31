# -*- coding: utf-8 -*-
"""Lifecycle & zero-data-loss migration hooks for ``kornte_engine`` (successor to ``kornte_pro``)."""

import logging
import os

_logger = logging.getLogger(__name__)

_TABLE_RENAMES = (
    ("kornte_pro_layout_profile", "kornte_engine_layout_profile"),
    ("kornte_pro_layout_rule", "kornte_engine_layout_rule"),
    # AI tables intentionally not touched: they belong to kornte_ai, never to the engine.
    ("kornte_pro_extension", "kornte_engine_extension"),
)

_TABLES = {
    "kornte_engine_layout_profile": "id SERIAL PRIMARY KEY, model_id INTEGER",
    "kornte_engine_layout_rule": "id SERIAL PRIMARY KEY, model_id INTEGER",
    "kornte_engine_extension": "id SERIAL PRIMARY KEY",
}

_MODEL_RENAMES = (
    ("kornte_pro.layout.profile", "kornte_engine.layout.profile"),
    ("kornte_pro.layout.rule", "kornte_engine.layout.rule"),
    ("kornte_pro.extension", "kornte_engine.extension"),
)

# Runtime-only XMLIDs & models transferred from legacy kornte_pro -> kornte_engine.
# Authoritative licensing XMLIDs transfer from legacy kornte_pro -> kornte_marketplace.
_RUNTIME_MODELS = (
    "kornte_engine.layout.profile",
    "kornte_engine.layout.rule",
    "kornte_engine.extension",
)

# Licensing and seat XMLIDs are owned by kornte_license; the engine transfers only its own
# runtime artefacts, never licensing records (see _LICENSING_XMLID_PREFIXES below).
_RUNTIME_NAMED_XMLIDS = ()

_LICENSING_XMLID_PREFIXES = (
    "group_license_",
    "module_category_kornte_license",
    "res_groups_privilege_license",
    "seq_kornte_license",
    "ir_cron_kornte_license",
    "menu_kornte_license",
    "action_kornte_license",
    "action_kornte_licensing",
    "view_kornte_license",
    "model_kornte_license",
    "model_kornte_finance",
    "access_kornte_license",
    "access_kornte_finance",
    "access_kornte_webhook",
    "rule_kornte_license",
    "finance_control_",
    "classification_",
    "portal_my_",
    "portal_license_",
    "portal_subscription_",
    "portal_deployment_",
    "portal_organization",
)


def adopt_legacy_kornte_pro_ui_and_runtime(cr):
    """Idempotently migrate legacy ``kornte_pro`` UI tables, config params & runtime XMLIDs to ``kornte_engine``."""
    summary = {"tables_renamed": 0, "params_migrated": 0, "xmlids_transferred": 0}

    # 1. Rename UI/experience PostgreSQL tables without losing existing records
    for old_tbl, new_tbl in _TABLE_RENAMES:
        cr.execute("SELECT to_regclass(%s), to_regclass(%s)", (f"public.{old_tbl}", f"public.{new_tbl}"))
        old_exists, new_exists = cr.fetchone()
        if old_exists and not new_exists:
            cr.execute(f'ALTER TABLE "{old_tbl}" RENAME TO "{new_tbl}"')
            # Rename primary key sequence if present
            cr.execute("SELECT to_regclass(%s)", (f"public.{old_tbl}_id_seq",))
            if cr.fetchone()[0]:
                cr.execute(f'ALTER SEQUENCE "{old_tbl}_id_seq" RENAME TO "{new_tbl}_id_seq"')
            summary["tables_renamed"] += 1

    # 2. Rename model strings in ir_model where old exists and new does not
    for old_m, new_m in _MODEL_RENAMES:
        cr.execute("SELECT id FROM ir_model WHERE model = %s", (old_m,))
        old_row = cr.fetchone()
        cr.execute("SELECT id FROM ir_model WHERE model = %s", (new_m,))
        new_row = cr.fetchone()
        if old_row and not new_row:
            cr.execute("UPDATE ir_model SET model = %s WHERE id = %s", (new_m, old_row[0]))
            cr.execute("UPDATE ir_model_fields SET model = %s WHERE model = %s", (new_m, old_m))
            cr.execute("UPDATE ir_model_fields SET relation = %s WHERE relation = %s", (new_m, old_m))
            cr.execute("UPDATE ir_model_data SET model = %s WHERE model = %s", (new_m, old_m))

    # 3. Migrate ir_config_parameter keys kornte_pro.* -> kornte_engine.* (preserving admin settings)
    cr.execute("SELECT key, value FROM ir_config_parameter WHERE key LIKE 'kornte_pro.%'")
    for old_key, val in cr.fetchall():
        new_key = "kornte_engine." + old_key[len("kornte_pro."):]
        cr.execute("SELECT 1 FROM ir_config_parameter WHERE key = %s", (new_key,))
        if not cr.fetchone():
            cr.execute(
                "INSERT INTO ir_config_parameter (key, value, create_uid, write_uid, create_date, write_date) "
                "VALUES (%s, %s, 1, 1, NOW() AT TIME ZONE 'UTC', NOW() AT TIME ZONE 'UTC')",
                (new_key, val),
            )
            summary["params_migrated"] += 1

    # 4. Transfer non-licensing + local-runtime ir_model_data rows from kornte_pro -> kornte_engine
    cr.execute("SELECT COUNT(*) FROM ir_model_data WHERE module = 'kornte_pro'")
    if cr.fetchone()[0]:
        cr.execute("""
            CREATE TABLE IF NOT EXISTS kornte_engine_legacy_imd_backup (
                imd_id INTEGER PRIMARY KEY,
                old_module VARCHAR NOT NULL,
                name VARCHAR NOT NULL,
                model VARCHAR NOT NULL,
                res_id INTEGER,
                migrated_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
        """)
        cr.execute("""
            INSERT INTO kornte_engine_legacy_imd_backup (imd_id, old_module, name, model, res_id)
            SELECT id, module, name, model, res_id
            FROM ir_model_data
            WHERE module = 'kornte_pro'
            ON CONFLICT (imd_id) DO NOTHING
        """)
        # Transfer explicitly runtime XMLIDs (skipping duplicates)
        cr.execute("""
            DELETE FROM ir_model_data old
            USING ir_model_data cur
            WHERE old.module = 'kornte_pro'
              AND cur.module = 'kornte_engine'
              AND old.name = cur.name
        """)
        if _RUNTIME_NAMED_XMLIDS or _RUNTIME_MODELS:
            cr.execute("""
                UPDATE ir_model_data
                SET module = 'kornte_engine'
                WHERE module = 'kornte_pro'
                  AND (name = ANY(%s) OR model = ANY(%s))
            """, (list(_RUNTIME_NAMED_XMLIDS), list(_RUNTIME_MODELS)))
            summary["xmlids_transferred"] += cr.rowcount

        # Rename field/model XMLIDs containing kornte_pro_ -> kornte_engine_ when no collision
        cr.execute("""
            UPDATE ir_model_data old
            SET module = 'kornte_engine',
                name = REPLACE(old.name, 'kornte_pro_', 'kornte_engine_')
            WHERE old.module = 'kornte_pro'
              AND old.name LIKE '%kornte_pro_%'
              AND NOT (old.name LIKE 'kornte_pro_licensing%')
              AND NOT EXISTS (
                  SELECT 1 FROM ir_model_data cur
                  WHERE cur.module = 'kornte_engine'
                    AND cur.name = REPLACE(old.name, 'kornte_pro_', 'kornte_engine_')
              )
        """)
        summary["xmlids_transferred"] += cr.rowcount

        # Transfer remaining non-licensing UI XMLIDs
        like_clauses = " AND ".join("old.name NOT LIKE %s" for _ in _LICENSING_XMLID_PREFIXES)
        like_params = [p + "%" for p in _LICENSING_XMLID_PREFIXES]
        cr.execute(f"""
            UPDATE ir_model_data old
            SET module = 'kornte_engine'
            WHERE old.module = 'kornte_pro'
              AND old.model NOT LIKE 'kornte.license%%'
              AND old.model NOT LIKE 'kornte.finance%%'
              AND {like_clauses}
              AND NOT EXISTS (
                  SELECT 1 FROM ir_model_data cur
                  WHERE cur.module = 'kornte_engine' AND cur.name = old.name
              )
        """, like_params)
        summary["xmlids_transferred"] += cr.rowcount

    if any(summary.values()):
        _logger.info("Migrated legacy kornte_pro UI & runtime state -> kornte_engine: %s", summary)
    return summary


# ---------------------------------------------------------------------------
# pro_engine -> kornte_engine : in-place module rename
# ---------------------------------------------------------------------------
LEGACY_ENGINE_MODULE = "pro_engine"
NEW_ENGINE_MODULE = "kornte_engine"

# Columns that may still carry the old technical prefix after the rename.
_TEXT_COLUMNS = (
    ("ir_act_window", "res_model"),
    ("ir_act_server", "code"),
    ("ir_ui_view", "key"),
    ("ir_model_constraint", "name"),
    ("ir_model_relation", "name"),
    ("ir_asset", "path"),
    ("ir_asset", "directive"),
)
_JSONB_COLUMNS = (
    ("ir_ui_view", "arch_db"),
    ("ir_rule", "domain_force"),
    ("ir_filters", "domain"),
    ("ir_act_window", "domain"),
    ("ir_act_window", "context"),
)


def platform_enforces_pro_engine():
    """True when the running platform gates KPL-1 applications on a module named ``pro_engine``.

    Kornte 2.0 (``kornte/kornte_entitlement_guard.py`` + ``base._kornte_validate_pro_engine_for_install``)
    refuses to install any KPL-1 application while ``pro_engine`` is not in state *installed*.
    On such a platform the legacy module must keep its registration: retiring it would make every
    premium application un-installable.  The free ``pro_engine`` compatibility bridge shipped next
    to ``kornte_engine`` satisfies the gate without any licensing logic.
    """
    try:
        from kornte.tools import config  # noqa: PLC0415

        root = getattr(config, "root_path", "") or ""
        return bool(root) and os.path.exists(os.path.join(root, "kornte_entitlement_guard.py"))
    except Exception:  # pragma: no cover - defensive: unknown platform
        return False


def migrate_legacy_pro_engine(cr):
    """Rename an installed ``pro_engine`` module to ``kornte_engine`` without data loss.

    Odoo treats a renamed module as a brand new module: it would create fresh tables and
    orphan every existing record.  This migration runs in ``pre_init_hook`` (before the
    ORM creates the new schema) and moves everything in place instead:

    * PostgreSQL tables and their sequences ``pro_engine_*`` -> ``kornte_engine_*``
    * ``ir_model`` / ``ir_model_fields`` / ``ir_model_data`` technical names and owners
    * configuration parameters, scheduled actions, views, rules and asset paths
    * the module registry entry, so the old module is retired but never uninstalled
      (the Odoo uninstaller is what would drop tables and delete data)
    """
    summary = {"tables": 0, "models": 0, "xmlids": 0, "params": 0, "columns": 0}

    if platform_enforces_pro_engine():
        _logger.info(
            "Platform enforces pro_engine for licensed applications; leaving the legacy module "
            "registered. kornte_engine provides the free engine features alongside it."
        )
        return summary

    cr.execute("SELECT state FROM ir_module_module WHERE name = %s", (LEGACY_ENGINE_MODULE,))
    row = cr.fetchone()
    if not row:
        return summary

    # 1. Retire the old registry entry first: no uninstall => no DROP TABLE, ever.
    cr.execute(
        "UPDATE ir_module_module SET state = 'uninstalled' WHERE name = %s AND state != 'uninstalled'",
        (LEGACY_ENGINE_MODULE,),
    )

    # 2. Tables & sequences
    cr.execute(
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_schema = 'public' AND table_name LIKE %s",
        (LEGACY_ENGINE_MODULE + "\\_%",),
    )
    for (old_table,) in cr.fetchall():
        new_table = NEW_ENGINE_MODULE + old_table[len(LEGACY_ENGINE_MODULE):]
        cr.execute("SELECT to_regclass(%s)", ("public." + new_table,))
        if cr.fetchone()[0]:
            cr.execute('SELECT COUNT(*) FROM "%s"' % new_table)
            if cr.fetchone()[0]:
                continue  # already migrated / in use: never overwrite live data
            cr.execute('DROP TABLE "%s" CASCADE' % new_table)
        cr.execute('ALTER TABLE "%s" RENAME TO "%s"' % (old_table, new_table))
        cr.execute("SELECT to_regclass(%s)", ("public." + old_table + "_id_seq",))
        if cr.fetchone()[0]:
            cr.execute(
                "SELECT to_regclass(%s)", ("public." + new_table + "_id_seq",)
            )
            if not cr.fetchone()[0]:
                cr.execute(
                    'ALTER SEQUENCE "%s_id_seq" RENAME TO "%s_id_seq"' % (old_table, new_table)
                )
        summary["tables"] += 1

    # 3. Model declarations
    cr.execute(
        "UPDATE ir_model SET model = replace(model, %s, %s) WHERE model LIKE %s",
        (LEGACY_ENGINE_MODULE, NEW_ENGINE_MODULE, LEGACY_ENGINE_MODULE + ".%"),
    )
    summary["models"] += cr.rowcount
    for column in ("model", "relation"):
        cr.execute(
            "UPDATE ir_model_fields SET %s = replace(%s, %%s, %%s) WHERE %s LIKE %%s" % (column, column, column),
            (LEGACY_ENGINE_MODULE, NEW_ENGINE_MODULE, LEGACY_ENGINE_MODULE + ".%"),
        )
        cr.execute(
            "UPDATE ir_model_fields SET %s = replace(%s, %%s, %%s) WHERE %s LIKE %%s" % (column, column, column),
            (LEGACY_ENGINE_MODULE, NEW_ENGINE_MODULE, LEGACY_ENGINE_MODULE + "\\_%"),
        )
    cr.execute(
        "UPDATE ir_model_data SET model = replace(model, %s, %s) WHERE model LIKE %s",
        (LEGACY_ENGINE_MODULE, NEW_ENGINE_MODULE, LEGACY_ENGINE_MODULE + ".%"),
    )

    # 4. External identifiers change owner so the new module updates them in place
    cr.execute(
        "UPDATE ir_model_data SET name = replace(name, %s, %s) WHERE module = %s",
        (LEGACY_ENGINE_MODULE, NEW_ENGINE_MODULE, LEGACY_ENGINE_MODULE),
    )
    cr.execute(
        "UPDATE ir_model_data SET module = %s WHERE module = %s",
        (NEW_ENGINE_MODULE, LEGACY_ENGINE_MODULE),
    )
    summary["xmlids"] += cr.rowcount

    # 5. Configuration parameters
    cr.execute("SELECT key, value FROM ir_config_parameter WHERE key LIKE %s", (LEGACY_ENGINE_MODULE + ".%",))
    for old_key, value in cr.fetchall():
        new_key = NEW_ENGINE_MODULE + old_key[len(LEGACY_ENGINE_MODULE):]
        cr.execute("SELECT 1 FROM ir_config_parameter WHERE key = %s", (new_key,))
        if cr.fetchone():
            cr.execute("DELETE FROM ir_config_parameter WHERE key = %s", (old_key,))
        else:
            cr.execute(
                "UPDATE ir_config_parameter SET key = %s WHERE key = %s", (new_key, old_key)
            )
        summary["params"] += 1

    # 6. Remaining textual references (xmlids, python paths, asset bundles, code)
    for table, column in _TEXT_COLUMNS:
        cr.execute(
            "SELECT data_type FROM information_schema.columns "
            "WHERE table_schema = 'public' AND table_name = %s AND column_name = %s",
            (table, column),
        )
        row = cr.fetchone()
        if not row or row[0] not in ("character varying", "text"):
            continue  # jsonb / other types are handled below
        cr.execute(
            "UPDATE %s SET %s = replace(%s, %%s, %%s) WHERE %s LIKE %%s"
            % (table, column, column, column),
            (LEGACY_ENGINE_MODULE, NEW_ENGINE_MODULE, "%" + LEGACY_ENGINE_MODULE + "%"),
        )
        summary["columns"] += cr.rowcount
    for table, column in _JSONB_COLUMNS:
        cr.execute(
            "SELECT data_type FROM information_schema.columns "
            "WHERE table_schema = 'public' AND table_name = %s AND column_name = %s",
            (table, column),
        )
        row = cr.fetchone()
        if not row:
            continue
        try:
            with cr.savepoint():
                if row[0] == "jsonb":
                    cr.execute(
                        "UPDATE %s SET %s = (SELECT jsonb_object_agg(k, replace(v, %%s, %%s)) "
                        "FROM jsonb_each_text(%s) AS t(k, v)) "
                        "WHERE %s::text LIKE %%s" % (table, column, column, column),
                        (LEGACY_ENGINE_MODULE, NEW_ENGINE_MODULE, "%" + LEGACY_ENGINE_MODULE + "%"),
                    )
                else:
                    cr.execute(
                        "UPDATE %s SET %s = replace(%s, %%s, %%s) WHERE %s LIKE %%s"
                        % (table, column, column, column),
                        (LEGACY_ENGINE_MODULE, NEW_ENGINE_MODULE, "%" + LEGACY_ENGINE_MODULE + "%"),
                    )
                summary["columns"] += cr.rowcount
        except Exception:  # noqa: BLE001 - a text column or absent table must not abort
            _logger.debug("Skipped rewrite for %s.%s", table, column, exc_info=True)

    _logger.info("Kornte Engine module rename applied: %s", summary)
    return summary


def pre_init_hook(env):
    """Adopt legacy data: pro_engine rename first, then the older kornte_pro transfer."""
    migrate_legacy_pro_engine(env.cr)
    adopt_legacy_kornte_pro_ui_and_runtime(env.cr)
    for table, columns in _TABLES.items():
        env.cr.execute(f'CREATE TABLE IF NOT EXISTS "{table}" ({columns})')


_MODULE_PARAM_DEFAULTS = {
    "kornte_engine.branding_enabled": "True",
    "kornte_engine.enterprise_extension_sdk": "True",
    "kornte_engine.enterprise_workspace_engine": "True",
}
_MODULE_PARAM_KEYS = tuple(_MODULE_PARAM_DEFAULTS) + (
    "kornte_engine.brand_display_name",
    "kornte_engine.company_website",
    "kornte_engine.communication_footer_label",
    "kornte_engine.communication_footer_url",
)


def post_init_hook(env):
    """Set default workspace configuration and clean obsolete legacy views."""
    params = env["ir.config_parameter"].sudo()
    for key, value in _MODULE_PARAM_DEFAULTS.items():
        if params.get_param(key) is None:
            params.set_param(key, value)

    obsolete_xmlids = [
        "kornte_engine.res_config_settings_view_form_kornte_legacy",
        "kornte_engine.res_config_settings_view_form_kornte_212",
    ]
    for xmlid in obsolete_xmlids:
        record = env.ref(xmlid, raise_if_not_found=False)
        if record and record._name == "ir.ui.view":
            record.sudo().unlink()


def uninstall_hook(env):
    """Remove generated views and module-owned defaults (preserves trial ledger & admin config)."""
    generated = env["ir.ui.view"].sudo().search([
        "|",
        ("key", "=like", "kornte_engine.generated_%"),
        ("name", "=like", "Kornte Pro Generated%"),
    ])
    generated.unlink()
    env.cr.execute(
        "DELETE FROM ir_config_parameter WHERE key = ANY(%s)",
        (list(_MODULE_PARAM_KEYS),),
    )
    _logger.info("Kornte Engine uninstall cleanup completed.")
