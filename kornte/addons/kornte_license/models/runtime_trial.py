# -*- coding: utf-8 -*-
# SPDX-License-Identifier: LicenseRef-KPL-1
"""14-Day Anti-Reset Premium Trial Ledger, Trial Rules, Concurrent Sessions & Enforcement Audit (kornte_engine).

SECURITY INVARIANTS:
- Every eligible customer/organization receives a **14-day free trial** (configurable
  per application, bundle, or subscription via ``kornte.runtime.trial.rule``).
- Reinstalling a premium application, clearing caches, replacing the installation
  directory, changing public IP, or creating a fresh database on the same host NEVER
  resets a trial because state is anchored to ``(db_uuid, host_fingerprint,
  installation_id, app_technical_name)`` across PostgreSQL, tamper-evident host
  ledger file, and central ``kornte.license.trial.registry``.
- Shared public IP addresses (NAT, VPN, corporate office, cloud hosting) NEVER
  automatically block legitimate organizations from obtaining their own trial.
- Exceptional trial extensions require an authorized system administrator action with
  mandatory explanation and append-only audit trail.
- No private signing keys are ever embedded in ``kornte_engine``.
"""

from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import logging
import os
import platform
import socket
import stat
import tempfile
import time
import urllib.error
import urllib.request

from kornte import api, fields, models, _
from kornte.exceptions import AccessError, UserError, ValidationError
from kornte.tools import config as kornte_config

from ..services.device_fingerprint import (
    build_hardware_identity_bundle,
    collect_local_device_attributes,
    compute_device_fingerprint,
    keyed_identifier_hash,
    mask_ip_address,
    match_hardware_identity,
)
from .installation_identity import check_trial_registration_rate_limit

_logger = logging.getLogger(__name__)

DEFAULT_TRIAL_DAYS = 14
MAX_TRIAL_EXTENSION_DAYS = 90
DEFAULT_SESSION_TTL_MINUTES = 30
MAX_CLOCK_BACKSTEP_SECONDS = 300


def _host_anchor_path():
    """Return path to the append-only host trial ledger outside any single app directory."""
    custom = (os.environ.get("KORNTE_TRIAL_STATE_FILE") or "").strip()
    if custom:
        return custom
    state_dir = (os.environ.get("KORNTE_TRIAL_STATE_DIR") or "").strip()
    if not state_dir:
        data_dir = kornte_config.get("data_dir") or tempfile.gettempdir()
        state_dir = os.path.join(data_dir, "kornte_engine_state")
    return os.path.join(state_dir, "trial_ledger.json")


def _utc_now():
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)


def _trial_hmac(db_uuid, host_fp, app_code, started_iso, expires_iso, duration_days):
    """Compute tamper-detection digest over immutable trial anchor attributes."""
    anchor_secret = hashlib.sha256(
        f"kornte-pro-engine-trial-anchor-v1|{db_uuid}|{host_fp}".encode("utf-8")
    ).digest()
    payload = f"{db_uuid}|{host_fp}|{app_code}|{started_iso}|{expires_iso}|{int(duration_days)}"
    return hmac.new(anchor_secret, payload.encode("utf-8"), hashlib.sha256).hexdigest()


def _read_host_ledger():
    path = _host_anchor_path()
    if not os.path.exists(path):
        return {"version": 2, "last_seen_ts": 0, "entries": {}}
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict) or not isinstance(data.get("entries"), dict):
            return {"version": 2, "last_seen_ts": 0, "entries": {}, "_corrupt": True}
        return data
    except Exception as exc:
        _logger.warning("Unable to read host trial ledger %s: %s", path, exc)
        return {"version": 2, "last_seen_ts": 0, "entries": {}, "_corrupt": True}


def _write_host_ledger(data):
    path = _host_anchor_path()
    try:
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, mode=0o700, exist_ok=True)
        tmp = f"{path}.tmp.{os.getpid()}"
        payload = {
            "version": 2,
            "last_seen_ts": int(data.get("last_seen_ts", 0)),
            "entries": data.get("entries", {}),
        }
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, sort_keys=True, separators=(",", ":"))
            fh.flush()
            os.fsync(fh.fileno())
        if os.name != "nt":
            try:
                os.chmod(tmp, stat.S_IRUSR | stat.S_IWUSR)
            except OSError:
                pass
        os.replace(tmp, path)
    except Exception as exc:
        _logger.debug("Host trial ledger write skipped (%s): %s", path, exc)


class KornteRuntimeTrialRule(models.Model):
    """Configurable 14-day trial eligibility rules for apps, bundles, and subscriptions."""

    _name = "kornte.runtime.trial.rule"
    _description = "Kornte Engine Trial Eligibility Rule"
    _order = "sequence asc, name asc"

    name = fields.Char(string="Rule Name", required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    scope = fields.Selection(
        [
            ("global", "Global Default"),
            ("application", "Individual Application"),
            ("bundle", "Application Bundle"),
            ("subscription", "Customer Subscription Tier"),
        ],
        string="Rule Scope",
        required=True,
        default="application",
        index=True,
    )
    app_technical_name = fields.Char(
        string="Application Technical Name",
        index=True,
        help="Required when scope is 'Individual Application'.",
    )
    bundle_app_codes = fields.Char(
        string="Bundle Module Codes (comma-separated)",
        help="Required when scope is 'Application Bundle'.",
    )
    subscription_tier = fields.Char(string="Subscription Tier Code")
    trial_eligible = fields.Boolean(string="Eligible for Free Trial", default=True)
    duration_days = fields.Integer(string="Trial Duration (Days)", default=DEFAULT_TRIAL_DAYS, required=True)
    allow_extension = fields.Boolean(string="Allow Admin Extension", default=True)
    max_extension_days = fields.Integer(string="Max Extension Days", default=30)
    flag_shared_signals = fields.Boolean(
        string="Flag Repeat Multi-Signal Matches for Review",
        default=True,
        help="Note: shared public IP alone is informational and never auto-blocks a trial.",
    )
    notes = fields.Text(string="Policy Notes")

    @api.constrains("duration_days", "max_extension_days")
    def _check_days(self):
        for rec in self:
            if rec.duration_days < 1 or rec.duration_days > 180:
                raise ValidationError(_("Trial duration must be between 1 and 180 days."))
            if rec.max_extension_days < 0 or rec.max_extension_days > 180:
                raise ValidationError(_("Maximum extension days must be between 0 and 180."))

    @api.model
    def resolve_rule_for(self, app_code):
        code = (app_code or "").strip()
        rule = self.sudo().search([
            ("active", "=", True),
            ("scope", "=", "application"),
            ("app_technical_name", "=", code),
        ], order="sequence asc, id asc", limit=1)
        if rule:
            return rule
        for brule in self.sudo().search([("active", "=", True), ("scope", "=", "bundle")], order="sequence asc, id asc"):
            codes = {c.strip() for c in (brule.bundle_app_codes or "").split(",") if c.strip()}
            if code in codes:
                return brule
        return self.sudo().search([("active", "=", True), ("scope", "=", "global")], order="sequence asc, id asc", limit=1)


class KornteRuntimeTrial(models.Model):
    """Immutable 14-day anti-reset trial record per premium application & installation."""

    _name = "kornte.runtime.trial"
    _description = "Kornte Kornte Engine 14-Day Anti-Reset Trial Record"
    _order = "started_at desc, id desc"
    _rec_name = "app_technical_name"

    app_technical_name = fields.Char(string="Application", required=True, readonly=True, index=True)
    db_uuid = fields.Char(string="Database UUID", required=True, readonly=True, index=True)
    host_fingerprint = fields.Char(string="Host Fingerprint", required=True, readonly=True, index=True)
    installation_id = fields.Many2one(
        "kornte.installation.identity",
        string="Installation Identity",
        readonly=True,
        ondelete="set null",
        index=True,
    )
    company_id = fields.Many2one(
        "res.company",
        string="Company / Organization",
        readonly=True,
        ondelete="set null",
        index=True,
        default=lambda self: self.env.company,
    )
    duration_days = fields.Integer(string="Trial Duration (Days)", required=True, default=DEFAULT_TRIAL_DAYS, readonly=True)
    started_at = fields.Datetime(string="First Activated (UTC)", required=True, readonly=True)
    expires_at = fields.Datetime(string="Trial Expires (UTC)", required=True, readonly=True, index=True)
    last_verified_at = fields.Datetime(string="Last Checked (UTC)", readonly=True)
    reinstall_count = fields.Integer(string="Reinstall / Reactivation Count", default=0, readonly=True)
    extension_days_used = fields.Integer(string="Admin Extension Days Used", default=0, readonly=True)
    last_extended_by_id = fields.Many2one("res.users", string="Last Extended By", readonly=True, ondelete="set null")
    extension_reason = fields.Char(string="Extension Justification", readonly=True)
    last_public_ip = fields.Char(string="Observed Public IP (Masked)", readonly=True)
    state = fields.Selection(
        [
            ("active", "Active (14-Day Trial)"),
            ("expired", "Expired — License Required"),
            ("converted", "Converted to Paid License"),
            ("pending_review", "Flagged for Policy Review"),
            ("revoked", "Revoked"),
            ("tampered", "Integrity Violation / Tampered"),
        ],
        required=True,
        default="active",
        readonly=True,
        index=True,
    )
    converted_license_ref = fields.Char(string="Converted License Ref", readonly=True)
    central_trial_ref = fields.Char(string="Central Authority Trial Ref", readonly=True, index=True)
    central_sync_state = fields.Selection(
        [
            ("local_only", "Local Anchor (Pending Central Sync)"),
            ("synced", "Verified by Central Authority"),
            ("denied_central", "Denied by Central Authority"),
        ],
        default="local_only",
        readonly=True,
    )
    integrity_digest = fields.Char(string="Integrity Digest (HMAC-SHA256)", required=True, readonly=True)
    days_remaining = fields.Integer(string="Days Remaining", compute="_compute_days_remaining")
    notes = fields.Char(string="Status Note", readonly=True)

    _trial_app_db_uniq = models.Constraint(
        "UNIQUE (app_technical_name, db_uuid)",
        "Only one 14-day trial may ever be recorded per application and database.",
    )

    def _compute_days_remaining(self):
        now = _utc_now()
        for rec in self:
            if rec.state != "active" or not rec.expires_at:
                rec.days_remaining = 0
            else:
                delta = (rec.expires_at - now).total_seconds()
                rec.days_remaining = max(0, int((delta + 86399) // 86400)) if delta > 0 else 0

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            raise AccessError(_("Trial records are server-managed and cannot be created manually."))
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.su:
            raise AccessError(_("Trial records are tamper-protected and cannot be modified manually."))
        immutable = {"app_technical_name", "db_uuid", "host_fingerprint", "started_at", "expires_at", "duration_days", "integrity_digest"}
        if immutable.intersection(vals) and not self.env.context.get("_kornte_trial_system_sync"):
            raise AccessError(_("Immutable trial start/expiry anchors cannot be reset or altered."))
        return super().write(vals)

    def unlink(self):
        if not self.env.context.get("_kornte_allow_test_purge"):
            raise AccessError(_("Trial records cannot be deleted; uninstalling an app does not reset its 14-day trial."))
        return super().unlink()

    @api.model
    def _current_db_uuid(self):
        return (self.env["ir.config_parameter"].sudo().get_param("database.uuid") or "local-db").strip()

    @api.model
    def _current_host_fingerprint(self):
        override = (os.environ.get("KORNTE_HOST_FINGERPRINT_OVERRIDE") or "").strip()
        if override:
            return hashlib.sha256(override.encode("utf-8")).hexdigest()[:32]
        try:
            attrs = collect_local_device_attributes(include_local_mac=False)
            fp = compute_device_fingerprint(attrs)
            if isinstance(fp, dict):
                return str(fp.get("fingerprint") or fp.get("hash") or "")[:64] or "host-default"
            return str(fp)[:64]
        except Exception:
            try:
                node = (platform.node() or socket.gethostname() or "unknown-host").strip()
            except Exception:
                node = "unknown-host"
            return hashlib.sha256(f"{node}|{self._current_db_uuid()}".encode("utf-8")).hexdigest()[:32]

    def _verify_integrity(self):
        """Return True iff the row's HMAC matches and the system clock has not been rolled back."""
        self.ensure_one()
        started_iso = fields.Datetime.to_string(self.started_at)
        expires_iso = fields.Datetime.to_string(self.expires_at)
        expected = _trial_hmac(
            self.db_uuid,
            self.host_fingerprint,
            self.app_technical_name,
            started_iso,
            expires_iso,
            self.duration_days,
        )
        if not hmac.compare_digest(expected, self.integrity_digest or ""):
            return False, "HMAC integrity mismatch (database record modified)"

        now_ts = int(time.time())
        if self.last_verified_at:
            last_ts = int(self.last_verified_at.replace(tzinfo=timezone.utc).timestamp())
            if now_ts + MAX_CLOCK_BACKSTEP_SECONDS < last_ts:
                return False, "Clock rollback detected against previous trial verification"

        ledger = _read_host_ledger()
        last_host_ts = int(ledger.get("last_seen_ts") or 0)
        if last_host_ts and now_ts + MAX_CLOCK_BACKSTEP_SECONDS < last_host_ts:
            return False, "Clock rollback detected against host trial ledger"

        key = f"{self.host_fingerprint}:{self.app_technical_name}"
        host_entry = ledger.get("entries", {}).get(key)
        if isinstance(host_entry, dict) and host_entry.get("expires_at"):
            host_exp = fields.Datetime.to_datetime(host_entry["expires_at"])
            # Allow authorized extensions recorded in both DB and ledger
            if host_exp and self.expires_at > host_exp + timedelta(seconds=60):
                return False, "Database trial expiry exceeds earliest recorded host anchor"

        return True, ""

    def _sync_with_central_authority(self, public_ip=None, mac_address=None):
        """Register or reconcile trial with central kornte_marketplace authority if available."""
        self.ensure_one()
        inst = self.installation_id.sudo() if self.installation_id else False
        if "kornte.license.trial.registry" in self.env:
            reg_model = self.env["kornte.license.trial.registry"].sudo()
            kwargs = {
                "app_technical_name": self.app_technical_name,
                "db_uuid": self.db_uuid,
                "host_fingerprint": self.host_fingerprint,
                "duration_days": self.duration_days,
            }
            if "installation_id" in reg_model._fields and inst:
                kwargs["installation_id"] = inst.installation_id
            if "public_ip_hash" in reg_model._fields and inst and inst.public_ip_hash:
                kwargs["public_ip_hash"] = inst.public_ip_hash
            elif "public_ip_hash" in reg_model._fields and public_ip:
                kwargs["public_ip_hash"] = keyed_identifier_hash(public_ip, purpose="public_ip")
            if "mac_hash" in reg_model._fields and inst and inst.mac_address_hash:
                kwargs["mac_hash"] = inst.mac_address_hash
            if "organization_key" in reg_model._fields and inst and inst.organization_key:
                kwargs["organization_key"] = inst.organization_key
            reg = reg_model.register_or_check_trial(**kwargs)
            vals = {
                "central_trial_ref": reg["trial_ref"],
                "central_sync_state": "synced" if reg["eligible"] else "denied_central",
            }
            if reg.get("expires_at") and reg["expires_at"] < self.expires_at:
                new_exp_iso = fields.Datetime.to_string(reg["expires_at"])
                new_start = reg.get("started_at") or self.started_at
                new_start_iso = fields.Datetime.to_string(new_start)
                vals.update({
                    "started_at": new_start,
                    "expires_at": reg["expires_at"],
                    "integrity_digest": _trial_hmac(
                        self.db_uuid, self.host_fingerprint, self.app_technical_name,
                        new_start_iso, new_exp_iso, self.duration_days,
                    ),
                })
            if reg.get("revoked"):
                vals["state"] = "revoked"
                vals["notes"] = "Revoked by central licensing authority"
            elif not reg["eligible"]:
                vals["state"] = "expired"
                vals["notes"] = reg.get("reason") or "Trial already consumed per central authority"
            self.sudo().with_context(_kornte_trial_system_sync=True).write(vals)
            return

        authority_url = (
            os.environ.get("KORNTE_LICENSING_AUTHORITY_URL")
            or self.env["ir.config_parameter"].sudo().get_param("kornte.license.remote_authority_url")
            or ""
        ).strip().rstrip("/")
        if not authority_url.startswith("https://"):
            return
        try:
            body = json.dumps({
                "app_technical_name": self.app_technical_name,
                "db_uuid": self.db_uuid,
                "host_fingerprint": self.host_fingerprint,
                "installation_id": inst.installation_id if inst else "",
                "organization_name": inst.organization_name if inst else "",
                "duration_days": self.duration_days,
            }).encode("utf-8")
            req = urllib.request.Request(
                f"{authority_url}/v1/trials/register",
                data=body,
                headers={"Content-Type": "application/json", "Accept": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=4) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            if isinstance(data, dict) and data.get("trial_ref"):
                vals = {
                    "central_trial_ref": data["trial_ref"],
                    "central_sync_state": "synced" if data.get("eligible") else "denied_central",
                }
                if not data.get("eligible"):
                    vals["state"] = "expired"
                    vals["notes"] = str(data.get("reason") or "Trial already consumed centrally")[:200]
                self.sudo().write(vals)
        except Exception as exc:
            _logger.debug("Remote trial sync skipped (offline): %s", exc)

    @api.model
    def start_or_get_trial(
        self,
        app_technical_name,
        duration_days=None,
        is_reinstall=False,
        public_ip=None,
        mac_address=None,
        organization_name=None,
        company_id=None,
    ):
        """Start the single 14-day trial for ``app_technical_name`` or return existing immutable anchor.

        Reinstalling a module, clearing caches, changing public IP, or deleting the
        PostgreSQL row / local installation ID NEVER grants a fresh 14-day window.
        """
        code = (app_technical_name or "").strip()
        if not code:
            raise ValidationError(_("Application technical name is required."))

        # Rate-limit trial registration requests (skip internal bulk module bootstrap)
        if not self.env.context.get("kornte_skip_rate_limit") and not self.env.su:
            rate_key = f"trial:{self._current_db_uuid()}:{public_ip or 'local'}"
            if not check_trial_registration_rate_limit(rate_key):
                raise AccessError(_("Too many trial registration attempts. Please retry shortly."))

        # Consult configurable trial rule
        rule = self.env["kornte.runtime.trial.rule"].sudo().resolve_rule_for(code)
        if rule and not rule.trial_eligible:
            raise AccessError(_("Application '%s' is not eligible for an automatic free trial per licensing policy.", code))
        effective_days = duration_days if duration_days is not None else (rule.duration_days if rule else DEFAULT_TRIAL_DAYS)
        duration = max(1, min(int(effective_days or DEFAULT_TRIAL_DAYS), 180))

        db_uuid = self._current_db_uuid()
        host_fp = self._current_host_fingerprint()
        now = _utc_now()
        now_ts = int(time.time())

        # Ensure persistent installation identity exists
        inst = False
        if "kornte.installation.identity" in self.env:
            try:
                inst = self.env["kornte.installation.identity"].sudo().register_or_sync_local_installation(
                    public_ip=public_ip,
                    mac_address=mac_address,
                    organization_name=organization_name,
                    company_id=company_id,
                )
            except Exception as exc:
                _logger.debug("Installation identity sync notice: %s", exc)

        existing = self.sudo().search([
            ("app_technical_name", "=", code),
            ("db_uuid", "=", db_uuid),
        ], limit=1)
        if existing:
            upd = {}
            if inst and not existing.installation_id:
                upd["installation_id"] = inst.id
            if public_ip:
                upd["last_public_ip"] = mask_ip_address(public_ip)
            if is_reinstall:
                upd["reinstall_count"] = existing.reinstall_count + 1
                upd["notes"] = f"Reinstall #{existing.reinstall_count + 1} preserved original {existing.duration_days}-day trial window (no reset)."
            if upd:
                existing.sudo().write(upd)
            existing._refresh_state()
            return existing

        # Check host anchor file (blocks fresh-DB / snapshot-restore / reinstall / format trial reset!)
        ledger = _read_host_ledger()
        host_key = f"{host_fp}:{code}"
        host_entry = ledger.get("entries", {}).get(host_key)
        hw_bundle = build_hardware_identity_bundle(include_local_mac=bool(mac_address))
        # Anti-format hardware match: if machine_id/OS/hostname changed after formatting, scan prior
        # entries for the same app using Tier-1 physical hardware anchors (motherboard/UUID/disks/CPU/TPM).
        if not host_entry and hw_bundle.get("component_digests"):
            for entry_key, entry in (ledger.get("entries") or {}).items():
                if not entry_key.endswith(f":{code}") or not isinstance(entry, dict):
                    continue
                prior_bundle = entry.get("hardware_bundle")
                if isinstance(prior_bundle, dict) and prior_bundle.get("component_digests"):
                    cmp = match_hardware_identity(hw_bundle, prior_bundle)
                    if cmp.get("block_fresh_trial"):
                        host_entry = entry
                        host_key = entry_key
                        break
        started_at = now
        expires_at = now + timedelta(days=duration)
        reinstalls = 0
        note = f"Initial {duration}-day premium evaluation started."
        if isinstance(host_entry, dict) and host_entry.get("started_at") and host_entry.get("expires_at"):
            prev_start = fields.Datetime.to_datetime(host_entry["started_at"])
            prev_exp = fields.Datetime.to_datetime(host_entry["expires_at"])
            if prev_start and prev_start < started_at:
                started_at = prev_start
            if prev_exp and prev_exp < expires_at:
                expires_at = prev_exp
            reinstalls = int(host_entry.get("reinstall_count", 0)) + 1
            note = "Restored original hardware/host trial anchor (format/reinstall/DB recreation cannot reset trial)."
            if inst:
                inst.sudo().write({
                    "reinstall_detections": inst.reinstall_detections + 1,
                    "suspicious_indicator": "multi_trial_attempt",
                    "suspicion_score": max(inst.suspicion_score, 75),
                })
                inst._log_event(
                    "trial_evaluated",
                    f"Restored prior trial anchor for '{code}' (reinstall/reset attempt #{reinstalls}).",
                    details={"app": code, "started_at": host_entry["started_at"], "expires_at": host_entry["expires_at"]},
                )

        started_iso = fields.Datetime.to_string(started_at)
        expires_iso = fields.Datetime.to_string(expires_at)
        digest = _trial_hmac(db_uuid, host_fp, code, started_iso, expires_iso, duration)
        init_state = "expired" if now > expires_at else "active"

        rec = self.sudo().create({
            "app_technical_name": code,
            "db_uuid": db_uuid,
            "host_fingerprint": host_fp,
            "installation_id": inst.id if inst else False,
            "company_id": int(company_id) if company_id else self.env.company.id,
            "duration_days": duration,
            "started_at": started_at,
            "expires_at": expires_at,
            "last_verified_at": now,
            "reinstall_count": reinstalls,
            "last_public_ip": mask_ip_address(public_ip) if public_ip else (inst.last_public_ip if inst else False),
            "state": init_state,
            "integrity_digest": digest,
            "notes": note,
        })

        ledger["last_seen_ts"] = max(int(ledger.get("last_seen_ts") or 0), now_ts)
        ledger.setdefault("entries", {})[host_key] = {
            "started_at": started_iso,
            "expires_at": expires_iso,
            "duration_days": duration,
            "db_uuid": db_uuid,
            "installation_id": inst.installation_id if inst else "",
            "reinstall_count": reinstalls,
            "hardware_anchor_hash": hw_bundle.get("hardware_anchor_hash", ""),
            "hardware_bundle": {
                "hardware_anchor_hash": hw_bundle.get("hardware_anchor_hash", ""),
                "component_digests": hw_bundle.get("component_digests", {}),
                "disk_digest_set": hw_bundle.get("disk_digest_set", []),
                "nic_digest_set": hw_bundle.get("nic_digest_set", []),
                "signal_quality": hw_bundle.get("signal_quality", "low"),
                "requires_server_anchor": hw_bundle.get("requires_server_anchor", True),
            },
        }
        _write_host_ledger(ledger)

        rec._sync_with_central_authority(public_ip=public_ip, mac_address=mac_address)
        rec._refresh_state()
        return rec

    def extend_trial(self, extra_days, reason):
        """Authorized administrative trial extension with HMAC re-anchoring & immutable audit."""
        self.ensure_one()
        if not (self.env.su or self.env.user.has_group("kornte_license.group_ultrademark_platform_admin")):
            raise AccessError(_("Only internal Ultrademark platform operators may extend a premium trial."))
        clean_reason = (reason or "").strip()
        if not clean_reason:
            raise ValidationError(_("A written administrative reason is required to extend a trial."))
        days = int(extra_days or 0)
        if days < 1 or days > MAX_TRIAL_EXTENSION_DAYS:
            raise ValidationError(_("Extension days must be between 1 and %d.", MAX_TRIAL_EXTENSION_DAYS))
        if self.state in ("converted", "revoked", "tampered"):
            raise UserError(_("Cannot extend a trial in state '%s'.", self.state))

        rule = self.env["kornte.runtime.trial.rule"].sudo().resolve_rule_for(self.app_technical_name)
        if rule and not rule.allow_extension:
            raise UserError(_("Trial policy '%s' prohibits extensions for %s.", rule.name, self.app_technical_name))
        if rule and (self.extension_days_used + days) > rule.max_extension_days:
            raise ValidationError(_(
                "Requested extension (+%(req)dd) exceeds policy cap of %(cap)dd (already used: %(used)dd).",
                req=days, cap=rule.max_extension_days, used=self.extension_days_used,
            ))

        now = _utc_now()
        old_exp = self.expires_at
        base_exp = max(self.expires_at or now, now)
        new_exp = base_exp + timedelta(days=days)
        new_dur = int(self.duration_days or DEFAULT_TRIAL_DAYS) + days
        started_iso = fields.Datetime.to_string(self.started_at)
        new_exp_iso = fields.Datetime.to_string(new_exp)
        new_digest = _trial_hmac(
            self.db_uuid, self.host_fingerprint, self.app_technical_name,
            started_iso, new_exp_iso, new_dur,
        )
        self.sudo().with_context(_kornte_trial_system_sync=True).write({
            "duration_days": new_dur,
            "expires_at": new_exp,
            "integrity_digest": new_digest,
            "state": "active",
            "extension_days_used": (self.extension_days_used or 0) + days,
            "last_extended_by_id": self.env.uid,
            "extension_reason": clean_reason[:240],
            "last_verified_at": now,
            "notes": f"Extended +{days}d until {new_exp_iso} UTC by {self.env.user.login}: {clean_reason[:120]}",
        })

        # Update host ledger so integrity check reflects authorized extension
        ledger = _read_host_ledger()
        host_key = f"{self.host_fingerprint}:{self.app_technical_name}"
        entry = ledger.setdefault("entries", {}).get(host_key, {})
        entry.update({
            "started_at": started_iso,
            "expires_at": new_exp_iso,
            "duration_days": new_dur,
            "db_uuid": self.db_uuid,
            "extension_days_used": self.extension_days_used,
        })
        ledger["entries"][host_key] = entry
        _write_host_ledger(ledger)

        # Mirror to central authority if unified
        if "kornte.license.trial.registry" in self.env and self.central_trial_ref:
            crec = self.env["kornte.license.trial.registry"].sudo().search(
                [("trial_ref", "=", self.central_trial_ref)], limit=1
            )
            if crec and hasattr(crec, "extend_trial"):
                crec.extend_trial(days, clean_reason)

        # Immutable audit logs
        self.env["kornte.runtime.enforcement.audit"].sudo().record(
            app_technical_name=self.app_technical_name,
            enforcement_point="workflow",
            outcome="trial",
            user_id=self.env.uid,
            reason=f"Authorized trial extension +{days}d ({old_exp} -> {new_exp}): {clean_reason[:120]}",
        )
        if "kornte.app.lifecycle.event" in self.env:
            self.env["kornte.app.lifecycle.event"].sudo().record_event(
                module_name=self.app_technical_name,
                action="activate",
                status="approved",
                reason=f"Trial extended +{days}d: {clean_reason}",
                details={"old_expires_at": str(old_exp), "new_expires_at": str(new_exp), "actor": self.env.user.login},
            )
        if self.installation_id:
            self.installation_id._log_event(
                "trial_extended",
                f"Trial for '{self.app_technical_name}' extended +{days}d until {new_exp_iso} UTC.",
                reason=clean_reason,
                details={"app": self.app_technical_name, "extra_days": days},
            )
        return new_exp

    @api.model
    def enforce_14_day_trial_policy(self):
        """Non-destructively migrate existing 14-day trials to 14-day windows keeping original started_at."""
        legacy = self.sudo().search([("duration_days", ">", DEFAULT_TRIAL_DAYS), ("state", "in", ("active", "expired"))])
        ledger = _read_host_ledger()
        now = _utc_now()
        migrated = 0
        for rec in legacy:
            new_exp = rec.started_at + timedelta(days=DEFAULT_TRIAL_DAYS)
            started_iso = fields.Datetime.to_string(rec.started_at)
            new_exp_iso = fields.Datetime.to_string(new_exp)
            digest = _trial_hmac(
                rec.db_uuid, rec.host_fingerprint, rec.app_technical_name,
                started_iso, new_exp_iso, DEFAULT_TRIAL_DAYS,
            )
            new_state = "active" if now <= new_exp else "expired"
            rec.sudo().with_context(_kornte_trial_system_sync=True).write({
                "duration_days": DEFAULT_TRIAL_DAYS,
                "expires_at": new_exp,
                "integrity_digest": digest,
                "state": new_state,
                "notes": "Normalized from legacy 30-day to 14-day policy (original start date preserved).",
            })
            host_key = f"{rec.host_fingerprint}:{rec.app_technical_name}"
            ledger.setdefault("entries", {})[host_key] = {
                "started_at": started_iso,
                "expires_at": new_exp_iso,
                "duration_days": DEFAULT_TRIAL_DAYS,
                "db_uuid": rec.db_uuid,
                "reinstall_count": rec.reinstall_count,
            }
            migrated += 1
        if migrated:
            _write_host_ledger(ledger)
        # Also link all trials to local installation identity if missing
        if "kornte.installation.identity" in self.env:
            inst = self.env["kornte.installation.identity"].sudo().register_or_sync_local_installation()
            unlinked = self.sudo().search([("installation_id", "=", False), ("db_uuid", "=", self._current_db_uuid())])
            if unlinked:
                unlinked.sudo().write({"installation_id": inst.id})
        return migrated

    def action_open_extend_wizard(self):
        self.ensure_one()
        if not self.env.user.has_group("base.group_system"):
            raise AccessError(_("Only system administrators may extend trials."))
        return {
            "type": "ir.actions.act_window",
            "name": _("Extend 14-Day Trial"),
            "res_model": "kornte.runtime.trial.extend.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_trial_id": self.id},
        }

    def _refresh_state(self):
        self.ensure_one()
        if self.state in ("converted", "revoked"):
            return self.state
        now = _utc_now()
        ok, err = self._verify_integrity()
        if not ok:
            self.sudo().write({"state": "tampered", "notes": err[:220]})
            if self.installation_id and "clock rollback" in err.lower():
                self.installation_id.sudo().write({"suspicious_indicator": "clock_rollback", "state": "flagged"})
            return "tampered"
        if now > self.expires_at:
            if self.state != "expired":
                self.sudo().write({
                    "state": "expired",
                    "last_verified_at": now,
                    "notes": f"{self.duration_days}-day trial expired. Valid signed license from Ultra Licensing (ultrademark.com) required. Customer data preserved.",
                })
            return "expired"
        self.sudo().write({"last_verified_at": now})
        ledger = _read_host_ledger()
        now_ts = int(time.time())
        if now_ts > int(ledger.get("last_seen_ts") or 0):
            ledger["last_seen_ts"] = now_ts
            _write_host_ledger(ledger)
        return self.state

    @api.model
    def is_trial_active(self, app_technical_name):
        """Return True ONLY when an authentic, unexpired trial exists for ``app_technical_name``."""
        code = (app_technical_name or "").strip()
        if not code:
            return False
        rec = self.sudo().search([
            ("app_technical_name", "=", code),
            ("db_uuid", "=", self._current_db_uuid()),
        ], limit=1)
        if not rec:
            return False
        return rec._refresh_state() == "active"

    @api.model
    def mark_converted(self, app_technical_name, license_ref):
        code = (app_technical_name or "").strip()
        rec = self.sudo().search([
            ("app_technical_name", "=", code),
            ("db_uuid", "=", self._current_db_uuid()),
        ], limit=1)
        if rec and rec.state in ("active", "expired", "pending_review"):
            rec.sudo().write({
                "state": "converted",
                "converted_license_ref": str(license_ref or "")[:120],
                "notes": f"Converted to active license {license_ref}.",
            })
        return rec


class KornteRuntimeTrialExtendWizard(models.TransientModel):
    """Audited wizard for granting an exceptional administrative trial extension."""

    _name = "kornte.runtime.trial.extend.wizard"
    _description = "Extend Premium Application Trial"

    trial_id = fields.Many2one("kornte.runtime.trial", string="Trial Record", required=True, readonly=True)
    app_technical_name = fields.Char(related="trial_id.app_technical_name", readonly=True)
    current_expires_at = fields.Datetime(related="trial_id.expires_at", string="Current Expiry (UTC)", readonly=True)
    extra_days = fields.Integer(string="Additional Days", default=15, required=True)
    reason = fields.Text(string="Administrative Justification", required=True)

    def action_extend(self):
        self.ensure_one()
        new_exp = self.trial_id.extend_trial(self.extra_days, self.reason)
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Trial Extended"),
                "message": _("%(app)s trial extended by %(d)d day(s) until %(exp)s UTC.",
                             app=self.app_technical_name, d=self.extra_days, exp=new_exp),
                "type": "success",
                "next": {"type": "ir.actions.act_window_close"},
            },
        }


class KornteRuntimeSession(models.Model):
    """Server-side concurrent active user session tracker enforcing ``max_concurrent_users``."""

    _name = "kornte.runtime.session"
    _description = "Kornte Kornte Engine Active Concurrent Session"
    _order = "last_seen_at desc, id desc"

    user_id = fields.Many2one("res.users", required=True, index=True, ondelete="cascade")
    app_code = fields.Char(string="Application / Scope", required=True, default="_global", index=True)
    session_hash = fields.Char(string="Session SHA-256 Hash", required=True, index=True)
    started_at = fields.Datetime(required=True, default=lambda self: _utc_now())
    last_seen_at = fields.Datetime(required=True, default=lambda self: _utc_now(), index=True)
    expires_at = fields.Datetime(required=True, index=True)
    is_active = fields.Boolean(default=True, index=True)

    _session_hash_app_uniq = models.Constraint(
        "UNIQUE (session_hash, app_code)",
        "Session hash must be unique per application scope.",
    )

    @staticmethod
    def _hash_token(raw_sid):
        return hashlib.sha256(str(raw_sid).encode("utf-8")).hexdigest()

    @api.model
    def _prune_expired(self):
        now = _utc_now()
        expired = self.sudo().search([("is_active", "=", True), ("expires_at", "<=", now)])
        if expired:
            expired.write({"is_active": False})

    @api.model
    def acquire_session(self, user_id, raw_session_id, app_code="_global", max_concurrent=0, ttl_minutes=DEFAULT_SESSION_TTL_MINUTES):
        scope = (app_code or "_global").strip()
        shash = self._hash_token(raw_session_id)
        now = _utc_now()
        exp = now + timedelta(minutes=max(1, int(ttl_minutes or DEFAULT_SESSION_TTL_MINUTES)))

        self.env.cr.execute("SELECT pg_advisory_xact_lock(%s)", (1263682139,))
        self._prune_expired()

        existing = self.sudo().search([
            ("session_hash", "=", shash),
            ("app_code", "=", scope),
        ], limit=1)
        if existing and existing.is_active:
            existing.write({"last_seen_at": now, "expires_at": exp})
            return existing

        limit_val = int(max_concurrent or 0)
        if limit_val > 0:
            active_count = self.sudo().search_count([
                ("app_code", "=", scope),
                ("is_active", "=", True),
                ("expires_at", ">", now),
            ])
            if active_count >= limit_val:
                self.env["kornte.runtime.enforcement.audit"].sudo().record(
                    app_technical_name=scope,
                    enforcement_point="session",
                    outcome="denied",
                    user_id=user_id,
                    reason=f"Concurrent user session limit reached ({active_count}/{limit_val}).",
                )
                raise AccessError(_(
                    "Concurrent session limit reached for '%(app)s' (%(cur)d/%(cap)d active sessions). "
                    "Close an existing session or expand your license at https://kornte.ultrademark.com/account/licenses.",
                    app=scope, cur=active_count, cap=limit_val,
                ))

        if existing:
            existing.write({
                "user_id": user_id,
                "started_at": now,
                "last_seen_at": now,
                "expires_at": exp,
                "is_active": True,
            })
            return existing
        return self.sudo().create({
            "user_id": user_id,
            "app_code": scope,
            "session_hash": shash,
            "started_at": now,
            "last_seen_at": now,
            "expires_at": exp,
            "is_active": True,
        })

    @api.model
    def release_session(self, raw_session_id, app_code=None):
        shash = self._hash_token(raw_session_id)
        dom = [("session_hash", "=", shash), ("is_active", "=", True)]
        if app_code:
            dom.append(("app_code", "=", app_code))
        recs = self.sudo().search(dom)
        if recs:
            recs.write({"is_active": False})
        return len(recs)


class KornteRuntimeEnforcementAudit(models.Model):
    """Immutable append-only audit log for server-side premium entitlement checks."""

    _name = "kornte.runtime.enforcement.audit"
    _description = "Kornte Kornte Engine Enforcement Audit Log"
    _order = "id desc"

    app_technical_name = fields.Char(required=True, readonly=True, index=True)
    enforcement_point = fields.Selection(
        [
            ("install", "Module Installation"),
            ("init", "Module Initialization"),
            ("model_write", "Model CRUD Mutation"),
            ("method", "Backend Method"),
            ("rpc", "HTTP / RPC Endpoint"),
            ("feature", "Premium Feature"),
            ("seat", "Named User Seat Allocation"),
            ("session", "Concurrent User Session"),
            ("cron", "Scheduled Task / Cron"),
            ("workflow", "Critical Workflow"),
        ],
        required=True,
        readonly=True,
        index=True,
    )
    outcome = fields.Selection(
        [
            ("allowed", "Allowed"),
            ("trial", "Allowed (14-Day Trial)"),
            ("grace", "Allowed (Offline Grace)"),
            ("denied", "Denied"),
        ],
        required=True,
        readonly=True,
        index=True,
    )
    user_id = fields.Many2one("res.users", readonly=True)
    reason = fields.Char(readonly=True)
    create_date = fields.Datetime(readonly=True)

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            raise AccessError(_("Enforcement audit entries are server-managed."))
        return super().create(vals_list)

    def write(self, vals):
        raise AccessError(_("Enforcement audit records are immutable."))

    def unlink(self):
        raise AccessError(_("Enforcement audit records cannot be deleted."))

    @api.model
    def record(self, app_technical_name, enforcement_point, outcome, reason="", user_id=None):
        return self.sudo().create({
            "app_technical_name": (app_technical_name or "_unknown")[:128],
            "enforcement_point": enforcement_point,
            "outcome": outcome,
            "user_id": user_id or self.env.uid,
            "reason": str(reason or "")[:255],
        })
