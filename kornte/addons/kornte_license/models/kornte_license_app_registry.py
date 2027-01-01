# -*- coding: utf-8 -*-
"""Central Premium Application Registry & Shared Entitlement Service."""

import logging
from kornte import api, fields, models, _
from kornte.exceptions import AccessError
from ..services.platform_guard import CANONICAL_KPL1_MODULES

_logger = logging.getLogger(__name__)

DEFAULT_APP_DEFINITIONS = [
    ("korntecare_core", "KornteCare Core", "healthcare", "korntecare_core"),
    ("korntecare_emr", "KornteCare EMR", "healthcare", "korntecare_emr"),
    ("korntecare_billing", "KornteCare Billing", "healthcare", "korntecare_billing"),
    ("korntecare_lab", "KornteCare Laboratory", "healthcare", "korntecare_lab"),
    ("korntecare_pharmacy", "KornteCare Pharmacy", "healthcare", "korntecare_pharmacy"),
    ("kornte_biometrics", "Kornte Biometrics", "enterprise", "kornte_biometrics"),
    ("ultra_attendance", "Ultra Attendance", "enterprise", "ultra_attendance"),
    ("kornte_iot", "Kornte IoT", "enterprise", "kornte_iot"),
    ("doc_design", "Doc Design", "enterprise", "doc_design"),
    ("kornte_ai", "Kornte AI", "enterprise", "kornte_ai"),
    ("field_service", "Field Service", "enterprise", "field_service"),
    ("conferencing", "Conferencing", "enterprise", "conferencing"),
    ("accounting", "Accounting", "enterprise", "accounting"),
    ("appointments", "Appointments", "enterprise", "appointments"),
    ("pos_enterprise", "POS Enterprise", "enterprise", "pos_enterprise"),
    ("studio", "Studio", "enterprise", "studio"),
    ("kornte_engine", "Kornte Engine", "enterprise", "kornte_engine"),
]


class KornteLicenseAppRegistry(models.Model):
    _name = "kornte.license.app.registry"
    _description = "Kornte License Premium Application Registry"
    _order = "app_name asc, technical_name asc"

    technical_name = fields.Char(string="Technical Identifier", required=True, index=True)
    app_name = fields.Char(string="Application Name", required=True)
    classification = fields.Selection(
        [
            ("enterprise", "Enterprise"),
            ("professional", "Professional"),
            ("standard", "Standard"),
            ("healthcare", "Healthcare"),
            ("oem", "OEM / Partner"),
        ],
        string="Classification",
        default="enterprise",
        required=True,
    )
    required_entitlement = fields.Char(
        string="Required Entitlement",
        help="Entitlement key checked in the installed license (defaults to technical_name).",
    )
    applicable_user_limit = fields.Integer(
        string="Applicable User Limit",
        compute="_compute_entitlement_status",
        help="0 indicates Unlimited when unlimited_users is active.",
    )
    unlimited_users = fields.Boolean(
        string="Unlimited Users",
        compute="_compute_entitlement_status",
    )
    version_info = fields.Char(string="Version & Compatibility", compute="_compute_entitlement_status")
    is_installed = fields.Boolean(string="Installed", compute="_compute_entitlement_status")
    entitlement_state = fields.Selection(
        [
            ("licensed", "Licensed"),
            ("unlicensed", "Unlicensed"),
            ("trial", "In Trial"),
            ("expired", "Expired"),
            ("suspended", "Suspended"),
            ("invalid", "Invalid"),
            ("not_covered", "Not Covered"),
        ],
        string="Entitlement Status",
        compute="_compute_entitlement_status",
    )
    entitled = fields.Boolean(string="Access Allowed", compute="_compute_entitlement_status")
    status_reason = fields.Char(string="Status Reason", compute="_compute_entitlement_status")

    _technical_name_uniq = models.Constraint(
        "unique(technical_name)",
        "Technical application identifier must be unique.",
    )

    @api.depends("technical_name", "required_entitlement")
    def _compute_entitlement_status(self):
        Inst = self.env["kornte.license.installation"].sudo()
        inst = Inst._get_or_create_singleton()
        IrMod = self.env["ir.module.module"].sudo()
        for rec in self:
            mod = IrMod.search([("name", "=", rec.technical_name)], limit=1)
            rec.is_installed = bool(mod and mod.state == "installed")
            rec.version_info = (mod.installed_version or mod.latest_version or "") if mod else ""
            status = inst.get_app_entitlement_status(rec.required_entitlement or rec.technical_name)
            rec.entitlement_state = status["state"]
            rec.entitled = status["entitled"]
            rec.status_reason = status["reason"]
            rec.unlimited_users = bool(status.get("unlimited_users"))
            rec.applicable_user_limit = 0 if rec.unlimited_users else int(status.get("user_limit") or 0)

    @api.model
    def seed_default_apps(self):
        """Ensure canonical KPL-1 / premium apps are registered in the central registry."""
        IrMod = self.env["ir.module.module"].sudo()
        existing = {r.technical_name: r for r in self.sudo().search([])}
        for tech, title, cls_name, req_ent in DEFAULT_APP_DEFINITIONS:
            if tech not in existing:
                rec = self.sudo().create({
                    "technical_name": tech,
                    "app_name": title,
                    "classification": cls_name,
                    "required_entitlement": req_ent,
                })
                existing[tech] = rec
        # Register any additional canonical KPL-1 modules present in ir.module.module
        for tech in sorted(CANONICAL_KPL1_MODULES):
            if tech in existing or tech in ("kornte_license", "kornte_internal_activator"):
                continue
            mod = IrMod.search([("name", "=", tech)], limit=1)
            if mod:
                self.sudo().create({
                    "technical_name": tech,
                    "app_name": mod.shortdesc or tech.replace("_", " ").title(),
                    "classification": "healthcare" if tech.startswith("korntecare") else "enterprise",
                    "required_entitlement": tech,
                })

    @api.model
    def register_app(self, technical_name, app_name=None, classification="enterprise", required_entitlement=None):
        """Public API for premium applications to register their licensing requirements."""
        tech = (technical_name or "").strip()
        if not tech:
            return self.browse()
        rec = self.sudo().search([("technical_name", "=", tech)], limit=1)
        vals = {
            "app_name": app_name or tech.replace("_", " ").title(),
            "classification": classification or "enterprise",
            "required_entitlement": required_entitlement or tech,
        }
        if rec:
            rec.sudo().write(vals)
            return rec
        return self.sudo().create({"technical_name": tech, **vals})

    @api.model
    def check_app_entitlement(self, technical_name):
        """Return boolean whether ``technical_name`` is currently entitled."""
        status = self.get_app_entitlement_status(technical_name)
        return bool(status.get("entitled"))

    @api.model
    def get_app_entitlement_status(self, technical_name):
        """Return detailed entitlement dict for ``technical_name``."""
        inst = self.env["kornte.license.installation"].sudo()._get_or_create_singleton()
        return inst.get_app_entitlement_status(technical_name)

    @api.model
    def assert_app_entitled(self, technical_name, allow_read=False):
        """Backend enforcement gate: raises AccessError when unlicensed (never deletes data)."""
        if allow_read:
            return True
        status = self.get_app_entitlement_status(technical_name)
        if not status.get("entitled"):
            raise AccessError(_(
                "Application '%(app)s' is currently %(state)s: %(reason)s. "
                "Existing customer records are preserved. Activate a valid Kornte License to resume full access.",
                app=technical_name,
                state=status.get("state", "unlicensed"),
                reason=status.get("reason", "No valid license installed."),
            ))
        return True
