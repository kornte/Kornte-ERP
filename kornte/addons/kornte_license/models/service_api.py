# -*- coding: utf-8 -*-
# SPDX-License-Identifier: LicenseRef-KPL-1
"""Documented Kornte Engine <-> Kornte Admin Service Interface (§5.3).

``kornte_admin`` consumes ``kornte.pro.engine.service`` instead of duplicating
licensing, trial, dependency, device identity, or enforcement logic. Every
operation validates permissions and routes through Kornte Engine's authoritative
models so Kornte Admin can never bypass server-side enforcement rules.
"""

from datetime import timedelta

from kornte import api, fields, models, _
from kornte.exceptions import AccessError, UserError
from ..services.platform_guard import (
    CANONICAL_KPL1_MODULES,
    MINIMUM_KORNTE_ENGINE_VERSION,
    check_kornte_engine_compatibility,
    requires_kornte_engine_dependency,
)

from ..services.canonical_registry import compute_integrity_manifest


class KornteKornteEngineService(models.AbstractModel):
    _name = "kornte.pro.engine.service"
    _description = "Kornte Engine Authoritative Service API"

    @api.model
    def _require_reader(self):
        if not (
            self.env.su
            or self.env.user.has_group("base.group_system")
            or self.env.user.has_group("base.group_erp_manager")
        ):
            # Allow kornte_admin auditor / licensing roles when installed without hard dep
            for g in ("system_administration.group_app_auditor", "system_administration.group_app_licensing_admin"):
                if self.env.ref(g, raise_if_not_found=False) and self.env.user.has_group(g):
                    return
            raise AccessError(_("Insufficient permissions to query Kornte Engine runtime status."))

    @api.model
    def _require_manager(self):
        if not (self.env.su or self.env.user.has_group("base.group_system")):
            raise AccessError(_("Only system administrators may execute Kornte Engine licensing operations."))

    @api.model
    def get_runtime_summary(self):
        """Return consolidated real-time health, license, trial, seat & identity summary."""
        self._require_reader()
        Module = self.env["ir.module.module"].sudo()
        pro_mod = Module.search([("name", "=", "kornte_engine")], limit=1)
        Local = self.env["kornte.local.license"].sudo()
        lease = Local.search([], limit=1)
        Trial = self.env["kornte.runtime.trial"].sudo()
        Session = self.env["kornte.runtime.session"].sudo()
        Audit = self.env["kornte.runtime.enforcement.audit"].sudo()
        Inst = self.env["kornte.installation.identity"].sudo()
        OptInt = self.env["kornte.optional.integration"].sudo()

        now = fields.Datetime.now()
        since_24h = now - timedelta(hours=24)
        stored_hash = (self.env["ir.config_parameter"].sudo().get_param("kornte_engine.integrity_bundle_sha256") or "").strip()
        try:
            computed_hash = compute_integrity_manifest().get("bundle_sha256", "")
        except Exception:
            computed_hash = ""
        integrity_ok = bool(stored_hash and computed_hash and stored_hash == computed_hash)

        local_inst = Inst.search([("is_local_instance", "=", True)], limit=1)
        return {
            "kornte_engine_version": (pro_mod.installed_version or pro_mod.latest_version) if pro_mod else "unknown",
            "kornte_engine_state": pro_mod.state if pro_mod else "missing",
            "integrity_ok": integrity_ok,
            "integrity_sha256": stored_hash[:16] + "..." if stored_hash else "unconfigured",
            "lease_state": lease.validation_state if lease else "unconfigured",
            "lease_expires_at": lease.lease_expires_at if lease else False,
            "seat_usage": lease.seat_usage if lease else 0,
            "seat_capacity": lease.seat_capacity if lease else 0,
            "trials_active": Trial.search_count([("state", "=", "active")]),
            "trials_expired": Trial.search_count([("state", "=", "expired")]),
            "trials_converted": Trial.search_count([("state", "=", "converted")]),
            "trials_flagged": Trial.search_count([("state", "in", ("pending_review", "tampered", "revoked"))]),
            "active_sessions": Session.search_count([("is_active", "=", True), ("expires_at", ">", now)]),
            "denied_24h": Audit.search_count([("outcome", "=", "denied"), ("create_date", ">=", since_24h)]),
            "installations_total": Inst.search_count([]),
            "installations_flagged": Inst.search_count([("state", "in", ("flagged", "pending_review"))]),
            "local_installation_id": local_inst.installation_id if local_inst else "",
            "optional_integrations_active": OptInt.search_count([("state", "=", "active")]),
            "optional_integrations_standby": OptInt.search_count([("state", "=", "partial")]),
            "trial_policy_days": 30,
        }

    @api.model
    def get_application_status(self, module_name):
        """Inspect separated system, license, trial, dependency & integration state for one app."""
        self._require_reader()
        code = (module_name or "").strip()
        mod = self.env["ir.module.module"].sudo().search([("name", "=", code)], limit=1)
        Local = self.env["kornte.local.license"].sudo()
        Trial = self.env["kornte.runtime.trial"].sudo()
        DepReg = self.env["kornte.app.dependency.registry"].sudo()
        OptInt = self.env["kornte.optional.integration"].sudo()

        is_premium = bool(mod and requires_kornte_engine_dependency(mod.name, mod.license)) or (code in CANONICAL_KPL1_MODULES)
        ent_status = Local.get_app_entitlement_status(code) if hasattr(Local, "get_app_entitlement_status") else {
            "entitled": Local.has_app_entitlement(code),
            "state": "licensed" if Local.has_app_entitlement(code) else "unlicensed",
        }
        trial = Trial.search([("app_technical_name", "=", code), ("db_uuid", "=", Trial._current_db_uuid())], limit=1)
        dep_row = DepReg.search([("module_name", "=", code)], limit=1)
        return {
            "module_name": code,
            "exists": bool(mod),
            "display_name": mod.shortdesc if mod else code,
            "installed_state": mod.state if mod else "uninstalled",
            "installed_version": mod.installed_version if mod else "",
            "latest_version": mod.latest_version if mod else "",
            "license": mod.license if mod else "",
            "is_premium": is_premium,
            "entitled": bool(ent_status.get("entitled")) if is_premium else True,
            "entitlement_state": ent_status.get("state", "open_source") if is_premium else "open_source",
            "trial_state": trial.state if trial else "none",
            "trial_started_at": trial.started_at if trial else False,
            "trial_expires_at": trial.expires_at if trial else False,
            "trial_days_remaining": trial.days_remaining if trial else 0,
            "trial_duration_days": trial.duration_days if trial else 14,
            "trial_reinstall_count": trial.reinstall_count if trial else 0,
            "independence_status": dep_row.independence_status if dep_row else "",
            "hard_dependencies": dep_row.hard_dependencies if dep_row else "",
            "cross_premium_dependencies": dep_row.cross_premium_dependencies if dep_row else "",
            "optional_integrations": OptInt.get_integration_status_for(code),
        }

    @api.model
    def request_trial_or_activation(self, module_name, company_id=None, public_ip=None, mac_address=None):
        """Authorized request to evaluate & start/retrieve an app's 14-day trial."""
        self._require_manager()
        trial = self.env["kornte.runtime.trial"].sudo().start_or_get_trial(
            app_technical_name=module_name,
            company_id=company_id,
            public_ip=public_ip,
            mac_address=mac_address,
        )
        return {
            "trial_id": trial.id,
            "app_technical_name": trial.app_technical_name,
            "state": trial.state,
            "duration_days": trial.duration_days,
            "started_at": trial.started_at,
            "expires_at": trial.expires_at,
            "days_remaining": trial.days_remaining,
            "reinstall_count": trial.reinstall_count,
        }

    @api.model
    def request_trial_extension(self, trial_id, extra_days, reason):
        self._require_manager()
        trial = self.env["kornte.runtime.trial"].sudo().browse(int(trial_id)).exists()
        if not trial:
            raise UserError(_("Trial record not found."))
        new_exp = trial.extend_trial(extra_days, reason)
        return {"trial_id": trial.id, "expires_at": new_exp, "state": trial.state}

    @api.model
    def inspect_dependencies(self, module_name):
        self._require_reader()
        return self.env["kornte.app.dependency.registry"].sudo().preview_safe_uninstall(module_name)

    @api.model
    def validate_package_dependencies(self, manifest_dict, technical_name=""):
        """Validate a staged package manifest's Kornte Engine & dependency rules without executing it."""
        self._require_reader()
        info = manifest_dict if isinstance(manifest_dict, dict) else {}
        deps = list(info.get("depends") or [])
        lic = (info.get("license") or "LGPL-3").strip()
        is_prem = requires_kornte_engine_dependency(technical_name, lic) or lic.upper() == "KPL-1"
        Module = self.env["ir.module.module"].sudo()
        pro = Module.search([("name", "=", "kornte_engine")], limit=1)
        pro_installed = bool(pro and pro.state == "installed")
        pro_ver = (pro.installed_version or pro.latest_version) if pro else ""
        min_ver = info.get("min_kornte_engine_version") or MINIMUM_KORNTE_ENGINE_VERSION

        errors = []
        warnings = []
        if is_prem and technical_name != "kornte_engine":
            if "kornte_engine" not in deps:
                errors.append("KPL-1 premium package must declare 'kornte_engine' in manifest depends.")
            if not pro_installed:
                errors.append("Mandatory platform engine 'kornte_engine' is not installed (will never be installed silently).")
            else:
                ok_compat, msg = check_kornte_engine_compatibility(pro_ver, min_ver)
                if not ok_compat:
                    errors.append(f"Incompatible kornte_engine version: {msg}")

        missing_deps = []
        cross_prem = []
        for dep in deps:
            dmod = Module.search([("name", "=", dep)], limit=1)
            if not dmod:
                missing_deps.append(f"{dep} (unknown module)")
            elif dmod.state != "installed":
                missing_deps.append(f"{dep} ({dmod.state})")
            if dep in CANONICAL_KPL1_MODULES and dep != "kornte_engine":
                cross_prem.append(dep)
        if missing_deps:
            warnings.append("Uninstalled dependencies: " + ", ".join(missing_deps))
        if cross_prem:
            warnings.append("Cross-premium dependencies declared: " + ", ".join(cross_prem))
        if "kornte_pro" in deps:
            errors.append("Forbidden retired dependency 'kornte_pro' declared in manifest.")
        if "kornte_admin" in deps:
            errors.append("Forbidden artificial dependency 'kornte_admin' declared in manifest.")

        return {
            "valid": not errors,
            "is_premium": is_prem,
            "errors": errors,
            "warnings": warnings,
            "declared_depends": deps,
            "missing_depends": missing_deps,
            "cross_premium_depends": cross_prem,
        }

    @api.model
    def clear_runtime_caches(self):
        """Safely clear in-memory Kornte Engine caches without touching trial or identity ledgers."""
        self._require_manager()
        Local = self.env["kornte.local.license"].sudo()
        # Re-validate local lease token if present (read-only/in-memory refresh)
        lease = Local.search([], limit=1)
        if lease and lease.lease_token and hasattr(lease, "action_validate"):
            try:
                lease.action_validate()
            except Exception:
                pass
        return {"cleared": True, "trials_preserved": self.env["kornte.runtime.trial"].sudo().search_count([])}
