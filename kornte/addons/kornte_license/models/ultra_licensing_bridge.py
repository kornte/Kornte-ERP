# SPDX-License-Identifier: LicenseRef-KPL-1
# -*- coding: utf-8 -*-
"""Ultra Licensing Authority Alignment, 14-Day Automatic Offline Validation,
10 Commercial Models, Multi-Instance Allocation & Identity Migration Workflows.

ARCHITECTURAL INVARIANT:
- Ultra Licensing (hosted on ultrademark.com with ultra-demark theme) is the SOLE
  licensing issuance authority. ``kornte_engine`` is strictly the local runtime
  enforcement layer — it NEVER mints authoritative customer license keys and has
  ZERO dependency on deprecated ``marketplace.kornte.com``.
- Safe deactivation invariant: expiry, revocation, tampering, or exceeding the
  14-day offline validation window restricts premium operations server-side ONLY;
  it NEVER deletes, alters, or corrupts customer data, attachments, reports,
  transactions, or audit trails, and never auto-uninstalls applications.
"""

from __future__ import annotations

import hashlib
import ipaddress
import logging
import re
import uuid
from datetime import timedelta
from urllib.parse import urlparse

from kornte import _, api, fields, models
from kornte.exceptions import AccessError, UserError, ValidationError

_logger = logging.getLogger(__name__)

OFFICIAL_ROOT_DOMAINS = ("ultrademark.com", "kornte.com")
APPROVED_SUBDOMAINS = frozenset({
    "www", "kornte", "licensing", "license", "portal", "api", "erp",
    "app", "cloud", "docs", "demo", "staging", "dev", "accounts", "console",
})
DISALLOWED_AUTHORITY_HOSTS = frozenset({"marketplace.kornte.com", "marketplace.kornte.net"})
_HOST_RE = re.compile(r"^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
_MAC_RE = re.compile(r"^([0-9a-f]{2}[:-]){5}[0-9a-f]{2}$")

COMMERCIAL_MODEL_SELECTION = [
    ("per_user", "Per-User / Named Seat"),
    ("per_app", "Per-Application"),
    ("bundle", "Bundle / Suite"),
    ("organization", "Organization-Wide"),
    ("company", "Company / Legal Entity"),
    ("instance", "Per-Instance / Server"),
    ("usage", "Usage / Metered"),
    ("hybrid", "Hybrid (Base + Add-on / Usage)"),
    ("enterprise", "Enterprise Agreement"),
    ("subscription", "Recurring Subscription"),
]

DEPLOYMENT_ENV_SELECTION = [
    ("production", "Production"),
    ("staging", "Staging / UAT"),
    ("development", "Development / Sandbox"),
    ("disaster_recovery", "Disaster Recovery (DR)"),
    ("on_premises", "On-Premises"),
    ("cloud", "Cloud / SaaS"),
    ("hybrid", "Hybrid Deployment"),
]

OFFLINE_VALIDATION_STATES = [
    ("unconfigured", "Unconfigured"),
    ("valid_cached", "Valid Cached Entitlement"),
    ("authority_unreachable", "Server Temporarily Unavailable (Cached Valid)"),
    ("expired", "Expired (Data Preserved)"),
    ("revoked_invalid", "Explicitly Revoked / Invalid"),
    ("corrupted_unverifiable", "Corrupted / Unverifiable Signature"),
    ("offline_window_exceeded", "14-Day Offline Window Exceeded"),
]


def canonicalize_hostname(raw_input: str) -> str:
    """Strictly canonicalize a URL or hostname; reject userinfo, control chars, and IP literals."""
    raw = (raw_input or "").strip()
    if not raw or any(ord(c) <= 32 or ord(c) == 127 or c == "\\" for c in raw):
        return ""
    if "@" in raw:
        return ""
    candidate = raw if "://" in raw else f"https://{raw}"
    parsed = urlparse(candidate)
    if parsed.username or parsed.password or not parsed.hostname:
        return ""
    host = parsed.hostname.lower().rstrip(".")
    try:
        ipaddress.ip_address(host)
        return ""
    except ValueError:
        pass
    try:
        host = host.encode("idna").decode("ascii").lower().rstrip(".")
    except UnicodeError:
        return ""
    if host == "localhost":
        return "localhost"
    if len(host) > 253 or not _HOST_RE.match(host):
        return ""
    return host


def is_approved_authority_url(url: str, allow_dev: bool = False) -> tuple[bool, str, str]:
    """Validate strict canonical domain boundary & HTTPS transport for Ultra Licensing URL."""
    raw = (url or "").strip()
    if not raw or "://" not in raw:
        return False, "", "Authority URL must be a full URL starting with https://."
    parsed = urlparse(raw)
    scheme = (parsed.scheme or "").lower()
    host = canonicalize_hostname(raw)
    if not host:
        return False, "", "Malformed hostname, IP literal, or unsafe userinfo detected."
    if host in DISALLOWED_AUTHORITY_HOSTS:
        return False, host, "Deprecated marketplace.kornte.com/net cannot be used as licensing authority."
    if host == "localhost" or host.endswith((".local", ".test", ".localhost")):
        if allow_dev and scheme in ("http", "https"):
            return True, host, "ok_dev_override"
        return False, host, "Local/dev authority hosts are blocked unless explicitly enabled for staging/dev."
    if scheme != "https":
        return False, host, "HTTPS is strictly required for production licensing communication."
    for root in OFFICIAL_ROOT_DOMAINS:
        if host == root:
            return True, host, "ok"
        suffix = f".{root}"
        if host.endswith(suffix):
            prefix = host[: -len(suffix)]
            labels = prefix.split(".")
            if len(labels) == 1 and labels[0] in APPROVED_SUBDOMAINS:
                return True, host, "ok"
            if len(labels) == 2 and labels[0] in ("staging", "dev", "test") and labels[1] in APPROVED_SUBDOMAINS:
                return True, host, "ok"
    return False, host, f"Host '{host}' is outside the canonical ultrademark.com / kornte.com domain boundary."


class KornteLocalLicenseUltraExt(models.Model):
    """Extends ``kornte.local.license`` with Ultra Licensing alignment, 6-state 14-day
    automatic offline checks, 10 commercial models, and multi-instance limits."""

    _inherit = "kornte.local.license"

    product_family = fields.Char(
        string="Product Family",
        default="kornte",
        readonly=True,
    )
    expected_key_prefix = fields.Char(
        string="Expected Key Prefix",
        default="KRNT",
        readonly=True,
    )
    authority_url = fields.Char(
        string="Ultra Licensing Authority URL",
        default="https://ultrademark.com/wp-json/ultra-licensing/v2",
        help="Authoritative Ultra Licensing endpoint hosted on ultrademark.com (requires ultra-demark theme).",
    )
    authority_host_verified = fields.Boolean(
        string="Canonical Domain Boundary Valid",
        compute="_compute_authority_host_verified",
    )
    commercial_model = fields.Selection(
        COMMERCIAL_MODEL_SELECTION,
        string="Commercial Model",
        default="subscription",
        required=True,
    )
    deployment_environment = fields.Selection(
        DEPLOYMENT_ENV_SELECTION,
        string="Deployment Environment",
        default="production",
        required=True,
    )
    offline_window_days = fields.Integer(
        string="Mandatory Offline Check Interval (Days)",
        default=14,
        required=True,
        help="Maximum days this instance may rely on a signed cached entitlement without re-validating (strictly capped at 14 days).",
    )
    last_online_sync_at = fields.Datetime(string="Last Online Authority Sync", readonly=True)
    next_offline_check_at = fields.Datetime(string="Next Mandatory 14-Day Check", readonly=True)
    offline_validation_state = fields.Selection(
        OFFLINE_VALIDATION_STATES,
        string="Offline Validation State (6-State)",
        default="unconfigured",
        required=True,
        readonly=True,
        index=True,
    )
    is_explicitly_revoked = fields.Boolean(string="Explicitly Revoked", default=False, readonly=True)
    revocation_reason = fields.Char(string="Revocation / Restriction Reason", readonly=True)
    max_instances = fields.Integer(string="Authorized Instance Cap", default=1, required=True)
    active_instance_count = fields.Integer(
        string="Active Allocated Instances",
        compute="_compute_active_instance_count",
    )
    customer_data_preserved = fields.Boolean(
        string="Safe Deactivation (Data Preserved)",
        default=True,
        readonly=True,
        help="Always True: licensing enforcement never deletes or corrupts customer records, attachments, or audit logs.",
    )
    last_offline_sweep_at = fields.Datetime(string="Last Automatic Offline Sweep", readonly=True)

    @api.depends("authority_url")
    def _compute_authority_host_verified(self):
        allow_dev = (
            self.env["ir.config_parameter"].sudo().get_param("kornte_engine.allow_dev_authority", "false").lower()
            == "true"
        )
        for rec in self:
            ok, _host, _msg = is_approved_authority_url(rec.authority_url or "", allow_dev=allow_dev)
            rec.authority_host_verified = ok

    @api.constrains("authority_url")
    def _check_authority_url_boundary(self):
        allow_dev = (
            self.env["ir.config_parameter"].sudo().get_param("kornte_engine.allow_dev_authority", "false").lower()
            == "true"
        )
        for rec in self:
            if rec.authority_url:
                ok, _host, msg = is_approved_authority_url(rec.authority_url, allow_dev=allow_dev)
                if not ok:
                    raise ValidationError(_("Invalid Ultra Licensing Authority URL: %s", msg))

    @api.constrains("offline_window_days")
    def _check_offline_window_days(self):
        for rec in self:
            if rec.offline_window_days < 1 or rec.offline_window_days > 14:
                raise ValidationError(_("Mandatory offline validation interval must be between 1 and 14 days."))

    @api.constrains("max_instances")
    def _check_max_instances(self):
        for rec in self:
            if rec.max_instances < 1:
                raise ValidationError(_("Authorized instance cap must be at least 1."))

    def _compute_active_instance_count(self):
        alloc_model = self.env["kornte.instance.allocation"].sudo()
        cnt = alloc_model.search_count([("state", "=", "active")])
        for rec in self:
            rec.active_instance_count = cnt

    def evaluate_offline_state(self, now=None, authority_unreachable: bool = False) -> dict:
        """Classify this local license deterministically into the exact 6 canonical offline states.

        CRITICAL INVARIANT: Never silently extends expired or explicitly revoked entitlements offline.
        """
        self.ensure_one()
        now_dt = now or fields.Datetime.now()
        window = max(1, min(14, int(self.offline_window_days or 14)))

        if self.is_explicitly_revoked:
            return {
                "state": "revoked_invalid",
                "allow_premium": False,
                "preserve_customer_data": True,
                "message": self.revocation_reason or _("License explicitly revoked by Ultra Licensing."),
            }
        if not self.lease_token and self.validation_state == "unconfigured":
            return {
                "state": "unconfigured",
                "allow_premium": False,
                "preserve_customer_data": True,
                "message": _("No signed entitlement lease installed yet; 14-day per-app evaluation trial applies."),
            }
        if self.validation_state == "invalid":
            return {
                "state": "corrupted_unverifiable",
                "allow_premium": False,
                "preserve_customer_data": True,
                "message": self.last_error or _("Signed entitlement lease failed cryptographic verification."),
            }
        if self.lease_expires_at and now_dt >= self.lease_expires_at:
            return {
                "state": "expired",
                "allow_premium": False,
                "preserve_customer_data": True,
                "message": _("Entitlement lease expired on %s UTC. Safe read & export access remains available.", self.lease_expires_at),
            }
        anchor = self.last_online_sync_at or self.last_validated_at
        if not anchor:
            return {
                "state": "corrupted_unverifiable",
                "allow_premium": False,
                "preserve_customer_data": True,
                "message": _("Missing last online validation timestamp; lease cannot be trusted offline."),
            }
        deadline = anchor + timedelta(days=window)
        if now_dt > deadline:
            overdue = max(1, int((now_dt - deadline).total_seconds() // 86400) + 1)
            return {
                "state": "offline_window_exceeded",
                "allow_premium": False,
                "preserve_customer_data": True,
                "next_check_at": deadline,
                "days_overdue": overdue,
                "message": _(
                    "Mandatory %d-day offline validation window exceeded (%d day(s) overdue). "
                    "Reconnect to Ultra Licensing (%s) to re-verify. Customer data is preserved.",
                    window, overdue, self.authority_url or "https://ultrademark.com",
                ),
            }
        rem_days = max(0, int((deadline - now_dt).total_seconds() // 86400))
        if authority_unreachable:
            return {
                "state": "authority_unreachable",
                "allow_premium": True,
                "preserve_customer_data": True,
                "next_check_at": deadline,
                "offline_days_remaining": rem_days,
                "message": _(
                    "Ultra Licensing server temporarily unreachable; operating on verified cached lease (%d offline day(s) remaining).",
                    rem_days,
                ),
            }
        return {
            "state": "valid_cached",
            "allow_premium": True,
            "preserve_customer_data": True,
            "next_check_at": deadline,
            "offline_days_remaining": rem_days,
            "message": _("Verified signed cached lease active (next mandatory check %s UTC).", deadline),
        }

    def action_run_offline_validation(self, now=None, authority_unreachable: bool = False):
        """Run automatic 14-day local validation sweep and persist resulting state (superuser/admin only)."""
        if not self.env.su and not self.env.user.has_group("base.group_system"):
            raise AccessError(_("System Administrator access is required to run license validation."))
        now_dt = now or fields.Datetime.now()
        results = []
        for rec in self:
            res = rec.evaluate_offline_state(now=now_dt, authority_unreachable=authority_unreachable)
            vals = {
                "offline_validation_state": res["state"],
                "last_offline_sweep_at": now_dt,
                "customer_data_preserved": True,
            }
            if res.get("next_check_at"):
                vals["next_offline_check_at"] = res["next_check_at"]
            rec.sudo().write(vals)
            results.append(res)
        return results[0] if len(results) == 1 else results

    @api.model
    def _cron_automatic_offline_validation(self):
        """Daily scheduled cron ensuring mandatory <=14-day offline verification across every instance."""
        records = self.sudo().search([])
        for rec in records:
            res = rec.action_run_offline_validation()
            _logger.info("kornte_engine 14-day automatic offline check: state=%s allow_premium=%s", res["state"], res["allow_premium"])
        return True

    def get_safe_deactivation_summary(self):
        """Return explicit server-side proof of safe deactivation guarantees."""
        self.ensure_one()
        return {
            "customer_data_deleted": False,
            "attachments_deleted": False,
            "audit_trail_preserved": True,
            "auto_uninstall_triggered": False,
            "admin_access_preserved": True,
            "safe_read_and_export_allowed": True,
            "offline_validation_state": self.offline_validation_state,
            "authority_url": self.authority_url,
        }


class KornteInstanceAllocation(models.Model):
    """Tracks multiple licensed Kornte instances per entitlement across environments
    (production, staging, development, DR, on-prem, cloud, hybrid) with strict cap enforcement."""

    _name = "kornte.instance.allocation"
    _description = "Licensed Kornte Instance Allocation"
    _order = "environment asc, create_date desc"

    name = fields.Char(string="Instance Label", required=True)
    instance_code = fields.Char(
        string="Installation ID",
        required=True,
        copy=False,
        index=True,
        default=lambda self: f"INST-{uuid.uuid4().hex[:16].upper()}",
    )
    environment = fields.Selection(DEPLOYMENT_ENV_SELECTION, required=True, default="production", index=True)
    commercial_model = fields.Selection(COMMERCIAL_MODEL_SELECTION, required=True, default="subscription")
    canonical_hostname = fields.Char(string="Canonical Hostname", required=True)
    company_id = fields.Many2one("res.company", string="Primary Company", default=lambda self: self.env.company)
    counts_toward_cap = fields.Boolean(
        string="Counts Toward License Cap",
        default=True,
        help="DR standby or approved non-production environments may follow agreement-specific quotas.",
    )
    state = fields.Selection(
        [
            ("pending", "Pending Activation"),
            ("active", "Active"),
            ("suspended", "Suspended (Data Preserved)"),
            ("decommissioned", "Decommissioned / Transferred"),
        ],
        default="active",
        required=True,
        index=True,
    )
    last_verified_at = fields.Datetime(string="Last Authority Verification", default=fields.Datetime.now)
    next_check_due_at = fields.Datetime(
        string="Next 14-Day Check Due",
        default=lambda self: fields.Datetime.now() + timedelta(days=14),
    )
    last_seen_ip = fields.Char(
        string="Last Seen IP (Supplementary Only)",
        help="Recorded strictly as a supplementary anomaly signal; never used as sole installation identity.",
    )
    local_agent_mac_hash = fields.Char(
        string="Local-Agent MAC SHA-256 (Optional)",
        readonly=True,
        help="Only populated by an authorized local network agent on managed premises; never fetched over the public internet.",
    )
    notes = fields.Text()

    _code_uniq = models.Constraint("UNIQUE(instance_code)", "Installation ID must be unique.")

    @api.model_create_multi
    def create(self, vals_list):
        Local = self.env["kornte.local.license"].sudo()
        lic = Local.search([], limit=1)
        is_platform = Local._is_main_licensing_platform()
        cap = int(lic.max_instances) if lic and lic.max_instances else 10
        current_active = self.sudo().search_count([("state", "=", "active"), ("counts_toward_cap", "=", True)])
        adding = sum(
            1 for v in vals_list
            if v.get("state", "active") == "active" and v.get("counts_toward_cap", True)
        )
        if not is_platform and lic and (current_active + adding) > cap:
            raise ValidationError(_(
                "Instance allocation cap exceeded (%d active + %d requested > %d authorized). "
                "Decommission an unused instance or expand your allocation in Ultra Licensing.",
                current_active, adding, cap,
            ))
        for vals in vals_list:
            if vals.get("canonical_hostname"):
                ch = canonicalize_hostname(vals["canonical_hostname"])
                if not ch:
                    raise ValidationError(_("Invalid canonical hostname: %s", vals["canonical_hostname"]))
                vals["canonical_hostname"] = ch
        return super().create(vals_list)

    def register_local_agent_mac(self, mac_address: str, agent_verified: bool = False):
        """Record hashed MAC strictly when supplied by an authorized local agent (never remote internet)."""
        self.ensure_one()
        if not agent_verified:
            raise AccessError(_("MAC addresses may only be recorded via an authorized local agent on a managed network."))
        cleaned = (mac_address or "").strip().lower()
        if not _MAC_RE.match(cleaned):
            raise ValidationError(_("Invalid MAC address format."))
        digest = hashlib.sha256(cleaned.encode("utf-8")).hexdigest()
        self.sudo().write({"local_agent_mac_hash": digest})
        return digest

    def _resolve_central_authority_url(self) -> tuple[str, bool]:
        """Resolve central authority URL consistently across kornte_engine, local license, and marketplace params."""
        icp = self.env["ir.config_parameter"].sudo()
        allow_dev = icp.get_param("kornte_engine.allow_dev_authority", "false").lower() == "true"
        url = (icp.get_param("kornte_engine.central_authority_url") or "").strip()
        if not url:
            url = (icp.get_param("kornte_engine.licensing_authority_url") or "").strip()
        if not url:
            local = self.env["kornte.local.license"].sudo().search([], limit=1)
            if local and getattr(local, "authority_url", None):
                url = local.authority_url.strip()
        if not url:
            url = (icp.get_param("kornte_marketplace.central_authority_url") or "").strip()
        if not url:
            url = "https://ultrademark.com/wp-json/ultra-licensing/v2"
        return url.rstrip("/"), allow_dev

    @staticmethod
    def _build_rest_route_fallback_url(base_url: str, path: str) -> str:
        """Build WordPress rewrite-free fallback URL (/index.php?rest_route=/ultra-licensing/v2/...).
        Works even when Permalinks are Plain, .htaccess is missing, or Nginx lacks try_files —
        wp-json is a virtual WordPress route, never a physical folder on disk."""
        parsed = urlparse(base_url)
        if not parsed.scheme or not parsed.netloc:
            return ""
        if "rest_route=" in (parsed.query or ""):
            return ""
        marker = "/wp-json/"
        if marker not in parsed.path:
            return ""
        route_prefix = parsed.path.split(marker, 1)[1].strip("/")
        clean_path = (path or "").strip()
        if not clean_path.startswith("/"):
            clean_path = "/" + clean_path
        return f"{parsed.scheme}://{parsed.netloc}/index.php?rest_route=/{route_prefix}{clean_path}"

    def _central_authority_request(self, method: str, path: str, payload: dict | None = None, timeout: int = 12) -> dict:
        """Authenticated backend-only service-to-service request to the single central licensing authority.
        Privileged credentials stay strictly in server ir.config_parameter and are never exposed to UI."""
        import json as _json
        import secrets as _secrets
        import socket as _socket
        import ssl as _ssl
        import time as _time
        import urllib.error as _err
        import urllib.request as _req

        icp = self.env["ir.config_parameter"].sudo()
        base_url, allow_dev = self._resolve_central_authority_url()
        ok, _host, msg = is_approved_authority_url(base_url, allow_dev=allow_dev)
        if not ok:
            _logger.warning("Ultra Licensing authority URL rejected: %s (%s)", base_url, msg)
            return {
                "_network_error": True,
                "_error_kind": "CONFIG_INVALID_URL",
                "_authority_url": base_url,
                "message": msg,
            }
        svc_key = (icp.get_param("kornte_engine.authority_service_token") or "").strip()
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "Kornte-ERP/2.0 (kornte_engine/2.7.5)",
            "X-ULIC-Timestamp": str(int(_time.time())),
            "X-ULIC-Nonce": _secrets.token_hex(16),
            "X-ULIC-Product": "kornte-erp/2.0",
        }
        if svc_key:
            headers["X-Ultra-Licensing-Key"] = svc_key
        data = _json.dumps(payload).encode("utf-8") if payload is not None else None
        full_url = base_url + path

        class _ApprovedRedirectHandler(_req.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg_txt, hdrs, newurl):
                r_ok, _r_host, r_msg = is_approved_authority_url(newurl, allow_dev=allow_dev)
                if not r_ok:
                    raise _err.URLError(f"Redirect blocked outside approved authority boundary: {r_msg}")
                # Preserve POST method, JSON body, and auth/replay headers across canonical redirects
                # (e.g. https://ultrademark.com -> https://www.ultrademark.com).
                new_headers = {k: v for k, v in req.headers.items() if k.lower() != "host"}
                return _req.Request(
                    newurl,
                    data=req.data,
                    headers=new_headers,
                    origin_req_host=req.origin_req_host,
                    unverifiable=True,
                    method=req.get_method(),
                )

        opener = _req.build_opener(_ApprovedRedirectHandler)

        def _do_open(target_url: str) -> dict:
            request_obj = _req.Request(target_url, data=data, headers=headers, method=method.upper())
            try:
                with opener.open(request_obj, timeout=timeout) as resp:
                    raw = resp.read().decode("utf-8")
                    return _json.loads(raw) if raw else {}
            except _err.HTTPError as exc:
                err_raw = ""
                try:
                    err_raw = exc.read().decode("utf-8", errors="replace")
                    body = _json.loads(err_raw) if err_raw else {}
                except Exception:
                    body = {"message": (err_raw[:200].strip() or str(exc))}
                body.setdefault("http_status", exc.code)
                body.setdefault("_authority_url", target_url)
                if exc.code >= 500:
                    body["_network_error"] = True
                    body["_error_kind"] = f"HTTP_{exc.code}"
                    _logger.warning("Ultra Licensing authority HTTP %s on %s: %s", exc.code, target_url, str(body.get("message", ""))[:200])
                return body
            except _err.URLError as exc:
                reason = exc.reason
                if isinstance(reason, _ssl.SSLError):
                    kind = "TLS_ERROR"
                elif isinstance(reason, (TimeoutError, _socket.timeout)):
                    kind = "TIMEOUT"
                elif isinstance(reason, _socket.gaierror):
                    kind = "DNS_ERROR"
                else:
                    kind = "CONNECTION_ERROR"
                detail = str(reason or exc)[:240]
                _logger.warning("Ultra Licensing authority %s on %s: %s", kind, target_url, detail)
                return {
                    "_network_error": True,
                    "_error_kind": kind,
                    "_authority_url": target_url,
                    "message": detail,
                }
            except Exception as exc:
                kind = "TIMEOUT" if isinstance(exc, (TimeoutError, _socket.timeout)) else "CONNECTION_ERROR"
                detail = f"{type(exc).__name__}: {str(exc)[:220]}"
                _logger.warning("Ultra Licensing authority %s on %s: %s", kind, target_url, detail)
                return {
                    "_network_error": True,
                    "_error_kind": kind,
                    "_authority_url": target_url,
                    "message": detail,
                }

        result = _do_open(full_url)
        # If pretty /wp-json/ route returns 404/405 (Plain Permalinks, missing .htaccess, or Nginx
        # rewrite mismatch — wp-json is a virtual WordPress route, NOT a folder on disk),
        # automatically retry the built-in rewrite-free WordPress endpoint index.php?rest_route=...
        if result.get("http_status") in (404, 405):
            fallback_url = self._build_rest_route_fallback_url(base_url, path)
            if fallback_url:
                fb_ok, _fb_host, _fb_msg = is_approved_authority_url(fallback_url, allow_dev=allow_dev)
                if fb_ok:
                    _logger.info("Pretty /wp-json route returned HTTP %s on %s; retrying rewrite-free WordPress fallback %s", result.get("http_status"), full_url, fallback_url)
                    fb_res = _do_open(fallback_url)
                    if not fb_res.get("_network_error") and fb_res.get("http_status") not in (404, 405):
                        return fb_res
                    if fb_res.get("http_status") in (404, 405):
                        fb_res["message"] = (
                            f"Both /wp-json and /index.php?rest_route= returned HTTP {fb_res.get('http_status')} on {base_url}. "
                            "Note: 'wp-json' is a virtual WordPress route (never a physical folder in WP root). "
                            "Confirm the ultra-licensing plugin is active on WordPress, check Settings → Permalinks → Post name, "
                            "or copy the verify-only Public JWKS JSON directly from WP Admin → Ultra Licensing → Settings & Cryptographic Keys."
                        )
                        return fb_res
        return result

    def activate_by_key_central(self, license_key: str, domain: str = "", product_slug: str = "kornte-erp") -> dict:
        """Option A: Activate a Kornte installation using a KRNT-* (or legacy KRN-*) key via central authority."""
        from ..services.asset_ownership_policy import validate_kornte_license_key
        clean_key = (license_key or "").strip().upper()
        ok, prefix, msg = validate_kornte_license_key(clean_key)
        if not ok:
            return {"valid": False, "error_code": "FAMILY_MISMATCH", "message": msg}
        local = self.env["kornte.local.license"].sudo()._get_or_create_singleton()
        host = canonicalize_hostname(domain) or canonicalize_hostname(
            self.env["ir.config_parameter"].sudo().get_param("web.base.url", "")
        ) or "localhost"
        binding = local.get_local_installation_binding() if hasattr(local, "get_local_installation_binding") else {}
        resp = self._central_authority_request("POST", "/licenses/activate", {
            "license_key": clean_key,
            "product_slug": product_slug,
            "product_family": "kornte",
            "domain": host,
            "installation_id": binding.get("installation_id") or "",
            "instance_uuid": binding.get("installation_id") or "",
            "platform_version": "2.0",
        })
        if resp.get("_network_error"):
            err_kind = resp.get("_error_kind") or "CONNECTION_ERROR"
            auth_url = resp.get("_authority_url") or self._resolve_central_authority_url()[0]
            raw_detail = (resp.get("message") or "").strip()
            hints = {
                "CONFIG_INVALID_URL": f"Configured licensing URL is invalid ({raw_detail}). Set System Parameter 'kornte_engine.central_authority_url' to a valid https:// URL.",
                "DNS_ERROR": f"DNS lookup failed for {auth_url} ({raw_detail}). Check server DNS/internet access or use Option B (.klic file).",
                "TLS_ERROR": f"TLS/SSL verification failed contacting {auth_url} ({raw_detail}). Check CA certificates/server clock or use Option B (.klic file).",
                "TIMEOUT": f"Connection to {auth_url} timed out. Confirm outbound HTTPS (443) is open and the licensing endpoint is reachable, or use Option B (.klic file).",
                "CONNECTION_ERROR": f"Could not connect to {auth_url} ({raw_detail}). Check outbound HTTPS/firewall rules or use Option B (.klic file).",
            }
            if err_kind.startswith("HTTP_"):
                detail_msg = f"Licensing server at {auth_url} returned {err_kind.replace('_', ' ')} ({raw_detail}). Check the WordPress ultra-licensing plugin logs or retry shortly."
            else:
                detail_msg = hints.get(err_kind, f"Licensing server at {auth_url} could not be reached ({raw_detail}).")
            diag_vals = {}
            if "authority_reachable" in local._fields:
                diag_vals["authority_reachable"] = False
            if "last_connection_error" in local._fields:
                diag_vals["last_connection_error"] = f"{err_kind}: {raw_detail}"[:180]
            if diag_vals:
                local.sudo().write(diag_vals)
            return {
                "valid": False,
                "error_code": "AUTHORITY_UNAVAILABLE",
                "error_kind": err_kind,
                "authority_url": auth_url,
                "message": f"Licensing verification service is temporarily unavailable. Existing valid cached state is preserved. [{err_kind}] {detail_msg}",
            }
        if not resp.get("success"):
            return {
                "valid": False,
                "error_code": resp.get("error") or "ACTIVATION_FAILED",
                "message": resp.get("message") or "License key activation declined.",
            }
        now_dt = fields.Datetime.now()
        vals = {
            "last_online_sync_at": now_dt,
            "next_offline_check_at": now_dt + timedelta(days=14),
            "offline_validation_state": "valid_cached",
            "is_explicitly_revoked": False,
            "revocation_reason": False,
            "authority_reachable": True,
            "last_connection_error": False,
        }
        if resp.get("signed_token"):
            vals["lease_token"] = resp["signed_token"]
        local.sudo().write({k: v for k, v in vals.items() if k in local._fields})
        return {
            "valid": True,
            "activated": True,
            "activation_method": "license_key",
            "license_key": resp.get("license_key") or clean_key,
            "key_prefix": resp.get("key_prefix") or prefix,
            "product_family": "kornte",
            "product": resp.get("product") or product_slug,
            "domain": resp.get("domain") or host,
            "expires_at": resp.get("expires_at"),
            "max_users": int(resp.get("max_users") or 0),
            "max_ess_users": int(resp.get("max_ess_users") or 0),
            "ess_tier": resp.get("ess_tier") or "none",
            "entitled_products": resp.get("entitled_products") or [resp.get("product") or product_slug],
            "portal_url": resp.get("portal_url") or "https://kornte.ultrademark.com/account/licenses",
            "purchase_url": resp.get("purchase_url") or "https://kornte.ultrademark.com/apps",
            "status": "active",
            "message": "Kornte license activated successfully.",
        }

    def action_decommission(self):
        if not self.env.su and not self.env.user.has_group("kornte_license.group_ultrademark_platform_admin"):
            raise AccessError(_("Only internal Ultrademark platform operators may decommission instance allocations."))
        for rec in self:
            rec.state = "decommissioned"


class KornteIdentityMigration(models.Model):
    """Auditable workflow for authorized instance migration, domain transfer, staging clone,
    disaster recovery failover, and hardware recovery without resetting 14-day trials."""

    _name = "kornte.identity.migration"
    _description = "Authorized Installation Migration & Recovery Workflow"
    _order = "create_date desc, id desc"

    reference = fields.Char(
        required=True,
        readonly=True,
        copy=False,
        default=lambda self: f"MIG-{uuid.uuid4().hex[:8].upper()}",
    )
    workflow_type = fields.Selection(
        [
            ("migration", "Server / Cloud Migration"),
            ("domain_transfer", "Authorized Domain Transfer"),
            ("staging_clone", "Staging / UAT Clone"),
            ("disaster_recovery", "Disaster Recovery Failover"),
            ("hardware_recovery", "Hardware Replacement Recovery"),
        ],
        required=True,
        default="migration",
    )
    allocation_id = fields.Many2one("kornte.instance.allocation", string="Instance Allocation", ondelete="set null")
    source_hostname = fields.Char(required=True)
    target_hostname = fields.Char(required=True)
    reason = fields.Text(required=True)
    requested_by_id = fields.Many2one("res.users", default=lambda self: self.env.user, readonly=True)
    approved_by_id = fields.Many2one("res.users", readonly=True)
    approved_at = fields.Datetime(readonly=True)
    preserves_trial_anchor = fields.Boolean(
        string="Preserves Original 14-Day Trial Anchor",
        default=True,
        readonly=True,
    )
    state = fields.Selection(
        [
            ("draft", "Draft"),
            ("approved", "Approved"),
            ("completed", "Completed"),
            ("rejected", "Rejected"),
        ],
        default="draft",
        required=True,
        index=True,
    )

    def action_approve_and_apply(self):
        if not self.env.su and not self.env.user.has_group("kornte_license.group_ultrademark_platform_admin"):
            raise AccessError(_("Only internal Ultrademark platform operators may approve installation migrations."))
        for rec in self:
            target = canonicalize_hostname(rec.target_hostname)
            if not target:
                raise ValidationError(_("Invalid target canonical hostname: %s", rec.target_hostname))
            if rec.allocation_id:
                rec.allocation_id.sudo().write({
                    "canonical_hostname": target,
                    "last_verified_at": fields.Datetime.now(),
                    "next_check_due_at": fields.Datetime.now() + timedelta(days=14),
                })
            rec.write({
                "target_hostname": target,
                "approved_by_id": self.env.user.id,
                "approved_at": fields.Datetime.now(),
                "state": "completed",
            })
        return True
