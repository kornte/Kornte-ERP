# -*- coding: utf-8 -*-
# SPDX-License-Identifier: LicenseRef-KPL-1
"""Internal activation control - absorbed from the retired
``kornte_internal_activator`` addon.

The module itself no longer exists; its models, security, views and behaviour
now live in ``kornte_license``, which is the single authoritative licensing
module. Config-parameter keys are preserved verbatim so that databases that
were activated by the old addon stay activated.
"""

import os

from kornte import _, api, fields, models
from kornte.exceptions import AccessError

PARAM_ENABLED = "kornte_internal_activator.enabled"
PARAM_ACTIVATED_AT = "kornte_internal_activator.activated_at"
PARAM_ACTIVATED_BY = "kornte_internal_activator.activated_by"

#: Legacy keys used by early builds - read as fallbacks during upgrade.
LEGACY_PARAM_KEYS = (
    "kornte.internal.activator.enabled",
    "kornte.internal.activator.activated_at",
    "kornte.internal.activator.activated_by",
)


def is_internal_activation_enabled(env):
    """True when the restricted internal activation switch is on."""
    icp = env["ir.config_parameter"].sudo()
    if icp.get_param("disable_platform_auto_unlock") == "1":
        return False
    if icp.get_param("kornte_license.disable_internal_activation") == "1":
        return False
    for key in (PARAM_ENABLED, "kornte.internal.activator.enabled"):
        if icp.get_param(key) == "1":
            return True
    return False


def _record_audit(env, decision, reason):
    if "kornte.runtime.enforcement.audit" in env:
        try:
            with env.cr.savepoint():
                env["kornte.runtime.enforcement.audit"].sudo().record(
                    "kornte_license",
                    "internal_activation",
                    decision,
                    reason=reason,
                )
        except Exception:  # pragma: no cover - audit is best effort
            pass


class KornteInternalActivatorLine(models.Model):
    _name = "kornte.internal.activator.line"
    _description = "Kornte Internal Activation App Check Line"
    _order = "module_name asc"

    activator_id = fields.Many2one(
        "kornte.internal.activator",
        required=True,
        ondelete="cascade",
        index=True,
    )
    module_name = fields.Char(string="Technical Name", readonly=True)
    app_title = fields.Char(string="Application", readonly=True)
    version = fields.Char(string="Version", readonly=True)
    license_tag = fields.Char(string="License", readonly=True)
    entitled = fields.Boolean(string="Entitled", readonly=True)
    entitlement_state = fields.Char(string="Status", readonly=True)
    data_preserved = fields.Boolean(string="Data Preserved", readonly=True)


class KornteInternalActivator(models.Model):
    _name = "kornte.internal.activator"
    _description = "Kornte Internal Activation Control"

    name = fields.Char(default="Kornte Internal Full Activation", readonly=True)
    state = fields.Selection(
        [
            ("active", "Active"),
            ("paused", "Paused (Standard Enforcement)"),
        ],
        compute="_compute_runtime_flags",
        string="Activation State",
    )
    activation_enabled = fields.Boolean(compute="_compute_runtime_flags", string="Enabled")
    activated_at = fields.Char(compute="_compute_runtime_flags", string="Activated At (UTC)")
    activated_by = fields.Char(compute="_compute_runtime_flags", string="Activated By")
    env_license_role = fields.Char(compute="_compute_runtime_flags", string="License Role Env")
    disable_override_active = fields.Boolean(
        compute="_compute_runtime_flags",
        string="Lockout Override",
    )
    marketplace_installed = fields.Boolean(compute="_compute_runtime_flags", string="Marketplace Installed")
    database_name = fields.Char(compute="_compute_runtime_flags", string="Database")

    seat_policy_summary = fields.Char(string="Internal Seat Policy", readonly=True)
    ess_policy_summary = fields.Char(string="ESS Seat Policy", readonly=True)
    installed_kpl1_count = fields.Integer(string="Installed KPL-1 Apps", readonly=True)
    entitled_kpl1_count = fields.Integer(string="Entitled", readonly=True)
    blocked_kpl1_count = fields.Integer(string="Blocked", readonly=True)
    last_checked_at = fields.Datetime(string="Last Verified", readonly=True)
    line_ids = fields.One2many(
        "kornte.internal.activator.line",
        "activator_id",
        string="Installed KPL-1 App Checks",
        readonly=True,
    )

    def _assert_admin(self):
        user = self.env.user
        if not (
            self.env.su
            or user.has_group("base.group_system")
            or user.has_group("kornte_license.group_activator_admin")
            or user.has_group("kornte_license.group_kornte_license_customer_admin")
            or (self.env.ref("system_administration.group_kornte_admin_manager",
                             raise_if_not_found=False)
                and user.has_group("system_administration.group_kornte_admin_manager"))
        ):
            raise AccessError(_("Only Kornte administrators may manage internal activation."))

    @api.model
    def _get_or_create_singleton(self):
        rec = self.sudo().search([], limit=1)
        if not rec:
            rec = self.sudo().create({"name": "Kornte Internal Full Activation"})
        return rec

    def _compute_runtime_flags(self):
        icp = self.env["ir.config_parameter"].sudo()
        enabled = icp.get_param(PARAM_ENABLED) == "1"
        override = icp.get_param("kornte_engine.disable_platform_auto_unlock") == "1"
        env_role = (os.environ.get("KORNTE_LICENSE_ROLE") or "").strip() or "(unset)"
        act_at = icp.get_param(PARAM_ACTIVATED_AT) or "\u2014"
        act_by = icp.get_param(PARAM_ACTIVATED_BY) or "\u2014"
        mp = self.env["kornte.local.license"].sudo()._is_marketplace_present()
        is_effective = enabled and not override
        for rec in self:
            rec.activation_enabled = enabled
            rec.disable_override_active = override
            rec.state = "active" if is_effective else "paused"
            rec.activated_at = act_at
            rec.activated_by = act_by
            rec.env_license_role = env_role
            rec.marketplace_installed = mp
            rec.database_name = self.env.cr.dbname

    def action_enable_activation(self):
        self._assert_admin()
        icp = self.env["ir.config_parameter"].sudo()
        now_str = fields.Datetime.to_string(fields.Datetime.now())
        actor = self.env.user.login or "admin"
        icp.set_param(PARAM_ENABLED, "1")
        icp.set_param(PARAM_ACTIVATED_AT, now_str)
        icp.set_param(PARAM_ACTIVATED_BY, actor)
        _record_audit(self.env, "allowed", f"Internal full activation ENABLED by {actor} at {now_str} UTC.")
        return self.action_run_check()

    def action_pause_activation(self):
        self._assert_admin()
        icp = self.env["ir.config_parameter"].sudo()
        actor = self.env.user.login or "admin"
        icp.set_param(PARAM_ENABLED, "0")
        _record_audit(self.env, "denied", f"Internal full activation PAUSED by {actor} - standard KPL-1 enforcement active.")
        return self.action_run_check()

    def action_run_check(self):
        self._assert_admin()
        self.ensure_one()
        Local = self.env["kornte.local.license"].sudo()
        Mod = self.env["ir.module.module"].sudo()

        mods = Mod.search([
            ("state", "=", "installed"),
            ("license", "ilike", "KPL"),
        ], order="name asc")

        lines = [(5, 0, 0)]
        entitled_count = 0
        blocked_count = 0
        has_status_fn = hasattr(Local, "get_app_entitlement_status")
        has_app_fn = hasattr(Local, "has_app_entitlement")
        for mod in mods:
            if has_status_fn:
                st = Local.get_app_entitlement_status(mod.name)
            elif has_app_fn:
                ok = bool(Local.has_app_entitlement(mod.name))
                st = {"entitled": ok, "state": "platform_authority" if ok else "unlicensed", "data_preserved": True}
            else:
                st = {"entitled": False, "state": "unknown", "data_preserved": True}
            is_ok = bool(st.get("entitled"))
            if is_ok:
                entitled_count += 1
            else:
                blocked_count += 1
            lines.append((0, 0, {
                "module_name": mod.name,
                "app_title": mod.shortdesc or mod.name,
                "version": mod.latest_version or "",
                "license_tag": mod.license or "",
                "entitled": is_ok,
                "entitlement_state": str(st.get("state") or "unknown"),
                "data_preserved": bool(st.get("data_preserved", True)),
            }))

        seat = Local._seat_policy() if hasattr(Local, "_seat_policy") else {"status": "Seat policy not available"}
        ess = Local._ess_seat_policy() if hasattr(Local, "_ess_seat_policy") else {"status": "ESS seat policy not available"}
        self.sudo().write({
            "seat_policy_summary": (seat or {}).get("status") or "",
            "ess_policy_summary": (ess or {}).get("status") or "",
            "installed_kpl1_count": len(mods),
            "entitled_kpl1_count": entitled_count,
            "blocked_kpl1_count": blocked_count,
            "last_checked_at": fields.Datetime.now(),
            "line_ids": lines,
        })
        return {
            "type": "ir.actions.act_window",
            "name": _("Activation"),
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "current",
        }

    def action_open_local_license(self):
        self._assert_admin()
        Local = self.env["kornte.local.license"].sudo()
        if hasattr(Local, "_get_or_create_singleton"):
            rec = Local._get_or_create_singleton()
        else:
            rec = Local.search([], limit=1) or Local.create({})
        return {
            "type": "ir.actions.act_window",
            "name": _("License Status"),
            "res_model": "kornte.local.license",
            "res_id": rec.id,
            "view_mode": "form",
            "target": "current",
        }

    @api.model
    def action_open_overview(self):
        rec = self._get_or_create_singleton()
        return {
            "type": "ir.actions.act_window",
            "name": _("Activation"),
            "res_model": self._name,
            "res_id": rec.id,
            "view_mode": "form",
            "target": "current",
        }
