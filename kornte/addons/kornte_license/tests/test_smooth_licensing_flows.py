# SPDX-License-Identifier: LicenseRef-KPL-1
# -*- coding: utf-8 -*-
"""End-to-end tests covering all Kornte licensing flows & UI actions (kornte_engine 2.6.2)."""

import base64
import hashlib
import json
import os
import tempfile
import time
from datetime import datetime, timedelta, timezone

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from kornte.exceptions import UserError
from kornte.tests.common import HttpCase, tagged

from ..services.activation_file import (
    CURRENT_SCHEMA_VERSION,
    FORMAT_ACTIVATION,
    b64url_encode,
    canonical_json_bytes,
    signing_input,
    verify_deactivation_proof,
    verify_installation_request,
)


def _sign_klic(priv_key, kid, binding, *, license_id="lic-smooth-001", version=1,
               is_perpetual=True, total_users=25, apps=None, jti=None, expires_days=365,
               update_days=365, bom=False):
    now = datetime.now(timezone.utc)
    payload = {
        "license_id": license_id,
        "license_key": "KRN-TEST-SMTH-2026",
        "owner": {
            "organization_name": "Acme Smooth Test Ltd",
            "organization_id": "ORG-TEST-01",
            "holder_email": "ops@example.com",
        },
        "product_id": "kornte.erp",
        "edition": "enterprise",
        "licensed_applications": list(apps or ["ultra_attendance", "doc_design"]),
        "application_entitlements": {
            a: {
                "enabled": True,
                "ownership": "perpetual" if is_perpetual else "subscription",
                "entitlement_id": f"ENT-{a.upper()}",
                "max_users": 0,
                "update_until": (now + timedelta(days=update_days)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
            for a in (apps or ["ultra_attendance", "doc_design"])
        },
        "user_limits": {
            "total_users": total_users,
            "named_users": total_users,
            "concurrent_users": total_users,
            "admin_users": 5,
            "portal_users": 50,
            "starter_quantity": 0,
        },
        "user_categories": {},
        "hybrid_entitlements": {"per_app_user_limits": {}},
        "installation_allowance": {"max_installations": 1, "is_agency": False, "non_prod_slots": 0},
        "license_type": "enterprise",
        "billing_model": "perpetual" if is_perpetual else "subscription",
        "is_perpetual": is_perpetual,
        "start_date": (now - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "expires_at": None if is_perpetual else (now + timedelta(days=expires_days)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "trial": {"is_trial": False, "duration_days": 0},
        "update_entitlement": {
            "enabled": update_days > 0,
            "active_until": (now + timedelta(days=update_days)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "security_updates_until": (now + timedelta(days=max(update_days, 365))).strftime("%Y-%m-%dT%H:%M:%SZ"),
        },
        "support_entitlement": {
            "enabled": True,
            "tier": "priority",
            "active_until": (now + timedelta(days=365)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        },
        "restrictions": {"offline_recheck_days": 14},
        "issuing_authority": {
            "authority": "ultra-license",
            "issuer_url": "https://ultrademark.com",
            "purchase_channel": "ultrademark_direct",
            "channel_url": "https://ultrademark.com/kornte/pricing",
            "source_order_ref": "ORD-SMOOTH-1",
        },
        "installation_binding": {
            "mode": "bound",
            "installation_id": binding["installation_id"],
            "instance_pubkey_thumbprint": binding["instance_pubkey_thumbprint"],
            "hardware_fingerprint_hash": binding["hardware_fingerprint_hash"],
            "db_uuid_hash": binding["db_uuid_hash"],
        },
        "license_version": version,
        "jti": jti or f"jti-{license_id}-v{version}",
        "status": "active",
    }
    pb64 = b64url_encode(canonical_json_bytes(payload))
    sig = priv_key.sign(signing_input(FORMAT_ACTIVATION, CURRENT_SCHEMA_VERSION, pb64))
    env = {
        "format": FORMAT_ACTIVATION,
        "schema_version": CURRENT_SCHEMA_VERSION,
        "alg": "EdDSA",
        "kid": kid,
        "payload_b64": pb64,
        "signature_b64": b64url_encode(sig),
        "sha256": hashlib.sha256(pb64.encode("ascii")).hexdigest(),
    }
    raw = json.dumps(env, indent=2).encode("utf-8")
    return (b"\xef\xbb\xbf" + raw) if bom else raw


@tagged("post_install", "-at_install")
class TestSmoothLicensingFlows(HttpCase):
    """Verify every licensing flow end-to-end (wizard, BOM, renewal, cron, sync outage, portal, transfer)."""

    def setUp(self):
        super().setUp()
        self._tmpdir = tempfile.TemporaryDirectory(prefix="kornte_vault_test_")
        self._orig_vault = os.environ.get("KORNTE_LICENSE_VAULT_DIR")
        os.environ["KORNTE_LICENSE_VAULT_DIR"] = self._tmpdir.name
        self.addCleanup(self._cleanup_vault)

        # Ensure client mode (not marketplace authority auto-unlock)
        self.env["ir.config_parameter"].sudo().set_param("kornte_engine.disable_platform_auto_unlock", "1")
        self.env["ir.config_parameter"].sudo().set_param("kornte_engine.licensing_public_key", "")
        self.env["ir.config_parameter"].sudo().set_param("kornte_engine.trusted_jwks_json", "")
        self.env["ir.config_parameter"].sudo().set_param("kornte_engine.ultra_license_api_url", "")

        self.priv = Ed25519PrivateKey.generate()
        self.pub_b64 = b64url_encode(
            self.priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        )
        self.kid = "test-smooth-kid-1"
        self.Local = self.env["kornte.local.license"].sudo()
        self.local = self.Local._get_or_create_singleton()
        self.binding = self.local.get_local_installation_binding()

    def _cleanup_vault(self):
        if self._orig_vault is None:
            os.environ.pop("KORNTE_LICENSE_VAULT_DIR", None)
        else:
            os.environ["KORNTE_LICENSE_VAULT_DIR"] = self._orig_vault
        self._tmpdir.cleanup()

    def test_01_wizard_klic_single_step_with_pubkey_and_bom(self):
        """1-Step wizard accepts vendor raw public key + Windows UTF-8 BOM .klic in a single click."""
        klic_bom = _sign_klic(self.priv, self.kid, self.binding, version=1, bom=True)
        wiz = self.env["kornte.license.activation.wizard"].create({
            "license_file": base64.b64encode(klic_bom),
            "license_filename": "license.klic",
            "jwks_public_key": self.pub_b64,
            "actor_note": "Initial Windows install",
        })
        # Optional preview works cleanly before activating
        prev_act = wiz.action_validate_preview()
        self.assertEqual(prev_act["type"], "ir.actions.act_window")
        self.assertEqual(wiz.preview_state, "valid")

        # 1-step activation persists key, verifies BOM .klic, records 'activation_wizard' history, reloads UI
        act = wiz.action_activate()
        self.assertEqual(act["type"], "ir.actions.client")
        self.assertEqual(act["tag"], "display_notification")
        self.assertEqual(act["params"]["type"], "success")
        self.assertEqual(act["params"]["next"]["tag"], "reload")

        self.local.invalidate_recordset()
        self.assertTrue(self.local.vault_sealed)
        self.assertEqual(self.local.active_license_version, 1)
        self.assertEqual(self.local.display_status, "active")
        self.assertEqual(self.local.history_ids[0].source, "activation_wizard")

    def test_02_renewal_upgrade_cron_and_ui_buttons(self):
        """Upgrade v1->v2, check renewal, 14-day cron sync, offline outage fallback, & UI button wrappers."""
        self.env["ir.config_parameter"].sudo().set_param(
            "kornte_engine.licensing_public_key", f"{self.kid}:{self.pub_b64}"
        )
        klic_v1 = _sign_klic(self.priv, self.kid, self.binding, version=1, total_users=15)
        imp_wiz = self.env["kornte.license.file.import.wizard"].create({
            "activation_file": base64.b64encode(klic_v1),
            "filename": "v1.klic",
            "actor_note": "Seed v1",
        })
        imp_wiz.action_validate_preview()
        self.assertEqual(imp_wiz.preview_state, "valid")
        res_act = imp_wiz.action_confirm_import()
        self.assertEqual(res_act["params"]["next"]["tag"], "reload")

        # Check renewal must see sealed .klic (NOT "Pending activation"!)
        chk = self.local.action_check_renewal()
        self.assertTrue(chk["claims_verified"])
        self.assertEqual(chk["status"], "active")
        ui_chk = self.local.action_ui_check_renewal()
        self.assertEqual(ui_chk["type"], "ir.actions.client")
        self.assertEqual(ui_chk["params"]["type"], "success")

        # Daily cron updates BOTH validation_state AND 6-state offline_validation_state
        self.Local._cron_automatic_offline_validation()
        self.local.invalidate_recordset()
        self.assertEqual(self.local.validation_state, "valid")
        self.assertEqual(self.local.offline_validation_state, "valid_cached")
        self.assertTrue(self.local.next_offline_check_at)

        # Stale v1 replay rejected cleanly without damaging active license
        stale = self.Local.validate_activation_file_bytes(klic_v1)
        self.assertFalse(stale["valid"])
        self.assertEqual(stale["error_code"], "STALE_LICENSE_VERSION")

        # Upgrade v1 -> v2 preserves history and raises seats cleanly
        klic_v2 = _sign_klic(self.priv, self.kid, self.binding, version=2, total_users=50)
        up = self.Local.import_activation_file_bytes(klic_v2, source="backend", actor_note="Upgrade 50")
        self.assertTrue(up["valid"])
        self.assertEqual(self.local.active_license_version, 2)
        self.assertEqual(self.local.licensed_total_users, 50)

        # Offline sync button works with no remote URL (returns clean notification)
        ui_sync = self.local.action_ui_sync_entitlements()
        self.assertEqual(ui_sync["type"], "ir.actions.client")
        self.assertEqual(ui_sync["params"]["type"], "success")

        # Singleton opener action opens form directly
        opener = self.Local.action_open_local_license_singleton()
        self.assertEqual(opener["res_id"], self.local.id)
        self.assertEqual(opener["view_mode"], "form")

        # Migrate button returns UI action
        mig = self.local.action_ui_migrate_legacy_license()
        self.assertEqual(mig["type"], "ir.actions.client")

    def test_03_kreq_deactivate_transfer_and_portal_http(self):
        """Portal two-step upload/confirm, .kreq verification, deactivation .kdeact download, and replay block."""
        self.env["ir.config_parameter"].sudo().set_param(
            "kornte_engine.licensing_public_key", json.dumps({
                "keys": [{"kty": "OKP", "crv": "Ed25519", "kid": self.kid, "x": self.pub_b64}]
            })
        )
        # Signed .kreq verifies cleanly
        kreq = self.local.generate_offline_installation_request()
        self.assertTrue(verify_installation_request(kreq)["valid"])

        # Reject private 'd' key inside wizard public key config
        self.env["ir.config_parameter"].sudo().set_param(
            "kornte_engine.licensing_public_key",
            json.dumps({"keys": [{"kty": "OKP", "crv": "Ed25519", "kid": "bad", "x": self.pub_b64, "d": "secret"}]}),
        )
        self.assertEqual(self.Local.get_trusted_public_jwks()["keys"], [])
        self.env["ir.config_parameter"].sudo().set_param(
            "kornte_engine.licensing_public_key", f"{self.kid}:{self.pub_b64}"
        )

        # Authenticated portal HTTP flow (preview -> confirm -> status -> deactivate -> download proof)
        self.authenticate("admin", "admin")
        page = self.url_open("/my/license-activation")
        self.assertEqual(page.status_code, 200)
        self.assertIn("License & Activation Management", page.text)
        offline_page = self.url_open("/kornte/activate")
        self.assertEqual(offline_page.status_code, 200)

        # Outage resilience: unreachable remote licensing URL keeps active license valid
        klic_outage = _sign_klic(self.priv, self.kid, self.binding, license_id="lic-outage-1", version=1)
        self.Local.import_activation_file_bytes(klic_outage, source="backend")
        outage = self.local.action_sync_entitlements_online(endpoint_url="http://127.0.0.1:1", timeout=1)
        self.assertTrue(outage["ok"])
        self.assertEqual(outage["mode"], "offline_fallback")
        self.assertTrue(self.Local.has_app_entitlement("ultra_attendance"))

        klic_v1 = _sign_klic(self.priv, self.kid, self.binding, license_id="lic-portal-99", version=1)
        prev = self.url_open(
            "/my/license-activation/preview",
            data=json.dumps({"activation_content": klic_v1.decode("utf-8"), "filename": "portal.klic"}),
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(prev.status_code, 200)
        prev_json = prev.json()
        self.assertTrue(prev_json["valid"], prev_json)
        tok = prev_json["preview_token"]

        # Simulate multi-worker confirm hitting a different worker without in-RAM _PREVIEW_CACHE
        from ..controllers import license_portal as lp
        lp._PREVIEW_CACHE.pop(tok, None)

        conf = self.url_open(
            "/my/license-activation/confirm",
            data=json.dumps({"preview_token": tok, "note": "Portal test"}),
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(conf.status_code, 200)
        self.assertTrue(conf.json()["activated"], conf.json())

        # Backend deactivate UI wrapper returns download URL to /my/license-activation/deactivation-proof
        deact_act = self.local.action_ui_deactivate_installation()
        self.assertEqual(deact_act["type"], "ir.actions.act_url")
        self.assertEqual(deact_act["url"], "/my/license-activation/deactivation-proof")

        dl = self.url_open("/my/license-activation/deactivation-proof")
        self.assertEqual(dl.status_code, 200)
        self.assertTrue(
            verify_deactivation_proof(
                dl.content,
                expected_license_uuid="lic-portal-99",
                expected_installation_id=self.binding["installation_id"],
                expected_pubkey_thumbprint=self.binding["instance_pubkey_thumbprint"],
            )["valid"]
        )

        # Replaying deactivated .klic JTI is strictly blocked
        replay = self.Local.validate_activation_file_bytes(klic_v1)
        self.assertFalse(replay["valid"])
        self.assertEqual(replay["error_code"], "REVOKED_LICENSE")

        # Empty import wizard gives friendly UserError
        empty_wiz = self.env["kornte.license.file.import.wizard"].new({"activation_file": False})
        with self.assertRaises(UserError):
            empty_wiz.action_confirm_import()

    def test_04_cross_stack_heartbeat_revocation_and_uld1_guidance(self):
        """Verify alignment with kornte_marketplace v3 heartbeat (`updated_klic`, `status=revoked`) & ULD1 guidance."""
        import io
        from unittest.mock import patch

        self.env["ir.config_parameter"].sudo().set_param(
            "kornte_engine.licensing_public_key", json.dumps({
                "keys": [{"kty": "OKP", "crv": "Ed25519", "kid": self.kid, "x": self.pub_b64}]
            })
        )
        klic_v1 = _sign_klic(self.priv, self.kid, self.binding, license_id="lic-xstack-1", version=1, total_users=15)
        self.Local.import_activation_file_bytes(klic_v1, source="backend")
        klic_v2 = _sign_klic(self.priv, self.kid, self.binding, license_id="lic-xstack-1", version=2, total_users=30)

        class _FakeResp:
            def __init__(self, body_dict):
                self._buf = io.BytesIO(json.dumps(body_dict).encode("utf-8"))
            def read(self):
                return self._buf.read()
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False

        # 1. kornte_marketplace v3 returns `updated_klic` (not only `updated_activation_file`)
        with patch("urllib.request.urlopen", return_value=_FakeResp({
            "status": "active",
            "next_nonce": "nonce-rot-2",
            "updated_klic": klic_v2.decode("utf-8"),
        })):
            res_up = self.local.action_sync_entitlements_online(endpoint_url="https://licensing.example", timeout=3)
        self.assertTrue(res_up["ok"], res_up)
        self.assertEqual(res_up["mode"], "online_updated")
        self.local.invalidate_recordset()
        self.assertEqual(self.local.active_license_version, 2)
        self.assertEqual(self.local.licensed_total_users, 30)

        # 2. kornte_marketplace v3 returns `status='revoked'` (even if boolean `revoked` absent)
        with patch("urllib.request.urlopen", return_value=_FakeResp({
            "status": "revoked",
            "license_state": "revoked",
        })):
            res_rev = self.local.action_sync_entitlements_online(endpoint_url="https://licensing.example", timeout=3)
        self.assertFalse(res_rev["ok"])
        self.assertEqual(res_rev["state"], "revoked")
        self.local.invalidate_recordset()
        self.assertTrue(self.local.is_revoked)

        # 3. ULD1 WordPress token pasted into kornte_engine offline wizard fails closed with clear .klic guidance
        wiz = self.env["kornte.license.activation.wizard"].create({
            "license_key": "ULD1.e30.c2ln",
            "organization_name": "Test Org",
        })
        uld_res = wiz.action_activate()
        self.assertEqual(uld_res["params"]["type"], "warning")
        self.assertIn(".klic", uld_res["params"]["message"])

        # 4. application_entitlements with `valid_until` (no `expires_at`) maps cleanly to quota expiry
        self.local._sync_app_quotas_from_payload({
            "licensed_applications": ["ultra_attendance"],
            "is_perpetual": False,
            "application_entitlements": {
                "ultra_attendance": {
                    "enabled": True,
                    "max_users": 25,
                    "valid_until": "2029-06-30T23:59:59Z",
                }
            },
        })
        q = self.local.app_quota_ids.filtered(lambda x: x.app_code == "ultra_attendance")
        self.assertTrue(q)
        self.assertEqual(str(q.expires_at)[:10], "2029-06-30")

    def test_05_starter_tier_5_retired_for_issuance_kept_for_legacy_verify(self):
        """Align with ultra-licensing 2.6.8: 5-user Starter tier retired for issuance, kept for legacy verify."""
        from ..services.asset_ownership_policy import (
            LEGACY_STARTER_USER_QUANTITIES,
            STARTER_USER_QUANTITIES,
            is_valid_starter_quantity,
        )
        self.assertNotIn(5, STARTER_USER_QUANTITIES)
        self.assertEqual(STARTER_USER_QUANTITIES, (10, 15, 20, 30, 50, 100, 150, 200, 500))
        self.assertIn(5, LEGACY_STARTER_USER_QUANTITIES)
        self.assertFalse(is_valid_starter_quantity(5))
        self.assertTrue(is_valid_starter_quantity(5, allow_legacy=True))
        self.assertTrue(is_valid_starter_quantity(10))

        # Legacy 5-user signed .klic must still pass verification
        self.env["ir.config_parameter"].sudo().set_param(
            "kornte_engine.licensing_public_key", json.dumps({
                "keys": [{"kty": "OKP", "crv": "Ed25519", "kid": self.kid, "x": self.pub_b64}]
            })
        )
        klic_legacy5 = _sign_klic(self.priv, self.kid, self.binding, license_id="lic-legacy-5", version=1, total_users=5)
        env5 = json.loads(klic_legacy5.decode("utf-8"))
        import base64 as _b64, hashlib as _hl
        pl5 = json.loads(_b64.urlsafe_b64decode(env5["payload_b64"] + "=" * (-len(env5["payload_b64"]) % 4)))
        pl5["user_limits"]["starter_quantity"] = 5
        pb5 = _b64.urlsafe_b64encode(json.dumps(pl5, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")).rstrip(b"=").decode("ascii")
        sig5 = _b64.urlsafe_b64encode(self.priv.sign(f"KRN-ACT:3.0:{pb5}".encode("ascii"))).rstrip(b"=").decode("ascii")
        raw5 = json.dumps({
            "format": "KRN-ACT", "schema_version": "3.0", "alg": "EdDSA", "kid": self.kid,
            "payload_b64": pb5, "signature_b64": sig5, "sha256": _hl.sha256(pb5.encode("ascii")).hexdigest(),
        }).encode("utf-8")
        res5 = self.Local.validate_activation_file_bytes(raw5)
        self.assertTrue(res5["valid"], res5)

        # Bogus starter quantity (7) must still be rejected
        pl7 = dict(pl5, user_limits=dict(pl5["user_limits"], starter_quantity=7))
        pb7 = _b64.urlsafe_b64encode(json.dumps(pl7, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")).rstrip(b"=").decode("ascii")
        sig7 = _b64.urlsafe_b64encode(self.priv.sign(f"KRN-ACT:3.0:{pb7}".encode("ascii"))).rstrip(b"=").decode("ascii")
        raw7 = json.dumps({
            "format": "KRN-ACT", "schema_version": "3.0", "alg": "EdDSA", "kid": self.kid,
            "payload_b64": pb7, "signature_b64": sig7, "sha256": _hl.sha256(pb7.encode("ascii")).hexdigest(),
        }).encode("utf-8")
        res7 = self.Local.validate_activation_file_bytes(raw7)
        self.assertFalse(res7["valid"])
        self.assertEqual(res7["error_code"], "INVALID_FILE_FORMAT")
