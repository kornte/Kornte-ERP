# -*- coding: utf-8 -*-
"""Mandatory Server-Side Premium Application Enforcement (kornte_engine).

Enforces entitlements across:
1. Installation (``ir.module.module.button_immediate_install``) — starts/resumes the
   immutable 14-day anti-reset trial; blocks reinstalling an app whose trial expired
   without an active signed license.
2. Module initialization & backend methods (``enforce_premium_app`` + ``@require_premium_app``).
3. Model operations (``kornte.premium.enforced.mixin``) — blocks create/write/unlink on
   expired premium apps while **strictly preserving customer read/export access**.
4. APIs & RPC endpoints (``assert_rpc_entitled``).
5. Scheduled tasks / background jobs (``ir.cron._callback``) — pauses expired premium cron
   jobs cleanly with audit trail without affecting core/open-source or other apps.
6. Open-source / community / OCA modules (``LGPL-3``, ``AGPL-3``, ``GPL-*``, ``MIT``,
   ``BSD-*``, ``Apache-*``, ``MPL-*``) are NEVER subject to KPL-1 licensing checks.
7. Concurrent user session caps (``max_concurrent_users``) complementing the advisory-locked
   named user seat enforcement in ``license_local.py``.
"""

from functools import wraps
import logging

from kornte import api, fields, models, _
from kornte.exceptions import AccessError
from kornte.tools import config as kornte_config

from ..services.canonical_registry import (
    BOOTSTRAP_EXEMPT_MODULES,
    CANONICAL_KPL1_MODULES,
    ENFORCED_PREMIUM_MODULES,
    compute_integrity_manifest,
    is_canonical_premium_module,
)
from ..services.entitlements import (
    app_entitlement_enabled,
    is_open_source_license_tag,
)

_logger = logging.getLogger(__name__)

# Read-only ORM / RPC methods always permitted so customer data is NEVER locked out.
READ_ONLY_RPC_METHODS = frozenset({
    "read", "search", "search_read", "web_search_read", "search_count",
    "fields_get", "get_views", "get_view", "web_read", "read_group",
    "formatted_read_group", "web_read_group", "export_data", "get_metadata",
    "default_get", "onchange", "name_search", "fetch", "exists", "check_access",
})


def require_premium_app(app_code, point="method", allow_read=False):
    """Decorator enforcing server-side premium app entitlement on backend methods & RPCs.

    Cannot be bypassed by UI/frontend modifications.
    """
    def decorator(fn):
        @wraps(fn)
        def wrapper(self, *args, **kwargs):
            env = getattr(self, "env", None)
            if env is None:
                from kornte.http import request
                env = request.env
            env["kornte.local.license"].sudo().enforce_premium_app(
                app_code, point=point, allow_read=allow_read,
            )
            return fn(self, *args, **kwargs)
        return wrapper
    return decorator


def assert_rpc_entitled(env, app_code, allow_read=False):
    """Fail-closed helper for HTTP / JSON-RPC controller endpoints belonging to premium apps."""
    return env["kornte.local.license"].sudo().enforce_premium_app(
        app_code, point="rpc", allow_read=allow_read,
    )


class KornteLocalLicenseEnforcement(models.Model):
    """Extends ``kornte.local.license`` with 14-day anti-reset trial & multi-point enforcement."""

    _inherit = "kornte.local.license"

    @api.model
    def _is_module_open_source(self, code):
        """Determine whether ``code`` is open-source / community / OCA.

        SECURITY: Canonical KPL-1 modules listed in the core server-side registry
        (``kornte.kornte_entitlement_guard.CANONICAL_KPL1_MODULES``) can NEVER be
        reclassified as open-source by editing a local ``__manifest__.py`` file or
        mutating ``ir.module.module.license``.
        """
        norm = (code or "").strip()
        if norm in CANONICAL_KPL1_MODULES:
            return False
        if "kornte.license.app" in self.env:
            app = self.env["kornte.license.app"].sudo().search([("technical_name", "=", norm)], limit=1)
            if app and not app.requires_license:
                return True
            if app and app.requires_license:
                return False
        if "ir.module.module" in self.env:
            mod = self.env["ir.module.module"].sudo().search([("name", "=", norm)], limit=1)
            if mod and is_open_source_license_tag(mod.license):
                return True
        return False

    @api.model
    def verify_kornte_engine_integrity(self):
        """Compute SHA-256 hashes of critical Kornte Engine files and record audit event."""
        manifest = compute_integrity_manifest()
        ICP = self.env["ir.config_parameter"].sudo()
        baseline = ICP.get_param("kornte_engine.integrity_bundle_sha256")
        if not baseline:
            ICP.set_param("kornte_engine.integrity_bundle_sha256", manifest["bundle_sha256"])
            status = "baseline_recorded"
        elif manifest["missing_files"]:
            status = "tamper_missing_files"
        elif baseline != manifest["bundle_sha256"]:
            status = "changed_since_baseline"
        else:
            status = "verified"
        if "kornte.runtime.enforcement.audit" in self.env:
            self.env["kornte.runtime.enforcement.audit"].sudo().record(
                "kornte_engine",
                "init",
                "allowed" if status in ("verified", "baseline_recorded") else "denied",
                reason=f"Integrity check={status} bundle={manifest['bundle_sha256'][:16]} missing={manifest['missing_files']}",
            )
        return {**manifest, "status": status, "baseline_sha256": baseline or manifest["bundle_sha256"]}

    @api.model
    def _should_enforce_orm_mutation(self, model_self, app_code):
        if not app_code or app_code in BOOTSTRAP_EXEMPT_MODULES or app_code not in ENFORCED_PREMIUM_MODULES:
            return False
        if self._is_main_licensing_platform():
            return False
        ctx = model_self.env.context
        if (
            ctx.get("install_mode")
            or ctx.get("module")
            or ctx.get("_kornte_in_entitlement_check")
            or ctx.get("kornte_skip_entitlement_hook")
            or not getattr(model_self.env.registry, "ready", False)
        ):
            return False
        if kornte_config.get("test_enable") and not ctx.get("kornte_enforce_in_test"):
            # During automated tests without explicit enforcement flag, only block if
            # an explicit trial row was moved to expired/revoked/tampered by the test.
            Trial = model_self.env["kornte.runtime.trial"].sudo()
            db_uuid = Trial._current_db_uuid()
            t = Trial.search([("app_technical_name", "=", app_code), ("db_uuid", "=", db_uuid)], limit=1)
            return bool(t and t.state in ("expired", "revoked", "tampered"))
        return True

    def _register_hook(self):
        """Automatically wrap create/write/unlink on all models originating from canonical KPL-1 modules.

        Read/search/export methods are intentionally NEVER blocked so customer data remains
        accessible and exportable even after trial/subscription expiry.
        """
        super()._register_hook()
        registry = self.env.registry
        wrapped_count = 0
        for model_name, model_cls in list(registry.items()):
            if getattr(model_cls, "_abstract", False) or getattr(model_cls, "_transient", False):
                continue
            orig_mod = getattr(model_cls, "_original_module", None) or getattr(model_cls, "_module", None)
            if not is_canonical_premium_module(orig_mod):
                continue
            if getattr(model_cls, "_kornte_orm_guard_wrapped", False):
                continue

            def _make_guard(orig_fn, mod_code, op_label):
                @wraps(orig_fn)
                def _guarded(rec_self, *args, **kwargs):
                    Local = rec_self.env["kornte.local.license"].sudo().with_context(_kornte_in_entitlement_check=True)
                    if Local._should_enforce_orm_mutation(rec_self, mod_code):
                        Local.enforce_premium_app(mod_code, point=op_label)
                    return orig_fn(rec_self, *args, **kwargs)
                return _guarded

            model_cls.create = api.model_create_multi(_make_guard(model_cls.create, orig_mod, "model_write"))
            model_cls.write = _make_guard(model_cls.write, orig_mod, "model_write")
            model_cls.unlink = _make_guard(model_cls.unlink, orig_mod, "model_write")
            model_cls._kornte_orm_guard_wrapped = True
            wrapped_count += 1
        if wrapped_count:
            _logger.info("Kornte Engine active: automatic ORM mutation guard attached to %d canonical KPL-1 model(s).", wrapped_count)

    @api.model
    def has_app_entitlement(self, app_technical_name):
        """Single server-side entitlement decision:
        1. Open-source / OCA / community -> True unconditionally.
        2. Valid signed offline Ed25519 lease (active or within offline grace) -> True.
        3. Authentic, unexpired, non-tampered 14-day ``kornte.runtime.trial`` -> True.
        4. Otherwise -> False (fail-closed).
        """
        if not isinstance(app_technical_name, str) or not app_technical_name.strip():
            return False
        if self._is_main_licensing_platform():
            return True
        code = app_technical_name.strip()

        # 1. Open-source / OCA / third-party unconditional protection
        if self._is_module_open_source(code):
            return True

        # 2. Signed offline Ed25519 lease check (handles grace period & revocation)
        claims = self._current_claims()
        if claims and app_entitlement_enabled(claims, code):
            # Auto-mark trial converted if one existed
            self.env["kornte.runtime.trial"].sudo().mark_converted(code, claims.get("sub") or "signed-lease")
            return True

        # 3. Authentic, already-started 14-day anti-reset trial check
        if self.env["kornte.runtime.trial"].sudo().is_trial_active(code):
            return True

        return False

    @api.model
    def get_app_entitlement_status(self, app_technical_name):
        """Return structured entitlement status for backend enforcement, UI banners, & diagnostics."""
        code = (app_technical_name or "").strip()
        base_portal = (
            self.env["ir.config_parameter"].sudo().get_param("kornte_engine.ultra_licensing_portal_url")
            or "https://kornte.ultrademark.com/account/licenses"
        ).rstrip("/")
        purchase_url = f"{base_portal}?product={code}" if code else base_portal
        if not code:
            return {"app": code, "entitled": False, "state": "invalid", "data_preserved": True, "purchase_url": purchase_url}
        if self._is_main_licensing_platform():
            return {
                "app": code,
                "entitled": True,
                "state": "platform_authority",
                "unlimited": True,
                "in_offline_grace": False,
                "data_preserved": True,
                "purchase_url": purchase_url,
            }
        if self._is_module_open_source(code):
            return {"app": code, "entitled": True, "state": "open_source", "data_preserved": True, "purchase_url": purchase_url}
        if code in BOOTSTRAP_EXEMPT_MODULES:
            return {"app": code, "entitled": True, "state": "platform_core", "data_preserved": True, "purchase_url": purchase_url}

        claims = self._current_claims()
        if claims and app_entitlement_enabled(claims, code):
            rec = self.sudo().search([], limit=1)
            in_grace = bool(rec and rec.in_offline_grace)
            return {
                "app": code,
                "entitled": True,
                "state": "grace" if in_grace else "licensed",
                "license_sub": claims.get("sub"),
                "in_offline_grace": in_grace,
                "data_preserved": True,
                "purchase_url": purchase_url,
            }

        db_uuid = self.env["kornte.runtime.trial"].sudo()._current_db_uuid()
        trial = self.env["kornte.runtime.trial"].sudo().search([
            ("app_technical_name", "=", code),
            ("db_uuid", "=", db_uuid),
        ], limit=1)
        if trial:
            st = trial._refresh_state()
            return {
                "app": code,
                "entitled": st == "active",
                "state": "trial" if st == "active" else st,
                "days_remaining": trial.days_remaining,
                "trial_expires_at": fields.Datetime.to_string(trial.expires_at) if trial.expires_at else False,
                "reinstall_count": trial.reinstall_count,
                "data_preserved": True,
                "purchase_url": purchase_url,
            }

        return {
            "app": code,
            "entitled": False,
            "state": "unlicensed",
            "days_remaining": 0,
            "data_preserved": True,
            "purchase_url": purchase_url,
        }

    @api.model
    def enforce_premium_app(self, app_technical_name, point="method", allow_read=False):
        """Strict server-side enforcement gate.

        When ``allow_read=True``, existing customer records remain readable/exportable even
        after trial or license expiry (customer data preservation policy). Mutations, APIs,
        workflows, and background tasks fail closed with ``AccessError``.
        """
        code = (app_technical_name or "").strip()
        if code in BOOTSTRAP_EXEMPT_MODULES or self._is_module_open_source(code):
            return True
        if allow_read:
            return True

        # Delegate authoritative licensing decision to kornte_license
        if "kornte.license.app.registry" in self.env:
            return self.env["kornte.license.app.registry"].sudo().assert_app_entitled(code, allow_read=allow_read)

        status = self.get_app_entitlement_status(code)
        if status["entitled"]:
            if status["state"] == "grace":
                self.env["kornte.runtime.enforcement.audit"].sudo().record(
                    code, point, "grace", reason="Authorized within offline renewal grace period.",
                )
            return True

        reason = f"Premium app '{code}' state={status['state']} (existing customer data preserved)."
        self.env["kornte.runtime.enforcement.audit"].sudo().record(
            code, point, "denied", reason=reason,
        )
        raise AccessError(_(
            "Premium application '%(app)s' requires an active Kornte License entitlement "
            "(current status: %(st)s). Existing customer data is preserved in read-only mode. "
            "Activate a signed license under Kornte License -> License Status & Activation.",
            app=code, st=status["state"],
        ))

    @api.model
    def enforce_concurrent_session(self, user_id, raw_session_id, app_code="_global"):
        """Check ``max_concurrent_users`` claim from the active signed lease (if configured)."""
        if self._is_main_licensing_platform():
            return self.env["kornte.runtime.session"].sudo().acquire_session(
                user_id=user_id,
                raw_session_id=raw_session_id,
                app_code=app_code,
                max_concurrent=0,
            )
        claims = self._current_claims()
        max_conc = 0
        if isinstance(claims, dict):
            limits = claims.get("limits") or {}
            ent = claims.get("entitlements") or {}
            raw = limits.get("max_concurrent_users")
            if raw is None:
                raw = ent.get("max_concurrent_users")
            if isinstance(raw, int) and not isinstance(raw, bool) and raw > 0:
                max_conc = raw
            # Per-app override in KRNL2 apps map
            top_apps = claims.get("apps") or {}
            if app_code != "_global" and isinstance(top_apps.get(app_code), dict):
                app_conc = top_apps[app_code].get("max_concurrent_users")
                if isinstance(app_conc, int) and not isinstance(app_conc, bool) and app_conc > 0:
                    max_conc = app_conc
        return self.env["kornte.runtime.session"].sudo().acquire_session(
            user_id=user_id,
            raw_session_id=raw_session_id,
            app_code=app_code,
            max_concurrent=max_conc,
        )


class KorntePremiumEnforcedMixin(models.AbstractModel):
    """Reusable mixin for premium KPL-1 models.

    Blocks create/write/unlink once trial/license expires while preserving read/search/export
    access so customer business data is NEVER held hostage or deleted.
    """

    _name = "kornte.premium.enforced.mixin"
    _description = "Kornte Premium Server-Side Enforcement Mixin"

    _kornte_premium_app = None  # Subclasses set e.g. "kornte_insurance"

    def _check_kornte_mutation_entitlement(self, op="model_write"):
        app_code = self._kornte_premium_app or (getattr(self, "_module", None) or "")
        if not app_code or app_code in BOOTSTRAP_EXEMPT_MODULES:
            return True
        if self.env.context.get("install_mode") or self.env.context.get("module"):
            return True
        return self.env["kornte.local.license"].sudo().enforce_premium_app(app_code, point=op)

    @api.model_create_multi
    def create(self, vals_list):
        self._check_kornte_mutation_entitlement("model_write")
        return super().create(vals_list)

    def write(self, vals):
        self._check_kornte_mutation_entitlement("model_write")
        return super().write(vals)

    def unlink(self):
        self._check_kornte_mutation_entitlement("model_write")
        return super().unlink()


class IrModuleModuleEnforcement(models.Model):
    """Installation-time enforcement: auto-starts immutable 14-day trial & blocks reinstall reset."""

    _inherit = "ir.module.module"

    def _kornte_engine_check_install_entitlement(self):
        Trial = self.env["kornte.runtime.trial"].sudo()
        Local = self.env["kornte.local.license"].sudo()
        if Local._is_main_licensing_platform():
            return
        for mod in self:
            if not mod.name or mod.name in BOOTSTRAP_EXEMPT_MODULES:
                continue
            canonical_kpl = is_canonical_premium_module(mod.name)
            if not canonical_kpl:
                if is_open_source_license_tag(mod.license):
                    continue
                if (mod.license or "").strip().upper() != "KPL-1":
                    continue
            elif is_open_source_license_tag(mod.license):
                # Tamper attempt: someone changed a canonical KPL-1 module's manifest license!
                self.env["kornte.runtime.enforcement.audit"].sudo().record(
                    mod.name,
                    "install",
                    "denied",
                    reason=f"Manifest license tamper detected: declared '{mod.license}' vs canonical 'KPL-1'.",
                )
            # If already covered by a valid signed lease, allow immediately
            claims = Local._current_claims()
            if claims and app_entitlement_enabled(claims, mod.name):
                Trial.mark_converted(mod.name, claims.get("sub") or "signed-lease")
                continue
            # Check/start the immutable 14-day trial (reinstall CANNOT reset!)
            had_before = bool(Trial.search([
                ("app_technical_name", "=", mod.name),
                ("db_uuid", "=", Trial._current_db_uuid()),
            ], limit=1))
            trial = Trial.start_or_get_trial(mod.name, is_reinstall=had_before)
            if trial.state != "active":
                self.env["kornte.runtime.enforcement.audit"].sudo().record(
                    mod.name,
                    "install",
                    "denied",
                    reason=f"Blocked reinstall/activation: prior 14-day trial is '{trial.state}' (started {trial.started_at}).",
                )
                raise AccessError(_(
                    "Cannot activate premium application '%(app)s': its 14-day evaluation trial "
                    "already ended on %(exp)s (status: %(st)s). Reinstalling does not reset a trial. "
                    "Obtain or manage your Kornte license at https://kornte.ultrademark.com/account/licenses?product=%(app)s.",
                    app=mod.name, exp=trial.expires_at, st=trial.state,
                ))

    def button_install(self):
        if not self.env.context.get("kornte_skip_trial_gate_bootstrap"):
            self._kornte_engine_check_install_entitlement()
        return super().button_install()


# Security housekeeping crons that expire stale tokens/sessions MUST keep running
# even when the owning commercial module is unlicensed or expired; commercial feature
# crons remain strictly fail-closed.
SECURITY_HOUSEKEEPING_CRON_XMLIDS = frozenset({
    "kornte_ess.cron_ess_cleanup_sessions",
    "hr_governace.cron_ess_cleanup_sessions",
})


class IrCronEnforcement(models.Model):
    """Scheduled task / background job enforcement for expired premium applications."""

    _inherit = "ir.cron"

    def _kornte_engine_owning_module(self):
        self.ensure_one()
        imd = self.env["ir.model.data"].sudo().search([
            ("model", "=", "ir.cron"),
            ("res_id", "=", self.id),
        ], limit=1)
        return (imd.module, f"{imd.module}.{imd.name}") if imd else (False, False)

    def _callback(self, cron_name, server_action_id):
        try:
            owner, xmlid = self._kornte_engine_owning_module() if len(self) == 1 else (False, False)
            if xmlid in SECURITY_HOUSEKEEPING_CRON_XMLIDS:
                return super()._callback(cron_name, server_action_id)
            if owner and owner not in BOOTSTRAP_EXEMPT_MODULES:
                mod = self.env["ir.module.module"].sudo().search([("name", "=", owner)], limit=1)
                is_kpl = is_canonical_premium_module(owner) or bool(mod and (mod.license or "").strip().upper() == "KPL-1")
                if is_kpl:
                    Local = self.env["kornte.local.license"].sudo()
                    status = Local.get_app_entitlement_status(owner)
                    # Fail-closed on unlicensed, expired, revoked, or tampered premium cron jobs
                    if not status["entitled"] and status["state"] in ("unlicensed", "expired", "revoked", "tampered"):
                        self.env["kornte.runtime.enforcement.audit"].sudo().record(
                            owner,
                            "cron",
                            "denied",
                            reason=f"Skipped scheduled job '{cron_name}' — app entitlement {status['state']}.",
                        )
                        _logger.warning(
                            "Kornte Engine skipped cron '%s' for %s premium app '%s' (data preserved).",
                            cron_name, status["state"], owner,
                        )
                        return
        except Exception as exc:
            _logger.debug("Cron entitlement check notice: %s", exc)
        return super()._callback(cron_name, server_action_id)
