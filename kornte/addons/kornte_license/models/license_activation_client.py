# SPDX-License-Identifier: LicenseRef-KPL-1
# -*- coding: utf-8 -*-
"""Standalone Kornte Licensing Client v3.0 (kornte_engine — ZERO kornte_marketplace dependency).

Implements:
- Hidden host-bound AES-256-GCM sealed license vault integration (``.klic.<slot>.bin``)
- Server-side Ed25519 ``KRN-ACT`` v3.0 activation file verification & import
- All 3 licensing models: Per-Application, Per-User (incl. 10 Starter quantities), Hybrid
- Configurable user-category seat consumption rules (``kornte.license.user.category.rule``)
- Per-application hybrid user limits (``kornte.license.app.quota``)
- Perpetual licensing with independent update & support entitlements
- Agency multi-site allowance & single-installation signed transfer proofs (``.kdeact``)
- Offline installation binding requests (``.kreq``)
- Immutable append-only license version history & audit trail (``kornte.license.history``)
- Anti-downgrade protection (rejects older ``license_version`` silently overwriting newer)
- Non-destructive expiration, revocation & downgrade (NEVER deletes users or data)
- 14-day automatic offline verification + graceful handling of marketplace outages
- Strict separation between application licensing and ACL / record rules / company isolation
- Legacy license migration helper preserving IDs, entitlements & renewal dates
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import math
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

from kornte import SUPERUSER_ID, _, api, fields, models
from kornte.exceptions import AccessError, UserError, ValidationError

from ..services.activation_file import (
    build_signed_deactivation_proof,
    build_signed_installation_request,
    evaluate_update_eligibility,
    get_effective_category_rules,
    parse_iso_utc,
    summarize_payload,
    verify_activation_file,
)
from ..services.asset_ownership_policy import (
    ASSET_OWNERSHIP_CLASSIFICATIONS,
    CHANNEL_SELECTION,
    COMMERCIAL_CHANNELS,
    DEFAULT_USER_CATEGORY_RULES,
    EXPIRY_WARNING_DAYS,
    OFFLINE_RECHECK_DAYS,
    STARTER_USER_QUANTITIES,
    TRIAL_DURATION_DAYS,
    is_restricted_platform_asset,
)
from ..services.entitlements import is_open_source_license_tag
from ..services.license_vault import (
    ClockRollbackError,
    VaultBindingMismatchError,
    VaultError,
    advance_hwm_state,
    clear_activation_envelope,
    compute_installation_identity,
    ensure_instance_keypair,
    load_trusted_jwks,
    read_hwm_state,
    save_trusted_jwks,
    seal_activation_envelope,
    unseal_activation_envelope,
)

_logger = logging.getLogger(__name__)


def _ts_to_dt_str(ts: int | None) -> str | bool:
    if not ts:
        return False
    dt = datetime.fromtimestamp(int(ts), timezone.utc).replace(tzinfo=None)
    return fields.Datetime.to_string(dt)


def _iso_to_dt_str(val: str | None) -> str | bool:
    if not val:
        return False
    try:
        return _ts_to_dt_str(parse_iso_utc(val))
    except Exception:
        return False


class KornteLicenseHistory(models.Model):
    """Immutable, append-only audit trail of every local license & entitlement change."""

    _name = "kornte.license.history"
    _description = "Kornte Local License Audit & Version History"
    _order = "create_date desc, id desc"

    local_license_id = fields.Many2one("kornte.local.license", required=True, ondelete="cascade", index=True)
    event_type = fields.Selection(
        [
            ("imported", "Activation File Imported"),
            ("upgraded", "License Upgraded / Updated"),
            ("renewed", "License Renewed"),
            ("synced_online", "Online Entitlement Sync"),
            ("offline_check", "14-Day Offline Validation"),
            ("offline_outage_ok", "Authority Unreachable (Cached Valid)"),
            ("validation_failed", "Validation Failed / Rejected"),
            ("deactivated", "Installation Deactivated (Transfer Proof Issued)"),
            ("expired", "License Expired (Data Preserved)"),
            ("revoked", "License Revoked (Data Preserved)"),
            ("clone_detected", "Clone / Split-Brain Conflict Detected"),
            ("clock_rollback", "Clock Rollback Detected"),
            ("migrated", "Legacy License Migrated"),
            ("trial_started", "14-Day Trial Started"),
            ("jwks_updated", "Public Verification Keys (JWKS) Updated"),
        ],
        required=True,
        readonly=True,
        index=True,
    )
    source = fields.Selection(
        [
            ("backend", "Backend Admin UI"),
            ("activation_wizard", "1-Step Activation Wizard"),
            ("frontend_portal", "Frontend Portal Upload"),
            ("offline_ui", "Standalone Offline Activation UI"),
            ("online_sync", "Online Ultra-License Sync"),
            ("cron", "Scheduled 14-Day Cron"),
            ("migration", "Migration Tool"),
            ("api", "Internal API"),
            ("admin_jwks", "Authority JWKS Configuration"),
        ],
        default="backend",
        required=True,
        readonly=True,
    )
    license_uuid = fields.Char(readonly=True, index=True)
    license_key_masked = fields.Char(readonly=True)
    license_version = fields.Integer(readonly=True)
    envelope_sha256 = fields.Char(readonly=True)
    purchase_channel = fields.Char(readonly=True)
    actor_id = fields.Many2one("res.users", readonly=True, default=lambda self: self.env.user)
    summary = fields.Char(required=True, readonly=True)
    details_json = fields.Text(readonly=True)
    create_date = fields.Datetime(readonly=True)

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            raise AccessError(_("License history entries are server-managed and immutable."))
        return super().create(vals_list)

    def write(self, vals):
        raise AccessError(_("License audit history records are immutable and cannot be modified."))

    def unlink(self):
        raise AccessError(_("License audit history records are immutable and cannot be deleted."))


class KornteLicenseUserCategoryRule(models.Model):
    """Configurable rules defining how each user category consumes licensed seats."""

    _name = "kornte.license.user.category.rule"
    _description = "License User Category Seat Consumption Rule"
    _order = "sequence asc, code asc"

    sequence = fields.Integer(default=10)
    code = fields.Char(required=True, index=True)
    name = fields.Char(required=True)
    seat_weight = fields.Float(
        default=1.0,
        required=True,
        help="Fractional or integer seats consumed by one active user in this category (e.g. 1.0 for internal, 0.0 for external portal).",
    )
    counts_toward_total = fields.Boolean(default=True)
    group_xmlid = fields.Char(
        string="Matched Security Group XMLID",
        help="Optional XMLID used to classify active users into this category (e.g. base.group_system, base.group_portal).",
    )
    description = fields.Char()
    active = fields.Boolean(default=True)

    _code_uniq = models.Constraint("UNIQUE(code)", "User category rule code must be unique.")

    @api.constrains("seat_weight")
    def _check_weight(self):
        for rec in self:
            if rec.seat_weight < 0 or not math.isfinite(rec.seat_weight):
                raise ValidationError(_("Seat weight must be a finite non-negative number."))

    @api.model
    def ensure_defaults(self):
        xmlid_map = {
            "admin": "base.group_system",
            "portal": "base.group_portal",
            "public": "base.group_public",
            "internal": "base.group_user",
        }
        seq = 10
        for code, cfg in DEFAULT_USER_CATEGORY_RULES.items():
            if not self.sudo().search([("code", "=", code)], limit=1):
                self.sudo().create({
                    "sequence": seq,
                    "code": code,
                    "name": cfg["label"],
                    "seat_weight": cfg["seat_weight"],
                    "counts_toward_total": cfg["counts_toward_total"],
                    "group_xmlid": xmlid_map.get(code, False),
                    "description": cfg["description"],
                })
            seq += 10


class KornteLicenseAppQuota(models.Model):
    """Materialized per-application entitlement & hybrid user limit snapshot (derived from sealed vault)."""

    _name = "kornte.license.app.quota"
    _description = "Licensed Application Entitlement & Hybrid Quota"
    _order = "app_code asc"

    local_license_id = fields.Many2one("kornte.local.license", required=True, ondelete="cascade", index=True)
    app_code = fields.Char(string="Technical Module", required=True, index=True, readonly=True)
    app_name = fields.Char(string="Application", compute="_compute_app_meta")
    entitlement_id = fields.Char(string="Entitlement ID", readonly=True)
    is_enabled = fields.Boolean(string="Licensed", default=True, readonly=True)
    is_installed = fields.Boolean(string="Installed", compute="_compute_app_meta")
    ownership = fields.Selection(
        [("perpetual", "Perpetual"), ("subscription", "Subscription"), ("trial", "14-Day Trial")],
        default="subscription",
        readonly=True,
    )
    max_app_users = fields.Integer(
        string="Max App Users (Hybrid)",
        default=0,
        readonly=True,
        help="0 means governed by global total user allowance; >0 enforces an app-specific user cap.",
    )
    user_category = fields.Char(string="Counted User Category", default="internal", readonly=True)
    assigned_user_ids = fields.Many2many(
        "res.users",
        "kornte_lic_app_quota_user_rel",
        "quota_id",
        "user_id",
        string="Assigned Licensed Users",
        help="Explicit named users authorized under this application's hybrid seat limit. Does NOT grant ACL permissions.",
    )
    assigned_user_count = fields.Integer(string="Assigned Users", compute="_compute_assigned_count")
    over_capacity = fields.Boolean(string="Over Capacity", compute="_compute_assigned_count")
    expires_at = fields.Datetime(string="App Expiry", readonly=True)
    update_until = fields.Datetime(string="Updates Until", readonly=True)
    support_until = fields.Datetime(string="Support Until", readonly=True)

    _lic_app_uniq = models.Constraint("UNIQUE(local_license_id, app_code)", "Duplicate app entitlement row.")

    @api.depends("app_code")
    def _compute_app_meta(self):
        Mod = self.env["ir.module.module"].sudo()
        mods = {m.name: m for m in Mod.search([("name", "in", self.mapped("app_code"))])}
        for rec in self:
            m = mods.get(rec.app_code)
            rec.app_name = (m.shortdesc if m else rec.app_code) or rec.app_code
            rec.is_installed = bool(m and m.state == "installed")

    @api.depends("assigned_user_ids", "assigned_user_ids.active", "max_app_users")
    def _compute_assigned_count(self):
        for rec in self:
            cnt = len(rec.assigned_user_ids.filtered(lambda u: u.active and u.id != SUPERUSER_ID))
            rec.assigned_user_count = cnt
            rec.over_capacity = bool(rec.max_app_users and cnt > rec.max_app_users)

    def write(self, vals):
        # Allow non-destructive downgrade/removal; block adding *new* users beyond hybrid max_app_users
        if "assigned_user_ids" in vals and not self.env.context.get("kornte_license_sync"):
            before = {r.id: len(r.assigned_user_ids.filtered(lambda u: u.active and u.id != SUPERUSER_ID)) for r in self}
            res = super().write(vals)
            for r in self:
                after = len(r.assigned_user_ids.filtered(lambda u: u.active and u.id != SUPERUSER_ID))
                if r.max_app_users and after > r.max_app_users and after > before.get(r.id, 0):
                    raise UserError(_(
                        "Hybrid seat limit reached for '%s': allowed %s user(s), attempted %s. "
                        "Existing users and records remain intact. Upgrade your license to add more seats.",
                        r.app_name, r.max_app_users, after,
                    ))
            return res
        return super().write(vals)


class KornteLocalLicenseV3(models.Model):
    """Extends ``kornte.local.license`` with sealed host vault & KRN-ACT v3.0 activation."""

    _inherit = "kornte.local.license"

    # Sealed vault & installation identity (zero raw token exposure!)
    vault_sealed = fields.Boolean(string="Sealed in Host Vault", default=False, readonly=True)
    vault_location_masked = fields.Char(string="Protected Vault Store", readonly=True, compute="_compute_vault_meta")
    vault_envelope_sha256 = fields.Char(string="Sealed Envelope SHA-256", readonly=True)
    installation_id_code = fields.Char(string="Installation ID", readonly=True, compute="_compute_vault_meta")
    instance_pubkey_thumbprint = fields.Char(string="Host Key Thumbprint", readonly=True, compute="_compute_vault_meta")

    # V3 Activation File Metadata
    active_license_uuid = fields.Char(string="License Identifier (UUID)", readonly=True, index=True)
    active_license_version = fields.Integer(string="License Version", default=0, readonly=True)
    product_identifier = fields.Char(string="Product ID", default="kornte.erp", readonly=True)
    licensed_edition = fields.Char(string="Edition", readonly=True)
    license_type = fields.Selection(
        [
            ("unlicensed", "Open-Source / Unlicensed"),
            ("trial", "14-Day Evaluation Trial"),
            ("starter", "Starter Package"),
            ("per_app", "Per-Application"),
            ("per_user", "Per-User"),
            ("hybrid", "Hybrid (Per-App + Per-User)"),
            ("agency", "Agency Multi-Site"),
            ("enterprise", "Enterprise"),
        ],
        string="License Type",
        default="unlicensed",
        readonly=True,
    )
    billing_model = fields.Selection(
        [("perpetual", "Perpetual (One-Time)"), ("subscription", "Recurring Subscription"), ("trial", "Trial")],
        string="Billing Model",
        readonly=True,
    )
    is_perpetual = fields.Boolean(string="Perpetual License", default=False, readonly=True)
    starter_quantity = fields.Integer(string="Starter User Quantity", default=0, readonly=True)
    licensed_total_users = fields.Integer(string="Licensed Total Users", default=0, readonly=True)
    licensed_concurrent_users = fields.Integer(string="Licensed Concurrent Users", default=0, readonly=True)
    licensed_portal_users = fields.Integer(string="Licensed Portal Users", default=0, readonly=True)
    weighted_user_usage = fields.Float(string="Weighted Seat Consumption", compute="_compute_v3_consumption")
    portal_user_usage = fields.Integer(string="Active Portal Users", compute="_compute_v3_consumption")
    over_seat_limit = fields.Boolean(string="Over User Allowance", compute="_compute_v3_consumption")

    # Installation allowance
    max_installations = fields.Integer(string="Permitted Installations", default=1, readonly=True)
    active_installations_count = fields.Integer(string="Active Installations", default=0, readonly=True)
    is_agency_license = fields.Boolean(string="Agency Multi-Site License", default=False, readonly=True)
    non_prod_slots = fields.Integer(string="Non-Prod Slots", default=0, readonly=True)

    # Independent support & update entitlements (Addendum §3)
    support_eligible = fields.Boolean(string="Support Entitlement Active", default=False, readonly=True)
    support_tier = fields.Char(string="Support Tier", readonly=True)
    support_expires_at = fields.Datetime(string="Support Entitlement Until", readonly=True)
    security_updates_until = fields.Datetime(string="Security Updates Until", readonly=True)
    license_start_at = fields.Datetime(string="License Start Date", readonly=True)

    # Trial & 14-day offline cycle
    is_trial_active = fields.Boolean(string="14-Day Trial Active", default=False, readonly=True)
    trial_expires_at = fields.Datetime(string="Trial Expires At", readonly=True)
    offline_recheck_days = fields.Integer(string="Offline Check Interval (Days)", default=OFFLINE_RECHECK_DAYS, readonly=True)
    next_verification_at = fields.Datetime(string="Next Scheduled Verification", readonly=True)

    # Commercial channel attribution (Single Ultra-License Authority)
    issuing_authority_name = fields.Char(string="Issuing Authority", default="Ultra-License", readonly=True)
    issuing_authority_url = fields.Char(string="Authority URL", default="https://ultrademark.com", readonly=True)
    purchase_channel = fields.Selection(CHANNEL_SELECTION, string="Purchase Channel", readonly=True)
    purchase_channel_url = fields.Char(string="Channel Portal URL", readonly=True)
    source_order_ref = fields.Char(string="Purchase / Order Ref", readonly=True)

    # Warnings, clone defense & transfer
    license_warnings = fields.Text(string="License Warnings", readonly=True)
    available_updates_note = fields.Char(string="Available Updates", compute="_compute_available_updates_note")
    active_activation_nonce = fields.Char(groups="base.group_system", readonly=True)
    clone_conflict_detected = fields.Boolean(string="Clone Conflict Flag", default=False, readonly=True)
    marketplace_installed = fields.Boolean(string="Kornte Marketplace Installed", compute="_compute_vault_meta")
    last_deactivation_proof = fields.Text(string="Last Signed Deactivation Proof", groups="base.group_system", readonly=True)

    app_quota_ids = fields.One2many("kornte.license.app.quota", "local_license_id", string="Licensed Applications")
    history_ids = fields.One2many("kornte.license.history", "local_license_id", string="License History")

    # ------------------------------------------------------------------
    # Vault & Installation Identity Helpers
    # ------------------------------------------------------------------
    @api.model
    def _get_db_uuid(self) -> str:
        ICP = self.env["ir.config_parameter"].sudo()
        val = ICP.get_param("database.uuid") or ""
        if not val:
            import uuid as _uuid
            val = str(_uuid.uuid4())
            ICP.set_param("database.uuid", val)
        return val

    @api.model
    def get_local_installation_binding(self) -> dict:
        return compute_installation_identity(self._get_db_uuid())

    @api.model
    def _get_or_create_singleton(self):
        rec = self.sudo().search([], limit=1)
        if not rec:
            rec = self.sudo().create({"name": "Kornte Local License", "singleton_key": True})
        return rec

    def _compute_vault_meta(self):
        try:
            binding = self.get_local_installation_binding()
        except Exception:
            binding = {}
        mp = bool(self.env["ir.module.module"].sudo().search_count([
            ("name", "=", "kornte_marketplace"), ("state", "=", "installed"),
        ]))
        for rec in self:
            rec.installation_id_code = binding.get("installation_id") or "unavailable"
            rec.instance_pubkey_thumbprint = binding.get("instance_pubkey_thumbprint") or ""
            rec.vault_location_masked = binding.get("vault_masked") or "<sealed-host-vault>"
            rec.marketplace_installed = mp

    def _compute_available_updates_note(self):
        for rec in self:
            if rec.vault_sealed:
                if rec.updates_eligible:
                    if rec.updates_expires_at:
                        rec.available_updates_note = _("Update channel active until %s", fields.Datetime.to_string(rec.updates_expires_at)[:10])
                    else:
                        rec.available_updates_note = _("Update channel active")
                else:
                    rec.available_updates_note = _("Maintenance expired — installed version continues working; renew for newer releases")
            elif rec.is_trial_active:
                rec.available_updates_note = _("14-day evaluation trial — security updates enabled")
            else:
                rec.available_updates_note = _("Open-source mode — import an activation file for commercial updates")

    @api.model
    def get_trusted_public_jwks(self) -> dict:
        """Load public-only Ed25519 verification keys from vault/env/config (and local authority public JWKS if co-installed)."""
        jwks = load_trusted_jwks()
        keys_by_kid = {str(k["kid"]): k for k in (jwks.get("keys") or []) if isinstance(k, dict) and "d" not in k and k.get("kid")}
        ICP = self.env["ir.config_parameter"].sudo()
        # If configured via ir.config_parameter (public-only JWKS JSON — never accepts private 'd'!)
        raw_param = (ICP.get_param("kornte_engine.trusted_jwks_json") or "").strip()
        if raw_param:
            try:
                doc = json.loads(raw_param)
                for k in (doc.get("keys") or []):
                    if isinstance(k, dict) and "d" not in k and k.get("kty") == "OKP" and k.get("crv") == "Ed25519" and k.get("kid") and k.get("x"):
                        keys_by_kid[str(k["kid"])] = {
                            "kty": "OKP", "crv": "Ed25519", "use": "sig", "alg": "EdDSA",
                            "kid": str(k["kid"]), "x": str(k["x"]),
                        }
            except Exception:
                pass
        # Also honor verify-only key entered in Activate Licence wizard (kornte_engine.licensing_public_key)
        raw_wiz_key = (ICP.get_param("kornte_engine.licensing_public_key") or "").strip()
        if raw_wiz_key:
            if raw_wiz_key.startswith("{"):
                try:
                    doc = json.loads(raw_wiz_key)
                    if isinstance(doc, dict) and "d" not in doc:
                        entries = doc.get("keys") if isinstance(doc.get("keys"), list) else ([doc] if doc.get("x") else [])
                        for k in entries:
                            if isinstance(k, dict) and "d" not in k and k.get("kty") == "OKP" and k.get("crv") == "Ed25519" and k.get("x"):
                                entry_kid = str(k.get("kid") or "*")
                                entry = {
                                    "kty": "OKP", "crv": "Ed25519", "use": "sig", "alg": "EdDSA",
                                    "kid": entry_kid, "x": str(k["x"]),
                                }
                                if entry_kid == "*":
                                    entry["_single_pinned_key"] = True
                                keys_by_kid[entry_kid] = entry
                except Exception:
                    pass
            elif ":" in raw_wiz_key and len(raw_wiz_key.split(":", 1)[0]) < 80:
                kid_part, x_part = raw_wiz_key.split(":", 1)
                kid_part, x_part = kid_part.strip(), x_part.strip()
                if kid_part and x_part:
                    try:
                        decoded = base64.urlsafe_b64decode(x_part + "=" * (-len(x_part) % 4))
                        if len(decoded) == 32:
                            keys_by_kid[kid_part] = {
                                "kty": "OKP", "crv": "Ed25519", "use": "sig", "alg": "EdDSA",
                                "kid": kid_part, "x": x_part,
                            }
                    except Exception:
                        pass
            else:
                try:
                    decoded = base64.urlsafe_b64decode(raw_wiz_key + "=" * (-len(raw_wiz_key) % 4))
                    if len(decoded) == 32:
                        keys_by_kid["*"] = {
                            "kty": "OKP", "crv": "Ed25519", "use": "sig", "alg": "EdDSA",
                            "kid": "*", "x": raw_wiz_key.rstrip("="), "_single_pinned_key": True,
                        }
                except Exception:
                    pass
        # Optional convenience: if kornte_marketplace is co-installed, export ONLY its public keys
        if "kornte.license.crypto.key" in self.env and not keys_by_kid:
            try:
                pub_keys = self.env["kornte.license.crypto.key"].sudo().search([("state", "in", ("active", "overlap_rotation", "retiring"))])
                for pk in pub_keys:
                    if pk.public_jwk_json:
                        j = json.loads(pk.public_jwk_json)
                        if isinstance(j, dict) and "d" not in j and j.get("kid") and j.get("x"):
                            keys_by_kid[str(j["kid"])] = j
            except Exception:
                pass
        return {"keys": list(keys_by_kid.values())}

    @api.model
    def register_trusted_public_jwks(self, jwks: dict) -> int:
        """Persist public-only Ed25519 verification keys into the hidden host vault."""
        if not self.env.user.has_group("base.group_system") and not self.env.su:
            raise AccessError(_("Only System Administrators may register trusted verification keys."))
        save_trusted_jwks(jwks)
        return len((jwks or {}).get("keys") or [])

    def _record_history(self, event_type: str, summary: str, *, source: str = "backend", payload: dict | None = None, sha256: str = "", details: dict | None = None):
        self.ensure_one()
        key = (payload or {}).get("license_key") or self.license_key_masked or ""
        masked = self._mask_key(key) if key and "*" not in key else key
        auth = (payload or {}).get("issuing_authority") or {}
        self.env["kornte.license.history"].sudo().create({
            "local_license_id": self.id,
            "event_type": event_type,
            "source": source,
            "license_uuid": (payload or {}).get("license_id") or self.active_license_uuid or "",
            "license_key_masked": masked,
            "license_version": int((payload or {}).get("license_version") or self.active_license_version or 0),
            "envelope_sha256": sha256 or self.vault_envelope_sha256 or "",
            "purchase_channel": auth.get("purchase_channel") or self.purchase_channel or "",
            "actor_id": self.env.user.id if self.env.user else SUPERUSER_ID,
            "summary": summary[:250],
            "details_json": json.dumps(details or {}, sort_keys=True, default=str)[:8000],
        })

    @staticmethod
    def _mask_key(key: str) -> str:
        s = (key or "").strip()
        if len(s) <= 8:
            return "****"
        return f"{s[:8]}...{s[-4:]}"

    # ------------------------------------------------------------------
    # Sealed V3 Envelope Loading & Server-Side Verification
    # ------------------------------------------------------------------
    def _current_sealed_v3_payload(self, now_ts: int | None = None) -> dict | None:
        """Unseal and re-verify the active ``.klic`` inside the hidden host vault."""
        rec = self[:1] or self.sudo().search([], limit=1)
        if not rec or not rec.vault_sealed:
            return None
        db_uuid = self._get_db_uuid()
        try:
            raw = unseal_activation_envelope(db_uuid)
        except VaultBindingMismatchError as exc:
            _logger.error("Sealed license vault host-binding mismatch: %s", exc)
            return None
        except VaultError as exc:
            _logger.warning("Sealed license vault unreadable: %s", exc)
            return None
        if not raw:
            return None
        hwm = read_hwm_state(db_uuid)
        res = verify_activation_file(
            raw,
            self.get_trusted_public_jwks(),
            self.get_local_installation_binding(),
            current_license_uuid=rec.active_license_uuid or None,
            current_license_version=rec.active_license_version or 0,
            hwm_state=hwm,
            expected_product_id=rec.product_identifier or "kornte.erp",
            allow_same_version_revalidate=True,
            now_ts=now_ts,
        )
        if not res["valid"]:
            return None
        return res["payload"]

    def validate_activation_file_bytes(self, raw_bytes: bytes | str, now_ts: int | None = None) -> dict:
        """Strictly validate a candidate ``.klic`` file server-side WITHOUT activating it."""
        rec = self._get_or_create_singleton()
        db_uuid = self._get_db_uuid()
        hwm = read_hwm_state(db_uuid)
        result = verify_activation_file(
            raw_bytes,
            self.get_trusted_public_jwks(),
            self.get_local_installation_binding(),
            current_license_uuid=rec.active_license_uuid or None,
            current_license_version=rec.active_license_version or 0,
            hwm_state=hwm,
            expected_product_id="kornte.erp",
            allow_same_version_revalidate=False,
            now_ts=now_ts,
        )
        # Annotate installed vs not-installed status for preview UI
        if result.get("valid") and result.get("summary"):
            apps = result["summary"].get("licensed_applications") or []
            Mod = self.env["ir.module.module"].sudo()
            mods = {m.name: m for m in Mod.search([("name", "in", apps)])}
            result["summary"]["app_details"] = [
                {
                    "code": a,
                    "name": (mods[a].shortdesc if a in mods else a),
                    "installed": bool(a in mods and mods[a].state == "installed"),
                    "hybrid_max_users": (result["summary"].get("hybrid_app_limits") or {}).get(a, 0),
                }
                for a in apps
            ]
            # Warn non-destructively if importing a lower user limit than current active users
            usage = rec.compute_weighted_user_consumption()
            new_cap = int(result["summary"].get("total_users") or 0)
            if new_cap and usage["weighted_total"] > new_cap:
                result["warnings"].append(
                    f"New user limit ({new_cap}) is below current active weighted consumption ({usage['weighted_total']:.1f}). "
                    "Existing user accounts and business data will NOT be deleted, but adding new users will be blocked until usage is within limit."
                )
            # Determine whether this is a fresh activation, upgrade, or renewal
            if rec.vault_sealed and rec.active_license_uuid == result["summary"]["license_id"]:
                result["action_kind"] = "upgrade_or_renewal"
                result["previous_version"] = rec.active_license_version
            elif rec.vault_sealed:
                result["action_kind"] = "replace_license"
            else:
                result["action_kind"] = "fresh_activation"
        return result

    def import_activation_file_bytes(self, raw_bytes: bytes | str, *, source: str = "backend", actor_note: str = "", now_ts: int | None = None) -> dict:
        """Verify, seal into hidden host-bound AES-256-GCM vault, and activate a ``.klic`` file.

        Never reinstalls Kornte, never wipes business data, and clears plaintext ``lease_token``.
        """
        if not self.env.user.has_group("base.group_system") and not self.env.su:
            raise AccessError(_("Only authorized System Administrators may activate or replace the installation license."))
        rec = self._get_or_create_singleton()
        if isinstance(raw_bytes, str):
            raw_bytes = raw_bytes.encode("utf-8")

        check = rec.validate_activation_file_bytes(raw_bytes, now_ts=now_ts)
        if not check["valid"]:
            rec._record_history(
                "clock_rollback" if check["error_code"] == "CLOCK_ROLLBACK_DETECTED" else "validation_failed",
                f"Rejected activation file [{check['error_code']}]: {check['message'][:180]}",
                source=source,
                payload=check.get("payload"),
                details={"error_code": check["error_code"], **(check.get("details") or {})},
            )
            return check

        payload = check["payload"]
        summary = check["summary"]
        db_uuid = self._get_db_uuid()

        # Seal ciphertext into hidden host-only vault directory (mode 0700 / 0600)
        sealed = seal_activation_envelope(db_uuid, bytes(raw_bytes))
        try:
            hwm = advance_hwm_state(
                db_uuid,
                license_uuid=payload["license_id"],
                license_version=int(payload["license_version"]),
                online_verified=(source == "online_sync"),
                now_ts=now_ts,
            )
        except ClockRollbackError as exc:
            clear_activation_envelope(db_uuid)
            rec._record_history("clock_rollback", str(exc), source=source, payload=payload)
            return {"valid": False, "error_code": "CLOCK_ROLLBACK_DETECTED", "message": str(exc), "warnings": []}

        # Update materialized metadata — NEVER write raw activation token into PostgreSQL!
        now_dt = fields.Datetime.now()
        recheck_days = int(summary.get("offline_recheck_days") or OFFLINE_RECHECK_DAYS)
        next_check_dt = fields.Datetime.to_string(fields.Datetime.to_datetime(now_dt) + timedelta(days=recheck_days))
        is_perp = bool(summary.get("is_perpetual"))
        upd = payload.get("update_entitlement") or {}
        sup = payload.get("support_entitlement") or {}
        upd_ok, _ = evaluate_update_eligibility(payload)
        sup_ts = parse_iso_utc(sup.get("active_until")) if sup.get("active_until") else None
        sup_ok = bool(sup.get("enabled")) and (sup_ts is None or sup_ts > int(time.time() if now_ts is None else now_ts))

        lic_type = payload.get("license_type") or "hybrid"
        if lic_type not in ("unlicensed", "trial", "starter", "per_app", "per_user", "hybrid", "agency", "enterprise"):
            lic_type = "agency" if summary.get("is_agency") else ("starter" if summary.get("starter_quantity") else "hybrid")

        bill_model = payload.get("billing_model") or ("perpetual" if is_perp else ("trial" if summary.get("is_trial") else "subscription"))
        if bill_model not in ("perpetual", "subscription", "trial"):
            bill_model = "perpetual" if is_perp else "subscription"

        channel = summary.get("purchase_channel") or "ultrademark_direct"
        if channel not in COMMERCIAL_CHANNELS:
            channel = "ultrademark_direct"

        was_same = bool(rec.vault_sealed and rec.active_license_uuid == payload["license_id"])
        prev_ver = rec.active_license_version

        write_vals = {
            "lease_token": False,  # Clear any plaintext DB token — canonical copy lives in hidden AES-GCM vault!
            "vault_sealed": True,
            "vault_envelope_sha256": sealed["envelope_sha256"],
            "active_license_uuid": payload["license_id"],
            "active_license_version": int(payload["license_version"]),
            "license_key_masked": self._mask_key(payload.get("license_key") or ""),
            "organization_name": summary.get("organization_name") or rec.organization_name,
            "product_identifier": summary.get("product_id") or "kornte.erp",
            "licensed_edition": summary.get("edition") or "standard",
            "license_type": lic_type,
            "billing_model": bill_model,
            "is_perpetual": is_perp,
            "starter_quantity": int(summary.get("starter_quantity") or 0),
            "licensed_total_users": int(summary.get("total_users") or 0),
            "licensed_concurrent_users": int(summary.get("concurrent_users") or 0),
            "licensed_portal_users": int(summary.get("portal_users") or 0),
            "licensed_ess_users": int(summary.get("ess_users") or (payload.get("user_limits") or {}).get("ess_users") or (payload.get("seats") or {}).get("ess_max") or 0),
            "ess_tier": str(summary.get("ess_tier") or (payload.get("user_limits") or {}).get("ess_tier") or "none"),
            "ess_policy_bound": bool("ess_users" in (payload.get("user_limits") or {}) or "ess_max" in (payload.get("seats") or {}) or "users.ess" in (payload.get("entitlements") or {})),
            "max_installations": int(summary.get("max_installations") or 1),
            "active_installations_count": max(1, int(summary.get("bound_sites_count") or 1)),
            "is_agency_license": bool(summary.get("is_agency")),
            "non_prod_slots": int(summary.get("non_prod_slots") or 0),
            "license_start_at": _iso_to_dt_str(payload.get("start_date")),
            "lease_expires_at": False if is_perp else _iso_to_dt_str(payload.get("expires_at")),
            "updates_eligible": upd_ok,
            "updates_expires_at": _iso_to_dt_str(upd.get("active_until")),
            "security_updates_until": _iso_to_dt_str(upd.get("security_updates_until")),
            "support_eligible": sup_ok,
            "support_tier": sup.get("tier") or ("standard" if sup_ok else "none"),
            "support_expires_at": _iso_to_dt_str(sup.get("active_until")),
            "is_trial_active": bool(summary.get("is_trial")),
            "trial_expires_at": _iso_to_dt_str((payload.get("trial") or {}).get("trial_expires_at")),
            "offline_recheck_days": recheck_days,
            "last_validated_at": now_dt,
            "next_verification_at": next_check_dt,
            "issuing_authority_name": (summary.get("issuing_authority") or "ultra-license").upper(),
            "issuing_authority_url": summary.get("issuer_url") or "https://ultrademark.com",
            "purchase_channel": channel,
            "purchase_channel_url": summary.get("channel_url") or COMMERCIAL_CHANNELS[channel]["url"],
            "source_order_ref": summary.get("source_order_ref") or False,
            "validation_state": "valid",
            "is_revoked": False,
            "is_suspended": False,
            "in_offline_grace": False,
            "clone_conflict_detected": False,
            "last_error": False,
            "license_warnings": "\n".join(check.get("warnings") or []) or False,
        }
        # Preserve seat_policy_bound cleanly via super write
        super(KornteLocalLicenseV3, rec.sudo()).write(write_vals)

        # Synchronize materialized per-application hybrid quota rows WITHOUT deleting assigned users
        rec._sync_app_quotas_from_payload(payload)

        # Sync configurable user category rules if embedded in license
        rec._sync_user_category_rules(payload)

        event = "upgraded" if was_same else "imported"
        note = f" ({actor_note})" if actor_note else ""
        rec._record_history(
            event,
            (
                f"Updated license to v{payload['license_version']} (from v{prev_ver}) — "
                f"{len(summary['licensed_applications'])} app(s), {summary['total_users']} user(s){note}"
                if was_same else
                f"Activated {lic_type} ({bill_model}) license v{payload['license_version']} — "
                f"{len(summary['licensed_applications'])} app(s), {summary['total_users']} user(s){note}"
            ),
            source=source,
            payload=payload,
            sha256=sealed["envelope_sha256"],
            details={"vault_masked": sealed["vault_masked"], "warnings": check.get("warnings") or [], "hwm_version": hwm.get("active_license_version")},
        )
        check["sealed"] = sealed
        check["activated"] = True
        return check

    def _sync_app_quotas_from_payload(self, payload: dict):
        self.ensure_one()
        Quota = self.env["kornte.license.app.quota"].sudo().with_context(kornte_license_sync=True)
        existing = {q.app_code: q for q in self.app_quota_ids}
        app_ents = payload.get("application_entitlements") or {}
        hybrid_caps = (payload.get("hybrid_entitlements") or {}).get("per_app_user_limits") or {}
        licensed = list(payload.get("licensed_applications") or [])
        seen = set()
        for app_code in licensed:
            if is_restricted_platform_asset(app_code):
                continue
            seen.add(app_code)
            ent = app_ents.get(app_code) if isinstance(app_ents.get(app_code), dict) else {}
            cap = int(ent.get("max_users") or hybrid_caps.get(app_code) or 0)
            own = ent.get("ownership") or ("perpetual" if payload.get("is_perpetual") else ("trial" if (payload.get("trial") or {}).get("is_trial") else "subscription"))
            if own not in ("perpetual", "subscription", "trial"):
                own = "subscription"
            vals = {
                "entitlement_id": ent.get("entitlement_id") or f"ENT-{app_code.upper()}",
                "is_enabled": bool(ent.get("enabled", True)),
                "ownership": own,
                "max_app_users": cap,
                "user_category": ent.get("user_category") or "internal",
                "expires_at": False if own == "perpetual" else _iso_to_dt_str(ent.get("expires_at") or ent.get("valid_until") or payload.get("expires_at")),
                "update_until": _iso_to_dt_str(ent.get("update_until") or (payload.get("update_entitlement") or {}).get("active_until")),
                "support_until": _iso_to_dt_str(ent.get("support_until") or (payload.get("support_entitlement") or {}).get("active_until")),
            }
            if app_code in existing:
                existing[app_code].write(vals)
            else:
                vals.update({"local_license_id": self.id, "app_code": app_code})
                Quota.create(vals)
        # Non-destructively mark removed apps disabled (preserve assignment history & all business data!)
        for app_code, q in existing.items():
            if app_code not in seen:
                q.write({"is_enabled": False})

    def _sync_user_category_rules(self, payload: dict):
        Rule = self.env["kornte.license.user.category.rule"].sudo()
        Rule.ensure_defaults()
        custom = payload.get("user_categories") or {}
        if isinstance(custom, dict):
            for code, cfg in custom.items():
                if not isinstance(cfg, dict):
                    continue
                row = Rule.search([("code", "=", code)], limit=1)
                vals = {
                    "seat_weight": float(cfg.get("seat_weight", 1.0)),
                    "counts_toward_total": bool(cfg.get("counts_toward_total", True)),
                }
                if cfg.get("label"):
                    vals["name"] = str(cfg["label"])
                if row:
                    row.write(vals)
                else:
                    vals.update({"code": code, "name": cfg.get("label") or code.replace("_", " ").title()})
                    Rule.create(vals)

    # ------------------------------------------------------------------
    # Weighted User Consumption & Hybrid Enforcement (NEVER bypasses ACL!)
    # ------------------------------------------------------------------
    def compute_weighted_user_consumption(self) -> dict:
        """Compute active user consumption split by configurable user category rules."""
        Rule = self.env["kornte.license.user.category.rule"].sudo()
        Rule.ensure_defaults()
        rules = {r.code: r for r in Rule.search([("active", "=", True)])}

        Users = self.env["res.users"].sudo().with_context(active_test=False)
        active_users = Users.search([("active", "=", True), ("id", "!=", SUPERUSER_ID)])
        grp_sys = self.env.ref("base.group_system", raise_if_not_found=False)
        grp_portal = self.env.ref("base.group_portal", raise_if_not_found=False)
        grp_public = self.env.ref("base.group_public", raise_if_not_found=False)

        counts = {"admin": 0, "internal": 0, "portal": 0, "public": 0}
        for u in active_users:
            gids = set(u.group_ids.ids) if hasattr(u, "group_ids") else set(u.groups_id.ids)
            if grp_public and grp_public.id in gids:
                counts["public"] += 1
            elif grp_portal and grp_portal.id in gids or u.share:
                counts["portal"] += 1
            elif grp_sys and grp_sys.id in gids:
                counts["admin"] += 1
            else:
                counts["internal"] += 1

        breakdown = {}
        weighted_total = 0.0
        for code, cnt in counts.items():
            rule = rules.get(code)
            weight = float(rule.seat_weight) if rule else (0.0 if code in ("portal", "public") else 1.0)
            counted = bool(rule.counts_toward_total) if rule else (code not in ("portal", "public"))
            consumed = cnt * weight if counted else 0.0
            weighted_total += consumed
            breakdown[code] = {
                "count": cnt,
                "seat_weight": weight,
                "counts_toward_total": counted,
                "seats_consumed": round(consumed, 2),
            }
        return {
            "weighted_total": round(weighted_total, 2),
            "raw_internal": counts["admin"] + counts["internal"],
            "portal_users": counts["portal"],
            "public_users": counts["public"],
            "ess_identities_active": self._ess_seat_breakdown()["active"] if hasattr(self, "_ess_seat_breakdown") else 0,
            "ess_identities_invited": self._ess_seat_breakdown()["invited"] if hasattr(self, "_ess_seat_breakdown") else 0,
            "ess_identities_suspended": self._ess_seat_breakdown()["suspended"] if hasattr(self, "_ess_seat_breakdown") else 0,
            "employee_records_total": self._ess_seat_breakdown()["employees_total"] if hasattr(self, "_ess_seat_breakdown") else 0,
            "device_only_employees": self._ess_seat_breakdown()["device_only"] if hasattr(self, "_ess_seat_breakdown") else 0,
            "breakdown": breakdown,
        }

    def _compute_v3_consumption(self):
        usage = self.compute_weighted_user_consumption()
        for rec in self:
            rec.weighted_user_usage = usage["weighted_total"]
            rec.portal_user_usage = usage["portal_users"]
            cap = rec.licensed_total_users or 0
            rec.over_seat_limit = bool(rec.vault_sealed and cap > 0 and usage["weighted_total"] > cap)

    @api.depends(
        "validation_state", "lease_token", "lease_expires_at",
        "in_offline_grace", "authority_reachable", "is_suspended", "is_revoked",
        "vault_sealed", "is_perpetual", "is_trial_active", "trial_expires_at", "clone_conflict_detected",
    )
    def _compute_display_status(self):
        super()._compute_display_status()
        if self._is_main_licensing_platform():
            return
        now = fields.Datetime.now()
        for rec in self:
            if not rec.vault_sealed:
                continue
            if rec.clone_conflict_detected:
                rec.display_status = "requires_attention"
                rec.display_status_label = "Clone / Conflict Detected"
                rec.display_status_next_step = "Duplicate installation detected on authority server. Verify single-installation binding or deactivate duplicate."
            elif rec.is_revoked:
                rec.display_status = "revoked"
                rec.display_status_label = "Revoked"
                rec.display_status_next_step = "License revoked. Customer data is preserved; contact Ultra-License support."
            elif rec.validation_state == "expired":
                rec.display_status = "expired"
                rec.display_status_label = "Expired (Data Preserved)"
                rec.display_status_next_step = "Renew your license and upload the updated .klic file. All business data remains intact."
            elif rec.is_perpetual:
                rec.display_status = "active"
                rec.display_status_label = "Active (Perpetual)"
                if rec.updates_eligible:
                    rec.display_status_next_step = "Perpetual usage right active indefinitely with active update entitlement."
                else:
                    rec.display_status_next_step = "Perpetual usage right active indefinitely. Optional maintenance/updates have expired."
            elif rec.lease_expires_at and rec.lease_expires_at <= now:
                rec.display_status = "expired"
                rec.display_status_label = "Expired (Data Preserved)"
                rec.display_status_next_step = "License period ended. Import a renewed .klic file to restore commercial writes. All data is preserved."
            elif rec.lease_expires_at and (rec.lease_expires_at - now) <= timedelta(days=EXPIRY_WARNING_DAYS):
                days_left = max(0, (rec.lease_expires_at - now).days)
                rec.display_status = "expiring_soon"
                rec.display_status_label = f"Expiring Soon ({days_left}d)"
                rec.display_status_next_step = "Renew before expiration to avoid interruption to licensed operations."
            elif not rec.authority_reachable:
                rec.display_status = "connection_unavailable"
                rec.display_status_label = "Offline (Cached License Valid)"
                rec.display_status_next_step = f"Central authority temporarily unreachable. Valid sealed license continues operating (auto-recheck every {rec.offline_recheck_days} days)."
            else:
                rec.display_status = "active"
                rec.display_status_label = "Active (14-Day Trial)" if rec.is_trial_active else "Active (Sealed Vault)"
                rec.display_status_next_step = "Installation license verified from host-bound encrypted vault."

    @api.model
    def _seat_policy(self):
        """Honor sealed v3.0 host-vault license before falling back to legacy JWT leases."""
        if self._is_main_licensing_platform():
            return super()._seat_policy()
        local = self.sudo().search([], limit=1)
        if local and local.vault_sealed:
            payload = local._current_sealed_v3_payload()
            if not payload:
                return {
                    "status": "Sealed license expired, revoked, or host-binding mismatch — new seat expansion frozen (existing data & users preserved)",
                    "capacity": -1,
                    "blocked": True,
                    "edition": local.licensed_edition or "expired",
                }
            ul = payload.get("user_limits") or {}
            cap = int(ul.get("total_users") or ul.get("named_users") or 0)
            starter = int(ul.get("starter_quantity") or 0)
            label = f"Starter {starter}-User License (Sealed Vault)" if starter else (
                f"Enforced {cap}-User License (Sealed Vault)" if cap else "Unlimited Licensed Users (Sealed Vault)"
            )
            return {
                "status": label,
                "capacity": cap if cap > 0 else -1,
                "blocked": False,
                "edition": payload.get("edition") or "standard",
                "starter_quantity": starter,
                "is_perpetual": bool(payload.get("is_perpetual")),
            }
        return super()._seat_policy()

    @api.model
    def has_app_entitlement(self, app_technical_name):
        """Evaluate application entitlement (STRICTLY separate from ACL / record rules / company isolation!)."""
        if not isinstance(app_technical_name, str) or not app_technical_name.strip():
            return False
        code = app_technical_name.strip()
        if self._is_main_licensing_platform():
            return True
        # Internal platform runtime dependencies operate as infrastructure, never customer-purchased apps
        if code == "kornte_engine":
            return True
        local = self.sudo().search([], limit=1)
        if local and local.vault_sealed:
            # Open-source modules remain independently usable
            if "ir.module.module" in self.env:
                mod = self.env["ir.module.module"].sudo().search([("name", "=", code)], limit=1)
                if mod and is_open_source_license_tag(mod.license):
                    return True
            payload = local._current_sealed_v3_payload()
            if not payload:
                return False
            # Restricted Ultrademark internal assets are NEVER unlocked via ordinary customer entitlements
            if is_restricted_platform_asset(code):
                return False
            licensed_apps = payload.get("licensed_applications") or []
            if code not in licensed_apps:
                return False
            ent = (payload.get("application_entitlements") or {}).get(code)
            if isinstance(ent, dict):
                if ent.get("enabled") is False:
                    return False
                if ent.get("ownership") != "perpetual" and not payload.get("is_perpetual"):
                    exp_ts = parse_iso_utc(ent.get("expires_at"))
                    if exp_ts and exp_ts <= int(time.time()):
                        return False
            return True
        return super().has_app_entitlement(code)

    @api.model
    def get_app_entitlement_status(self, app_technical_name):
        """Consult sealed ``KRN-ACT`` v3.0 host vault before falling back to legacy lease / trial."""
        code = (app_technical_name or "").strip()
        if code and not self._is_main_licensing_platform():
            local = self.sudo().search([], limit=1)
            if local and local.vault_sealed:
                payload = local._current_sealed_v3_payload()
                if payload and not is_restricted_platform_asset(code):
                    if self.has_app_entitlement(code):
                        return {
                            "app": code,
                            "entitled": True,
                            "state": "perpetual" if payload.get("is_perpetual") else "licensed",
                            "license_sub": payload.get("license_id"),
                            "license_version": payload.get("license_version"),
                            "is_perpetual": bool(payload.get("is_perpetual")),
                            "in_offline_grace": False,
                            "data_preserved": True,
                            "purchase_url": ((payload.get("issuing_authority") or {}).get("channel_url") or "https://kornte.ultrademark.com/account/licenses"),
                        }
                elif local.validation_state == "expired":
                    return {
                        "app": code,
                        "entitled": False,
                        "state": "expired",
                        "data_preserved": True,
                        "purchase_url": "https://kornte.ultrademark.com/account/licenses",
                    }
        return super().get_app_entitlement_status(app_technical_name)

    @api.model
    def evaluate_full_app_status(self, app_code: str, user=None, model_name: str | None = None) -> dict:
        """Inspect all 7 distinct layers separately (Prompt §9):
        1. Application licensing, 2. Installation, 3. Activation, 4. User auth,
        5. Model ACL, 6. Record rules, 7. Company isolation.
        """
        user = user or self.env.user
        Mod = self.env["ir.module.module"].sudo()
        mod = Mod.search([("name", "=", app_code)], limit=1)
        is_installed = bool(mod and mod.state == "installed")
        is_restricted = is_restricted_platform_asset(app_code)
        is_oss = bool(mod and is_open_source_license_tag(mod.license))
        local = self._get_or_create_singleton()
        payload = local._current_sealed_v3_payload() if local.vault_sealed else None

        quota = local.app_quota_ids.filtered(lambda q: q.app_code == app_code)[:1]
        is_licensed = self.has_app_entitlement(app_code)
        user_allowance_ok = True
        if local.vault_sealed and payload:
            usage = local.compute_weighted_user_consumption()
            cap = int((payload.get("user_limits") or {}).get("total_users") or 0)
            if cap > 0 and usage["weighted_total"] > cap:
                user_allowance_ok = False
            if quota and quota.max_app_users > 0 and quota.assigned_user_count > quota.max_app_users:
                user_allowance_ok = False
            if quota and quota.max_app_users > 0 and quota.assigned_user_ids and user.id not in quota.assigned_user_ids.ids and user.id != SUPERUSER_ID:
                user_allowance_ok = False

        acl_read = None
        acl_write = None
        if model_name and model_name in self.env:
            m_env = self.env[model_name].with_user(user)
            acl_read = bool(m_env.has_access("read"))
            acl_write = bool(m_env.has_access("write"))

        expired = bool(local.vault_sealed and not payload)
        return {
            "app_code": app_code,
            "is_restricted_platform_asset": is_restricted,
            "is_open_source": is_oss,
            "is_licensed": is_licensed,
            "is_installed": is_installed,
            "is_enabled": bool(is_installed and is_licensed and (not quota or quota.is_enabled)),
            "license_active": bool(payload) or self._is_main_licensing_platform(),
            "entitlement_expired": expired,
            "user_allowance_valid": user_allowance_ok,
            "installation_allowance_valid": bool(local.active_installations_count <= max(1, local.max_installations)),
            "hybrid_max_app_users": quota.max_app_users if quota else 0,
            "hybrid_assigned_users": quota.assigned_user_count if quota else 0,
            "acl_enforced_separately": True,
            "user_acl_read": acl_read,
            "user_acl_write": acl_write,
            "effective_write_allowed": bool(is_licensed and is_installed and user_allowance_ok and (acl_write is not False)),
        }

    @api.model
    def is_app_update_eligible(self, app_technical_name, release_date=None, is_security_patch=False):
        if self._is_main_licensing_platform():
            return True
        local = self.sudo().search([], limit=1)
        if local and local.vault_sealed:
            payload = local._current_sealed_v3_payload()
            if not payload:
                return False
            if not self.has_app_entitlement(app_technical_name):
                return False
            ok, _reason = evaluate_update_eligibility(payload, release_date=release_date, is_security_patch=is_security_patch)
            return ok
        return super().is_app_update_eligible(app_technical_name, release_date=release_date)

    # ------------------------------------------------------------------
    # Offline Request (.kreq), Deactivation Transfer Proof (.kdeact), Sync, Cron & Migration
    # ------------------------------------------------------------------
    def generate_offline_installation_request(self) -> bytes:
        """Generate a signed ``.kreq`` file identifying this installation for air-gapped activation."""
        binding = self.get_local_installation_binding()
        priv, _pub, _tp = ensure_instance_keypair(binding["vault_dir"])
        base_url = self.env["ir.config_parameter"].sudo().get_param("web.base.url") or ""
        return build_signed_installation_request(priv, binding, self.env.cr.dbname, base_url=base_url)

    def action_deactivate_installation(self, reason: str = "Authorized installation transfer", source: str = "backend") -> dict:
        """Deactivate this installation cleanly, wipe sealed vault, emit signed ``.kdeact`` transfer proof.

        NEVER deletes customer users, records, attachments, or audit logs!
        """
        if not self.env.user.has_group("base.group_system") and not self.env.su:
            raise AccessError(_("Only System Administrators may deactivate an installation license."))
        rec = self._get_or_create_singleton()
        db_uuid = self._get_db_uuid()
        binding = self.get_local_installation_binding()
        payload = rec._current_sealed_v3_payload()
        lic_uuid = (payload or {}).get("license_id") or rec.active_license_uuid or ""
        lic_key = (payload or {}).get("license_key") or rec.license_key_masked or ""
        lic_ver = int((payload or {}).get("license_version") or rec.active_license_version or 1)
        jti = (payload or {}).get("jti")
        if not lic_uuid:
            raise UserError(_("No active license is currently bound to this installation."))

        priv, _pub, _tp = ensure_instance_keypair(binding["vault_dir"])
        proof_bytes = build_signed_deactivation_proof(priv, binding, lic_uuid, lic_key, lic_ver, reason=reason)
        proof_text = proof_bytes.decode("utf-8")

        # Wipe sealed .klic from hidden host vault & record revoked JTI + deactivation in monotonic HWM
        clear_activation_envelope(db_uuid)
        advance_hwm_state(
            db_uuid,
            license_uuid=lic_uuid,
            license_version=lic_ver,
            revoke_jti=jti,
            mark_deactivated=True,
        )

        super(KornteLocalLicenseV3, rec.sudo()).write({
            "vault_sealed": False,
            "lease_token": False,
            "validation_state": "unconfigured",
            "license_type": "unlicensed",
            "is_perpetual": False,
            "is_trial_active": False,
            "last_deactivation_proof": proof_text,
            "license_warnings": _("Installation deactivated on %s. Customer data preserved. Use the signed .kdeact receipt to transfer this license.", fields.Datetime.now()),
        })
        rec.app_quota_ids.sudo().with_context(kornte_license_sync=True).write({"is_enabled": False})
        rec._record_history(
            "deactivated",
            f"Deactivated license v{lic_ver} for transfer ({reason[:120]}). All business data preserved.",
            source=source,
            payload=payload,
            details={"installation_id": binding["installation_id"], "customer_data_preserved": True},
        )
        return {
            "deactivated": True,
            "license_id": lic_uuid,
            "installation_id": binding["installation_id"],
            "proof_filename": f"kornte-deactivation-{lic_uuid[:8]}.kdeact",
            "proof_json": proof_text,
            "customer_data_preserved": True,
        }

    def action_run_offline_validation(self, now_ts: int | None = None, force_check: bool = False) -> dict:
        """14-day automatic offline validation hook (non-destructive, outage-resilient)."""
        self.ensure_one()
        if not self.vault_sealed:
            if hasattr(super(), "action_run_offline_validation"):
                return super().action_run_offline_validation()
            return {"state": "unconfigured", "allow_premium": False, "customer_data_preserved": True}

        now = int(time.time() if now_ts is None else now_ts)
        db_uuid = self._get_db_uuid()
        try:
            raw = unseal_activation_envelope(db_uuid)
        except VaultBindingMismatchError as exc:
            super(KornteLocalLicenseV3, self.sudo()).write({
                "validation_state": "invalid",
                "offline_validation_state": "corrupted_unverifiable",
                "last_offline_sweep_at": fields.Datetime.now(),
                "customer_data_preserved": True,
                "last_error": str(exc)[:240],
            })
            self._record_history("validation_failed", f"Vault binding mismatch: {exc}", source="cron")
            return {"state": "corrupted_unverifiable", "allow_premium": False, "customer_data_preserved": True, "error": str(exc)}

        hwm = read_hwm_state(db_uuid)
        res = verify_activation_file(
            raw or b"",
            self.get_trusted_public_jwks(),
            self.get_local_installation_binding(),
            current_license_uuid=self.active_license_uuid or None,
            current_license_version=self.active_license_version or 0,
            hwm_state=hwm,
            expected_product_id=self.product_identifier or "kornte.erp",
            allow_same_version_revalidate=True,
            now_ts=now,
        )
        if not res["valid"]:
            code = res["error_code"]
            new_state = "expired" if code == "EXPIRED_LICENSE" else "invalid"
            offline_state = (
                "expired" if code == "EXPIRED_LICENSE"
                else ("revoked_invalid" if code == "REVOKED_LICENSE" else "corrupted_unverifiable")
            )
            super(KornteLocalLicenseV3, self.sudo()).write({
                "validation_state": new_state,
                "offline_validation_state": offline_state,
                "last_offline_sweep_at": _ts_to_dt_str(now),
                "customer_data_preserved": True,
                "is_revoked": (code == "REVOKED_LICENSE"),
                "last_error": res["message"][:240],
            })
            self._record_history(
                "expired" if code == "EXPIRED_LICENSE" else "validation_failed",
                f"14-day validation flagged {code}: {res['message'][:160]} (all customer data preserved)",
                source="cron",
            )
            return {
                "state": "expired" if code == "EXPIRED_LICENSE" else "revoked_invalid",
                "error_code": code,
                "allow_premium": False,
                "customer_data_preserved": True,
            }

        payload = res["payload"]
        recheck_secs = int((payload.get("restrictions") or {}).get("offline_recheck_days") or OFFLINE_RECHECK_DAYS) * 86400
        last_online = int(hwm.get("last_online_verify_utc") or hwm.get("last_seen_utc") or now)
        due = force_check or ((now - last_online) >= recheck_secs)

        # Advance monotonic clock HWM cleanly
        try:
            advance_hwm_state(db_uuid, now_ts=now)
        except ClockRollbackError as exc:
            super(KornteLocalLicenseV3, self.sudo()).write({
                "validation_state": "invalid",
                "offline_validation_state": "corrupted_unverifiable",
                "last_offline_sweep_at": _ts_to_dt_str(now),
                "customer_data_preserved": True,
                "last_error": str(exc)[:240],
            })
            self._record_history("clock_rollback", str(exc), source="cron")
            return {"state": "corrupted_unverifiable", "allow_premium": False, "customer_data_preserved": True}

        upd_ok, _ = evaluate_update_eligibility(payload)
        next_due = _ts_to_dt_str(now + recheck_secs)
        super(KornteLocalLicenseV3, self.sudo()).write({
            "validation_state": "valid",
            "offline_validation_state": "valid_cached" if self.authority_reachable else "authority_unreachable",
            "last_offline_sweep_at": _ts_to_dt_str(now),
            "next_offline_check_at": next_due,
            "customer_data_preserved": True,
            "updates_eligible": upd_ok,
            "last_validated_at": _ts_to_dt_str(now),
            "next_verification_at": next_due,
            "last_error": False,
        })
        if due:
            self._record_history(
                "offline_check",
                f"Automatic 14-day offline verification passed (v{payload['license_version']}, perpetual={bool(payload.get('is_perpetual'))}).",
                source="cron",
                payload=payload,
                details={"next_check": next_due, "recheck_days": recheck_secs // 86400},
            )
        return {
            "state": "valid_cached",
            "allow_premium": True,
            "recheck_due": due,
            "recheck_interval_days": recheck_secs // 86400,
            "next_verification_at": next_due,
            "customer_data_preserved": True,
        }

    def action_sync_entitlements_online(self, endpoint_url: str | None = None, timeout: int = 8) -> dict:
        """Attempt online synchronization with Ultra-License.

        Gracefully preserves an already-activated valid license if the marketplace
        or licensing endpoint is temporarily unreachable!
        """
        rec = self._get_or_create_singleton()
        if not rec.vault_sealed or not rec.active_license_uuid:
            return {"ok": False, "state": "unconfigured", "message": "No sealed license active to synchronize."}

        ICP = self.env["ir.config_parameter"].sudo()
        base = (endpoint_url or ICP.get_param("kornte_engine.ultra_license_api_url") or "").strip().rstrip("/")
        if not base:
            # Offline / standalone mode — run local 14-day cryptographic re-verification cleanly
            res = rec.action_run_offline_validation(force_check=True)
            return {
                "ok": res["allow_premium"],
                "mode": "offline_local",
                "state": res["state"],
                "message": "No remote sync URL configured; local cryptographic vault verification completed.",
                "marketplace_required": False,
            }

        binding = rec.get_local_installation_binding()
        priv, _pub, _tp = ensure_instance_keypair(binding["vault_dir"])
        db_uuid = rec._get_db_uuid()
        hwm = read_hwm_state(db_uuid)
        body = {
            "license_uuid": rec.active_license_uuid,
            "installation_id": binding["installation_id"],
            "instance_pubkey_b64": binding["instance_pubkey_b64"],
            "hardware_fingerprint_hash": binding["hardware_fingerprint_hash"],
            "current_version": rec.active_license_version,
            "activation_nonce": hwm.get("active_activation_nonce") or rec.active_activation_nonce or "",
            "timestamp": int(time.time()),
        }
        raw_body = json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")
        sig_b64 = base64.urlsafe_b64encode(priv.sign(raw_body)).rstrip(b"=").decode("ascii")
        url = f"{base}/v1/licensing/licenses/{rec.active_license_uuid}/heartbeat"
        req = urllib.request.Request(
            url, data=raw_body, method="POST",
            headers={
                "Content-Type": "application/json",
                "X-Kornte-Inst-Signature": sig_b64,
                "X-Kornte-Installation-Id": binding["installation_id"],
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            if data.get("next_nonce"):
                advance_hwm_state(db_uuid, online_verified=True, activation_nonce=str(data["next_nonce"]))
                super(KornteLocalLicenseV3, rec.sudo()).write({
                    "active_activation_nonce": str(data["next_nonce"]),
                    "authority_reachable": True,
                    "last_connection_error": False,
                    "clone_conflict_detected": False,
                })
            # If authority returned a newer signed .klic envelope, import it seamlessly without restart!
            # Accept both canonical `updated_activation_file` and `kornte_marketplace` v3 `updated_klic`.
            updated_klic_raw = data.get("updated_activation_file") or data.get("updated_klic")
            if updated_klic_raw:
                klic_bytes = updated_klic_raw.encode("utf-8") if isinstance(updated_klic_raw, str) else json.dumps(updated_klic_raw).encode("utf-8")
                imp = rec.import_activation_file_bytes(
                    klic_bytes,
                    source="online_sync",
                    actor_note="automatic entitlement sync",
                )
                return {"ok": imp.get("valid", False), "mode": "online_updated", "import_result": imp}
            if data.get("revoked") or str(data.get("status") or "").lower() == "revoked" or str(data.get("license_state") or "").lower() in ("revoked", "cancelled"):
                super(KornteLocalLicenseV3, rec.sudo()).write({"is_revoked": True, "validation_state": "invalid"})
                rec._record_history("revoked", "License marked revoked by Ultra-License authority (customer data preserved).", source="online_sync")
                return {"ok": False, "mode": "online", "state": "revoked", "customer_data_preserved": True}
            rec._record_history("synced_online", "Online Ultra-License heartbeat & entitlement sync verified.", source="online_sync")
            return {"ok": True, "mode": "online", "state": "valid", "data": data}
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")[:400]
            if exc.code == 409 and "CLONE" in err_body.upper():
                super(KornteLocalLicenseV3, rec.sudo()).write({
                    "clone_conflict_detected": True,
                    "validation_state": "invalid",
                    "last_error": "Clone conflict detected by Ultra-License authority (stale activation nonce).",
                })
                rec._record_history("clone_detected", "Authority rejected heartbeat: split-brain cloned installation detected.", source="online_sync", details={"http": 409, "body": err_body})
                return {"ok": False, "error_code": "LICENSE_CONFLICT_CLONE_DETECTED", "message": "Duplicate/cloned installation detected by authority.", "customer_data_preserved": True}
            # Temporary 5xx outage: preserve valid cached sealed license!
            super(KornteLocalLicenseV3, rec.sudo()).write({
                "authority_reachable": False,
                "last_connection_error": f"HTTP {exc.code}: {err_body[:160]}",
            })
            rec._record_history("offline_outage_ok", f"Authority returned HTTP {exc.code}; continuing with valid cached sealed license.", source="online_sync")
            return {"ok": True, "mode": "offline_fallback", "authority_reachable": False, "message": "Authority temporarily unavailable; already-activated license remains operational."}
        except Exception as exc:
            # Network / marketplace outage: NEVER interrupt an already-activated valid installation!
            super(KornteLocalLicenseV3, rec.sudo()).write({
                "authority_reachable": False,
                "last_connection_error": str(exc)[:180],
            })
            rec._record_history("offline_outage_ok", f"Authority/Marketplace unreachable ({type(exc).__name__}); cached sealed license remains active.", source="online_sync")
            return {
                "ok": True,
                "mode": "offline_fallback",
                "authority_reachable": False,
                "message": "Licensing server / marketplace temporarily unreachable. Already-activated installation continues operating safely.",
            }

    def action_migrate_legacy_license(self) -> dict:
        """Non-destructively migrate legacy local or marketplace license records without forced reactivation."""
        rec = self._get_or_create_singleton()
        migrated = {"local_updated": False, "legacy_marketplace_migrated": 0, "preserved_fields": []}
        if rec.lease_token and not rec.vault_sealed:
            # Preserve legacy lease token in sealed vault slot without interrupting operation
            db_uuid = self._get_db_uuid()
            sealed = seal_activation_envelope(db_uuid, rec.lease_token.encode("utf-8"))
            super(KornteLocalLicenseV3, rec.sudo()).write({
                "vault_envelope_sha256": sealed["envelope_sha256"],
                "purchase_channel": rec.purchase_channel or "migration",
                "purchase_channel_url": "https://ultrademark.com",
            })
            migrated["local_updated"] = True
            migrated["preserved_fields"].extend(["license_key_masked", "lease_expires_at", "updates_expires_at", "organization_name"])
            rec._record_history("migrated", "Backed up legacy lease metadata into sealed vault without forcing reactivation.", source="migration")
        if "kornte.license" in self.env and hasattr(self.env["kornte.license"], "action_migrate_legacy_to_v3"):
            migrated["legacy_marketplace_migrated"] = self.env["kornte.license"].sudo().action_migrate_legacy_to_v3()
        return migrated

    def get_sanitized_license_snapshot(self) -> dict:
        """Return complete UI/export-safe license summary (all 15 dashboard indicators, ZERO secrets)."""
        rec = self._get_or_create_singleton()
        usage = rec.compute_weighted_user_consumption()
        binding = rec.get_local_installation_binding()
        trial_info = {"active": rec.is_trial_active, "duration_days": TRIAL_DURATION_DAYS, "expires_at": fields.Datetime.to_string(rec.trial_expires_at) if rec.trial_expires_at else None}
        if "kornte.runtime.trial" in self.env and not rec.vault_sealed:
            tr = self.env["kornte.runtime.trial"].sudo().search([], limit=1)
            if tr and getattr(tr, "state", None) == "active":
                trial_info["active"] = True
                trial_info["expires_at"] = fields.Datetime.to_string(tr.expires_at) if getattr(tr, "expires_at", False) else None
        return {
            "status_code": rec.display_status,
            "status_label": rec.display_status_label,
            "next_step": rec.display_status_next_step,
            "vault_sealed": bool(rec.vault_sealed),
            "has_deactivation_proof": bool(rec.sudo().last_deactivation_proof),
            "vault_location": binding["vault_masked"],
            "vault_envelope_sha256": rec.vault_envelope_sha256 or None,
            "marketplace_installed": bool(rec.marketplace_installed),
            "installation_id": binding["installation_id"],
            "instance_pubkey_thumbprint": binding["instance_pubkey_thumbprint"],
            "license_id": rec.active_license_uuid or None,
            "license_key_masked": rec.license_key_masked or None,
            "license_version": rec.active_license_version or 0,
            "organization_name": rec.organization_name or self.env.company.name,
            "product_id": rec.product_identifier or "kornte.erp",
            "edition": rec.licensed_edition or "open_source",
            "license_type": rec.license_type,
            "billing_model": rec.billing_model or "none",
            "is_perpetual": bool(rec.is_perpetual),
            "starter_quantity": rec.starter_quantity or 0,
            "supported_starter_quantities": list(STARTER_USER_QUANTITIES),
            "user_limits": {
                "total_users": rec.licensed_total_users,
                "concurrent_users": rec.licensed_concurrent_users,
                "portal_users": rec.licensed_portal_users,
            },
            "user_consumption": usage,
            "over_seat_limit": bool(rec.over_seat_limit),
            "installation_allowance": {
                "max_installations": rec.max_installations,
                "active_installations": rec.active_installations_count,
                "is_agency": bool(rec.is_agency_license),
                "non_prod_slots": rec.non_prod_slots,
            },
            "trial": trial_info,
            "start_date": fields.Datetime.to_string(rec.license_start_at) if rec.license_start_at else None,
            "expires_at": None if rec.is_perpetual else (fields.Datetime.to_string(rec.lease_expires_at) if rec.lease_expires_at else None),
            "update_entitlement": {
                "eligible": bool(rec.updates_eligible),
                "expires_at": fields.Datetime.to_string(rec.updates_expires_at) if rec.updates_expires_at else None,
                "security_updates_until": fields.Datetime.to_string(rec.security_updates_until) if rec.security_updates_until else None,
                "note": rec.available_updates_note,
            },
            "support_entitlement": {
                "eligible": bool(rec.support_eligible),
                "tier": rec.support_tier or "none",
                "expires_at": fields.Datetime.to_string(rec.support_expires_at) if rec.support_expires_at else None,
            },
            "verification": {
                "last_validated_at": fields.Datetime.to_string(rec.last_validated_at) if rec.last_validated_at else None,
                "next_verification_at": fields.Datetime.to_string(rec.next_verification_at) if rec.next_verification_at else None,
                "offline_recheck_days": rec.offline_recheck_days or OFFLINE_RECHECK_DAYS,
                "authority_reachable": bool(rec.authority_reachable),
                "clone_conflict_detected": bool(rec.clone_conflict_detected),
            },
            "issuing_authority": {
                "name": rec.issuing_authority_name or "ULTRA-LICENSE",
                "url": rec.issuing_authority_url or "https://ultrademark.com",
                "purchase_channel": rec.purchase_channel or None,
                "channel_url": rec.purchase_channel_url or None,
                "source_order_ref": rec.source_order_ref or None,
            },
            "purchase_channels": COMMERCIAL_CHANNELS,
            "warnings": [w for w in (rec.license_warnings or "").splitlines() if w.strip()],
            "licensed_applications": [
                {
                    "app_code": q.app_code,
                    "app_name": q.app_name,
                    "entitlement_id": q.entitlement_id,
                    "is_enabled": q.is_enabled,
                    "is_installed": q.is_installed,
                    "ownership": q.ownership,
                    "max_app_users": q.max_app_users,
                    "assigned_users": q.assigned_user_count,
                    "over_capacity": q.over_capacity,
                    "update_until": fields.Datetime.to_string(q.update_until) if q.update_until else None,
                }
                for q in rec.app_quota_ids
            ],
            "history": [
                {
                    "id": h.id,
                    "event_type": h.event_type,
                    "source": h.source,
                    "license_version": h.license_version,
                    "summary": h.summary,
                    "purchase_channel": h.purchase_channel,
                    "date": fields.Datetime.to_string(h.create_date) if h.create_date else None,
                }
                for h in rec.history_ids[:25]
            ],
        }

    # Backend button wrappers (return proper Kornte UI actions)
    @api.model
    def action_open_local_license_singleton(self):
        rec = self._get_or_create_singleton()
        return {
            "type": "ir.actions.act_window",
            "name": _("Runtime License"),
            "res_model": "kornte.local.license",
            "res_id": rec.id,
            "view_mode": "form",
            "views": [(self.env.ref("kornte_license.view_kornte_local_license_form").id, "form")],
            "target": "current",
        }

    def action_ui_check_renewal(self):
        self.ensure_one()
        res = self.action_check_renewal()
        ok = res.get("claims_verified") or res.get("status") in ("active", "expiring_soon")
        notif_type = "success" if ok else ("warning" if res.get("status") in ("pending_activation", "connection_unavailable") else "danger")
        msg = res.get("message") or res.get("error") or _("Current status: %s", res.get("label") or res.get("status"))
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Licence Status: %s", res.get("label") or res.get("status")),
                "message": str(msg)[:300],
                "type": notif_type,
                "sticky": not ok,
                "next": {"type": "ir.actions.client", "tag": "reload"},
            },
        }

    def action_ui_sync_entitlements(self):
        self.ensure_one()
        res = self.action_sync_entitlements_online()
        ok = bool(res.get("ok"))
        mode = res.get("mode") or ""
        notif_type = "success" if (ok and mode != "offline_fallback") else ("warning" if ok else "danger")
        msg = res.get("message") or (
            _("Entitlements updated from authority.") if mode == "online_updated"
            else _("Synchronization result: %s", res.get("state") or mode or "completed")
        )
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Entitlement Sync"),
                "message": str(msg)[:300],
                "type": notif_type,
                "sticky": notif_type != "success",
                "next": {"type": "ir.actions.client", "tag": "reload"},
            },
        }

    def action_ui_deactivate_installation(self):
        self.ensure_one()
        res = self.action_deactivate_installation(reason="Authorized transfer from backend UI", source="backend")
        return {
            "type": "ir.actions.act_url",
            "url": "/my/license-activation/deactivation-proof",
            "target": "self",
        }

    def action_ui_migrate_legacy_license(self):
        self.ensure_one()
        res = self.action_migrate_legacy_license()
        msg = _("Legacy migration check completed. Local vault backed up: %s | Legacy marketplace rows migrated: %s",
                _("Yes") if res.get("local_updated") else _("No"), res.get("legacy_marketplace_migrated", 0))
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Legacy License Migration"),
                "message": msg,
                "type": "info",
                "sticky": False,
                "next": {"type": "ir.actions.client", "tag": "reload"},
            },
        }

    def action_download_deactivation_proof(self):
        return {"type": "ir.actions.act_url", "url": "/my/license-activation/deactivation-proof", "target": "self"}

    def action_open_file_import_wizard(self):
        return {
            "type": "ir.actions.act_window",
            "name": _("Import Activation File (.klic)"),
            "res_model": "kornte.license.file.import.wizard",
            "view_mode": "form",
            "target": "new",
        }

    def action_download_license_info(self):
        return {"type": "ir.actions.act_url", "url": "/my/license-activation/export-info", "target": "self"}

    def action_download_installation_request(self):
        return {"type": "ir.actions.act_url", "url": "/my/license-activation/installation-request", "target": "self"}

    def action_open_frontend_portal(self):
        """Open the activation UI as an in-app modal popup instead of leaving to a new browser page."""
        return {
            "type": "ir.actions.act_window",
            "name": _("Activate Kornte Licence"),
            "res_model": "kornte.license.activation.wizard",
            "view_mode": "form",
            "target": "new",
        }

    @api.model
    def save_trusted_public_jwks(self, raw_input: str | dict) -> dict:
        """Validate & merge verify-only Ed25519 public key(s) into kornte_engine.trusted_jwks_json.
        Strictly refuses any private key material ('d' JWK parameter)."""
        if isinstance(raw_input, dict):
            doc = raw_input
            raw_str = json.dumps(doc)
        else:
            raw_str = (raw_input or "").strip()
            if not raw_str:
                return {"ok": False, "error_code": "EMPTY_KEY", "message": "Paste verify-only JWKS JSON or an Ed25519 public key first."}
            doc = None

        parsed_keys = []
        if doc is not None or raw_str.startswith("{"):
            try:
                if doc is None:
                    doc = json.loads(raw_str)
            except Exception as exc:
                return {"ok": False, "error_code": "INVALID_JSON", "message": f"Invalid JWKS JSON: {exc}"}
            if not isinstance(doc, dict) or "d" in doc:
                return {"ok": False, "error_code": "PRIVATE_KEY_REJECTED", "message": "Private keys ('d') are strictly forbidden in Kornte ERP. Provide verify-only public JWKS only."}
            entries = doc.get("keys") if isinstance(doc.get("keys"), list) else ([doc] if doc.get("x") else [])
            for k in entries:
                if not isinstance(k, dict):
                    continue
                if "d" in k:
                    return {"ok": False, "error_code": "PRIVATE_KEY_REJECTED", "message": "Private keys ('d') are strictly forbidden in Kornte ERP."}
                if k.get("kty") != "OKP" or k.get("crv") != "Ed25519" or not k.get("x"):
                    continue
                x_val = str(k["x"]).strip()
                try:
                    raw_x = base64.urlsafe_b64decode(x_val + "=" * (-len(x_val) % 4))
                    if len(raw_x) != 32:
                        continue
                except Exception:
                    continue
                kid_val = str(k.get("kid") or "ud-pinned-1").strip()
                parsed_keys.append({
                    "kty": "OKP", "crv": "Ed25519", "use": "sig", "alg": "EdDSA",
                    "kid": kid_val, "x": x_val.rstrip("="),
                })
        elif ":" in raw_str and len(raw_str.split(":", 1)[0]) < 80:
            kid_part, x_part = [p.strip() for p in raw_str.split(":", 1)]
            try:
                raw_x = base64.urlsafe_b64decode(x_part + "=" * (-len(x_part) % 4))
                if len(raw_x) != 32:
                    return {"ok": False, "error_code": "INVALID_KEY", "message": "Ed25519 public key must decode to exactly 32 bytes."}
            except Exception as exc:
                return {"ok": False, "error_code": "INVALID_KEY", "message": f"Invalid base64url public key: {exc}"}
            parsed_keys.append({
                "kty": "OKP", "crv": "Ed25519", "use": "sig", "alg": "EdDSA",
                "kid": kid_part or "ud-pinned-1", "x": x_part.rstrip("="),
            })
        else:
            try:
                raw_x = base64.urlsafe_b64decode(raw_str + "=" * (-len(raw_str) % 4))
                if len(raw_x) != 32:
                    return {"ok": False, "error_code": "INVALID_KEY", "message": "Paste a valid JWKS JSON object, 'kid:base64url', or 32-byte base64url Ed25519 public key."}
            except Exception as exc:
                return {"ok": False, "error_code": "INVALID_KEY", "message": f"Unrecognized public key format: {exc}"}
            parsed_keys.append({
                "kty": "OKP", "crv": "Ed25519", "use": "sig", "alg": "EdDSA",
                "kid": "ud-pinned-1", "x": raw_str.rstrip("="),
            })

        if not parsed_keys:
            return {"ok": False, "error_code": "NO_ED25519_KEYS", "message": "No valid verify-only Ed25519 (OKP) public keys were found in the supplied JWKS."}

        ICP = self.env["ir.config_parameter"].sudo()
        existing_map = {}
        cur_raw = (ICP.get_param("kornte_engine.trusted_jwks_json") or "").strip()
        if cur_raw:
            try:
                cur_doc = json.loads(cur_raw)
                for ek in (cur_doc.get("keys") or []):
                    if isinstance(ek, dict) and "d" not in ek and ek.get("kid") and ek.get("x"):
                        existing_map[str(ek["kid"])] = ek
            except Exception:
                pass
        added_kids = []
        for pk in parsed_keys:
            existing_map[pk["kid"]] = pk
            added_kids.append(pk["kid"])
        merged = {"keys": list(existing_map.values())}
        ICP.set_param("kornte_engine.trusted_jwks_json", json.dumps(merged))
        rec = self.sudo().search([], limit=1)
        if rec:
            rec._record_history(
                "jwks_updated",
                f"Configured verify-only Ed25519 public verification key(s): {', '.join(added_kids)}.",
                source="admin_jwks",
                details={"kids": added_kids},
            )
        return {
            "ok": True,
            "added_kids": added_kids,
            "kids": list(existing_map.keys()),
            "message": f"Saved {len(added_kids)} verify-only public key(s): {', '.join(added_kids)}. You can now re-upload and verify your .klic file.",
        }

    @api.model
    def fetch_trusted_jwks_from_authority(self, authority_url: str = "") -> dict:
        """Fetch verify-only public JWKS from the approved Ultra-License authority (/jwks)."""
        if authority_url:
            clean_url = authority_url.strip().rstrip("/")
            if clean_url.endswith("/jwks"):
                clean_url = clean_url[:-5]
            self.env["ir.config_parameter"].sudo().set_param("kornte_engine.central_authority_url", clean_url)
        alloc = self.env["kornte.instance.allocation"].sudo()
        resolved_url = alloc._resolve_central_authority_url()[0]
        resp = alloc._central_authority_request("GET", "/jwks", None, timeout=12)
        if resp.get("_network_error"):
            err_kind = resp.get("_error_kind") or "CONNECTION_ERROR"
            raw_msg = (resp.get("message") or "").strip()
            return {
                "ok": False,
                "error_code": err_kind,
                "authority_url": f"{resolved_url}/jwks",
                "message": f"Could not fetch public JWKS from {resolved_url}/jwks [{err_kind}]: {raw_msg}. You can paste the JWKS JSON manually below for offline setup.",
            }
        if not isinstance(resp, dict) or not isinstance(resp.get("keys"), list):
            http_st = resp.get("http_status")
            detail = resp.get("message") or f"HTTP {http_st or 'response'} did not contain a JWKS 'keys' array."
            return {
                "ok": False,
                "error_code": "INVALID_JWKS_RESPONSE",
                "authority_url": f"{resolved_url}/jwks",
                "message": f"Authority at {resolved_url}/jwks did not return valid JWKS JSON ({detail}).",
            }
        saved = self.save_trusted_public_jwks(resp)
        saved["authority_url"] = f"{resolved_url}/jwks"
        return saved

    def action_open_ultrademark_store(self):
        return {"type": "ir.actions.act_url", "url": "https://kornte.ultrademark.com/apps", "target": "new"}

    def action_open_kornte_marketplace_store(self):
        return {"type": "ir.actions.act_url", "url": "https://kornte.ultrademark.com/apps", "target": "new"}


class KornteLicenseFileImportWizard(models.TransientModel):
    """Lightweight backend wizard to preview & import a signed ``.klic`` activation file."""

    _name = "kornte.license.file.import.wizard"
    _description = "Import Signed Kornte Activation File (.klic)"

    activation_file = fields.Binary(string="Activation File (.klic)", required=True, attachment=False)
    filename = fields.Char(string="Filename")
    actor_note = fields.Char(string="Audit Note", help="Optional audit note, e.g. Q4 Starter 50-user upgrade.")
    preview_state = fields.Selection([("draft", "Upload"), ("valid", "Verified — Ready"), ("invalid", "Validation Error")], default="draft", readonly=True)
    preview_message = fields.Text(string="Validation Summary", readonly=True)

    def _decode_uploaded_bytes(self) -> bytes:
        self.ensure_one()
        if not self.activation_file:
            raise UserError(_("Please select a signed .klic activation file first."))
        try:
            raw = base64.b64decode(self.activation_file)
        except Exception as exc:
            raise UserError(_("Could not decode the uploaded activation file: %s", exc)) from exc
        if not raw:
            raise UserError(_("The uploaded activation file is empty."))
        return raw

    def action_validate_preview(self):
        self.ensure_one()
        raw = self._decode_uploaded_bytes()
        res = self.env["kornte.local.license"].validate_activation_file_bytes(raw)
        if res["valid"]:
            s = res["summary"]
            lines = [
                f"STATUS: VERIFIED ({res.get('action_kind', 'activation')})",
                f"License ID: {s.get('license_id')} (v{s.get('license_version')})",
                f"Organization: {s.get('organization_name')}",
                f"Type / Billing: {s.get('license_type')} / {'PERPETUAL (no expiry)' if s.get('is_perpetual') else s.get('billing_model')}",
                f"Users: {s.get('total_users')} (Starter Qty: {s.get('starter_quantity') or 'Custom'})",
                f"Installations: {s.get('max_installations')} ({'Agency Multi-Site' if s.get('is_agency') else 'Single/Bound'})",
                f"Applications ({s.get('licensed_app_count')}): {', '.join(s.get('licensed_applications') or [])}",
                f"Updates Until: {s.get('update_until') or 'N/A'} | Support Until: {s.get('support_until') or 'N/A'}",
                f"Purchase Channel: {s.get('purchase_channel')} ({s.get('channel_url')})",
            ]
            if res.get("warnings"):
                lines.append("WARNINGS:\n - " + "\n - ".join(res["warnings"]))
            self.write({"preview_state": "valid", "preview_message": "\n".join(lines)})
        else:
            self.write({"preview_state": "invalid", "preview_message": f"[{res['error_code']}] {res['message']}"})
        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "new",
        }

    def action_confirm_import(self):
        self.ensure_one()
        raw = self._decode_uploaded_bytes()
        res = self.env["kornte.local.license"].import_activation_file_bytes(
            raw, source="backend", actor_note=self.actor_note or "",
        )
        if not res.get("valid"):
            raise UserError(_("[%s] %s", res.get("error_code"), res.get("message")))
        s = res.get("summary") or {}
        warns = res.get("warnings") or []
        msg = _("License %s (v%s) verified and sealed into host vault.", s.get("license_id") or "", s.get("license_version") or 1)
        if warns:
            msg += " " + _("Note: %s", "; ".join(warns[:2]))
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Activation Complete"),
                "message": msg,
                "type": "success" if not warns else "warning",
                "sticky": bool(warns),
                "next": {"type": "ir.actions.client", "tag": "reload"},
            },
        }
