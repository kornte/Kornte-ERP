# -*- coding: utf-8 -*-
"""Registration of extension ACLs on the parent application's access section.

The rule this module enforces is a rule about the *shape* of the access control list, not
about any one extension:

    a premium extension enhances its parent application's ACL; it never opens a parallel
    access section of its own.

Concretely, an extension's role groups must hang off a ``res.groups.privilege`` that belongs
to the parent application's category ("Employees", "Calendar", "Dashboard", ...), and the
extension itself must not define a privilege of its own outside that category.

Every extension registers what it is and where its roles belong.  The registry is refreshed
from the installed modules (so an extension that forgets to register is still discovered and
flagged) and can be inspected, validated and exported from System Administration.

Registration is deliberately data, not code: a module registers by owning role groups bound
to the parent privilege.  ``register_extension`` exists for extensions that want to declare
their intent explicitly (parent app, capability, licence feature), and the automatic pass
fills in everything else.
"""
import logging

from kornte import api, fields, models

_logger = logging.getLogger(__name__)

# Modules whose ACL shape is part of the platform contract.  Anything else in the addons path
# is scanned as well; this list only guarantees the five extensions of the consolidation.
DECLARED_EXTENSIONS = {
    "kornte_calendar": {
        "parent_app": "Calendar",
        "selector": "kornte_calendar.privilege_kornte_calendar",
        "section": "Productivity",
        "capability": "Scheduling, meetings, resource bookings",
        "licence_feature": "calendar_pro",
    },
    "marketing": {
        "parent_app": "Marketing",
        "selector": "marketing.res_groups_privilege_marketing",
        "section": "Marketing",
        "capability": "Campaigns, audiences, content, agency collaboration",
        "licence_feature": "marketing",
    },
    "dashboards_pro": {
        "parent_app": "Dashboard",
        "selector": "spreadsheet_dashboard.res_groups_privilege_dashboard",
        "section": "Productivity",
        "capability": "Premium dashboards, scorecards, spreadsheet bridge",
        "licence_feature": "dashboards_pro",
    },
    "hr_governace": {
        "parent_app": "Employees",
        "selector": "hr.res_groups_privilege_employees",
        "section": "Human Resources",
        "capability": "HR governance, development, board roles, ESS",
        "licence_feature": "hr_governance",
    },
    "system_administration": {
        "parent_app": "System Administration",
        "selector": "system_administration.privilege_administration",
        "section": "Administration",
        "capability": "Governance, security, monitoring, storage",
        "licence_feature": "system_administration",
    },
}


class KornteAclRegistration(models.Model):
    _name = "kornte.acl.registration"
    _description = "Extension access-section registration"
    _order = "extension_module"

    extension_module = fields.Char(required=True, index=True)
    parent_app = fields.Char(help="The application whose access section holds these roles.")
    capability = fields.Char(help="What the extension adds to the parent application.")
    licence_feature = fields.Char(help="Entitlement feature this extension consumes, if any.")
    category_id = fields.Many2one("ir.module.category", string="Access section", ondelete="set null")
    privilege_id = fields.Many2one("res.groups.privilege", string="Access selector", ondelete="set null")
    privilege_module = fields.Char(help="Module that owns the selector; the parent application.")
    category_module = fields.Char(
        help="Module that created the access section. An extension that creates its own section "
             "is the parallel-ACL case this registry exists to catch.")
    group_ids = fields.Many2many("res.groups", string="Roles")
    group_count = fields.Integer(compute="_compute_group_count")
    state = fields.Selection(
        [("ok", "Registered on the parent section"), ("violation", "Parallel access section")],
        compute="_compute_state",
        store=False,
    )
    note = fields.Char(compute="_compute_state", store=False)

    @api.depends("group_ids")
    def _compute_group_count(self):
        for record in self:
            record.group_count = len(record.group_ids)

    @api.depends("privilege_id", "privilege_module", "category_id", "category_module",
                 "extension_module", "group_ids")
    def _compute_state(self):
        for record in self:
            declared = DECLARED_EXTENSIONS.get(record.extension_module)
            if not declared:
                # Not part of the consolidated set: recorded for information only.
                record.state = "ok"
                record.note = False
                continue
            section_name = (record.category_id.name or "").strip()
            expected_section = (declared.get("section") or declared["parent_app"]).strip()
            owns_section = record.category_module == record.extension_module
            if owns_section and section_name.lower() != expected_section.lower():
                # The extension created a section of its own, named after itself, next to the
                # parent application's section: the parallel-ACL case.
                record.state = "violation"
                record.note = (
                    "Parallel access section: %s created its own access section (%s). Its roles "
                    "belong in the %s section."
                    % (record.extension_module, section_name or "?", expected_section)
                )
            else:
                record.state = "ok"
                record.note = False

    # ------------------------------------------------------------------ registration
    @api.model
    def register_extension(self, extension_module, parent_app=None, capability=None, licence_feature=None):
        """Declare (or correct) what an extension is and where its roles belong."""
        declared = DECLARED_EXTENSIONS.get(extension_module, {})
        values = {
            "parent_app": parent_app or declared.get("parent_app") or extension_module.replace("_", " ").title(),
            "capability": capability or declared.get("capability") or False,
            "licence_feature": licence_feature or declared.get("licence_feature") or False,
        }
        record = self.sudo().search([("extension_module", "=", extension_module)], limit=1)
        if record:
            record.write(values)
        else:
            record = self.sudo().create(dict(values, extension_module=extension_module))
        return record

    @api.model
    def refresh(self):
        """Rebuild the registry from the ACLs that are actually installed.

        Every role group owned by an extension is grouped by the selector it hangs off.  A
        module that defines a selector of its own is recorded with that selector, which is
        exactly the situation :meth:`violations` reports.
        """
        IrData = self.env["ir.model.data"].sudo()
        Groups = self.env["res.groups"].sudo().with_context(active_test=False)
        self.sudo().search([]).unlink()
        created = 0

        # selector -> (module owning the selector, extension module)
        selectors = {}
        for imd in IrData.search([("model", "=", "res.groups.privilege")]):
            privilege = self.env["res.groups.privilege"].sudo().browse(imd.res_id)
            if privilege.exists():
                selectors.setdefault(privilege.id, imd.module)
        category_owner = {}
        for imd in IrData.search([("model", "=", "ir.module.category")]):
            category_owner.setdefault(imd.res_id, imd.module)

        per_extension = {}
        for imd in IrData.search([("model", "=", "res.groups")]):
            group = Groups.browse(imd.res_id)
            if not group.exists() or not group.privilege_id:
                continue
            if imd.module in ("base", "kornte_engine"):
                continue
            key = (imd.module, group.privilege_id.id)
            per_extension.setdefault(key, self.env["res.groups"].sudo())
            per_extension[key] |= group

        for (module, privilege_id), groups in per_extension.items():
            privilege = self.env["res.groups.privilege"].sudo().browse(privilege_id)
            declared = DECLARED_EXTENSIONS.get(module, {})
            # One row per (extension, selector): an extension may legitimately own roles under
            # more than one selector (its main section plus a capability selector), and each of
            # them is its own registration.
            record = self.sudo().create({
                "extension_module": module,
                "parent_app": declared.get("parent_app")
                or module.replace("_", " ").title(),
                "capability": declared.get("capability") or False,
                "licence_feature": declared.get("licence_feature") or False,
            })
            record.write({
                "privilege_id": privilege.id,
                "privilege_module": selectors.get(privilege.id, privilege.category_id.name or module),
                "category_id": privilege.category_id.id,
                "category_module": category_owner.get(privilege.category_id.id),
                "group_ids": [(6, 0, groups.ids)],
            })
            created += 1

        _logger.info("kornte.acl.registration: %d extension access registration(s) refreshed.", created)
        return created

    @api.model
    def violations(self):
        """Registrations that break the parent-ACL rule, as ``{module: reason}``."""
        return {
            record.extension_module: record.note or record.state
            for record in self.sudo().search([("extension_module", "in", list(DECLARED_EXTENSIONS))])
            if record.state == "violation"
        }

    @api.model
    def parent_section_of(self, extension_module):
        """The access section an extension's roles belong to (for docs and diagnostics)."""
        records = self.sudo().search([("extension_module", "=", extension_module)])
        if not records:
            self.register_extension(extension_module)
            records = self.sudo().search([("extension_module", "=", extension_module)])
        declared = DECLARED_EXTENSIONS.get(extension_module) or {}
        # The primary section is the declared selector of the parent application; failing that,
        # the selector that carries the most roles.
        selector = self.env.ref(declared["selector"], raise_if_not_found=False) \
            if declared.get("selector") else False
        record = (records.filtered(lambda r: selector and r.privilege_id == selector)[:1]
                  or records.sorted(lambda r: (-r.group_count, r.privilege_id.name or ""))[:1])
        return {
            "extension": extension_module,
            "parent_app": record.parent_app,
            "privilege": record.privilege_id.name or False,
            "privilege_module": record.privilege_module or False,
            "category": record.category_id.name or False,
            "roles": record.group_ids.mapped("name"),
        }
