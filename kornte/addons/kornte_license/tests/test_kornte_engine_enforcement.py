# -*- coding: utf-8 -*-
"""Automated tests for Kornte Engine v2.0.0 verify-only runtime enforcement & 14-day anti-reset trial."""

from datetime import timedelta
import os
import pathlib
import tempfile
from unittest.mock import patch

from kornte import fields
from kornte.exceptions import AccessError
from kornte.tests import TransactionCase, tagged

from ..services import license_documents


@tagged("post_install", "-at_install")
class TestKornteEngineEnforcement(TransactionCase):

    def setUp(self):
        super().setUp()
        self._tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmpdir.cleanup)
        self._ledger = os.path.join(self._tmpdir.name, "trial_ledger.json")
        self._env_patch = patch.dict(os.environ, {
            "KORNTE_TRIAL_STATE_FILE": self._ledger,
            "KORNTE_HOST_FINGERPRINT_OVERRIDE": "test-host-fp-nairobi-01",
        })
        self._env_patch.start()
        self.addCleanup(self._env_patch.stop)

    def test_01_kornte_engine_is_strictly_verify_only_no_private_keys(self):
        """kornte_engine MUST NOT sign licenses or embed private Ed25519 keys."""
        with self.assertRaises(RuntimeError):
            license_documents.sign_lease({"sub": "x"})
        with self.assertRaises(RuntimeError):
            license_documents.sign_lease_v2({"sub": "x"})

        root = pathlib.Path(license_documents.__file__).resolve().parent.parent
        for p in root.rglob("*"):
            if not p.is_file() or p.suffix not in (".py", ".pem", ".key", ".json", ".xml"):
                continue
            if "tests" in p.parts or "__pycache__" in p.parts:
                continue
            txt = p.read_text(encoding="utf-8", errors="ignore")
            self.assertNotIn(
                "BEGIN PRIVATE KEY", txt,
                f"Embedded private key marker found in runtime package {p}!",
            )

    def test_02_open_source_and_oca_unconditionally_allowed(self):
        """Core LGPL-3 and OCA AGPL-3 modules remain usable with zero license lease."""
        Local = self.env["kornte.local.license"].sudo()
        for mod_name in ("base", "web", "mail"):
            self.assertTrue(Local.has_app_entitlement(mod_name), f"Core module {mod_name} must never be blocked")
            st = Local.get_app_entitlement_status(mod_name)
            self.assertEqual(st["state"], "open_source")
        # If OCA field_service is in ir.module.module, verify AGPL-3 bypass
        fs = self.env["ir.module.module"].sudo().search([("name", "=", "field_service")], limit=1)
        if fs:
            self.assertTrue(Local.has_app_entitlement("field_service"))

    def test_03_trial_14_day_anti_reset_on_reinstall_and_db_wipe(self):
        """Reinstalling an app or purging its trial row MUST NOT reset its 14-day trial window."""
        Trial = self.env["kornte.runtime.trial"].sudo()
        Local = self.env["kornte.local.license"].sudo()
        app_code = "kpl_test_premium_module_alpha"

        # Before starting trial, passive lookup stays False (fail-closed)
        self.assertFalse(Local.has_app_entitlement(app_code))

        t1 = Trial.start_or_get_trial(app_code, duration_days=14)
        self.assertEqual(t1.state, "active")
        self.assertEqual(t1.duration_days, 14)
        self.assertTrue(13 <= t1.days_remaining <= 14)
        self.assertTrue(Local.has_app_entitlement(app_code))
        orig_start = t1.started_at
        orig_exp = t1.expires_at

        # Reinstall #1 preserves exact timestamps & bumps reinstall_count
        t2 = Trial.start_or_get_trial(app_code, duration_days=14, is_reinstall=True)
        self.assertEqual(t2.id, t1.id)
        self.assertEqual(t2.started_at, orig_start)
        self.assertEqual(t2.expires_at, orig_exp)
        self.assertEqual(t2.reinstall_count, 1)

        # Normal unlink is forbidden (even for superuser without internal test flag)
        with self.assertRaises(AccessError):
            t2.unlink()

        # Simulate DB wipe / fresh clone on same host: host ledger MUST restore earliest expiry!
        t2.with_context(_kornte_allow_test_purge=True).unlink()
        t3 = Trial.start_or_get_trial(app_code, duration_days=14)
        self.assertEqual(t3.started_at, orig_start)
        self.assertEqual(t3.expires_at, orig_exp)
        self.assertGreaterEqual(t3.reinstall_count, 1)

    def test_04_trial_tamper_detection_and_data_preservation(self):
        """Manual SQL tampering with expires_at flags 'tampered'; expiry blocks writes but preserves reads."""
        Trial = self.env["kornte.runtime.trial"].sudo()
        Local = self.env["kornte.local.license"].sudo()
        Audit = self.env["kornte.runtime.enforcement.audit"].sudo()
        app_code = "kpl_test_tamper_beta"

        rec = Trial.start_or_get_trial(app_code, duration_days=14)
        self.assertTrue(Local.enforce_premium_app(app_code, point="method"))

        # Simulate direct SQL tampering extending trial by +365 days
        fake_exp = fields.Datetime.to_string(rec.expires_at + timedelta(days=365))
        self.env.cr.execute(
            "UPDATE kornte_runtime_trial SET expires_at = %s WHERE id = %s",
            (fake_exp, rec.id),
        )
        rec.invalidate_recordset()
        self.assertFalse(Trial.is_trial_active(app_code))
        self.assertEqual(rec.state, "tampered")

        # Server-side write/method enforcement fails closed with AccessError
        denied = False
        try:
            Local.enforce_premium_app(app_code, point="model_write")
        except AccessError:
            denied = True
        self.assertTrue(denied, "enforce_premium_app MUST raise AccessError for tampered trial.")
        self.assertGreaterEqual(
            Audit.search_count([("app_technical_name", "=", app_code), ("outcome", "=", "denied")]),
            1,
            "Audit entry must be recorded on denial.",
        )

        # Customer data preservation: read/export explicitly permitted even when expired/tampered!
        self.assertTrue(Local.enforce_premium_app(app_code, point="method", allow_read=True))

        # Audit log is strictly immutable
        entry = Audit.search([("app_technical_name", "=", app_code)], limit=1)
        with self.assertRaises(AccessError):
            entry.write({"reason": "forged"})
        with self.assertRaises(AccessError):
            entry.unlink()

    def test_05_strict_concurrent_user_session_limit(self):
        """A concurrent user limit of 2 MUST allow 2 active sessions and strictly reject the 3rd."""
        Session = self.env["kornte.runtime.session"].sudo()
        uid = self.env.uid
        scope = "kpl_test_conc_app"

        Session.acquire_session(uid, "sid-alpha-1", app_code=scope, max_concurrent=2)
        Session.acquire_session(uid, "sid-beta-2", app_code=scope, max_concurrent=2)
        # Heartbeating an already-active session succeeds
        Session.acquire_session(uid, "sid-alpha-1", app_code=scope, max_concurrent=2)
        # 3rd concurrent session MUST fail closed
        with self.assertRaises(AccessError):
            Session.acquire_session(uid, "sid-gamma-3", app_code=scope, max_concurrent=2)
        # Releasing session 1 frees the slot for session 3
        Session.release_session("sid-alpha-1", app_code=scope)
        s3 = Session.acquire_session(uid, "sid-gamma-3", app_code=scope, max_concurrent=2)
        self.assertTrue(s3.is_active)
