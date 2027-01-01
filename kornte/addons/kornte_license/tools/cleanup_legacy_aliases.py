# -*- coding: utf-8 -*-
"""Post-restructuring cleanup of stale aliases and duplicated ACL rows.

Runs after the ownership transfer. It only ever:

* re-points an auto-generated ``ir_model_data`` alias (``model_*``, ``field_*``,
  ``model_inherit*``, ``selection_*``, ``constraint_*``, ``access_*``) to the
  module that actually owns the underlying model, or deletes it when the new
  owner already published an identical alias;
* deletes *exact duplicate* ``ir.model.access`` rows left behind by the ACL
  split, keeping the row owned by the model's current module.

No business record, table or attachment is touched.
"""
import logging

_logger = logging.getLogger(__name__)

AUTO_PREFIXES = (
    "model_inherit_", "model_", "field_", "selection_", "constraint_", "access_",
)

LEGACY_MODULES = ("kornte_engine", "kornte_admin", "kornte_data_governance", "kdm_migration",
                  "kornte_internal_activator")


def _model_owner_map(cr):
    """model name -> owning module (from the model_* alias)."""
    cr.execute("""
        SELECT m.model, d.module
        FROM ir_model m
        JOIN ir_model_data d ON d.model = 'ir.model' AND d.res_id = m.id
        WHERE d.name = 'model_' || replace(m.model, '.', '_')
    """)
    return dict(cr.fetchall())


def _field_model_map(cr):
    cr.execute("SELECT id, model FROM ir_model_fields")
    return dict(cr.fetchall())


def cleanup(cr, verbose=True):
    stats = {"aliases_moved": 0, "aliases_dropped": 0, "acl_dropped": 0}

    owners = _model_owner_map(cr)
    fields = _field_model_map(cr)

    # ---------- 1. duplicate ACL rows -----------------------------------
    cr.execute("""
        SELECT model_id, group_id, perm_read, perm_write, perm_create, perm_unlink,
               array_agg(id ORDER BY id)
        FROM ir_model_access
        GROUP BY 1, 2, 3, 4, 5, 6
        HAVING count(*) > 1
    """)
    dup_rows = cr.fetchall()
    for model_id, group_id, pr, pw, pc, pu, ids in dup_rows:
        cr.execute("SELECT model FROM ir_model WHERE id = %s", (model_id,))
        row = cr.fetchone()
        if not row:
            continue
        owner = owners.get(row[0])
        # pick the row whose alias belongs to the owning module
        cr.execute("""
            SELECT res_id, module FROM ir_model_data
            WHERE model = 'ir.model.access' AND res_id = ANY(%s)
        """, (list(ids),))
        alias = dict(cr.fetchall())
        keep = None
        for rid in ids:
            if alias.get(rid) == owner:
                keep = rid
                break
        if keep is None:
            keep = min(ids)
        drop = [i for i in ids if i != keep]
        if drop:
            cr.execute("DELETE FROM ir_model_data WHERE model='ir.model.access' AND res_id = ANY(%s)", (drop,))
            cr.execute("DELETE FROM ir_model_access WHERE id = ANY(%s)", (drop,))
            stats["acl_dropped"] += len(drop)

    # ---------- 2. stale auto aliases -----------------------------------
    cr.execute("""
        SELECT id, module, name, model, res_id
        FROM ir_model_data
        WHERE module = ANY(%s)
          AND (name LIKE 'model_inherit%%' OR name LIKE 'model_%%' OR name LIKE 'field_%%'
               OR name LIKE 'selection_%%' OR name LIKE 'constraint_%%' OR name LIKE 'access_%%')
    """, (list(LEGACY_MODULES),))
    rows = cr.fetchall()
    for imd_id, module, name, target_model, res_id in rows:
        if target_model == "ir.model":
            cr.execute("SELECT model FROM ir_model WHERE id = %s", (res_id,))
            r = cr.fetchone()
            owner = owners.get(r[0]) if r else None
        elif target_model == "ir.model.fields":
            owner = owners.get(fields.get(res_id))
        elif target_model == "ir.model.access":
            cr.execute("SELECT model_id FROM ir_model_access WHERE id = %s", (res_id,))
            r = cr.fetchone()
            if not r:
                owner = None
            else:
                cr.execute("SELECT model FROM ir_model WHERE id = %s", (r[0],))
                rr = cr.fetchone()
                owner = owners.get(rr[0]) if rr else None
        elif target_model == "ir.model.fields.selection":
            cr.execute(
                "SELECT f.model FROM ir_model_fields_selection s "
                "JOIN ir_model_fields f ON f.id = s.field_id WHERE s.id = %s",
                (res_id,),
            )
            r = cr.fetchone()
            owner = owners.get(r[0]) if r else None
        elif target_model in ("ir.model.relation", "ir.model.inherit"):
            owner = None
            try:
                cr.execute("SELECT model FROM ir_model WHERE id = %s", (res_id,))
                r = cr.fetchone()
                owner = owners.get(r[0]) if r else None
            except Exception:
                owner = None
        else:
            owner = None

        if not owner or owner == module:
            continue

        cr.execute("SELECT 1 FROM ir_model_data WHERE module = %s AND name = %s", (owner, name))
        if cr.fetchone():
            cr.execute("DELETE FROM ir_model_data WHERE id = %s", (imd_id,))
            stats["aliases_dropped"] += 1
        else:
            cr.execute("UPDATE ir_model_data SET module = %s WHERE id = %s", (owner, imd_id))
            stats["aliases_moved"] += 1

    if verbose:
        _logger.info("Kornte alias cleanup: %s", stats)
    return stats
