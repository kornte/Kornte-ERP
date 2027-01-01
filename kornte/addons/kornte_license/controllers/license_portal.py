# SPDX-License-Identifier: LicenseRef-KPL-1
# -*- coding: utf-8 -*-
"""Frontend License File Upload & Activation Controller (kornte_engine).

Works 100% independently WITHOUT ``kornte_marketplace`` installed, AND works
completely offline for air-gapped local installations!

Routes:
- ``GET  /my/license-activation``           Customer portal & account licensing dashboard
- ``GET  /kornte/activate``                 Standalone local / offline activation interface
- ``GET  /my/license-activation/status``    Authenticated JSON status snapshot
- ``POST /my/license-activation/preview``   Server-side .klic upload & Ed25519 validation
- ``POST /my/license-activation/confirm``   Commits ONLY server-verified cached .klic bytes
- ``POST /my/license-activation/sync``      Online entitlement sync (outage-safe)
- ``POST /my/license-activation/deactivate``Deactivate & emit signed .kdeact transfer receipt
- ``GET  /my/license-activation/export-info`` Download sanitized current license summary JSON
- ``GET  /my/license-activation/installation-request`` Download signed .kreq for air-gapped binding

SECURITY INVARIANT:
- Never trusts license details submitted through browser forms!
- Preview step hashes & caches the exact uploaded raw bytes inside a server-side
  session store keyed by a random CSPRNG ``preview_token`` (TTL 15 min). Confirm step
  re-validates and seals those exact bytes on the server.
- Enforces user permission checks (`base.group_system` required to mutate the
  installation's license or deactivate it; regular/portal users may only view).
- Applies lightweight per-user/IP rate limiting on upload attempts.
"""

from __future__ import annotations

import json
import secrets
import time
from collections import defaultdict

from kornte import _, http
from kornte.http import request
from kornte.addons.portal.controllers.portal import CustomerPortal

from ..services.activation_file import MAX_ACTIVATION_FILE_BYTES
from ..services.asset_ownership_policy import COMMERCIAL_CHANNELS, STARTER_USER_QUANTITIES

# Bounded server-side preview token cache: token -> {uid, raw_bytes, expires_at, filename}
_PREVIEW_CACHE: dict[str, dict] = {}
_PREVIEW_TTL_SECONDS = 900
_RATE_BUCKETS: dict[str, list[float]] = defaultdict(list)
_RATE_MAX_PER_MIN = 30


def _purge_expired_previews() -> None:
    now = time.time()
    stale = [k for k, v in _PREVIEW_CACHE.items() if v["expires_at"] < now]
    for k in stale:
        _PREVIEW_CACHE.pop(k, None)
    if len(_PREVIEW_CACHE) > 200:
        for k in sorted(_PREVIEW_CACHE, key=lambda x: _PREVIEW_CACHE[x]["expires_at"])[:50]:
            _PREVIEW_CACHE.pop(k, None)


def _check_rate_limit(bucket_key: str) -> bool:
    now = time.time()
    hits = [t for t in _RATE_BUCKETS[bucket_key] if now - t < 60.0]
    if len(hits) >= _RATE_MAX_PER_MIN:
        _RATE_BUCKETS[bucket_key] = hits
        return False
    hits.append(now)
    _RATE_BUCKETS[bucket_key] = hits
    return True


def _json_response(data: dict, status: int = 200):
    return request.make_response(
        json.dumps(data, default=str),
        status=status,
        headers=[
            ("Content-Type", "application/json; charset=utf-8"),
            ("Cache-Control", "no-store"),
            ("X-Content-Type-Options", "nosniff"),
        ],
    )


def _extract_uploaded_klic_bytes() -> tuple[bytes | None, str]:
    """Read raw uploaded .klic bytes from multipart file upload or raw JSON/text body."""
    up = request.httprequest.files.get("activation_file")
    if up is not None:
        raw = up.read(MAX_ACTIVATION_FILE_BYTES + 1)
        return raw, (up.filename or "license.klic")
    ct = (request.httprequest.content_type or "").lower()
    if "application/json" in ct:
        try:
            body = json.loads(request.httprequest.get_data(as_text=True) or "{}")
            if isinstance(body, dict) and isinstance(body.get("activation_content"), str):
                return body["activation_content"].encode("utf-8"), str(body.get("filename") or "license.klic")
        except Exception:
            return None, ""
    raw_text = request.params.get("activation_content")
    if isinstance(raw_text, str) and raw_text.strip():
        return raw_text.encode("utf-8"), str(request.params.get("filename") or "license.klic")
    return None, ""


class KornteFrontendLicensePortal(CustomerPortal):
    """Injects License Activation shortcut into /my portal & serves standalone frontend activation UI."""

    def _prepare_home_portal_values(self, counters):
        values = super()._prepare_home_portal_values(counters)
        if "kornte_local_license_count" in counters:
            local = request.env["kornte.local.license"].sudo().search([], limit=1)
            values["kornte_local_license_count"] = 1 if (local and local.vault_sealed) else 0
        return values

    def _can_manage_installation_license(self) -> bool:
        return bool(request.env.user and request.env.user.has_group("base.group_system"))

    @http.route(
        ["/my/license-activation", "/kornte/activate"],
        type="http",
        auth="user",
        website=False,
        sitemap=False,
    )
    def page_license_activation(self, **kw):
        snap = request.env["kornte.local.license"].sudo().get_sanitized_license_snapshot()
        is_offline_ui = request.httprequest.path.rstrip("/") == "/kornte/activate"
        is_modal = str(kw.get("modal") or "").lower() in ("1", "true", "yes")
        can_manage = self._can_manage_installation_license()
        return request.render(
            "kornte_license.frontend_license_activation_page",
            {
                "snap": snap,
                "snap_json": json.dumps(snap, default=str),
                "is_offline_ui": is_offline_ui,
                "is_modal": is_modal,
                "can_manage": can_manage,
                "starter_quantities": list(STARTER_USER_QUANTITIES),
                "channels": COMMERCIAL_CHANNELS,
                "csrf_token": request.csrf_token(),
            },
        )

    @http.route("/my/license-activation/status", type="http", auth="user", methods=["GET"], csrf=False)
    def api_license_status(self, **kw):
        snap = request.env["kornte.local.license"].sudo().get_sanitized_license_snapshot()
        snap["can_manage"] = self._can_manage_installation_license()
        return _json_response(snap)

    @http.route("/my/license-activation/preview", type="http", auth="user", methods=["POST"], csrf=False)
    def api_preview_activation_file(self, **kw):
        """Server-side validation & preview of uploaded .klic file (never trusts client JSON)."""
        if not self._can_manage_installation_license():
            return _json_response(
                {"valid": False, "error_code": "FORBIDDEN", "message": "Administrator permission is required to upload activation files."},
                status=403,
            )
        rkey = f"preview:{request.env.user.id}:{request.httprequest.remote_addr or ''}"
        if not _check_rate_limit(rkey):
            return _json_response(
                {"valid": False, "error_code": "RATE_LIMITED", "message": "Too many validation attempts. Please wait one minute."},
                status=429,
            )

        raw, filename = _extract_uploaded_klic_bytes()
        if raw is None or len(raw) == 0:
            return _json_response(
                {"valid": False, "error_code": "INVALID_FILE_FORMAT", "message": "No activation file (.klic) was uploaded."},
                status=400,
            )
        if len(raw) > MAX_ACTIVATION_FILE_BYTES:
            return _json_response(
                {"valid": False, "error_code": "INVALID_FILE_FORMAT", "message": "Activation file exceeds the 256 KiB safety limit."},
                status=400,
            )

        res = request.env["kornte.local.license"].sudo().validate_activation_file_bytes(raw)
        if not res.get("valid"):
            return _json_response(
                {
                    "valid": False,
                    "error_code": res.get("error_code"),
                    "message": res.get("message"),
                    "details": res.get("details") or {},
                    "warnings": res.get("warnings") or [],
                    "filename": filename,
                },
                status=422,
            )

        # Store EXACT verified raw bytes server-side under opaque CSPRNG preview_token
        _purge_expired_previews()
        token = secrets.token_urlsafe(32)
        expires_at = time.time() + _PREVIEW_TTL_SECONDS
        _PREVIEW_CACHE[token] = {
            "uid": request.env.user.id,
            "db": request.env.cr.dbname,
            "raw_bytes": bytes(raw),
            "filename": filename,
            "expires_at": expires_at,
        }
        # Mirror to server-side session store so multi-worker deployments resolve seamlessly
        try:
            request.session["kornte_klic_preview"] = {
                "token": token,
                "uid": request.env.user.id,
                "db": request.env.cr.dbname,
                "raw_text": bytes(raw).decode("utf-8-sig"),
                "filename": filename,
                "expires_at": expires_at,
            }
        except Exception:
            pass
        return _json_response({
            "valid": True,
            "preview_token": token,
            "expires_in_seconds": _PREVIEW_TTL_SECONDS,
            "filename": filename,
            "action_kind": res.get("action_kind"),
            "previous_version": res.get("previous_version"),
            "message": res.get("message"),
            "warnings": res.get("warnings") or [],
            "summary": res.get("summary"),
        })

    @http.route("/my/license-activation/confirm", type="http", auth="user", methods=["POST"], csrf=False)
    def api_confirm_activation(self, **kw):
        """Seal & activate the server-cached verified ``.klic`` (ignores any browser-forged claim fields!)."""
        if not self._can_manage_installation_license():
            return _json_response(
                {"valid": False, "error_code": "FORBIDDEN", "message": "Administrator permission is required to confirm activation."},
                status=403,
            )
        token = ""
        note = ""
        source = "frontend_portal"
        ct = (request.httprequest.content_type or "").lower()
        if "application/json" in ct:
            try:
                body = json.loads(request.httprequest.get_data(as_text=True) or "{}")
                token = str(body.get("preview_token") or "")
                note = str(body.get("note") or "")[:160]
                if body.get("offline_ui"):
                    source = "offline_ui"
            except Exception:
                pass
        else:
            token = str(request.params.get("preview_token") or "")
            note = str(request.params.get("note") or "")[:160]
            if request.params.get("offline_ui"):
                source = "offline_ui"

        _purge_expired_previews()
        entry = _PREVIEW_CACHE.pop(token, None)
        sess_entry = None
        try:
            sess_entry = request.session.pop("kornte_klic_preview", None)
        except Exception:
            sess_entry = None
        if not entry and isinstance(sess_entry, dict) and secrets.compare_digest(str(sess_entry.get("token") or ""), token):
            if float(sess_entry.get("expires_at") or 0) >= time.time():
                entry = {
                    "uid": sess_entry.get("uid"),
                    "db": sess_entry.get("db"),
                    "raw_bytes": str(sess_entry.get("raw_text") or "").encode("utf-8"),
                    "filename": str(sess_entry.get("filename") or "license.klic"),
                    "expires_at": float(sess_entry.get("expires_at") or 0),
                }
        if not entry or entry["uid"] != request.env.user.id or entry["db"] != request.env.cr.dbname:
            return _json_response(
                {"valid": False, "error_code": "INVALID_PREVIEW_TOKEN", "message": "Preview session expired or invalid. Please re-upload and validate your .klic file."},
                status=400,
            )

        res = request.env["kornte.local.license"].import_activation_file_bytes(
            entry["raw_bytes"],
            source=source,
            actor_note=note or f"uploaded {entry['filename']}",
        )
        if not res.get("valid"):
            return _json_response(
                {"valid": False, "error_code": res.get("error_code"), "message": res.get("message")},
                status=422,
            )
        snap = request.env["kornte.local.license"].sudo().get_sanitized_license_snapshot()
        return _json_response({
            "valid": True,
            "activated": True,
            "message": "Activation file verified and sealed into host-bound encrypted vault.",
            "warnings": res.get("warnings") or [],
            "snapshot": snap,
        })

    @http.route("/my/license-activation/activate-key", type="http", auth="user", methods=["POST"], csrf=False)
    def api_activate_by_key(self, **kw):
        """Option A: Seamless Kornte key activation (KRNT-* / legacy KRN-*) verified centrally behind the scenes."""
        if not self._can_manage_installation_license():
            return _json_response(
                {"valid": False, "error_code": "FORBIDDEN", "message": "Administrator permission is required to activate this installation."},
                status=403,
            )
        rkey = f"activate_key:{request.env.user.id}:{request.httprequest.remote_addr or ''}"
        if not _check_rate_limit(rkey):
            return _json_response(
                {"valid": False, "error_code": "RATE_LIMITED", "message": "Too many activation attempts. Please wait one minute."},
                status=429,
            )
        license_key = ""
        domain = ""
        ct = (request.httprequest.content_type or "").lower()
        if "application/json" in ct:
            try:
                body = json.loads(request.httprequest.get_data(as_text=True) or "{}")
                license_key = str(body.get("license_key") or "")
                domain = str(body.get("domain") or "")
            except Exception:
                pass
        else:
            license_key = str(request.params.get("license_key") or "")
            domain = str(request.params.get("domain") or "")
        if not license_key.strip():
            return _json_response(
                {"valid": False, "error_code": "MISSING_KEY", "message": "Please enter your Kornte license key."},
                status=400,
            )
        alloc = request.env["kornte.instance.allocation"].sudo()
        if hasattr(alloc, "activate_by_key_central"):
            res = alloc.activate_by_key_central(license_key, domain=domain)
        else:
            res = {"valid": False, "error_code": "UNAVAILABLE", "message": "Activation handler unavailable."}
        status = 200 if res.get("valid") else (503 if res.get("error_code") == "AUTHORITY_UNAVAILABLE" else 422)
        return _json_response(res, status=status)

    @http.route("/my/license-activation/sync", type="http", auth="user", methods=["POST"], csrf=False)
    def api_sync_entitlements(self, **kw):
        if not self._can_manage_installation_license():
            return _json_response({"ok": False, "error_code": "FORBIDDEN"}, status=403)
        res = request.env["kornte.local.license"].action_sync_entitlements_online()
        return _json_response(res)

    @http.route("/my/license-activation/fetch-jwks", type="http", auth="user", methods=["POST"], csrf=False)
    def api_fetch_public_jwks(self, **kw):
        if not self._can_manage_installation_license():
            return _json_response(
                {"ok": False, "error_code": "FORBIDDEN", "message": "Administrator permission is required to fetch verification keys."},
                status=403,
            )
        authority_url = ""
        try:
            body = json.loads(request.httprequest.get_data(as_text=True) or "{}")
            authority_url = str(body.get("authority_url") or "")
        except Exception:
            pass
        res = request.env["kornte.local.license"].sudo().fetch_trusted_jwks_from_authority(authority_url=authority_url)
        return _json_response(res, status=200 if res.get("ok") else 502)

    @http.route("/my/license-activation/save-jwks", type="http", auth="user", methods=["POST"], csrf=False)
    def api_save_public_jwks(self, **kw):
        if not self._can_manage_installation_license():
            return _json_response(
                {"ok": False, "error_code": "FORBIDDEN", "message": "Administrator permission is required to configure verification keys."},
                status=403,
            )
        raw_jwks = ""
        try:
            body = json.loads(request.httprequest.get_data(as_text=True) or "{}")
            raw_jwks = body.get("jwks") or body.get("public_key") or ""
        except Exception:
            pass
        res = request.env["kornte.local.license"].sudo().save_trusted_public_jwks(raw_jwks)
        return _json_response(res, status=200 if res.get("ok") else 422)

    @http.route("/my/license-activation/deactivate", type="http", auth="user", methods=["POST"], csrf=False)
    def api_deactivate_installation(self, **kw):
        if not self._can_manage_installation_license():
            return _json_response({"ok": False, "error_code": "FORBIDDEN"}, status=403)
        reason = "Authorized installation transfer via frontend portal"
        ct = (request.httprequest.content_type or "").lower()
        if "application/json" in ct:
            try:
                body = json.loads(request.httprequest.get_data(as_text=True) or "{}")
                if body.get("reason"):
                    reason = str(body["reason"])[:200]
            except Exception:
                pass
        elif request.params.get("reason"):
            reason = str(request.params.get("reason"))[:200]
        try:
            res = request.env["kornte.local.license"].action_deactivate_installation(reason=reason, source="frontend_portal")
            return _json_response({"ok": True, **res})
        except Exception as exc:
            return _json_response({"ok": False, "message": str(exc)}, status=400)

    @http.route("/my/license-activation/export-info", type="http", auth="user", methods=["GET"], csrf=False)
    def download_license_info(self, **kw):
        snap = request.env["kornte.local.license"].sudo().get_sanitized_license_snapshot()
        body = json.dumps(snap, indent=2, sort_keys=True, default=str).encode("utf-8")
        inst_id = (snap.get("installation_id") or "kornte").lower()
        return request.make_response(
            body,
            headers=[
                ("Content-Type", "application/json; charset=utf-8"),
                ("Content-Disposition", f'attachment; filename="kornte-license-info-{inst_id}.json"'),
                ("Cache-Control", "no-store"),
            ],
        )

    @http.route("/my/license-activation/installation-request", type="http", auth="user", methods=["GET"], csrf=False)
    def download_installation_request(self, **kw):
        if not self._can_manage_installation_license():
            return _json_response({"ok": False, "error_code": "FORBIDDEN"}, status=403)
        local = request.env["kornte.local.license"]._get_or_create_singleton()
        data = local.generate_offline_installation_request()
        inst_id = (local.get_local_installation_binding().get("installation_id") or "kornte").lower()
        return request.make_response(
            data,
            headers=[
                ("Content-Type", "application/json; charset=utf-8"),
                ("Content-Disposition", f'attachment; filename="kornte-install-request-{inst_id}.kreq"'),
                ("Cache-Control", "no-store"),
            ],
        )

    @http.route("/my/license-activation/deactivation-proof", type="http", auth="user", methods=["GET"], csrf=False)
    def download_deactivation_proof(self, **kw):
        if not self._can_manage_installation_license():
            return _json_response({"ok": False, "error_code": "FORBIDDEN"}, status=403)
        local = request.env["kornte.local.license"].sudo().search([], limit=1)
        proof_text = (local.last_deactivation_proof or "") if local else ""
        if not proof_text:
            return _json_response(
                {"ok": False, "error_code": "NOT_FOUND", "message": "No deactivation receipt has been generated yet."},
                status=404,
            )
        lic_tag = ((local.active_license_uuid or "license")[:8]).lower()
        return request.make_response(
            proof_text.encode("utf-8"),
            headers=[
                ("Content-Type", "application/json; charset=utf-8"),
                ("Content-Disposition", f'attachment; filename="kornte-deactivation-{lic_tag}.kdeact"'),
                ("Cache-Control", "no-store"),
                ("X-Content-Type-Options", "nosniff"),
            ],
        )
