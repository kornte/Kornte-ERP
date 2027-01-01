# -*- coding: utf-8 -*-
"""Consolidated Local Runtime Lease Verifier & Database-Wide Internal Seat Enforcement (kornte_engine).

Consolidates former ``kornte_license/models/local_license.py`` and ``user_entitlement.py``:
- Offline Ed25519 lease verification with anti-rollback host state file & clock skew guard.
- Transaction-serialized internal user seat enforcement using advisory lock + REPEATABLE READ
  write fence on ``kornte_local_license``.
- Explicit open-source bypass on ``has_app_entitlement`` / ``check_app_entitlement`` so
  open-source applications remain usable independently without a proprietary license lease.
"""

import json
import logging
import os
import stat
from datetime import datetime, timedelta, timezone

from kornte import SUPERUSER_ID, api, fields, models, _
from kornte.exceptions import AccessError, UserError

from ..services.anti_rollback import check_and_advance
from ..services.entitlements import (
    app_entitlement_enabled,
    app_update_eligible,
    cloud_addon_enabled,
    entitlement_enabled,
    is_open_source_license_tag,
)
from ..services.license_documents import instance_public_key_from_private_file, verify_lease

_logger = logging.getLogger(__name__)

# Same transaction-scoped lock for every user/group mutation, across workers.
SEAT_LOCK = 1263682131
ESS_SEAT_LOCK = 1263682132


class RuntimeSeatEvent(models.Model):
    _name = "kornte.runtime.seat.event"
    _description = "Runtime License Seat Audit"
    _order = "id desc"

    actor_id = fields.Many2one("res.users", readonly=True)
    seat_category = fields.Selection([("internal", "Full Operational System User"), ("ess", "Employee Self-Service Identity")], default="internal", readonly=True, index=True)
    operation = fields.Char(readonly=True, required=True)
    before_count = fields.Integer(readonly=True)
    after_count = fields.Integer(readonly=True)
    capacity = fields.Integer(readonly=True, help="-1 means legacy/unlimited, not zero seats.")
    create_date = fields.Datetime(readonly=True)

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            raise AccessError(_("Runtime seat events are server-managed."))
        return super().create(vals_list)

    def write(self, vals):
        raise AccessError(_("Runtime seat audit events cannot be changed."))

    def unlink(self):
        raise AccessError(_("Runtime seat audit events cannot be deleted."))


class KornteLocalLicense(models.Model):
    """Offline lease verifier for a customer-local Kornte database."""

    _name = "kornte.local.license"
    _description = "Kornte Local Runtime License"
    _rec_name = "name"

    name = fields.Char(required=True, default="Kornte Local License", readonly=True)
    singleton_key = fields.Boolean(required=True, default=True, readonly=True)
    lease_token = fields.Text(
        groups="base.group_system",
        help="Signed lease from the central Control Plane.",
    )
    last_sequence = fields.Integer(readonly=True)
    lease_expires_at = fields.Datetime(readonly=True)
    offline_grace_until = fields.Datetime(readonly=True)
    in_offline_grace = fields.Boolean(readonly=True, default=False)
    delivery_model = fields.Char(readonly=True)
    environment = fields.Selection(
        [
            ("production", "Production"),
            ("staging", "Staging (Neutralized)"),
            ("development", "Development"),
        ],
        required=True,
        default="production",
        index=True,
    )
    last_validated_at = fields.Datetime(readonly=True)
    validation_state = fields.Selection(
        [
            ("unconfigured", "Unconfigured"),
            ("valid", "Valid"),
            ("grace", "Offline Grace Period"),
            ("expired", "Expired"),
            ("invalid", "Invalid"),
        ],
        required=True,
        default="unconfigured",
        readonly=True,
    )
    last_error = fields.Char(readonly=True)

    # Simplified customer identity & 8-state presentation (Directive §3.2 & §3.3)
    organization_name = fields.Char(string="Organisation Name")
    instance_label = fields.Char(string="Instance Label", default="Production")
    license_key_masked = fields.Char(string="Licence Key", readonly=True)
    updates_eligible = fields.Boolean(
        string="Update Entitlement Active",
        default=True,
        help="Maintained separately from licence activation validity.",
    )
    updates_expires_at = fields.Datetime(string="Updates / Maintenance Expiry", readonly=True)
    authority_reachable = fields.Boolean(string="Authority Reachable", default=True, readonly=True)
    last_connection_error = fields.Char(string="Last Connection Error", readonly=True)
    is_suspended = fields.Boolean(string="Suspended", default=False, readonly=True)
    is_revoked = fields.Boolean(string="Revoked", default=False, readonly=True)
    display_status = fields.Selection(
        [
            ("active", "Active"),
            ("pending_activation", "Pending activation"),
            ("expiring_soon", "Expiring soon"),
            ("expired", "Expired"),
            ("suspended", "Suspended"),
            ("revoked", "Revoked"),
            ("connection_unavailable", "Connection unavailable"),
            ("requires_attention", "Requires attention"),
        ],
        string="Canonical Licence Status",
        compute="_compute_display_status",
    )
    display_status_label = fields.Char(string="Status Label", compute="_compute_display_status")
    display_status_next_step = fields.Char(string="Recommended Action", compute="_compute_display_status")

    @api.model
    def _is_main_licensing_platform(self):
        """Return True when ``kornte_marketplace`` is installed in authority mode.

        Having ``kornte_marketplace`` installed identifies Ultra Demark's main
        company licensing platform installation, where all applications, seats,
        concurrent sessions, and runtime limits are automatically activated.
        Respects explicit ``KORNTE_LICENSE_ROLE=client`` lockouts and an optional
        internal test override (``kornte_engine.disable_platform_auto_unlock=1``).
        """
        if (os.environ.get("KORNTE_LICENSE_ROLE") or "").strip().lower() == "client":
            return False
        if "ir.config_parameter" in self.env:
            if self.env["ir.config_parameter"].sudo().get_param("kornte_engine.disable_platform_auto_unlock") == "1":
                return False
        if "kornte.license" in self.env:
            return True
        if "ir.module.module" in self.env:
            mod = self.env["ir.module.module"].sudo().search(
                [("name", "=", "kornte_marketplace"), ("state", "=", "installed")],
                limit=1,
            )
            return bool(mod)
        return False

    @api.depends(
        "validation_state", "lease_token", "lease_expires_at",
        "in_offline_grace", "authority_reachable", "is_suspended", "is_revoked",
    )
    def _compute_display_status(self):
        labels = {
            "active": ("Active", "No action required. Your Kornte installation is authorised."),
            "pending_activation": ("Pending activation", "Open-source mode (up to 10 internal users). Click Activate Licence to unlock premium entitlements."),
            "expiring_soon": ("Expiring soon", "Renew before expiry to avoid interruption to premium applications and updates."),
            "expired": ("Expired", "Renew your licence and click Check Renewal. Existing customer data remains intact."),
            "suspended": ("Suspended", "Licence is on administrative hold. Contact Ultra-Demark support."),
            "revoked": ("Revoked", "This licence has been revoked and cannot be activated."),
            "connection_unavailable": ("Connection unavailable", "Temporary network outage contacting central authority. Existing verified licence is NOT invalid."),
            "requires_attention": ("Requires attention", "Review the error note or re-apply your signed licence key."),
        }
        now = fields.Datetime.now()
        is_platform = self._is_main_licensing_platform()
        for rec in self:
            if is_platform:
                rec.display_status = "active"
                rec.display_status_label = "Active (Main Licensing Platform)"
                rec.display_status_next_step = (
                    "kornte_marketplace is installed — this is the main company licensing platform. "
                    "All applications, seats, and platform limits are auto-activated."
                )
                continue
            if rec.is_revoked:
                code = "revoked"
            elif rec.is_suspended:
                code = "suspended"
            elif not rec.authority_reachable:
                code = "connection_unavailable"
            elif not rec.lease_token or rec.validation_state == "unconfigured":
                code = "pending_activation"
            elif rec.validation_state == "expired":
                code = "expired"
            elif rec.validation_state == "invalid":
                code = "requires_attention"
            elif rec.in_offline_grace or rec.validation_state == "grace":
                code = "connection_unavailable"
            elif rec.lease_expires_at and (rec.lease_expires_at - now) <= timedelta(days=30):
                code = "expiring_soon"
            else:
                code = "active"
            rec.display_status = code
            lbl, nxt = labels[code]
            rec.display_status_label = lbl
            rec.display_status_next_step = nxt

    def action_open_activation_wizard(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Activate Kornte Licence"),
            "res_model": "kornte.license.activation.wizard",
            "view_mode": "form",
            "target": "new",
        }

    def action_check_renewal(self):
        """One-click licence renewal & status re-check (never falsely invalidates on temporary outage)."""
        self.ensure_one()
        if not self.env.user.has_group("base.group_system"):
            raise AccessError(_("Only System Administrators may re-check licence renewals."))
        if self._is_main_licensing_platform():
            return {
                "status": "active",
                "label": "Active (Main Licensing Platform)",
                "message": "kornte_marketplace is installed — all applications, seats, and platform limits are auto-activated.",
                "unlimited": True,
                "updates_eligible": True,
                "claims_verified": True,
            }
        # Sealed KRN-ACT v3.0 (.klic) vault takes precedence over legacy lease_token
        if getattr(self, "vault_sealed", False):
            res = self.action_run_offline_validation(force_check=True)
            allow = bool(res.get("allow_premium"))
            return {
                "status": self.display_status if allow else res.get("state", "invalid"),
                "label": self.display_status_label,
                "message": (
                    _("Sealed .klic licence verified. Next scheduled check: %s", res.get("next_verification_at") or "scheduled")
                    if allow else
                    _("Sealed licence check flagged %s. Existing customer data remains preserved.", res.get("error_code") or res.get("state"))
                ),
                "expires_at": None if getattr(self, "is_perpetual", False) else (fields.Datetime.to_string(self.lease_expires_at) if self.lease_expires_at else None),
                "is_perpetual": bool(getattr(self, "is_perpetual", False)),
                "updates_eligible": bool(self.updates_eligible),
                "claims_verified": allow,
            }
        if not self.lease_token:
            return {
                "status": "pending_activation",
                "label": "Pending activation",
                "message": "Running in open-source mode (10-user ceiling). Use Activate Licence to apply a commercial key or .klic file.",
            }
        try:
            claims = self._validate_lease()
            self.write({"last_validated_at": fields.Datetime.now(), "authority_reachable": True, "last_connection_error": False})
            return {
                "status": self.display_status,
                "label": self.display_status_label,
                "expires_at": fields.Datetime.to_string(self.lease_expires_at) if self.lease_expires_at else None,
                "updates_eligible": bool(self.updates_eligible),
                "claims_verified": bool(claims),
            }
        except Exception as exc:
            return {
                "status": self.display_status,
                "label": self.display_status_label,
                "error": str(exc)[:200],
            }

    _singleton_uniq = models.Constraint(
        "UNIQUE (singleton_key)",
        "Only one local license configuration is allowed per database.",
    )

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su and not self.env.user.has_group("base.group_system"):
            raise AccessError(_("System Administrator access is required to configure the local license."))
        for vals in vals_list:
            if set(vals) - {"name", "singleton_key", "lease_token", "organization_name", "instance_label", "environment"}:
                raise UserError(_("Local license validation fields are controlled by the verifier."))
            if vals.get("lease_token") and (
                not isinstance(vals["lease_token"], str) or len(vals["lease_token"]) > 16384
            ):
                raise UserError(_("Signed license lease must be a string no larger than 16 KB."))
            vals["singleton_key"] = True
        return super().create(vals_list)

    def write(self, vals):
        protected = {
            "last_sequence", "lease_expires_at", "offline_grace_until",
            "in_offline_grace", "delivery_model", "last_validated_at",
            "validation_state", "last_error",
        }
        if protected.intersection(vals) and not self.env.su:
            raise AccessError(_("Verifier-managed license state cannot be edited manually."))
        if "lease_token" in vals:
            if not self.env.su and not self.env.user.has_group("base.group_system"):
                raise AccessError(_("System Administrator access is required to install a license lease."))
            if vals["lease_token"] and (
                not isinstance(vals["lease_token"], str) or len(vals["lease_token"]) > 16384
            ):
                raise UserError(_("Signed license lease must be a string no larger than 16 KB."))
        if "singleton_key" in vals and vals["singleton_key"] is not True:
            raise UserError(_("The local license singleton marker cannot be changed."))
        return super().write(vals)

    def unlink(self):
        raise UserError(_("Local license validation history cannot be deleted."))

    @api.model
    def _secure_read(self, path, max_bytes, private=False):
        if os.name == "nt":
            try:
                if stat.S_ISLNK(os.lstat(path).st_mode):
                    raise ValueError("Configured license path must not be a symbolic link")
            except OSError as exc:
                raise ValueError("Configured license file cannot be opened") from exc
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        try:
            descriptor = os.open(path, flags)
        except OSError as exc:
            raise ValueError("Configured license file cannot be opened") from exc
        try:
            file_stat = os.fstat(descriptor)
            if not stat.S_ISREG(file_stat.st_mode):
                raise ValueError("Configured license path must be a regular file")
            if private and os.name != "nt" and stat.S_IMODE(file_stat.st_mode) & 0o077:
                raise ValueError("Private license identity files must have mode 0600 or stricter")
            with os.fdopen(descriptor, "rb", closefd=True) as stream:
                descriptor = -1
                data = stream.read(max_bytes + 1)
        finally:
            if descriptor >= 0:
                os.close(descriptor)
        if not data or len(data) > max_bytes:
            raise ValueError("Configured license file is empty or too large")
        return data

    @api.model
    def _identity(self):
        identity_path = os.environ.get("KORNTE_LICENSE_DEPLOYMENT_ID_FILE", "")
        private_key_path = os.environ.get("KORNTE_LICENSE_INSTANCE_PRIVATE_KEY_FILE", "")
        if not identity_path or not private_key_path:
            raise ValueError("Local license identity paths are not configured")
        identity = json.loads(self._secure_read(identity_path, 4096, private=True))
        if (
            not isinstance(identity, dict)
            or not isinstance(identity.get("deployment_uuid"), str)
            or identity.get("deployment_type") not in ("hosted", "local")
        ):
            raise ValueError("Local deployment identity is invalid")
        raw_public_key = instance_public_key_from_private_file(private_key_path)
        return identity["deployment_uuid"], identity["deployment_type"], raw_public_key

    @api.model
    def _public_jwks(self):
        path = os.environ.get("KORNTE_LICENSE_PUBLIC_JWKS_FILE", "")
        if not path:
            raise ValueError("Trusted license verification keys are not configured")
        jwks = json.loads(self._secure_read(path, 65536, private=False))
        if not isinstance(jwks, dict) or not isinstance(jwks.get("keys"), list):
            raise ValueError("Trusted license verification keys are invalid")
        return jwks

    def _validate_lease(self):
        self.ensure_one()
        if not self.lease_token:
            raise ValueError("No signed license lease is installed")
        deployment_uuid, deployment_type, public_key = self._identity()
        expected_issuer = os.environ.get("KORNTE_LICENSE_ISSUER", "").strip().rstrip("/")
        if not expected_issuer.startswith("https://"):
            raise ValueError("Expected license issuer must be configured as HTTPS")
        now = fields.Datetime.to_datetime(fields.Datetime.now())
        if self.last_validated_at:
            last_seen = fields.Datetime.to_datetime(self.last_validated_at)
            if now < last_seen - timedelta(minutes=5):
                raise ValueError("Local system clock moved backwards beyond the 5-minute tolerance")
        claims = verify_lease(
            self.lease_token,
            self._public_jwks(),
            deployment_uuid,
            public_key,
            expected_issuer=expected_issuer,
            expected_deployment_type=deployment_type,
        )
        if claims["seq"] < self.last_sequence:
            raise ValueError("License sequence rollback detected")
        host_state_path = os.environ.get("KORNTE_LICENSE_HOST_STATE_FILE", "").strip()
        if host_state_path:
            check_and_advance(host_state_path, deployment_uuid, public_key, claims["seq"])
        if claims["seq"] > self.last_sequence:
            self.sudo().write({"last_sequence": claims["seq"]})
        expires_at = datetime.fromtimestamp(claims["exp"], timezone.utc).replace(tzinfo=None)
        grace_ts = claims.get("_offline_grace_until") or claims.get("offline_grace_until")
        grace_dt = (
            datetime.fromtimestamp(grace_ts, timezone.utc).replace(tzinfo=None)
            if isinstance(grace_ts, int) and not isinstance(grace_ts, bool)
            else False
        )
        in_grace = bool(claims.get("_in_offline_grace"))
        self.sudo().write({
            "lease_expires_at": fields.Datetime.to_string(expires_at),
            "offline_grace_until": fields.Datetime.to_string(grace_dt) if grace_dt else False,
            "in_offline_grace": in_grace,
            "delivery_model": claims.get("delivery_model") or claims.get("deployment_type") or False,
            "last_validated_at": fields.Datetime.now(),
            "validation_state": "grace" if in_grace else "valid",
            "last_error": "Operating in offline grace period — refresh lease when connectivity returns." if in_grace else False,
        })
        return claims

    def action_validate(self):
        if not self.env.user.has_group("base.group_system"):
            raise AccessError(_("System Administrator access is required to validate a license."))
        self.ensure_one()
        try:
            claims = self._validate_lease()
        except Exception as exc:
            self.sudo().write({
                "validation_state": "expired" if "not currently valid" in str(exc) else "invalid",
                "last_error": str(exc)[:255],
            })
            return {
                "type": "ir.actions.client",
                "tag": "display_notification",
                "params": {
                    "title": _("License validation failed"),
                    "message": str(exc)[:255],
                    "type": "warning",
                    "sticky": True,
                },
            }
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("License valid"),
                "message": _(
                    "Validated license %(license)s, sequence %(sequence)s.",
                    license=claims["sub"],
                    sequence=claims["seq"],
                ),
                "type": "success",
                "sticky": False,
            },
        }

    @api.model
    def _current_claims(self):
        license_rec = self.sudo().search([], limit=1)
        if not license_rec:
            return False
        try:
            return license_rec._validate_lease()
        except Exception as exc:
            license_rec.sudo().write({
                "validation_state": "expired" if "not currently valid" in str(exc) else "invalid",
                "last_error": str(exc)[:255],
            })
            return False

    @api.model
    def get_entitlement(self, entitlement_code):
        if not isinstance(entitlement_code, str) or not entitlement_code:
            return False
        if self._is_main_licensing_platform():
            return {"enabled": True, "quantity": 0, "unlimited": True, "platform_authority": True}
        claims = self._current_claims()
        if not claims:
            return False
        return claims.get("entitlements", {}).get(entitlement_code, False)

    @api.model
    def has_entitlement(self, entitlement_code):
        if self._is_main_licensing_platform():
            return True
        return entitlement_enabled(self.get_entitlement(entitlement_code))

    @api.model
    def check_entitlement(self, entitlement_code):
        if self._is_main_licensing_platform():
            return True
        if not self.has_entitlement(entitlement_code):
            raise AccessError(_("This Kornte feature requires a current license entitlement."))
        return True

    @api.model
    def has_app_entitlement(self, app_technical_name):
        """Check whether an application is permitted on this runtime instance.

        Open-source, community, OCA, and third-party modules (``requires_license=False``
        in ``kornte.license.app`` OR an open-source manifest license such as ``LGPL-3``,
        ``GPL-2+``, ``GPL-3``, ``AGPL-3``, ``MIT``, ``Apache-2.0``, ``BSD-*``) return
        ``True`` unconditionally without requiring any signed license lease (Spec AC-21).
        Main company licensing platform installs (``kornte_marketplace`` installed) also
        auto-activate all applications.
        """
        if not isinstance(app_technical_name, str) or not app_technical_name.strip():
            return False
        if self._is_main_licensing_platform():
            return True
        code = app_technical_name.strip()
        if "kornte.license.app" in self.env:
            app = self.env["kornte.license.app"].sudo().search([("technical_name", "=", code)], limit=1)
            if app and not app.requires_license:
                return True
            if not app and "ir.module.module" in self.env:
                mod = self.env["ir.module.module"].sudo().search([("name", "=", code)], limit=1)
                if mod and is_open_source_license_tag(mod.license):
                    return True
        elif "ir.module.module" in self.env:
            mod = self.env["ir.module.module"].sudo().search([("name", "=", code)], limit=1)
            if mod and is_open_source_license_tag(mod.license):
                return True
        claims = self._current_claims()
        if not claims:
            return False
        return app_entitlement_enabled(claims, code)

    @api.model
    def is_app_update_eligible(self, app_technical_name, release_date=None):
        """Check whether a licensed app is eligible for updates released on ``release_date`` (AC-14)."""
        if self._is_main_licensing_platform():
            return True
        claims = self._current_claims()
        if not claims:
            return False
        return app_update_eligible(claims, app_technical_name, release_date=release_date)

    @api.model
    def has_cloud_addon(self, addon_code):
        """Check whether a hybrid cloud add-on is currently active (isolated from local ERP, AC-15)."""
        if self._is_main_licensing_platform():
            return True
        claims = self._current_claims()
        if not claims:
            return False
        return cloud_addon_enabled(claims, addon_code)

    @api.model
    def check_app_entitlement(self, app_technical_name):
        if not self.has_app_entitlement(app_technical_name):
            raise AccessError(_(
                "Premium application '%s' requires an active Kornte Pro license entitlement.",
                app_technical_name,
            ))
        return True


class LocalLicenseSeats(models.Model):
    """Server-managed database-wide internal seat enforcement bound to signed local lease."""

    _inherit = "kornte.local.license"

    seat_policy_bound = fields.Boolean(
        readonly=True,
        copy=False,
        default=False,
        help="Server-managed: a signed seat policy has been installed.",
    )
    seat_usage = fields.Integer(compute="_compute_seat_summary", string="Active Internal Users")
    seat_capacity = fields.Integer(compute="_compute_seat_summary", string="Signed Seat Capacity")
    seat_available = fields.Integer(compute="_compute_seat_summary", string="Available Seats")
    seat_policy_status = fields.Char(compute="_compute_seat_summary", string="Seat Enforcement")
    # Independent Employee Self-Service (ESS) entitlement counters & policy — NEVER merged with internal seats!
    ess_policy_bound = fields.Boolean(default=False, readonly=True, copy=False, help="Server-managed: signed ESS entitlement installed.")
    licensed_ess_users = fields.Integer(string="Licensed ESS Identities", default=0, readonly=True, help="-1 = Unlimited, 0 = None/Default.")
    ess_tier = fields.Char(string="ESS Tier", default="none", readonly=True)
    ess_seat_usage = fields.Integer(compute="_compute_ess_seat_summary", string="Consumed ESS Entitlements (Active + Invited)")
    ess_seat_active = fields.Integer(compute="_compute_ess_seat_summary", string="Active ESS Identities")
    ess_seat_invited = fields.Integer(compute="_compute_ess_seat_summary", string="Pending ESS Invitations")
    ess_seat_suspended = fields.Integer(compute="_compute_ess_seat_summary", string="Suspended ESS Identities")
    ess_seat_capacity = fields.Integer(compute="_compute_ess_seat_summary", string="ESS Capacity (-1 = Unlimited)")
    ess_seat_available = fields.Integer(compute="_compute_ess_seat_summary", string="Available ESS Entitlements")
    ess_seat_policy_status = fields.Char(compute="_compute_ess_seat_summary", string="ESS Enforcement Status")
    employee_records_total = fields.Integer(compute="_compute_ess_seat_summary", string="Total Active Employee Records (Non-Consuming)")
    device_only_employees_count = fields.Integer(compute="_compute_ess_seat_summary", string="Device-Only Biometric Employees (Non-Consuming)")

    def write(self, vals):
        if any(k in vals for k in ("seat_policy_bound", "ess_policy_bound", "licensed_ess_users", "ess_tier")):
            raise AccessError(_("Seat and ESS enforcement bindings are server-managed."))
        return super().write(vals)

    @api.model
    def _seat_count(self):
        self.env["res.users"].flush_model(["active", "share"])
        return self.env["res.users"].sudo().with_context(active_test=False).search_count([
            ("active", "=", True),
            ("share", "=", False),
            ("id", "!=", SUPERUSER_ID),
        ])

    @api.model
    def _seat_policy(self):
        if self._is_main_licensing_platform():
            return {
                "status": "Main Licensing Platform (kornte_marketplace installed — all limits auto-activated)",
                "capacity": -1,
                "blocked": False,
                "edition": "platform_authority",
                "unlimited": True,
            }
        local = self.sudo().search([], limit=1)
        if local and local.seat_policy_bound and not local.lease_token:
            return {"status": "Bound license removed — seat expansion frozen", "capacity": -1, "blocked": True}
        if not local or not local.lease_token:
            # Directive §3.1: Enforce open-source 10-user internal ceiling when unlicensed!
            # Cannot be raised above 10 via ir.config_parameter without a valid signed lease.
            raw_cap = self.env["ir.config_parameter"].sudo().get_param("kornte_engine.open_source_max_users", "10")
            try:
                os_cap = min(10, max(1, int(raw_cap)))
            except (TypeError, ValueError):
                os_cap = 10
            return {
                "status": f"Open-Source Edition (enforced {os_cap}-user limit — activate a licence to expand)",
                "capacity": os_cap,
                "blocked": False,
                "edition": "open_source",
            }
        try:
            claims = local._validate_lease()
            grant = (claims.get("entitlements") or {}).get("users.internal")
            if grant is None and isinstance(claims.get("seats"), dict) and "internal_max" in claims["seats"]:
                internal_max = claims["seats"]["internal_max"]
                if type(internal_max) is int and internal_max >= 0:
                    grant = {"enabled": True, "quantity": internal_max}
                else:
                    raise ValueError("Invalid KRNL2 seats.internal_max claim")
            if grant is None and local.seat_policy_bound:
                raise ValueError("Bound seat entitlement missing from replacement lease")
            if grant is None:
                return {"status": "Legacy lease — no signed user entitlement", "capacity": -1, "blocked": False}
            if (
                not isinstance(grant, dict)
                or grant.get("enabled") is not True
                or type(grant.get("quantity")) is not int
                or grant["quantity"] < 0
            ):
                raise ValueError("Invalid users.internal entitlement")
            if not local.seat_policy_bound:
                # Internal super-call, not an RPC-forgeable context bypass.
                super(LocalLicenseSeats, local.sudo()).write({"seat_policy_bound": True})
            cap = grant["quantity"]
            return {
                "status": "Enforced (database-wide)" if cap else "Signed unlimited grant",
                "capacity": cap if cap else -1,
                "blocked": False,
            }
        except Exception as exc:
            _logger.warning("Runtime license validation failed; new seat expansion frozen: %s", type(exc).__name__)
            return {"status": "Lease invalid/expired — seat expansion frozen", "capacity": -1, "blocked": True}

    def _compute_seat_summary(self):
        used = self._seat_count()
        policy = self._seat_policy()
        for local in self:
            local.seat_usage = used
            local.seat_capacity = policy["capacity"]
            local.seat_available = max(policy["capacity"] - used, 0) if policy["capacity"] >= 0 else -1
            local.seat_policy_status = policy["status"]

    @api.model
    def _seat_lock_and_snapshot(self):
        self.env.cr.execute("SELECT pg_advisory_xact_lock(%s)", [SEAT_LOCK])
        # Touch singleton row as REPEATABLE READ write fence across workers.
        self.env.cr.execute("UPDATE kornte_local_license SET last_sequence = last_sequence")
        return self._seat_count(), self._seat_policy()

    @api.model
    def _seat_check_transition(self, before, policy, operation):
        after = self._seat_count()
        capacity = policy["capacity"]
        if after > before and (policy["blocked"] or (capacity >= 0 and after > capacity)):
            _logger.warning(
                "LICENSE_SEAT_REFUSED actor=%s operation=%s used=%s attempted=%s capacity=%s",
                self.env.uid, operation, before, after, capacity,
            )
            raise UserError(_(
                "Full operational system-user activation refused — entitlement 'users.internal' exhausted. "
                "Active full operational users: %(used)s. "
                "Requested total: %(after)s. Licensed capacity: %(capacity)s. "
                "Employee Self-Service (ESS) accounts remain available under their separate entitlement. "
                "Archive a full operational user or upgrade your seats in Kornte Marketplace. "
                "Existing users and administrators retain access.",
                used=before,
                after=after,
                capacity=str(capacity) if capacity >= 0 else _("unavailable (validate the license)"),
            ))
        if after != before:
            self.env["kornte.runtime.seat.event"].sudo().create({
                "actor_id": self.env.uid,
                "operation": operation,
                "before_count": before,
                "after_count": after,
                "seat_category": "internal",
                "capacity": capacity,
            })

    # ------------------------------------------------------------------
    # Independent Employee Self-Service (ESS) Entitlement Engine
    # NEVER counts ESS or biometric-only employees against users.internal!
    # ------------------------------------------------------------------
    @api.model
    def _ess_seat_breakdown(self):
        counts = {
            "active": 0, "invited": 0, "suspended": 0, "revoked": 0, "converted": 0,
            "employees_total": 0, "device_only": 0,
        }
        if "hr.employee" in self.env:
            Emp = self.env["hr.employee"].sudo()
            counts["employees_total"] = Emp.search_count([("active", "=", True)])
        reserve_invited = (self.env["ir.config_parameter"].sudo().get_param("kornte_engine.ess_reserve_on_invite", "1") != "0")
        has_ess = "kornte.ess.identity" in self.env
        if has_ess:
            Ess = self.env["kornte.ess.identity"].sudo()
            for st in ("active", "invited", "suspended", "revoked", "converted"):
                counts[st] = Ess.search_count([("state", "=", st)])
        counts["consumed"] = counts["active"] + (counts["invited"] if reserve_invited else 0)
        # Count device-only biometric employees (no internal user AND no active/invited ESS identity)
        if "hr.employee" in self.env:
            emps = self.env["hr.employee"].sudo().search([("active", "=", True)])
            ess_emp_ids = set()
            if has_ess:
                ess_emp_ids = set(self.env["kornte.ess.identity"].sudo().search([("state", "in", ("active", "invited"))]).mapped("employee_id").ids)
            bio_emp_ids = set()
            if "hr.biometric.device.user" in self.env:
                bio_emp_ids |= set(self.env["hr.biometric.device.user"].sudo().search([("employee_id", "!=", False)]).mapped("employee_id").ids)
            if "kia.subject" in self.env and "employee_id" in self.env["kia.subject"]._fields:
                bio_emp_ids |= set(self.env["kia.subject"].sudo().search([("employee_id", "!=", False)]).mapped("employee_id").ids)
            for emp in emps:
                has_bio = bool(emp.id in bio_emp_ids or getattr(emp, "ua_biometric_user_id", False) or getattr(emp, "biometric_code", False))
                has_internal = bool(emp.user_id and emp.user_id.active and not emp.user_id.share)
                has_ess_id = emp.id in ess_emp_ids
                if has_bio and not has_internal and not has_ess_id:
                    counts["device_only"] += 1
        return counts

    @api.model
    def _ess_seat_count(self):
        return self._ess_seat_breakdown()["consumed"]

    @api.model
    def _ess_seat_policy(self):
        if self._is_main_licensing_platform():
            return {
                "status": "Main Licensing Platform (ESS limits auto-activated)",
                "capacity": -1,
                "blocked": False,
                "tier": "unlimited",
                "unlimited": True,
            }
        local = self.sudo().search([], limit=1)
        if local and local.vault_sealed:
            payload = local._current_sealed_v3_payload()
            if not payload:
                return {
                    "status": "Sealed license expired/invalid — new ESS activations frozen (existing employees preserved)",
                    "capacity": 0,
                    "blocked": True,
                    "tier": local.ess_tier or "none",
                }
            ul = payload.get("user_limits") or {}
            seats_claim = payload.get("seats") or {}
            ent_ess = (payload.get("entitlements") or {}).get("users.ess")
            if isinstance(ent_ess, dict) and ent_ess.get("enabled") is True and "quantity" in ent_ess:
                cap = int(ent_ess["quantity"])
                tier = str(ent_ess.get("tier") or local.ess_tier or "standard")
            elif "ess_users" in ul:
                cap = int(ul["ess_users"])
                tier = str(ul.get("ess_tier") or local.ess_tier or "standard")
            elif "ess_max" in seats_claim:
                cap = int(seats_claim["ess_max"])
                tier = str(local.ess_tier or "standard")
            elif local.ess_policy_bound:
                cap = int(local.licensed_ess_users or 0)
                tier = str(local.ess_tier or "standard")
            else:
                cap = int(self.env["ir.config_parameter"].sudo().get_param("kornte_engine.open_source_max_ess_users", "25"))
                tier = "legacy_default"
            if cap < 0:
                return {"status": "Signed Unlimited ESS Entitlement", "capacity": -1, "blocked": False, "tier": "unlimited", "unlimited": True}
            return {
                "status": f"Enforced ESS Allowance ({cap} identities — tier: {tier})" if cap > 0 else "ESS entitlement disabled (0 allowance)",
                "capacity": cap,
                "blocked": cap == 0,
                "tier": tier,
            }
        if local and local.lease_token:
            try:
                claims = local._validate_lease()
                grant = (claims.get("entitlements") or {}).get("users.ess")
                if grant is None and isinstance(claims.get("seats"), dict) and "ess_max" in claims["seats"]:
                    cap = int(claims["seats"]["ess_max"])
                    tier = str(claims.get("ess_tier") or "standard")
                elif isinstance(grant, dict) and grant.get("enabled") is True:
                    cap = int(grant.get("quantity", 0))
                    tier = str(grant.get("tier") or "standard")
                elif local.ess_policy_bound:
                    cap = int(local.licensed_ess_users or 0)
                    tier = str(local.ess_tier or "standard")
                else:
                    return {"status": "Legacy lease — ESS governed independently (upgrade license to bind ESS cap)", "capacity": -1, "blocked": False, "tier": "legacy"}
                if cap < 0:
                    return {"status": "Signed Unlimited ESS Entitlement", "capacity": -1, "blocked": False, "tier": "unlimited", "unlimited": True}
                return {"status": f"Enforced ESS Allowance ({cap} identities — tier: {tier})" if cap > 0 else "ESS entitlement disabled (0 allowance)", "capacity": cap, "blocked": cap == 0, "tier": tier}
            except Exception as exc:
                _logger.warning("ESS license validation failed: %s", type(exc).__name__)
                return {"status": "Lease invalid/expired — new ESS activations frozen", "capacity": 0, "blocked": True, "tier": "expired"}
        if local and local.ess_policy_bound:
            cap = int(local.licensed_ess_users or 0)
            if cap < 0:
                return {"status": "Bound Unlimited ESS Entitlement", "capacity": -1, "blocked": False, "tier": local.ess_tier or "unlimited", "unlimited": True}
            return {"status": f"Bound ESS Allowance ({cap} identities — tier: {local.ess_tier or 'standard'})" if cap > 0 else "ESS disabled (0 allowance)", "capacity": cap, "blocked": cap == 0, "tier": local.ess_tier or "standard"}
        # Unlicensed Open-Source default: strictly separate from open_source_max_users (10)!
        raw_cap = self.env["ir.config_parameter"].sudo().get_param("kornte_engine.open_source_max_ess_users", "25")
        try:
            os_ess_cap = max(0, int(raw_cap))
        except (TypeError, ValueError):
            os_ess_cap = 25
        return {
            "status": f"Open-Source ESS Allowance ({os_ess_cap} identities — separate from internal users)",
            "capacity": os_ess_cap,
            "blocked": os_ess_cap == 0,
            "tier": "open_source",
        }

    def _compute_ess_seat_summary(self):
        b = self._ess_seat_breakdown()
        policy = self._ess_seat_policy()
        cap = policy["capacity"]
        for local in self:
            local.ess_seat_usage = b["consumed"]
            local.ess_seat_active = b["active"]
            local.ess_seat_invited = b["invited"]
            local.ess_seat_suspended = b["suspended"]
            local.ess_seat_capacity = cap
            local.ess_seat_available = max(cap - b["consumed"], 0) if cap >= 0 else -1
            local.ess_seat_policy_status = policy["status"]
            local.employee_records_total = b["employees_total"]
            local.device_only_employees_count = b["device_only"]

    @api.model
    def _ess_seat_lock_and_snapshot(self):
        self.env.cr.execute("SELECT pg_advisory_xact_lock(%s)", [ESS_SEAT_LOCK])
        return self._ess_seat_count(), self._ess_seat_policy()

    @api.model
    def _ess_seat_check_transition(self, before, policy, operation, delta=0):
        after = self._ess_seat_count() if delta == 0 else (before + int(delta))
        cap = policy["capacity"]
        if after > before and (policy.get("blocked") or (cap >= 0 and after > cap)):
            _logger.warning(
                "LICENSE_ESS_REFUSED actor=%s operation=%s used=%s attempted=%s capacity=%s",
                self.env.uid, operation, before, after, cap,
            )
            raise UserError(_(
                "Employee Self-Service (ESS) activation refused — ESS entitlement capacity exhausted. "
                "Consumed ESS identities (active + reserved invites): %(used)s. "
                "Requested total: %(after)s. Licensed ESS allowance: %(capacity)s. "
                "No employee will be converted to a full internal system user. "
                "Suspend unused ESS identities or upgrade your ESS allowance in Kornte Marketplace.",
                used=before,
                after=after,
                capacity=str(cap) if cap >= 0 else _("unlimited"),
            ))
        if after != before:
            self.env["kornte.runtime.seat.event"].sudo().create({
                "actor_id": self.env.uid,
                "seat_category": "ess",
                "operation": operation,
                "before_count": before,
                "after_count": after,
                "capacity": cap,
            })

    @api.model
    def apply_verified_ess_entitlement(self, max_ess_users, ess_tier="standard", actor_note="Verified authority ESS sync"):
        """Server-only helper used by verified license sync/upgrade paths (never modifies users.internal)."""
        if not (self.env.su or self.env.user.has_group("base.group_system")):
            raise AccessError(_("Only System Administrators or verified authority sync may update ESS capacity."))
        rec = self._get_or_create_singleton() if hasattr(self, "_get_or_create_singleton") else self.sudo().search([], limit=1)
        if not rec:
            rec = self.sudo().create({})
        val = int(max_ess_users)
        super(LocalLicenseSeats, rec.sudo()).write({
            "ess_policy_bound": True,
            "licensed_ess_users": val,
            "ess_tier": str(ess_tier or ("unlimited" if val < 0 else "standard")),
        })
        if hasattr(rec, "_record_history"):
            rec._record_history(
                "upgraded",
                f"ESS entitlement updated to {val} ({ess_tier}) — {actor_note} (internal seats unchanged)",
                source="backend",
                details={"max_ess_users": val, "ess_tier": ess_tier},
            )
        return rec

    @api.model
    def build_authority_usage_payload(self):
        """Build separated licensing usage payload for Ultra Licensing (POST /kornte/usage)."""
        internal_active = self._seat_count()
        b = self._ess_seat_breakdown()
        return {
            "internal_users_active": internal_active,
            "ess_users_active": b["active"],
            "ess_users_invited": b["invited"],
            "ess_users_suspended": b["suspended"],
            "employee_records_total": b["employees_total"],
            "device_only_employees": b["device_only"],
            "ess_consumed_total": b["consumed"],
        }

    def sync_usage_to_authority(self):
        """Report separated usage counters to Ultra Licensing /kornte/usage endpoint."""
        rec = self.sudo().search([], limit=1)
        if not rec or not getattr(rec, "authority_url", None) or not getattr(rec, "license_key_masked", None):
            return {"success": False, "skipped": True, "reason": "no_online_authority_configured"}
        payload = self.build_authority_usage_payload()
        if hasattr(rec, "_authority_post"):
            return rec._authority_post("/kornte/usage", payload)
        return {"success": False, "skipped": True, "payload": payload}


class ResUsersSeats(models.Model):
    _inherit = "res.users"

    kornte_license_state = fields.Selection(
        [
            ("internal", "Consumes an internal-user seat"),
            ("inactive", "Inactive — no seat consumed"),
            ("external", "Portal/public — no internal seat consumed"),
            ("system", "Platform system identity — excluded"),
        ],
        compute="_compute_kornte_license_state",
        string="License Counting Status",
        groups="base.group_system",
    )

    @api.depends("active", "share")
    def _compute_kornte_license_state(self):
        for user in self:
            user.kornte_license_state = (
                "system" if user.id == SUPERUSER_ID
                else "inactive" if not user.active
                else "external" if user.share
                else "internal"
            )

    @api.model_create_multi
    def create(self, vals_list):
        runtime = self.env["kornte.local.license"]
        before, policy = runtime._seat_lock_and_snapshot()
        with self.env.cr.savepoint():
            users = super().create(vals_list)
            runtime._seat_check_transition(before, policy, "user.create")
        return users

    def write(self, vals):
        watched = {"active", "share", "group_ids", "company_ids", "company_id"}
        if not watched.intersection(vals):
            return super().write(vals)
        runtime = self.env["kornte.local.license"]
        before, policy = runtime._seat_lock_and_snapshot()
        with self.env.cr.savepoint():
            result = super().write(vals)
            runtime._seat_check_transition(before, policy, "user.write")
        return result


class ResGroupsSeats(models.Model):
    _inherit = "res.groups"

    def write(self, vals):
        if not {"user_ids", "implied_ids"}.intersection(vals):
            return super().write(vals)
        runtime = self.env["kornte.local.license"]
        before, policy = runtime._seat_lock_and_snapshot()
        with self.env.cr.savepoint():
            result = super().write(vals)
            runtime._seat_check_transition(before, policy, "group.write")
        return result
