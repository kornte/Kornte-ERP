# -*- coding: utf-8 -*-
"""Tamper, Bypass & Central Ownership Registry Tests (v5.0 — Sections 5 & 6)."""

from datetime import timedelta
from types import SimpleNamespace

from kornte import fields
from kornte.exceptions import AccessError
from ..services.platform_guard import (
    CANONICAL_KPL1_MODULES,
    ENFORCED_PREMIUM_MODULES,
    is_canonical_premium_module,
    verify_loaded_graph_kornte_engine,
)
from kornte.tests.common import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestV5EnforcementAndOwnership(TransactionCase):
    def test_01_manifest_license_flip_cannot_bypass_canonical_kpl1(self):
        """Even if a developer mutates ir.module.module.license to LGPL-3, enforcement holds."""
        Local = self.env["kornte.local.license"].sudo()
        mod = self.env["ir.module.module"].sudo().search([("name", "=", "ultra_attendance")], limit=1)
        self.assertTrue(mod, "ultra_attendance module must exist in registry")
        # Attempt tamper: flip license metadata to LGPL-3
        mod.write({"license": "LGPL-3"})
        self.assertFalse(
            Local._is_module_open_source("ultra_attendance"),
            "Canonical KPL-1 module must NEVER become open-source via manifest/DB license flip!",
        )
        # Ensure kornte_ai is also protected without needing a circular manifest dep
        self.assertTrue(is_canonical_premium_module("kornte_ai"))
        self.assertFalse(Local._is_module_open_source("kornte_ai"))

    def test_02_core_lgpl_and_field_service_agpl_exempt(self):
        """Core LGPL-3 and upstream AGPL-3 modules are unconditionally exempt from KPL-1 locks."""
        Local = self.env["kornte.local.license"].sudo()
        self.assertFalse(is_canonical_premium_module("base"))
        self.assertFalse(is_canonical_premium_module("hr_attendance"))
        self.assertFalse(is_canonical_premium_module("field_service"))
        self.assertTrue(Local._is_module_open_source("hr_attendance"))
        self.assertTrue(Local._is_module_open_source("field_service"))
        self.assertTrue(Local.has_app_entitlement("hr_attendance"))
        self.assertTrue(Local.has_app_entitlement("field_service"))

    def test_03_loader_guard_detects_missing_kornte_engine(self):
        """Core loader detects canonical KPL-1 modules loaded without kornte_engine."""
        fake_reg = SimpleNamespace(db_name="tampered_db")
        res = verify_loaded_graph_kornte_engine(fake_reg, {"base", "web", "ultra_attendance", "accounting"})
        self.assertFalse(res["kornte_engine_active"])
        self.assertIn("ultra_attendance", res["unprotected_modules"])
        self.assertIn("accounting", res["unprotected_modules"])
        self.assertEqual(fake_reg._kornte_missing_kornte_engine_modules, frozenset({"ultra_attendance", "accounting"}))

        ok_reg = SimpleNamespace(db_name="valid_db")
        res_ok = verify_loaded_graph_kornte_engine(ok_reg, {"base", "web", "kornte_engine", "ultra_attendance"})
        self.assertTrue(res_ok["kornte_engine_active"])
        self.assertEqual(res_ok["unprotected_modules"], [])

    def test_04_automatic_orm_guard_blocks_mutations_preserves_reads(self):
        """When a KPL-1 app is unlicensed/expired, create/write/unlink fail while read succeeds."""
        if "ultra.attendance.location" not in self.env:
            self.skipTest("ultra_attendance not installed")
        Loc = self.env["ultra.attendance.location"].sudo()
        # Create a row with active trial first
        Trial = self.env["kornte.runtime.trial"].sudo()
        trial = Trial.start_or_get_trial("ultra_attendance")
        self.assertEqual(trial.state, "active")

        rec = Loc.with_context(kornte_enforce_in_test=True).create({
            "name": "Phase2 Guard Test Location",
            "latitude": -1.286389,
            "longitude": 36.817223,
            "radius_m": 100.0,
        })
        self.assertTrue(rec.id)

        # Force trial expired directly via SQL to simulate elapsed 14-day period
        past = fields.Datetime.now() - timedelta(days=2)
        self.env.cr.execute(
            "UPDATE kornte_runtime_trial SET expires_at = %s, state = 'expired' WHERE id = %s",
            (past, trial.id),
        )
        trial.invalidate_recordset()

        # Customer read & search MUST remain accessible (data preservation rule!)
        fetched = Loc.search_read([("id", "=", rec.id)], ["name"])
        self.assertEqual(fetched[0]["name"], "Phase2 Guard Test Location")

        # Mutations MUST fail closed with AccessError!
        with self.assertRaises(AccessError):
            Loc.with_context(kornte_enforce_in_test=True).create({
                "name": "Blocked Create",
                "latitude": -1.29,
                "longitude": 36.82,
                "radius_m": 100.0,
            })
        with self.assertRaises(AccessError):
            rec.with_context(kornte_enforce_in_test=True).write({"name": "Blocked Write"})
        with self.assertRaises(AccessError):
            rec.with_context(kornte_enforce_in_test=True).unlink()

        # Re-check RPC helper: read passes, write fails
        IrHttp = self.env["ir.http"].sudo()
        self.assertTrue(IrHttp.check_kornte_rpc_entitlement("ultra.attendance.location", "search_read"))
        with self.assertRaises(AccessError):
            IrHttp.check_kornte_rpc_entitlement("ultra.attendance.location", "write")

    def test_05_integrity_self_check_and_audit(self):
        res = self.env["kornte.local.license"].sudo().verify_kornte_engine_integrity()
        self.assertEqual(res["missing_files"], [])
        self.assertGreaterEqual(res["file_count"], 8)
        self.assertEqual(len(res["bundle_sha256"]), 64)
        self.assertIn(res["status"], ("baseline_recorded", "verified"))

    def test_06_central_ownership_registry_sync_and_field_service_identity(self):
        Ownership = self.env["kornte.app.ownership"].sudo()
        summary = Ownership.sync_registry_from_modules()
        self.assertGreaterEqual(summary["total"], 500)

        fsm = Ownership.search([("module_name", "=", "field_service")], limit=1)
        self.assertTrue(fsm, "field_service must be registered in kornte.app.ownership")
        self.assertTrue(fsm.is_kornte_product, "Field Service MUST be recognized as a Kornte product!")
        self.assertEqual(fsm.ownership_class, "kornte_developed")
        self.assertEqual(fsm.canonical_license, "AGPL-3")
        self.assertFalse(fsm.requires_kornte_engine)

        att = Ownership.search([("module_name", "=", "ultra_attendance")], limit=1)
        self.assertEqual(att.ownership_class, "kornte_premium")
        self.assertTrue(att.requires_kornte_engine)
        self.assertTrue(att.spdx_aligned)
        self.assertFalse(att.manifest_tamper_warning)

        core = Ownership.search([("module_name", "=", "hr_attendance")], limit=1)
        self.assertEqual(core.ownership_class, "core_platform")
        self.assertFalse(core.requires_kornte_engine)
        self.assertEqual(len(CANONICAL_KPL1_MODULES), 122)
        self.assertEqual(len(ENFORCED_PREMIUM_MODULES), 118)
