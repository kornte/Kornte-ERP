# -*- coding: utf-8 -*-
"""Base helper for consolidating Enterprise extension ACLs onto parent apps.

Defined in kornte_engine so any addon depending on kornte_engine (mrp_planning,
crm_enterprise, sales_enterprise, purchase_enterprise, project_enterprise,
pos_enterprise, kra_etims) can safely invoke kornte_consolidate_extension_acl
regardless of whether kornte_admin is installed or loaded first.
"""
import json
import logging

from kornte import api, models

_logger = logging.getLogger(__name__)


class ResGroupsPrivilege(models.Model):
    _inherit = "res.groups.privilege"

    @api.model
    def kornte_consolidate_extension_acl(
        self,
        privilege_xmlids=None,
        category_xmlids=None,
        group_migrations=None,
    ):
        """Migrate users from duplicate extension groups and drop superseded privileges/categories."""
        Users = self.env["res.users"].sudo().with_context(active_test=False)
        for old_xmlid, target_xmlid in (group_migrations or {}).items():
            old_group = self.env.ref(old_xmlid, raise_if_not_found=False)
            target_group = self.env.ref(target_xmlid, raise_if_not_found=False)
            if not old_group or not target_group:
                continue
            users = Users.search([("group_ids", "in", old_group.id)])
            missing = users.filtered(lambda u: target_group not in u.group_ids)
            if missing:
                missing.write({"group_ids": [(4, target_group.id)]})
                _logger.info(
                    "ACL consolidation: migrated %d user(s) from %s to %s",
                    len(missing), old_xmlid, target_xmlid,
                )

        Groups = self.env["res.groups"].sudo()
        IrData = self.env["ir.model.data"].sudo()
        for priv_xmlid in (privilege_xmlids or []):
            priv = self.env.ref(priv_xmlid, raise_if_not_found=False)
            if not priv or not priv.exists():
                continue
            if Groups.with_context(active_test=False).search_count([("privilege_id", "=", priv.id)]):
                _logger.warning(
                    "ACL consolidation: skipped removing privilege %s — still referenced by group(s).",
                    priv_xmlid,
                )
                continue
            name = priv.name
            if IrData.search_count([("model", "=", "res.groups.privilege"), ("res_id", "=", priv.id)]) > 1:
                _logger.warning(
                    "ACL consolidation: skipped unlinking shared privilege %s (%s).", priv_xmlid, name
                )
                continue
            priv.sudo().unlink()
            _logger.info("ACL consolidation: removed superseded empty privilege %s (%s)", priv_xmlid, name)

        for cat_xmlid in (category_xmlids or []):
            cat = self.env.ref(cat_xmlid, raise_if_not_found=False)
            if not cat or not cat.exists():
                continue
            has_privs = self.sudo().search_count([("category_id", "=", cat.id)])
            has_children = self.env["ir.module.category"].sudo().search_count([("parent_id", "=", cat.id)])
            if not has_privs and not has_children:
                name = cat.name
                cat.sudo().unlink()
                _logger.info("ACL consolidation: removed superseded category %s (%s)", cat_xmlid, name)

        return True

    @api.model
    def kornte_flag_acl_migration_review(self, module, version, leftovers):
        """Record what a migration could not map, so a human reviews it instead of guessing.

        Migrations that retire or re-point access records must never silently drop an
        assignment, a role or a record rule, and must never broaden access to make an upgrade
        pass.  Anything unmappable is stored here (JSON, one parameter per module and version)
        and stays visible to the administrator; it is not an exception, because one unreadable
        leftover must not block the upgrade of everything else.
        """
        parameter = "kornte.acl.migration_review.%s.%s" % (module, version)
        payload = {
            "module": module,
            "version": version,
            "leftovers": leftovers,
            "count": len(leftovers),
        }
        self.env["ir.config_parameter"].sudo().set_param(parameter, json.dumps(payload, default=str))
        _logger.warning(
            "ACL migration %s %s: %d item(s) need review (%s)",
            module, version, len(leftovers), parameter,
        )
        return parameter
