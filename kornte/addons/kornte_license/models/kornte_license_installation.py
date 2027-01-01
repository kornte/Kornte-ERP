# -*- coding: utf-8 -*-
"""Authoritative Customer-Side License Installation, Activation & Status Engine."""

import base64
import json
import logging
from datetime import datetime, timedelta, timezone

from kornte import api, fields, models, _
from kornte.exceptions import AccessError, UserError

from ..services.crypto_engine import (
    compute_key_id,
    hash_secret,
    verify_license_token,
)

_logger = logging.getLogger(__name__)

PARAM_PUBKEY_RING = "kornte_license.public_keyring_json"
PARAM_ACTIVE_TOKEN_HASH = "kornte_license.active_token_hash"
PARAM_TRIAL_START = "kornte_license.trial_started_at"
DEFAULT_TRIAL_DAYS = 14


class KornteLicenseInstallation(models.Model):
    _name = "kornte.license.installation"
    _description = "Kornte License Installation Status & Activation"
    _inherit = ["mail.thread"]

    name = fields.Char(string="Installation Name", default="Primary Kornte Installation", required=True)
    company_id = fields.Many2one("res.company", string="Company", default=lambda self: self.env.company)
    database_uuid = fields.Char(string="Database UUID", compute="_compute_db_uuid")

    # Customer activation inputs
    license_key_input = fields.Text(
        string="Enter License Key / Signed Token",
        help="Paste a signed KRNL3 license key/token to activate offline.",
    )
    license_file_data = fields.Binary(string="Upload License File (.klic / .json)")
    license_file_name = fields.Char(string="License File Name")
    revocation_file_data = fields.Binary(string="Upload Signed Revocation Record (.krev)")
    revocation_file_name = fields.Char(string="Revocation File Name")

    # Verified non-secret license metadata (plaintext token is NOT stored after activation)
    state = fields.Selection(
        [
            ("unlicensed", "Unlicensed"),
            ("trial", "Trial"),
            ("licensed", "Licensed"),
            ("expired", "Expired"),
            ("suspended", "Suspended / Revoked"),
            ("invalid", "Invalid"),
        ],
        string="License Status",
        default="unlicensed",
        tracking=True,
        readonly=True,
    )
    status_message = fields.Char(string="Status Details", readonly=True)
    active_license_id = fields.Char(string="Active License ID", readonly=True, index=True)
    active_key_ref = fields.Char(string="Key Reference", readonly=True)
    customer_name = fields.Char(string="Licensed Organization", readonly=True)
    classification = fields.Char(string="Classification", readonly=True)
    activation_policy = fields.Char(string="Activation Policy", readonly=True)
    installation_entitlement = fields.Char(string="Installation Entitlement", readonly=True)
    domain_binding = fields.Char(string="Domain / DB Binding", readonly=True)
    licensed_apps_json = fields.Text(string="Licensed Applications (JSON)", readonly=True)
    licensed_apps_display = fields.Char(string="Licensed Applications", compute="_compute_display_fields")

    unlimited_users = fields.Boolean(string="Unlimited Users", readonly=True)
    user_limit = fields.Integer(string="Licensed User Limit", readonly=True)
    user_limit_display = fields.Char(string="Seat Capacity", compute="_compute_user_consumption")
    active_licensed_users = fields.Integer(string="Active Licensed Users", compute="_compute_user_consumption")
    remaining_users = fields.Char(string="Remaining User Seats", compute="_compute_user_consumption")
    user_usage_percent = fields.Float(string="User Usage (%)", compute="_compute_user_consumption")
    user_limit_warning = fields.Char(string="User Limit Notice", compute="_compute_user_consumption")
    portal_users_count = fields.Integer(string="Portal Users (Excluded)", compute="_compute_user_consumption")
    employee_records_count = fields.Integer(string="Employee Records (Excluded)", compute="_compute_user_consumption")
    entitled_apps_count = fields.Integer(string="Entitled Premium Apps", compute="_compute_display_fields")
    installed_apps_count = fields.Integer(string="Installed Premium Apps", compute="_compute_display_fields")
    validity_display = fields.Char(string="Validity / Term", compute="_compute_display_fields")

    issued_at = fields.Datetime(string="Issued At", readonly=True)
    activated_at = fields.Datetime(string="Activated At", readonly=True)
    expires_at = fields.Datetime(string="Expires At", readonly=True)
    is_perpetual = fields.Boolean(string="Perpetual Offline License", compute="_compute_display_fields")
    trial_ends_at = fields.Datetime(string="Trial Ends At", readonly=True)

    # Internal activation compatibility (migrated from kornte_internal_activator)
    internal_unlimited_mode = fields.Boolean(
        string="Internal Platform Activation",
        default=False,
        readonly=True,
        help="Preserved from legacy internal activator migration when enabled.",
    )

    @api.depends()
    def _compute_db_uuid(self):
        db_uuid = self.env["ir.config_parameter"].sudo().get_param("database.uuid") or ""
        for rec in self:
            rec.database_uuid = db_uuid

    @api.depends("licensed_apps_json", "expires_at", "activation_policy", "state", "trial_ends_at")
    def _compute_display_fields(self):
        Registry = self.env["kornte.license.app.registry"].sudo()
        installed_mods = Registry.search([("is_installed", "=", True)]) if Registry else Registry.browse()
        for rec in self:
            apps = rec._get_licensed_apps_list()
            rec.licensed_apps_display = _("All Registered Premium Apps (*)") if "*" in apps else (", ".join(apps) if apps else _("None"))
            rec.is_perpetual = bool(
                rec.state == "licensed" and not rec.expires_at and (rec.activation_policy or "").startswith("offline_perpetual")
            )
            rec.installed_apps_count = len(installed_mods)
            if rec.state == "licensed" and (rec.internal_unlimited_mode or "*" in apps):
                rec.entitled_apps_count = len(installed_mods)
            elif rec.state == "licensed":
                rec.entitled_apps_count = len([m for m in installed_mods if m.technical_name in apps])
            else:
                rec.entitled_apps_count = 0
            if rec.is_perpetual:
                rec.validity_display = _("Perpetual Offline (No Expiry)")
            elif rec.expires_at:
                rec.validity_display = _("Expires %s") % rec.expires_at.strftime("%Y-%m-%d")
            elif rec.state == "trial" and rec.trial_ends_at:
                rec.validity_display = _("Trial until %s") % rec.trial_ends_at.strftime("%Y-%m-%d")
            else:
                rec.validity_display = _("Not Activated")

    def _compute_user_consumption(self):
        Policy = self.env["kornte.license.user.policy"].sudo()
        active_count = Policy.count_active_licensed_users()
        portal_count = self.env["res.users"].sudo().search_count([("active", "=", True), ("share", "=", True)])
        emp_count = self.env["hr.employee"].sudo().search_count([("active", "=", True)]) if "hr.employee" in self.env else 0
        for rec in self:
            rec.active_licensed_users = active_count
            rec.portal_users_count = portal_count
            rec.employee_records_count = emp_count
            if rec.internal_unlimited_mode or rec.unlimited_users:
                rec.user_limit_display = _("Unlimited")
                rec.remaining_users = _("Unlimited")
                rec.user_usage_percent = 0.0
                rec.user_limit_warning = False
            elif rec.user_limit and rec.user_limit > 0:
                rec.user_limit_display = str(rec.user_limit)
                rem = max(rec.user_limit - active_count, 0)
                rec.remaining_users = str(rem)
                pct = round((active_count / float(rec.user_limit)) * 100.0, 1)
                rec.user_usage_percent = pct
                if active_count >= rec.user_limit:
                    rec.user_limit_warning = _("User limit reached (%s / %s). Upgrade license to add more users.") % (
                        active_count, rec.user_limit
                    )
                elif pct >= 80.0:
                    rec.user_limit_warning = _("Approaching user limit (%s / %s, %.0f%% used).") % (
                        active_count, rec.user_limit, pct
                    )
                else:
                    rec.user_limit_warning = False
            else:
                rec.user_limit_display = "0"
                rec.remaining_users = "0"
                rec.user_usage_percent = 0.0
                rec.user_limit_warning = False

    def action_sync_app_registry(self):
        self.ensure_one()
        self.env["kornte.license.app.registry"].sudo().seed_default_apps()
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Application Registry Synced"),
                "message": _("Premium application entitlements have been refreshed against installed modules."),
                "type": "success",
                "sticky": False,
            },
        }

    def action_open_app_entitlements(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Application Entitlements"),
            "res_model": "kornte.license.app.registry",
            "view_mode": "list,form",
            "target": "current",
        }

    def _get_licensed_apps_list(self):
        self.ensure_one()
        if self.internal_unlimited_mode:
            return ["*"]
        if not self.licensed_apps_json:
            return []
        try:
            data = json.loads(self.licensed_apps_json)
            return data if isinstance(data, list) else []
        except Exception:
            return []

    @api.model
    def _get_or_create_singleton(self):
        rec = self.sudo().search([], order="id asc", limit=1)
        if not rec:
            rec = self.sudo().create({"name": "Primary Kornte Installation"})
        return rec

    @api.model
    def _get_public_keyring(self):
        raw = self.env["ir.config_parameter"].sudo().get_param(PARAM_PUBKEY_RING) or "{}"
        try:
            data = json.loads(raw)
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    @api.model
    def register_public_key(self, public_pem: str, kid: str | None = None):
        """Register an Ed25519 public verification key (supports key rotation)."""
        pem = (public_pem or "").strip()
        if not pem:
            raise UserError(_("Public key PEM cannot be empty."))
        key_id = kid or compute_key_id(pem)
        ring = self._get_public_keyring()
        ring[key_id] = pem
        self.env["ir.config_parameter"].sudo().set_param(PARAM_PUBKEY_RING, json.dumps(ring))
        return key_id

    @api.model
    def _parse_iso_to_naive_utc(self, iso_str):
        if not iso_str:
            return False
        dt = datetime.fromisoformat(str(iso_str).replace("Z", "+00:00"))
        if dt.tzinfo is not None:
            dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
        return dt

    def _extract_token_from_inputs(self):
        self.ensure_one()
        token = (self.license_key_input or "").strip()
        if not token and self.license_file_data:
            raw_bytes = base64.b64decode(self.license_file_data)
            text = raw_bytes.decode("utf-8").strip()
            if text.startswith("{"):
                data = json.loads(text)
                token = (data.get("token") or data.get("license_token") or data.get("key") or "").strip()
            else:
                token = text
        return token

    @api.model
    def action_open_installation(self):
        """Always open the single authoritative installation record."""
        rec = self._get_or_create_singleton()
        return {
            "type": "ir.actions.act_window",
            "name": _("License Status & Activation"),
            "res_model": self._name,
            "res_id": rec.id,
            "view_mode": "form",
            "target": "current",
        }

    def _sync_legacy_local_license(self, active, key_ref="", user_limit=0, is_perpetual=True, error_msg=""):
        if "kornte.local.license" not in self.env:
            return
        local = self.env["kornte.local.license"].sudo().search([], limit=1)
        if not local:
            return
        vals = {}
        if "validation_state" in local._fields:
            vals["validation_state"] = "valid" if active else "invalid"
        if "is_perpetual" in local._fields:
            vals["is_perpetual"] = bool(is_perpetual) if active else False
        if "licensed_total_users" in local._fields:
            vals["licensed_total_users"] = int(user_limit or 0) if active else 0
        if "license_key_masked" in local._fields:
            vals["license_key_masked"] = key_ref or ""
        if "last_error" in local._fields:
            vals["last_error"] = False if active else (error_msg or "No signed license installed")
        if vals:
            local.write(vals)

    def action_activate_offline(self):
        """Activate a signed license offline using local Ed25519 verification."""
        self.ensure_one()
        if not self.env.is_superuser() and not self.env.user.has_group("kornte_license.group_kornte_license_customer_admin"):
            raise AccessError(_("Only Kornte License administrators may activate licenses."))

        token = self._extract_token_from_inputs()
        if not token:
            raise UserError(_("Please enter a license key or upload a signed license file."))

        return self.activate_signed_token(token)

    def activate_signed_token(self, token: str):
        """Verify and activate a signed KRNL3 token locally on the singleton installation."""
        self.ensure_one()
        target = self._get_or_create_singleton()
        keyring = target._get_public_keyring()
        ok, payload, reason = verify_license_token(token, public_keyring=keyring)
        if not ok:
            target.sudo().write({
                "state": "invalid" if "expired" not in reason.lower() else "expired",
                "status_message": reason,
            })
            raise UserError(_("License activation failed: %s") % reason)

        lic_id = payload.get("license_id") or ""
        if self.env["kornte.license.revocation"].sudo().is_license_revoked(lic_id):
            target.sudo().write({
                "state": "suspended",
                "status_message": _("This license (%s) has been revoked.") % lic_id,
            })
            raise UserError(_("Activation blocked: license %s has been revoked.") % lic_id)

        # Check optional domain / database binding ONLY when configured on the license
        binding = (payload.get("domain_binding") or "").strip()
        if binding:
            db_uuid = self.env["ir.config_parameter"].sudo().get_param("database.uuid") or ""
            base_url = self.env["ir.config_parameter"].sudo().get_param("web.base.url") or ""
            if binding not in (db_uuid, base_url) and binding not in base_url:
                raise UserError(_(
                    "This license is bound to '%s', which does not match this installation (%s)."
                ) % (binding, db_uuid or base_url))

        apps = payload.get("apps") or []
        unlimited = bool(payload.get("unlimited_users"))
        limit_val = 0 if unlimited else int(payload.get("user_limit") or 10)
        expires_dt = self._parse_iso_to_naive_utc(payload.get("expires_at"))
        issued_dt = self._parse_iso_to_naive_utc(payload.get("issued_at")) or fields.Datetime.now()
        key_ref = payload.get("key_ref") or ""

        # Store ONLY SHA-256 hash of token, clearing plaintext input fields immediately
        self.env["ir.config_parameter"].sudo().set_param(PARAM_ACTIVE_TOKEN_HASH, hash_secret(token))
        target.sudo().write({
            "state": "licensed",
            "status_message": _("Active offline license verified via Ed25519 signature."),
            "active_license_id": lic_id,
            "active_key_ref": key_ref,
            "customer_name": payload.get("customer") or self.env.company.name,
            "classification": payload.get("classification") or "enterprise",
            "activation_policy": payload.get("activation_policy") or "offline_perpetual",
            "installation_entitlement": payload.get("installation_entitlement") or "single",
            "domain_binding": binding,
            "licensed_apps_json": json.dumps(apps),
            "unlimited_users": unlimited,
            "user_limit": limit_val,
            "issued_at": issued_dt,
            "activated_at": fields.Datetime.now(),
            "expires_at": expires_dt,
            "internal_unlimited_mode": False,
            "license_key_input": False,
            "license_file_data": False,
            "license_file_name": False,
        })
        if self.id != target.id:
            self.sudo().write({
                "license_key_input": False,
                "license_file_data": False,
                "license_file_name": False,
            })
        target._sync_legacy_local_license(True, key_ref=key_ref, user_limit=limit_val, is_perpetual=not bool(expires_dt))

        # Mark issued inventory record activated if on the same system
        issued_rec = self.env["kornte.license.issued"].sudo().search([("license_id", "=", lic_id)], limit=1)
        if issued_rec and issued_rec.state in ("issued", "delivered"):
            issued_rec.write({"state": "activated", "activated_at": fields.Datetime.now()})

        self.env["kornte.license.audit"].sudo().log_event(
            event_type="activation",
            license_id=lic_id,
            key_ref=payload.get("key_ref") or "",
            summary=_("Offline license activated for apps: %s (users: %s).") % (
                ", ".join(apps), "Unlimited" if unlimited else limit_val
            ),
        )
        return True

    def action_deactivate_for_transfer(self):
        """Deactivate the active license on this installation for controlled transfer."""
        self.ensure_one()
        if not self.env.is_superuser() and not self.env.user.has_group("kornte_license.group_kornte_license_customer_admin"):
            raise AccessError(_("Only Kornte License administrators may transfer or deactivate licenses."))
        if self.state != "licensed":
            raise UserError(_("No active license to transfer."))

        old_id = self.active_license_id
        old_ref = self.active_key_ref
        if old_id:
            self.env["kornte.license.revocation"].sudo().create({
                "license_id": old_id,
                "key_ref": old_ref,
                "reason": "Deactivated for installation transfer",
                "source": "local_deactivation",
            })

        self.env["ir.config_parameter"].sudo().set_param(PARAM_ACTIVE_TOKEN_HASH, "")
        self._sync_legacy_local_license(False, error_msg="License deactivated for installation transfer")
        self.sudo().write({
            "state": "unlicensed",
            "status_message": _("License deactivated for installation transfer. Customer data preserved."),
            "active_license_id": False,
            "active_key_ref": False,
            "licensed_apps_json": "[]",
            "unlimited_users": False,
            "user_limit": 0,
            "expires_at": False,
        })
        self.env["kornte.license.audit"].sudo().log_event(
            event_type="transfer",
            license_id=old_id or "",
            key_ref=old_ref or "",
            summary=_("License deactivated on this installation for controlled transfer."),
        )
        return True

    def action_apply_revocation_file(self):
        self.ensure_one()
        if not self.revocation_file_data:
            raise UserError(_("Please upload a signed revocation file first."))
        raw = base64.b64decode(self.revocation_file_data).decode("utf-8").strip()
        self.env["kornte.license.revocation"].sudo().apply_signed_revocation(raw)
        self.sudo().write({"revocation_file_data": False, "revocation_file_name": False})
        return True

    def start_or_check_trial(self):
        """Return (is_in_trial, trial_ends_dt) for unlicensed installations."""
        self.ensure_one()
        ICP = self.env["ir.config_parameter"].sudo()
        raw = ICP.get_param(PARAM_TRIAL_START)
        if not raw:
            now_dt = datetime.now(timezone.utc).replace(tzinfo=None)
            ICP.set_param(PARAM_TRIAL_START, now_dt.isoformat())
            ends_dt = now_dt + timedelta(days=DEFAULT_TRIAL_DAYS)
            self.sudo().write({"trial_ends_at": ends_dt})
            return True, ends_dt
        try:
            start_dt = datetime.fromisoformat(raw.replace("Z", "+00:00")).replace(tzinfo=None)
        except Exception:
            start_dt = datetime.now(timezone.utc).replace(tzinfo=None)
        ends_dt = start_dt + timedelta(days=DEFAULT_TRIAL_DAYS)
        now_dt = datetime.now(timezone.utc).replace(tzinfo=None)
        return now_dt <= ends_dt, ends_dt

    def get_app_entitlement_status(self, technical_name: str) -> dict:
        """Authoritative per-app entitlement evaluation used by all Kornte apps."""
        self.ensure_one()
        app = (technical_name or "").strip()

        if self.internal_unlimited_mode:
            return {
                "app": app,
                "state": "licensed",
                "entitled": True,
                "unlimited_users": True,
                "user_limit": 0,
                "reason": "Internal platform activation active.",
                "data_preserved": True,
            }

        # Check revocation first
        if self.active_license_id and self.env["kornte.license.revocation"].sudo().is_license_revoked(self.active_license_id):
            return {
                "app": app,
                "state": "suspended",
                "entitled": False,
                "unlimited_users": False,
                "user_limit": 0,
                "reason": "Installed license has been revoked.",
                "data_preserved": True,
            }

        if self.state == "licensed":
            # Check expiration (perpetual licenses have expires_at = False)
            if self.expires_at and fields.Datetime.now() > self.expires_at:
                self.sudo().write({"state": "expired", "status_message": _("License expired at %s.") % self.expires_at})
                return {
                    "app": app,
                    "state": "expired",
                    "entitled": False,
                    "unlimited_users": False,
                    "user_limit": 0,
                    "reason": f"License expired at {self.expires_at}.",
                    "data_preserved": True,
                }

            apps = self._get_licensed_apps_list()
            if "*" in apps or app in apps:
                return {
                    "app": app,
                    "state": "licensed",
                    "entitled": True,
                    "unlimited_users": bool(self.unlimited_users),
                    "user_limit": int(self.user_limit or 0),
                    "reason": "Licensed via Kornte License.",
                    "data_preserved": True,
                }
            return {
                "app": app,
                "state": "not_covered",
                "entitled": False,
                "unlimited_users": bool(self.unlimited_users),
                "user_limit": int(self.user_limit or 0),
                "reason": f"Application '{app}' is not covered by the installed license.",
                "data_preserved": True,
            }

        if self.state == "suspended":
            return {
                "app": app,
                "state": "suspended",
                "entitled": False,
                "unlimited_users": False,
                "user_limit": 0,
                "reason": self.status_message or "License suspended or revoked.",
                "data_preserved": True,
            }

        if self.state == "invalid":
            return {
                "app": app,
                "state": "invalid",
                "entitled": False,
                "unlimited_users": False,
                "user_limit": 0,
                "reason": self.status_message or "Installed license signature is invalid.",
                "data_preserved": True,
            }

        if self.state == "expired":
            return {
                "app": app,
                "state": "expired",
                "entitled": False,
                "unlimited_users": False,
                "user_limit": 0,
                "reason": self.status_message or "License has expired.",
                "data_preserved": True,
            }

        if self.state == "trial":
            in_trial, ends_dt = self.start_or_check_trial()
            if in_trial:
                return {
                    "app": app,
                    "state": "trial",
                    "entitled": True,
                    "unlimited_users": False,
                    "user_limit": 10,
                    "reason": f"14-day evaluation trial active until {ends_dt}.",
                    "data_preserved": True,
                }
            self.sudo().write({"state": "expired", "status_message": _("Evaluation trial expired.")})
            return {
                "app": app,
                "state": "expired",
                "entitled": False,
                "unlimited_users": False,
                "user_limit": 0,
                "reason": "Evaluation trial has expired.",
                "data_preserved": True,
            }

        return {
            "app": app,
            "state": "unlicensed",
            "entitled": False,
            "unlimited_users": False,
            "user_limit": 0,
            "reason": "No valid Kornte License is activated on this installation.",
            "data_preserved": True,
        }
