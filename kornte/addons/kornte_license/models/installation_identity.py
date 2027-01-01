# -*- coding: utf-8 -*-
# SPDX-License-Identifier: LicenseRef-KPL-1
"""Persistent Device & Installation Identity Registry (kornte_engine v2.2.0).

Maintains a privacy-conscious, cryptographically protected registry of Kornte
installations, associated devices, public IP history, and optional agent-supplied
MAC hashes so trial history survives app/platform reinstallations, directory
replacements, cache clearing, and IP changes — without ever auto-blocking
legitimate customers sharing corporate NAT/VPN public IPs.

Privacy & Data Protection (Kenya DPA 2019):
- Raw machine IDs and MAC addresses are NEVER stored in PostgreSQL; only keyed
  HMAC-SHA256 digests are persisted.
- MAC addresses are optional and NEVER assumed over routed internet connections.
- Distinguishes organization-owned infrastructure from personal devices.
- Supports authorized inspection, correction, revocation, and retention schedules.
- Every administrative action is written into an immutable hash-chained event log.
"""

from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import logging
import os
import secrets
import stat
import tempfile
import threading
import time
import uuid

from kornte import api, fields, models, _
from kornte.exceptions import AccessError, UserError, ValidationError
from kornte.tools import config as kornte_config

from ..services.device_fingerprint import (
    collect_local_device_attributes,
    compute_device_fingerprint,
    correlate_device_signals,
    keyed_identifier_hash,
    mask_ip_address,
    normalize_mac_address,
)

_logger = logging.getLogger(__name__)

PRIVACY_NOTICE_VERSION = "KDPA-2019-v2.2"
DEFAULT_RETENTION_DAYS = 1095  # 3 years (licensing & fraud prevention accountability)
REPLAY_WINDOW_SECONDS = 300
TRIAL_RATE_LIMIT_MAX = 20
TRIAL_RATE_LIMIT_WINDOW_SECONDS = 60

_RATE_LOCK = threading.Lock()
_RATE_BUCKETS = {}
_SEEN_NONCES = {}


def _utc_now():
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)


def _identity_anchor_path():
    custom = (os.environ.get("KORNTE_IDENTITY_STATE_FILE") or "").strip()
    if custom:
        return custom
    state_dir = (os.environ.get("KORNTE_TRIAL_STATE_DIR") or "").strip()
    if not state_dir:
        data_dir = kornte_config.get("data_dir") or tempfile.gettempdir()
        state_dir = os.path.join(data_dir, "kornte_engine_state")
    return os.path.join(state_dir, "installation_identity.json")


def _read_identity_anchor():
    path = _identity_anchor_path()
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except Exception as exc:
        _logger.debug("Unable to read installation identity anchor: %s", exc)
        return {}


def _write_identity_anchor(data):
    path = _identity_anchor_path()
    try:
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, mode=0o700, exist_ok=True)
        tmp = f"{path}.tmp.{os.getpid()}"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, sort_keys=True, separators=(",", ":"))
            fh.flush()
            os.fsync(fh.fileno())
        if os.name != "nt":
            try:
                os.chmod(tmp, stat.S_IRUSR | stat.S_IWUSR)
            except OSError:
                pass
        os.replace(tmp, path)
    except Exception as exc:
        _logger.debug("Installation identity anchor write skipped: %s", exc)


def check_trial_registration_rate_limit(bucket_key, limit=TRIAL_RATE_LIMIT_MAX, window=TRIAL_RATE_LIMIT_WINDOW_SECONDS):
    """In-memory sliding-window rate limiter protecting trial registration endpoints."""
    key = str(bucket_key or "global")[:128]
    now = time.monotonic()
    cutoff = now - max(1, int(window))
    with _RATE_LOCK:
        hits = [t for t in _RATE_BUCKETS.get(key, []) if t >= cutoff]
        if len(hits) >= max(1, int(limit)):
            _RATE_BUCKETS[key] = hits
            return False
        hits.append(now)
        _RATE_BUCKETS[key] = hits
        return True


def reset_trial_rate_limiter_for_tests():
    with _RATE_LOCK:
        _RATE_BUCKETS.clear()
        _SEEN_NONCES.clear()


def _normalize_org_key(name):
    clean = " ".join(str(name or "").strip().lower().split())
    return keyed_identifier_hash(clean, purpose="org") if clean else ""


def _hardware_profile_key(manufacturer, model, arch, os_type):
    parts = [
        (manufacturer or "").strip().lower(),
        (model or "").strip().lower(),
        (arch or "").strip().lower(),
        (os_type or "").strip().lower(),
    ]
    joined = "|".join(parts)
    if not any(parts[:2]):
        return ""
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:24]


class KornteInstallationIdentity(models.Model):
    """Persistent server-validated Kornte installation & device identity record."""

    _name = "kornte.installation.identity"
    _description = "Kornte Engine Installation & Device Identity"
    _order = "last_validated_at desc, id desc"
    _rec_name = "installation_id"

    installation_id = fields.Char(
        string="Installation ID",
        required=True,
        readonly=True,
        copy=False,
        index=True,
        default=lambda self: f"INST-{uuid.uuid4().hex[:16].upper()}",
    )
    db_uuid = fields.Char(string="Database UUID", required=True, readonly=True, index=True)
    company_id = fields.Many2one(
        "res.company",
        string="Company / Tenant",
        index=True,
        ondelete="set null",
        default=lambda self: self.env.company,
    )
    organization_name = fields.Char(string="Registered Organization", index=True)
    organization_key = fields.Char(string="Organization Key (HMAC)", readonly=True, index=True)
    partner_id = fields.Many2one("res.partner", string="Licensing Account", ondelete="set null", index=True)
    is_local_instance = fields.Boolean(string="Current Local Installation", default=False, readonly=True, index=True)

    # Deployment & version metadata
    created_at = fields.Datetime(string="First Registered (UTC)", required=True, readonly=True, default=_utc_now)
    last_validated_at = fields.Datetime(string="Last Validated (UTC)", readonly=True, default=_utc_now)
    kornte_version = fields.Char(string="Kornte Version", default="2.0", readonly=True)
    product_edition = fields.Selection(
        [
            ("community", "Community (OSS)"),
            ("enterprise", "Enterprise (Kornte Engine)"),
            ("saas_tenant", "Kornte SaaS Tenant"),
            ("unified_authority", "Unified Authority"),
        ],
        string="Product Edition",
        default="enterprise",
        readonly=True,
    )
    infrastructure_ownership = fields.Selection(
        [
            ("organization", "Organization-Owned Infrastructure"),
            ("managed_cloud", "Managed Cloud / Hosting"),
            ("self_hosted", "Self-Hosted Server"),
            ("workstation", "Authorized Work Device (Non-Personal)"),
        ],
        string="Infrastructure Type",
        default="organization",
        help="Distinguishes organization-owned infrastructure from personal user devices.",
    )

    # Privacy-preserving cryptographic device signals (no raw serials/MACs persisted)
    device_fingerprint = fields.Char(string="Device Fingerprint (SHA-256)", required=True, readonly=True, index=True)
    machine_id_hash = fields.Char(string="Machine ID Digest (HMAC)", readonly=True, index=True)
    mac_address_hash = fields.Char(
        string="MAC Digest (HMAC, Optional)",
        readonly=True,
        index=True,
        help="Keyed HMAC-SHA256 of MAC address ONLY when explicitly supplied by an authorized local agent. Empty over routed networks.",
    )
    mac_collection_status = fields.Selection(
        [
            ("not_collected", "Not Collected (Standard Routed / No Agent)"),
            ("agent_authorized", "Collected via Authorized Local Agent (Hashed)"),
            ("network_managed", "Collected via Managed Network Integration (Hashed)"),
        ],
        string="MAC Collection Status",
        default="not_collected",
        readonly=True,
    )
    hardware_manufacturer = fields.Char(string="Hardware Vendor", readonly=True)
    device_model = fields.Char(string="Device Model", readonly=True)
    os_type = fields.Char(string="OS Type", readonly=True)
    os_version = fields.Char(string="OS Version", readonly=True)
    cpu_architecture = fields.Char(string="CPU Architecture", readonly=True)
    platform_type = fields.Char(string="Environment Type", readonly=True)
    tpm_attested = fields.Boolean(string="Hardware / TPM Available", readonly=True)

    # Network observations (never standalone proof of abuse)
    last_public_ip = fields.Char(string="Last Observed Public IP (Masked)", readonly=True)
    public_ip_hash = fields.Char(string="Public IP Digest (HMAC)", readonly=True, index=True)
    shared_network_detected = fields.Boolean(
        string="Shared Network / NAT Observed",
        readonly=True,
        help="True when multiple distinct organizations share this public IP. Never auto-blocks trials.",
    )

    # Cryptographic token & replay protection
    identity_token_hash = fields.Char(string="Identity Token Digest (SHA-256)", readonly=True, groups="base.group_system")
    token_version = fields.Integer(string="Token Version", default=1, readonly=True)
    last_nonce = fields.Char(string="Last Verified Nonce", readonly=True, groups="base.group_system")
    last_nonce_ts = fields.Integer(string="Last Nonce Timestamp", readonly=True, groups="base.group_system")

    # Status & anti-abuse evaluation
    state = fields.Selection(
        [
            ("active", "Active & Verified"),
            ("pending_review", "Pending Policy Review"),
            ("flagged", "Flagged — Repeat Signals"),
            ("reassociated", "Device Re-associated"),
            ("revoked", "Revoked"),
        ],
        string="Identity Status",
        default="active",
        required=True,
        readonly=True,
        index=True,
    )
    suspicious_indicator = fields.Selection(
        [
            ("none", "None"),
            ("shared_ip_notice", "Shared Public IP (Informational)"),
            ("repeat_installation", "Repeat Installation Detected"),
            ("multi_trial_attempt", "Repeated Trial Registration"),
            ("clock_rollback", "Clock Rollback Detected"),
            ("token_mismatch", "Forged / Invalid Token Attempt"),
        ],
        string="Risk Indicator",
        default="none",
        readonly=True,
        index=True,
    )
    suspicion_score = fields.Integer(string="Correlation Score (0-100)", default=0, readonly=True)
    reinstall_detections = fields.Integer(string="Reinstall Detections", default=0, readonly=True)
    device_revoked = fields.Boolean(string="Device Association Revoked", default=False, readonly=True)
    entitled_apps_summary = fields.Char(string="Trials / Active Entitlements", compute="_compute_trial_summary")
    trial_count = fields.Integer(string="Trial Count", compute="_compute_trial_summary")
    active_trial_count = fields.Integer(string="Active 14-Day Trials", compute="_compute_trial_summary")

    # Privacy & retention compliance (Kenya DPA 2019)
    privacy_notice_version = fields.Char(string="Privacy Notice", default=PRIVACY_NOTICE_VERSION, readonly=True)
    retention_until = fields.Date(
        string="Retention Review Date",
        readonly=True,
        default=lambda self: fields.Date.today() + timedelta(days=DEFAULT_RETENTION_DAYS),
    )
    admin_explanation = fields.Text(string="Latest Administrative Note", readonly=True)

    ip_history_ids = fields.One2many("kornte.installation.ip.history", "installation_rec_id", string="IP History", readonly=True)
    event_ids = fields.One2many("kornte.installation.identity.event", "installation_rec_id", string="Identity Audit History", readonly=True)

    _installation_id_uniq = models.Constraint(
        "UNIQUE (installation_id)",
        "Installation ID must be globally unique.",
    )

    def _compute_trial_summary(self):
        Trial = self.env["kornte.runtime.trial"].sudo()
        for rec in self:
            trials = Trial.search([
                "|",
                ("db_uuid", "=", rec.db_uuid),
                ("host_fingerprint", "=", rec.device_fingerprint),
            ])
            active = trials.filtered(lambda t: t.state == "active")
            expired = trials.filtered(lambda t: t.state == "expired")
            converted = trials.filtered(lambda t: t.state == "converted")
            rec.trial_count = len(trials)
            rec.active_trial_count = len(active)
            rec.entitled_apps_summary = f"{len(active)} active trial(s), {len(converted)} licensed, {len(expired)} expired"

    def _require_admin(self):
        if not (self.env.su or self.env.user.has_group("kornte_license.group_ultrademark_platform_admin")):
            raise AccessError(_("Only internal Ultrademark platform operators may modify or override installation identities."))

    def unlink(self):
        if not self.env.context.get("_kornte_allow_test_purge"):
            raise AccessError(_("Installation identity records cannot be deleted; revoke them instead to preserve audit history."))
        return super().unlink()

    def _log_event(self, event_type, summary, details=None, reason=""):
        self.ensure_one()
        self.env["kornte.installation.identity.event"].sudo().append_event(
            installation_rec=self,
            event_type=event_type,
            summary=summary,
            reason=reason,
            details=details or {},
        )

    def _record_ip_observation(self, raw_public_ip, source="runtime"):
        self.ensure_one()
        ip_clean = (raw_public_ip or "").strip()
        if not ip_clean:
            return
        ip_hash = keyed_identifier_hash(ip_clean, purpose="public_ip")
        masked = mask_ip_address(ip_clean)
        # Check whether another distinct organization shares this public IP
        other_orgs = self.sudo().search_count([
            ("id", "!=", self.id),
            ("public_ip_hash", "=", ip_hash),
            ("organization_key", "!=", self.organization_key or ""),
        ])
        shared = bool(other_orgs)
        now = _utc_now()
        History = self.env["kornte.installation.ip.history"].sudo()
        latest = History.search([
            ("installation_rec_id", "=", self.id),
            ("public_ip_hash", "=", ip_hash),
        ], order="last_seen_at desc", limit=1)
        if latest:
            latest.write({
                "last_seen_at": now,
                "observation_count": latest.observation_count + 1,
                "shared_network": shared or latest.shared_network,
            })
        else:
            History.create({
                "installation_rec_id": self.id,
                "masked_ip": masked,
                "public_ip_hash": ip_hash,
                "first_seen_at": now,
                "last_seen_at": now,
                "source": source,
                "shared_network": shared,
            })
        self.sudo().write({
            "last_public_ip": masked,
            "public_ip_hash": ip_hash,
            "shared_network_detected": shared or self.shared_network_detected,
        })

    @api.model
    def _issue_raw_token(self, installation_id, token_version):
        raw = f"krni.{installation_id}.v{token_version}.{secrets.token_urlsafe(24)}"
        digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
        return raw, digest

    @api.model
    def verify_signed_request(self, installation_id, raw_token, nonce, timestamp_sec):
        """Verify cryptographic token and reject forged identities or replayed requests."""
        rec = self.sudo().search([("installation_id", "=", (installation_id or "").strip())], limit=1)
        if not rec or rec.state == "revoked":
            return False, "Unknown or revoked installation identity."
        digest = hashlib.sha256(str(raw_token or "").encode("utf-8")).hexdigest()
        if not rec.identity_token_hash or not hmac.compare_digest(digest, rec.identity_token_hash):
            rec.sudo().write({"suspicious_indicator": "token_mismatch"})
            rec._log_event("token_rejected", "Invalid identity token rejected.")
            return False, "Invalid installation identity token."
        now_ts = int(time.time())
        try:
            req_ts = int(timestamp_sec)
        except (TypeError, ValueError):
            return False, "Invalid request timestamp."
        if abs(now_ts - req_ts) > REPLAY_WINDOW_SECONDS:
            rec._log_event("replay_rejected", f"Stale timestamp rejected (drift={now_ts - req_ts}s).")
            return False, "Request timestamp outside allowed replay window."
        clean_nonce = (nonce or "").strip()
        if not clean_nonce or len(clean_nonce) < 8:
            return False, "Valid nonce (>= 8 chars) is required."
        nonce_key = f"{rec.installation_id}:{clean_nonce}"
        with _RATE_LOCK:
            # Prune expired nonces
            cutoff = now_ts - REPLAY_WINDOW_SECONDS
            for k in list(_SEEN_NONCES):
                if _SEEN_NONCES[k] < cutoff:
                    del _SEEN_NONCES[k]
            if nonce_key in _SEEN_NONCES or rec.last_nonce == clean_nonce:
                rec._log_event("replay_rejected", f"Replayed nonce '{clean_nonce[:12]}' blocked.")
                return False, "Replayed request nonce rejected."
            _SEEN_NONCES[nonce_key] = now_ts
        rec.sudo().write({"last_nonce": clean_nonce[:64], "last_nonce_ts": req_ts, "last_validated_at": _utc_now()})
        return True, "ok"

    @api.model
    def register_or_sync_local_installation(
        self,
        public_ip=None,
        mac_address=None,
        mac_basis="not_collected",
        organization_name=None,
        company_id=None,
        device_attrs=None,
    ):
        """Ensure the local Kornte installation has a persistent, host-anchored identity record.

        Even if the local installation anchor file is deleted, correlates back against
        PostgreSQL ``(db_uuid, device_fingerprint, machine_id_hash)`` so a device never
        appears falsely new.
        """
        db_uuid = (self.env["ir.config_parameter"].sudo().get_param("database.uuid") or "local-db").strip()
        company = self.env["res.company"].sudo().browse(int(company_id)) if company_id else self.env.company.sudo()
        org = (organization_name or (company.name if company else "") or "Kornte Organization").strip()
        org_key = _normalize_org_key(org)

        attrs = dict(device_attrs) if isinstance(device_attrs, dict) else collect_local_device_attributes(include_local_mac=False)
        fp = compute_device_fingerprint(attrs)
        mid_hash = keyed_identifier_hash(attrs.get("machine_id"), purpose="machine_id")
        norm_mac = normalize_mac_address(mac_address or attrs.get("mac_address") or "")
        mac_hash = keyed_identifier_hash(norm_mac, purpose="mac") if (norm_mac and mac_basis != "not_collected") else ""
        mac_status = mac_basis if mac_hash else "not_collected"

        anchor = _read_identity_anchor()
        anchored_inst_id = (anchor.get("installation_id") or "").strip()

        existing = False
        reinstall_detected = False
        if anchored_inst_id:
            existing = self.sudo().search([("installation_id", "=", anchored_inst_id)], limit=1)
        if not existing:
            existing = self.sudo().search([("db_uuid", "=", db_uuid)], order="id asc", limit=1)
        if not existing and mid_hash:
            existing = self.sudo().search([("machine_id_hash", "=", mid_hash), ("device_revoked", "=", False)], order="id asc", limit=1)
            if existing:
                reinstall_detected = True
        if not existing:
            existing = self.sudo().search([("device_fingerprint", "=", fp), ("device_revoked", "=", False)], order="id asc", limit=1)
            if existing:
                reinstall_detected = True

        edition = "unified_authority" if "kornte.license.trial.registry" in self.env else "enterprise"
        now = _utc_now()

        if existing:
            upd = {
                "last_validated_at": now,
                "is_local_instance": True,
                "hardware_manufacturer": (attrs.get("manufacturer") or existing.hardware_manufacturer or "")[:80],
                "device_model": (attrs.get("device_model") or existing.device_model or "")[:80],
                "os_type": (attrs.get("os_name") or existing.os_type or "")[:64],
                "os_version": (attrs.get("os_version") or existing.os_version or "")[:64],
                "cpu_architecture": (attrs.get("architecture") or existing.cpu_architecture or "")[:32],
                "platform_type": (attrs.get("platform_type") or existing.platform_type or "server")[:32],
                "tpm_attested": bool(attrs.get("tpm_present")),
                "product_edition": edition,
            }
            if mac_hash and not existing.mac_address_hash:
                upd["mac_address_hash"] = mac_hash
                upd["mac_collection_status"] = mac_status
            if not anchored_inst_id or reinstall_detected or existing.db_uuid != db_uuid:
                if anchor.get("deleted_marker") or reinstall_detected or existing.db_uuid != db_uuid:
                    upd["reinstall_detections"] = existing.reinstall_detections + 1
                    upd["suspicious_indicator"] = "repeat_installation"
                    upd["suspicion_score"] = max(existing.suspicion_score, 65)
            existing.sudo().write(upd)
            if public_ip:
                existing._record_ip_observation(public_ip, source="sync")
            if reinstall_detected:
                existing._log_event(
                    "reinstall_detected",
                    f"Re-registration matched existing installation {existing.installation_id} via persistent device signals.",
                    details={"incoming_db_uuid": db_uuid, "reinstall_count": existing.reinstall_detections},
                )
            # Re-anchor local file if removed
            if not anchored_inst_id:
                _write_identity_anchor({
                    "version": 2,
                    "installation_id": existing.installation_id,
                    "db_uuid": existing.db_uuid,
                    "device_fingerprint": existing.device_fingerprint,
                    "created_at": fields.Datetime.to_string(existing.created_at),
                })
            return existing

        inst_id = anchored_inst_id or f"INST-{uuid.uuid4().hex[:16].upper()}"
        _raw_tok, tok_hash = self._issue_raw_token(inst_id, 1)
        rec = self.sudo().create({
            "installation_id": inst_id,
            "db_uuid": db_uuid,
            "company_id": company.id if company else False,
            "organization_name": org,
            "organization_key": org_key,
            "is_local_instance": True,
            "created_at": now,
            "last_validated_at": now,
            "kornte_version": "2.0",
            "product_edition": edition,
            "device_fingerprint": fp,
            "machine_id_hash": mid_hash,
            "mac_address_hash": mac_hash,
            "mac_collection_status": mac_status,
            "hardware_manufacturer": (attrs.get("manufacturer") or "")[:80],
            "device_model": (attrs.get("device_model") or "")[:80],
            "os_type": (attrs.get("os_name") or "")[:64],
            "os_version": (attrs.get("os_version") or "")[:64],
            "cpu_architecture": (attrs.get("architecture") or "")[:32],
            "platform_type": (attrs.get("platform_type") or "server")[:32],
            "tpm_attested": bool(attrs.get("tpm_present")),
            "identity_token_hash": tok_hash,
            "token_version": 1,
            "state": "active",
            "suspicious_indicator": "none",
            "privacy_notice_version": PRIVACY_NOTICE_VERSION,
        })
        if public_ip:
            rec._record_ip_observation(public_ip, source="initial_register")
        rec._log_event(
            "registered",
            f"Registered installation identity {inst_id} for organization '{org}'.",
            details={"edition": edition, "platform_type": rec.platform_type, "tpm": rec.tpm_attested, "mac_collected": bool(mac_hash)},
        )
        _write_identity_anchor({
            "version": 2,
            "installation_id": inst_id,
            "db_uuid": db_uuid,
            "device_fingerprint": fp,
            "created_at": fields.Datetime.to_string(now),
        })
        return rec

    @api.model
    def evaluate_registration_signals(
        self,
        organization_name="",
        db_uuid="",
        installation_id="",
        device_attrs=None,
        public_ip="",
        mac_address="",
        exclude_id=None,
    ):
        """Evaluate a candidate installation/trial request against all known identities.

        Returns correlation summary enforcing shared-IP fairness: two unrelated
        organizations behind the same corporate NAT/VPN IP are NEVER blocked.
        """
        attrs = dict(device_attrs) if isinstance(device_attrs, dict) else {}
        fp = compute_device_fingerprint(attrs) if attrs else ""
        mid_hash = keyed_identifier_hash(attrs.get("machine_id"), purpose="machine_id") if attrs else ""
        norm_mac = normalize_mac_address(mac_address)
        mac_hash = keyed_identifier_hash(norm_mac, purpose="mac") if norm_mac else ""
        ip_hash = keyed_identifier_hash(public_ip, purpose="public_ip") if public_ip else ""
        org_key = _normalize_org_key(organization_name)
        hw_key = _hardware_profile_key(
            attrs.get("manufacturer"), attrs.get("device_model"),
            attrs.get("architecture"), attrs.get("os_name"),
        )
        candidate = {
            "installation_id": installation_id,
            "db_uuid": db_uuid,
            "device_fingerprint": fp,
            "machine_id_hash": mid_hash,
            "organization_key": org_key,
            "mac_hash": mac_hash,
            "public_ip_hash": ip_hash,
            "hardware_profile": hw_key,
        }
        dom = [("id", "!=", int(exclude_id))] if exclude_id else []
        best = {
            "matched_record": None,
            "matched_installation_id": None,
            "score": 0,
            "matched_signals": [],
            "risk_level": "none",
            "is_shared_network_only": False,
            "allow_fresh_trial": True,
            "explanation": "Eligible: no matching prior installation or organization record.",
        }
        for rec in self.sudo().search(dom):
            existing = {
                "installation_id": rec.installation_id,
                "db_uuid": rec.db_uuid,
                "device_fingerprint": rec.device_fingerprint,
                "machine_id_hash": rec.machine_id_hash,
                "organization_key": rec.organization_key,
                "mac_hash": rec.mac_address_hash,
                "public_ip_hash": rec.public_ip_hash,
                "hardware_profile": _hardware_profile_key(
                    rec.hardware_manufacturer, rec.device_model, rec.cpu_architecture, rec.os_type
                ),
            }
            res = correlate_device_signals(candidate, existing)
            if res["score"] > best["score"]:
                allow = res["risk_level"] in ("none", "low") or res["is_shared_network_only"]
                best = {
                    **res,
                    "matched_record": rec,
                    "matched_installation_id": rec.installation_id,
                    "allow_fresh_trial": allow,
                }
        return best

    # ------------------------------------------------------------------ Admin Actions
    def action_revalidate(self):
        self._require_admin()
        now = _utc_now()
        for rec in self:
            if rec.state == "revoked":
                raise UserError(_("Cannot revalidate revoked installation %s. Re-register explicitly.", rec.installation_id))
            if rec.is_local_instance:
                attrs = collect_local_device_attributes(include_local_mac=False)
                new_fp = compute_device_fingerprint(attrs)
                drift = new_fp != rec.device_fingerprint
                rec.sudo().write({
                    "last_validated_at": now,
                    "os_version": (attrs.get("os_version") or rec.os_version or "")[:64],
                    "tpm_attested": bool(attrs.get("tpm_present")),
                    "state": "pending_review" if drift else "active",
                })
                rec._log_event(
                    "revalidated",
                    "Installation revalidated cleanly." if not drift else "Hardware/environment fingerprint drift detected during revalidation.",
                    details={"drift": drift, "tpm": bool(attrs.get("tpm_present"))},
                )
            else:
                rec.sudo().write({"last_validated_at": now})
                rec._log_event("revalidated", "Remote installation status checked by administrator.")
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {"title": _("Revalidation Complete"), "message": _("Installation identity revalidated and logged."), "type": "success"},
        }

    def action_rotate_token(self):
        self._require_admin()
        for rec in self:
            if rec.state == "revoked":
                raise UserError(_("Cannot rotate token for revoked installation %s.", rec.installation_id))
            new_ver = (rec.token_version or 1) + 1
            _raw, digest = self._issue_raw_token(rec.installation_id, new_ver)
            rec.sudo().write({
                "identity_token_hash": digest,
                "token_version": new_ver,
                "last_validated_at": _utc_now(),
            })
            rec._log_event("token_rotated", f"Identity token rotated to v{new_ver}.")
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {"title": _("Token Rotated"), "message": _("Cryptographic identity token rotated cleanly."), "type": "success"},
        }

    def action_revoke_installation(self, reason="Revoked by system administrator"):
        self._require_admin()
        clean_reason = (reason or "").strip()
        if not clean_reason:
            raise ValidationError(_("An administrative explanation is required to revoke an installation."))
        for rec in self:
            rec.sudo().write({
                "state": "revoked",
                "identity_token_hash": False,
                "admin_explanation": clean_reason,
                "last_validated_at": _utc_now(),
            })
            rec._log_event("revoked", f"Installation revoked: {clean_reason}", reason=clean_reason)
        return True

    def action_revoke_device_association(self, reason="Device association revoked by administrator"):
        self._require_admin()
        clean_reason = (reason or "").strip()
        if not clean_reason:
            raise ValidationError(_("An administrative explanation is required."))
        for rec in self:
            rec.sudo().write({
                "device_revoked": True,
                "state": "reassociated",
                "admin_explanation": clean_reason,
                "last_validated_at": _utc_now(),
            })
            rec._log_event("device_revoked", f"Device association revoked: {clean_reason}", reason=clean_reason)
        return True

    def action_clear_suspicion(self, reason="Reviewed and verified legitimate by administrator"):
        self._require_admin()
        clean_reason = (reason or "").strip()
        if not clean_reason:
            raise ValidationError(_("An administrative explanation is required."))
        for rec in self:
            rec.sudo().write({
                "state": "active",
                "suspicious_indicator": "none",
                "suspicion_score": 0,
                "admin_explanation": clean_reason,
                "last_validated_at": _utc_now(),
            })
            rec._log_event("review_cleared", f"Suspicious flag cleared: {clean_reason}", reason=clean_reason)
        return True

    def action_correct_association(self, organization_name, company_id=None, reason="Corrected device association"):
        self._require_admin()
        clean_reason = (reason or "").strip()
        if not clean_reason:
            raise ValidationError(_("An administrative explanation is required."))
        new_org = (organization_name or "").strip()
        if not new_org:
            raise ValidationError(_("Organization name is required."))
        for rec in self:
            old_org = rec.organization_name or ""
            vals = {
                "organization_name": new_org,
                "organization_key": _normalize_org_key(new_org),
                "admin_explanation": clean_reason,
                "device_revoked": False,
                "state": "active" if rec.state != "revoked" else "revoked",
            }
            if company_id is not None:
                vals["company_id"] = int(company_id) if company_id else False
            rec.sudo().write(vals)
            rec._log_event(
                "association_corrected",
                f"Organization association changed from '{old_org}' to '{new_org}'.",
                reason=clean_reason,
                details={"before_org": old_org, "after_org": new_org, "company_id": company_id},
            )
        return True

    def action_open_admin_wizard(self):
        self.ensure_one()
        self._require_admin()
        return {
            "type": "ir.actions.act_window",
            "name": _("Installation Identity Action"),
            "res_model": "kornte.installation.admin.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_installation_rec_id": self.id,
                "default_organization_name": self.organization_name,
                "default_company_id": self.company_id.id,
            },
        }

    def action_sync_local_button(self):
        self._require_admin()
        rec = self.register_or_sync_local_installation()
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Local Installation Synced"),
                "message": _("Verified local installation %s.", rec.installation_id),
                "type": "success",
            },
        }


class KornteInstallationIpHistory(models.Model):
    """Observed public IP address history (masked + HMAC digest, informational)."""

    _name = "kornte.installation.ip.history"
    _description = "Installation Public IP Observation"
    _order = "last_seen_at desc, id desc"

    installation_rec_id = fields.Many2one("kornte.installation.identity", required=True, ondelete="cascade", index=True)
    masked_ip = fields.Char(string="Public IP (Masked)", required=True, readonly=True)
    public_ip_hash = fields.Char(string="IP Digest (HMAC)", required=True, readonly=True, index=True)
    first_seen_at = fields.Datetime(string="First Observed (UTC)", required=True, readonly=True)
    last_seen_at = fields.Datetime(string="Last Observed (UTC)", required=True, readonly=True)
    observation_count = fields.Integer(string="Observations", default=1, readonly=True)
    source = fields.Char(string="Source", default="runtime", readonly=True)
    shared_network = fields.Boolean(string="Shared IP / NAT", default=False, readonly=True)


class KornteInstallationIdentityEvent(models.Model):
    """Strictly immutable, hash-chained tamper-evident audit log for device identities."""

    _name = "kornte.installation.identity.event"
    _description = "Installation Identity Tamper-Evident Audit Event"
    _order = "id desc"

    installation_rec_id = fields.Many2one("kornte.installation.identity", required=True, ondelete="restrict", index=True)
    occurred_at = fields.Datetime(string="Timestamp (UTC)", required=True, readonly=True, default=_utc_now, index=True)
    actor_user_id = fields.Many2one("res.users", string="Administrator / Actor", readonly=True, ondelete="set null")
    event_type = fields.Selection(
        [
            ("registered", "Registered"),
            ("revalidated", "Revalidated"),
            ("reinstall_detected", "Reinstall Detected"),
            ("trial_evaluated", "Trial Eligibility Evaluated"),
            ("trial_extended", "Trial Extended"),
            ("token_rotated", "Token Rotated"),
            ("token_rejected", "Invalid Token Rejected"),
            ("replay_rejected", "Replay Attack Blocked"),
            ("review_cleared", "Suspicion Cleared"),
            ("association_corrected", "Association Corrected"),
            ("device_revoked", "Device Association Revoked"),
            ("revoked", "Installation Revoked"),
        ],
        required=True,
        readonly=True,
        index=True,
    )
    summary = fields.Char(required=True, readonly=True)
    reason = fields.Text(string="Administrative Explanation", readonly=True)
    details_json = fields.Text(string="Details (JSON)", readonly=True)
    prev_chain_hash = fields.Char(string="Previous Hash", readonly=True)
    chain_hash = fields.Char(string="Event Hash (SHA-256)", readonly=True, index=True)

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            raise AccessError(_("Identity audit events are server-managed and cannot be created directly."))
        return super().create(vals_list)

    def write(self, vals):
        raise AccessError(_("Identity audit history is strictly immutable."))

    def unlink(self):
        if not self.env.context.get("_kornte_allow_test_purge"):
            raise AccessError(_("Identity audit history cannot be deleted."))
        return super().unlink()

    @api.model
    def append_event(self, installation_rec, event_type, summary, reason="", details=None):
        now = _utc_now()
        last = self.sudo().search([("installation_rec_id", "=", installation_rec.id)], order="id desc", limit=1)
        prev_hash = last.chain_hash if last and last.chain_hash else ("0" * 64)
        det_str = json.dumps(details or {}, sort_keys=True, default=str)
        payload = f"{prev_hash}|{installation_rec.installation_id}|{fields.Datetime.to_string(now)}|{event_type}|{summary}|{reason}|{det_str}"
        digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
        return self.sudo().create({
            "installation_rec_id": installation_rec.id,
            "occurred_at": now,
            "actor_user_id": self.env.uid,
            "event_type": event_type,
            "summary": str(summary or "")[:240],
            "reason": reason or "",
            "details_json": det_str,
            "prev_chain_hash": prev_hash,
            "chain_hash": digest,
        })

    @api.model
    def verify_hash_chain(self, installation_rec_id):
        """Verify tamper-evidence of the audit hash chain for an installation."""
        events = self.sudo().search([("installation_rec_id", "=", int(installation_rec_id))], order="id asc")
        prev = "0" * 64
        for ev in events:
            if (ev.prev_chain_hash or "") != prev:
                return False, f"Chain break at event #{ev.id}"
            payload = f"{prev}|{ev.installation_rec_id.installation_id}|{fields.Datetime.to_string(ev.occurred_at)}|{ev.event_type}|{ev.summary}|{ev.reason or ''}|{ev.details_json or '{}'}"
            expected = hashlib.sha256(payload.encode("utf-8")).hexdigest()
            if not hmac.compare_digest(expected, ev.chain_hash or ""):
                return False, f"Digest mismatch at event #{ev.id}"
            prev = ev.chain_hash
        return True, f"Verified {len(events)} hash-chained event(s)."


class KornteInstallationAdminWizard(models.TransientModel):
    """Audited administrative actions for installation & device identity records."""

    _name = "kornte.installation.admin.wizard"
    _description = "Installation Identity Administrative Action"

    installation_rec_id = fields.Many2one("kornte.installation.identity", string="Installation", required=True, readonly=True)
    action_type = fields.Selection(
        [
            ("clear_suspicion", "Clear Suspicious Flag (Approve Review)"),
            ("correct_association", "Correct Organization / Company Association"),
            ("revoke_device", "Revoke Device Association (Allow Hardware Transfer)"),
            ("revoke_installation", "Revoke Installation Registration"),
        ],
        string="Action",
        required=True,
        default="clear_suspicion",
    )
    organization_name = fields.Char(string="Organization Name")
    company_id = fields.Many2one("res.company", string="Company / Tenant")
    reason = fields.Text(string="Administrative Explanation", required=True)

    def action_confirm(self):
        self.ensure_one()
        rec = self.installation_rec_id
        if self.action_type == "clear_suspicion":
            rec.action_clear_suspicion(reason=self.reason)
        elif self.action_type == "correct_association":
            rec.action_correct_association(
                organization_name=self.organization_name,
                company_id=self.company_id.id if self.company_id else False,
                reason=self.reason,
            )
        elif self.action_type == "revoke_device":
            rec.action_revoke_device_association(reason=self.reason)
        elif self.action_type == "revoke_installation":
            rec.action_revoke_installation(reason=self.reason)
        return {"type": "ir.actions.act_window_close"}
