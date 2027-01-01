# SPDX-License-Identifier: LicenseRef-KPL-1
# -*- coding: utf-8 -*-
"""Auditable Premium Application Dependency & Lifecycle Manager (§2.1, §2.2, §3).

Provides:
1. ``kornte.app.dependency.registry`` — Server-authoritative inventory classifying
   every Kornte custom addon's hard dependencies, cross-premium dependencies,
   optional integrations, shared platform services, external integrations, and
   ``kornte_engine`` compatibility.
2. ``kornte.app.lifecycle.event`` — Strictly immutable audit trail for install,
   rejection, upgrade, activation, and uninstall lifecycle operations.
3. ``kornte.optional.integration`` — Live optional-integration matrix reporting
   which cooperating app pairs are active vs available without forcing installs.
"""

from __future__ import annotations

import json
import logging

from kornte import api, fields, models, _
from kornte.exceptions import UserError
from ..services.platform_guard import (
    CANONICAL_KPL1_MODULES,
    KORNTE_OPERATED_OSS_MODULES,
    MINIMUM_KORNTE_ENGINE_VERSION,
    KORNTE_ENGINE_PRE_DEPS,
    check_kornte_engine_compatibility,
    requires_kornte_engine_dependency,
)

_logger = logging.getLogger(__name__)

# Documented optional integration catalog (never converted to hard dependencies!)
OPTIONAL_INTEGRATION_CATALOG = [
    (
        "hr_attendance_sync",
        "HR + Attendance",
        "hr",
        "ultra_attendance",
        "Employee attendance, shift tracking and workforce records.",
        "Shared employee reference & attendance event bridge.",
    ),
    (
        "memberships_doc_design",
        "Memberships + Doc Design",
        "ultra_memberships",
        "doc_design",
        "Branded membership CR-80 ID cards, digital passes & print queue.",
        "doc.credential.template / doc.card.print.job service API.",
    ),
    (
        "attendance_physical_access",
        "Attendance + Physical Access Control",
        "ultra_attendance",
        "kornte_biometrics",
        "Opt-in, policy-manager-approved attendance feed from controlled doors (OFF by default).",
        "kia.api.service -> ultra.attendance.event bridge.",
    ),
    (
        "visitor_physical_access",
        "Visitor Management + Physical Access Control",
        "appointments",
        "kornte_biometrics",
        "Visitor pre-registration, approved temporary credentials & movement tracking.",
        "kia.visitor.pass & kornte.security.event shared bus.",
    ),
    (
        "visitor_doc_design",
        "Visitor Management + Doc Design",
        "appointments",
        "doc_design",
        "Printed visitor badges, lanyard passes & QR movement cards.",
        "doc.credential.template & doc.card.print.job service API.",
    ),
    (
        "doc_design_kia",
        "Physical Access Control + Doc Design",
        "kornte_biometrics",
        "doc_design",
        "Employee, visitor, contractor & VIP card printing + inline RFID/NFC encoding metadata.",
        "doc.credential.template.render_bulk_credentials_pdf() + doc.card.print.job.",
    ),
    (
        "doc_design_hr",
        "Doc Design + HR",
        "doc_design",
        "hr",
        "Employee onboarding ID card production and bulk replacement queues.",
        "Runtime model lookup on hr.employee.",
    ),
    (
        "doc_design_attendance",
        "Doc Design + Attendance",
        "doc_design",
        "ultra_attendance",
        "Attendance-linked QR/RFID employee badges.",
        "Runtime lookup on ultra.attendance.badge.",
    ),
    (
        "cctv_physical_access",
        "CCTV + Physical Access Control",
        "kornte_cctv",
        "kornte_biometrics",
        "Camera-to-door pairing, access-event correlation & honest footage availability checks.",
        "kornte.security.event shared bus + location_code / door_code correlation.",
    ),
    (
        "cctv_visitor_mgmt",
        "CCTV + Visitor Management",
        "kornte_cctv",
        "appointments",
        "Lobby/checkpoint camera correlation for visitor entry, movement and exit.",
        "kornte.security.event shared bus.",
    ),
    (
        "field_service_physical_access",
        "Field Service + Physical Access Control",
        "field_service",
        "kornte_biometrics",
        "Time-bounded temporary access grants for dispatched technicians.",
        "kia.api.service.resolve_or_create_subject() & kia.access.grant.",
    ),
    (
        "physical_access_smart_locks",
        "Physical Access Control + Smart Locks",
        "kornte_biometrics",
        "kornte_biometrics",
        "Standalone/wireless mortise, hotel & BLE smart-lock authorization via gateway/API.",
        "kornte_device_gateway adapter contract + kia.door.controller.",
    ),
    (
        "physical_access_auto_doors",
        "Physical Access Control + Automatic Doors",
        "kornte_biometrics",
        "kornte_biometrics",
        "Safety-compliant sliding/swing/revolving doors, gates, barriers & turnstiles.",
        "kia.auto.door.operator (never bypasses safety sensors or emergency release).",
    ),
    (
        "cctv_security_monitoring",
        "CCTV + Unified Security Monitoring",
        "kornte_cctv",
        "kornte_engine",
        "Centralized security operations event feed, incident review & evidence linking.",
        "kornte.security.event & kornte.security.alert.rule.",
    ),
]


class KornteAppDependencyRegistry(models.Model):
    _name = "kornte.app.dependency.registry"
    _description = "Auditable Application Dependency Registry"
    _order = "is_premium desc, module_name asc"

    module_name = fields.Char(required=True, index=True, readonly=True)
    display_name_label = fields.Char(string="Application Name", readonly=True)
    is_application = fields.Boolean(string="Standalone App", readonly=True)
    is_premium = fields.Boolean(string="KPL-1 Premium", readonly=True, index=True)
    license_code = fields.Char(string="License", readonly=True)
    module_version = fields.Char(string="Version", readonly=True)
    installed_state = fields.Char(string="State", readonly=True, index=True)

    declares_kornte_engine = fields.Boolean(string="Declares kornte_engine", readonly=True)
    min_kornte_engine_version = fields.Char(string="Min kornte_engine Version", readonly=True)
    kornte_engine_compatible = fields.Boolean(string="kornte_engine Compatible", readonly=True)

    hard_dependencies = fields.Text(string="All Declared Hard Dependencies", readonly=True)
    core_dependencies = fields.Text(string="Core Platform Dependencies (LGPL-3)", readonly=True)
    cross_premium_dependencies = fields.Text(string="Cross-Premium Hard Dependencies", readonly=True)
    cross_premium_count = fields.Integer(string="Cross-Premium Dep Count", readonly=True)
    optional_integrations_json = fields.Text(string="Optional Integrations", readonly=True)
    shared_platform_services = fields.Char(string="Shared Platform Services", readonly=True)
    external_integrations = fields.Char(string="External Integrations", readonly=True)

    independence_status = fields.Selection([
        ("platform_engine", "Mandatory Platform Engine"),
        ("independent", "Fully Independent (kornte_engine only)"),
        ("oss_independent", "Open-Source Independent"),
        ("suite_submodule", "Sub-Module of Parent Suite"),
        ("shared_premium_dep", "Has Cross-Premium Hard Dep (Review)"),
        ("missing_kornte_engine", "Missing kornte_engine Declaration"),
    ], readonly=True, index=True)
    notes = fields.Text(readonly=True)
    last_synced_at = fields.Datetime(readonly=True)

    _module_name_uniq = models.Constraint(
        "unique(module_name)",
        "Dependency registry already contains this module.",
    )

    def _compute_display_name(self):
        for rec in self:
            rec.display_name = f"{rec.display_name_label or rec.module_name} ({rec.module_name})"

    @api.model
    def _is_suite_submodule(self, mod_name: str, cross_deps: list[str]) -> bool:
        """Distinguish legitimate parent-suite sub-modules (e.g. korntecare_icu -> korntecare_core)."""
        if not cross_deps:
            return False
        prefixes = (
            ("korntecare_", "korntecare_"),
            ("payroll_", "payroll"),
            ("planning_", "planning"),
            ("subscription_", "subscription"),
            ("tenders_", "tenders"),
            ("rental_", "rental"),
            ("loan_", "loan"),
            ("referral_", "referral"),
            ("volunteers_", "volunteers"),
        )
        for mod_pref, dep_pref in prefixes:
            if mod_name.startswith(mod_pref) and all(
                d == dep_pref or d.startswith(dep_pref) for d in cross_deps
            ):
                return True
        return False

    @api.model
    def sync_dependency_registry(self):
        """Rebuild the auditable dependency registry from live manifests and DB state."""
        Module = self.env["ir.module.module"].sudo()
        pro = Module.search([("name", "=", "kornte_engine")], limit=1)
        pro_ver = (pro.installed_version or pro.latest_version) if pro else ""
        now = fields.Datetime.now()

        custom_names = set(CANONICAL_KPL1_MODULES) | set(KORNTE_OPERATED_OSS_MODULES)
        mods = Module.search([("name", "in", sorted(custom_names))])
        existing = {r.module_name: r for r in self.sudo().search([])}

        # Map optional integrations per module
        opt_map = {}
        for code, title, a, b, desc, contract in OPTIONAL_INTEGRATION_CATALOG:
            for src, peer in ((a, b), (b, a)):
                opt_map.setdefault(src, []).append({
                    "code": code, "title": title, "peer_module": peer,
                    "description": desc, "contract": contract,
                })

        synced = 0
        for mod in mods:
            info = Module.get_module_info(mod.name) or {}
            deps = list(info.get("depends") or [])
            is_prem = requires_kornte_engine_dependency(mod.name, mod.license)
            declares_pro = "kornte_engine" in deps
            cross_prem = sorted(d for d in deps if d in CANONICAL_KPL1_MODULES and d != "kornte_engine")
            core_deps = sorted(d for d in deps if d not in custom_names)
            min_ver = info.get("min_kornte_engine_version") or MINIMUM_KORNTE_ENGINE_VERSION
            ok_compat, compat_msg = check_kornte_engine_compatibility(pro_ver, min_ver) if (pro and pro.state == "installed") else (False, "kornte_engine not installed")

            if mod.name == "kornte_engine":
                status = "platform_engine"
                note = "Mandatory foundation engine for all KPL-1 premium applications."
            elif mod.name in KORNTE_OPERATED_OSS_MODULES:
                status = "oss_independent"
                note = "Preserved upstream open-source license lineage (not subject to KPL-1 locking)."
            elif mod.name in KORNTE_ENGINE_PRE_DEPS:
                status = "independent"
                note = "Protected KPL-1 AI module loaded with kornte_engine (avoids circular manifest dependency)."
            elif is_prem and not declares_pro:
                status = "missing_kornte_engine"
                note = "Requires explicit 'kornte_engine' declaration in __manifest__.py."
            elif not cross_prem:
                status = "independent"
                note = "Zero cross-premium hard dependencies; independently installable when kornte_engine is present."
            elif self._is_suite_submodule(mod.name, cross_prem):
                status = "suite_submodule"
                note = f"Specialized extension sub-module of parent suite: {', '.join(cross_prem)}."
            else:
                status = "shared_premium_dep"
                note = f"Declares cross-premium hard dependency on: {', '.join(cross_prem)}."

            shared_svcs = ["kornte_engine.presentation", "kornte.security.event", "kornte.runtime.enforcement"] if is_prem else []
            ext_deps = info.get("external_dependencies") or {}
            ext_str = ", ".join(
                f"{k}:{','.join(v)}" for k, v in ext_deps.items() if v
            )

            vals = {
                "module_name": mod.name,
                "display_name_label": mod.shortdesc or info.get("name") or mod.name,
                "is_application": bool(mod.application),
                "is_premium": is_prem or mod.name == "kornte_engine",
                "license_code": mod.license or info.get("license") or "",
                "module_version": mod.latest_version or info.get("version") or "",
                "installed_state": mod.state or "uninstalled",
                "declares_kornte_engine": declares_pro,
                "min_kornte_engine_version": min_ver if is_prem else "",
                "kornte_engine_compatible": bool(ok_compat) if is_prem else True,
                "hard_dependencies": ", ".join(deps),
                "core_dependencies": ", ".join(core_deps),
                "cross_premium_dependencies": ", ".join(cross_prem),
                "cross_premium_count": len(cross_prem),
                "optional_integrations_json": json.dumps(opt_map.get(mod.name, []), indent=2),
                "shared_platform_services": ", ".join(shared_svcs),
                "external_integrations": ext_str,
                "independence_status": status,
                "notes": note if ok_compat or not is_prem else f"{note} ({compat_msg})",
                "last_synced_at": now,
            }
            if mod.name in existing:
                existing[mod.name].write(vals)
            else:
                self.sudo().create(vals)
            synced += 1

        # Also sync optional integration matrix
        self.env["kornte.optional.integration"].sudo().sync_integrations()
        return synced

    @api.model
    def preview_safe_uninstall(self, module_name: str) -> dict:
        """Inspect genuine hard downstream impacts & optional peers before uninstalling."""
        Module = self.env["ir.module.module"].sudo()
        mod = Module.search([("name", "=", module_name)], limit=1)
        if not mod:
            raise UserError(_("Module '%s' was not found.", module_name))
        downstream = (mod.downstream_dependencies() - mod).filtered(
            lambda m: m.state in ("installed", "to upgrade")
        )
        blocking_premium = sorted(
            m.name for m in downstream
            if (module_name == "kornte_license" and requires_kornte_engine_dependency(m.name, m.license))
            or (m.application and requires_kornte_engine_dependency(m.name, m.license))
        )
        optional_peers = sorted({
            (b if a == module_name else a)
            for _c, _t, a, b, _d, _ct in OPTIONAL_INTEGRATION_CATALOG
            if module_name in (a, b) and a != b
        })
        installed_optional_peers = sorted(
            Module.search([("name", "in", optional_peers), ("state", "=", "installed")]).mapped("name")
        )
        return {
            "module": module_name,
            "state": mod.state,
            "can_uninstall_directly": (mod.state in ("installed", "to upgrade")) and not blocking_premium,
            "blocking_hard_dependents": blocking_premium,
            "all_installed_downstream": sorted(downstream.mapped("name")),
            "unaffected_optional_peers": installed_optional_peers,
            "data_retention_notice": (
                "Uninstalling removes only this module's schema/data. Shared records and "
                "optional peer application data remain intact. Take a database backup before removal."
            ),
        }

    def action_sync_registry(self):
        count = self.sync_dependency_registry()
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Dependency Registry Synced"),
                "message": _("Audited %d Kornte module(s) and updated the optional integration matrix.", count),
                "type": "success",
                "sticky": False,
            },
        }


class KornteAppLifecycleEvent(models.Model):
    _name = "kornte.app.lifecycle.event"
    _description = "Application Lifecycle & Dependency Audit Event"
    _order = "occurred_at desc, id desc"

    occurred_at = fields.Datetime(default=fields.Datetime.now, required=True, readonly=True, index=True)
    actor_user_id = fields.Many2one("res.users", default=lambda self: self.env.user, readonly=True, ondelete="set null")
    module_name = fields.Char(required=True, readonly=True, index=True)
    action = fields.Selection([
        ("install", "Install"),
        ("activate", "Activate"),
        ("upgrade", "Upgrade"),
        ("uninstall", "Uninstall"),
        ("dependency_check", "Dependency Check"),
        ("integrity_check", "Integrity Check"),
    ], required=True, readonly=True, index=True)
    status = fields.Selection([
        ("approved", "Approved"),
        ("completed", "Completed"),
        ("rejected", "Rejected"),
        ("warning", "Warning"),
    ], required=True, readonly=True, index=True)
    reason = fields.Text(readonly=True)
    details_json = fields.Text(string="Details (JSON)", readonly=True)

    @api.model
    def record_event(self, module_name, action, status, reason="", details=None):
        st_map = {"blocked": "rejected", "denied": "rejected", "allowed": "approved", "ok": "completed", "error": "rejected"}
        act_valid = {"install", "activate", "upgrade", "uninstall", "dependency_check", "integrity_check"}
        st_valid = {"approved", "completed", "rejected", "warning"}
        norm_act = action if action in act_valid else "dependency_check"
        norm_st = st_map.get(status, status)
        if norm_st not in st_valid:
            norm_st = "warning"
        return self.sudo().create({
            "module_name": module_name,
            "action": norm_act,
            "status": norm_st,
            "reason": reason or "",
            "details_json": json.dumps(details or {}, default=str),
        })

    def write(self, vals):
        raise UserError(_("Application lifecycle audit events are strictly immutable."))

    def unlink(self):
        raise UserError(_("Application lifecycle audit events cannot be deleted."))


class KornteOptionalIntegration(models.Model):
    _name = "kornte.optional.integration"
    _description = "Optional Cross-Application Integration Matrix"
    _order = "state asc, name asc"

    code = fields.Char(required=True, readonly=True, index=True)
    name = fields.Char(string="Integration Pair", required=True, readonly=True)
    primary_module = fields.Char(required=True, readonly=True, index=True)
    secondary_module = fields.Char(required=True, readonly=True, index=True)
    primary_installed = fields.Boolean(readonly=True)
    secondary_installed = fields.Boolean(readonly=True)
    state = fields.Selection([
        ("active", "Active (Both Installed)"),
        ("partial", "Standby (Optional Peer Not Installed)"),
        ("inactive", "Inactive (Neither Installed)"),
    ], readonly=True, index=True)
    description = fields.Text(string="Expected Collaboration", readonly=True)
    integration_contract = fields.Char(string="Service / Event Contract", readonly=True)
    enabled_by_company = fields.Boolean(
        string="Allow When Available",
        default=True,
        help="Optional administrative toggle; note Access->Attendance bridge remains OFF by default on res.company/kia.door.",
    )

    _code_uniq = models.Constraint("unique(code)", "Integration code must be unique.")

    @api.model
    def sync_integrations(self):
        Module = self.env["ir.module.module"].sudo()
        installed = set(Module.search([("state", "=", "installed")]).mapped("name"))
        existing = {r.code: r for r in self.sudo().search([])}
        for code, title, a, b, desc, contract in OPTIONAL_INTEGRATION_CATALOG:
            pa = a in installed
            pb = b in installed
            st = "active" if (pa and pb) else ("partial" if (pa or pb) else "inactive")
            vals = {
                "code": code,
                "name": title,
                "primary_module": a,
                "secondary_module": b,
                "primary_installed": pa,
                "secondary_installed": pb,
                "state": st,
                "description": desc,
                "integration_contract": contract,
            }
            if code in existing:
                existing[code].write(vals)
            else:
                if code == "attendance_physical_access":
                    vals["enabled_by_company"] = False
                self.sudo().create(vals)
        return len(OPTIONAL_INTEGRATION_CATALOG)

    @api.model
    def get_integration_status_for(self, module_name: str) -> list[dict]:
        """Return safe live optional-integration indicators for any module's UI/settings."""
        Module = self.env["ir.module.module"].sudo()
        installed = set(Module.search([("state", "=", "installed")]).mapped("name"))
        out = []
        for code, title, a, b, desc, contract in OPTIONAL_INTEGRATION_CATALOG:
            if module_name not in (a, b):
                continue
            peer = b if a == module_name else a
            out.append({
                "code": code,
                "title": title,
                "peer_module": peer,
                "peer_installed": peer in installed,
                "active": (a in installed) and (b in installed),
                "description": desc,
                "contract": contract,
            })
        return out
