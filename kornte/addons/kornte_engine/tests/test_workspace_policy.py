# -*- coding: utf-8 -*-
"""Phase 4 server tests: sidebar preference, administrator lock, refreshed workspace data.

Spec: docs/SPEC_PHASE4_PERSONAL_WORKSPACES.md, sections 9 to 11 (PL, SB, FV-5).
"""
from kornte.exceptions import UserError
from kornte.tests import TransactionCase, tagged

LOCK = "kornte_engine.personalisation_locked"


@tagged("post_install", "-at_install")
class TestWorkspacePolicy(TransactionCase):
    def setUp(self):
        super().setUp()
        self.admin = self.env.ref("base.user_admin")
        self.admin_settings = self.env["res.users.settings"].with_user(self.admin)
        self.admin_settings = self.admin_settings._find_or_create_for_user(self.admin)
        self.user = self.env["res.users"].create({
            "name": "Policy User",
            "login": "policy_user",
            "group_ids": [(6, 0, [self.env.ref("base.group_user").id])],
        })
        self.user_settings = self.env["res.users.settings"]._find_or_create_for_user(self.user)
        self.icp = self.env["ir.config_parameter"].sudo()

    def _lock(self, value=True):
        self.icp.set_param(LOCK, "True" if value else "False")

    def _as_user(self):
        return self.user_settings.with_user(self.user)

    def _visible_menu_id(self):
        menus = self.env["ir.ui.menu"].with_user(self.user)
        visible = menus.browse(sorted(menus._visible_menu_ids()))
        menu = visible.filtered(lambda m: m.action)[:1]
        self.assertTrue(menu, "The workspace user needs one visible menu that opens an action.")
        return menu.id

    # --- sidebar preference (SB-2) -------------------------------------------

    def test_sidebar_collapsed_is_stored_on_settings(self):
        us = self._as_user()
        us.obs_sidebar_collapsed = True
        self.assertTrue(self.user_settings.with_user(self.user).obs_sidebar_collapsed)

    def test_sidebar_collapsed_is_saved_in_profiles(self):
        us = self._as_user()
        us.obs_sidebar_collapsed = True
        profile_id = us.kornte_workspace_save_profile("Collapsed")
        us.obs_sidebar_collapsed = False
        us.kornte_workspace_switch_profile(profile_id)
        self.assertTrue(us.obs_sidebar_collapsed)

    def test_profile_rejects_non_boolean_sidebar_value(self):
        with self.assertRaises(UserError):
            self._as_user()._kornte_validate_profile_data({"obs_sidebar_collapsed": "yes"})

    # --- administrator lock (PL) ----------------------------------------------

    def test_lock_refuses_non_admin_look_changes(self):
        self._lock()
        us = self._as_user()
        with self.assertRaises(UserError):
            us.write({"obs_layout": "wide"})
        with self.assertRaises(UserError):
            us.kornte_workspace_save_profile("Blocked")
        with self.assertRaises(UserError):
            us.kornte_workspace_set_landing(self._visible_menu_id())
        with self.assertRaises(UserError):
            us.kornte_workspace_reset()

    def test_lock_keeps_favourites_pins_colour_mode_and_sidebar(self):
        self._lock()
        us = self._as_user()
        self.assertTrue(us.kornte_workspace_toggle_favourite(self._visible_menu_id()))
        us.color_scheme = "dark"
        us.obs_sidebar_collapsed = True
        self.assertEqual(us.color_scheme, "dark")
        self.assertTrue(us.obs_sidebar_collapsed)

    def test_lock_does_not_apply_to_administrators(self):
        self._lock()
        self.admin_settings.obs_layout = "wide"
        self.assertEqual(self.admin_settings.obs_layout, "wide")

    def test_lock_forces_company_colour_and_typography(self):
        self.icp.set_param("kornte_engine.default_theme_preset", "emerald")
        self.user_settings.obs_theme_preset = "ocean"
        self.assertEqual(self._as_user().obs_effective_theme_preset, "ocean")
        self._lock()
        # Non-stored computed values are cached per transaction. A parameter change in the same test needs a reset.
        self.env.invalidate_all()
        self.assertEqual(self._as_user().obs_effective_theme_preset, "emerald")
        self.assertEqual(self.user_settings.with_user(self.user).obs_theme_preset, "ocean")

    # --- refreshed workspace data (FV-5) ----------------------------------------

    def test_workspace_data_refreshes_names_and_drops_unreadable_records(self):
        us = self._as_user()
        # Names are normalised by the platform (title case), so the fixture already is in that form.
        partner = self.env["res.partner"].create({"name": "Fresh Name", "phone": "+254700000111"})
        cron = self.env["ir.cron"].sudo().search([], limit=1)
        self.assertTrue(cron, "The database needs at least one scheduled action for this test.")
        us._kornte_write({"obs_pinned_records": [
            {"model": "res.partner", "res_id": partner.id, "name": "Stale name"},
            {"model": "ir.cron", "res_id": cron.id, "name": "Not readable"},
            {"model": "res.partner", "res_id": 999999999, "name": "Deleted"},
        ]})
        data = us.kornte_workspace_data()
        self.assertEqual([(p["model"], p["name"]) for p in data["pins"]], [("res.partner", "Fresh Name")])

    def test_workspace_data_hides_favourites_the_user_cannot_see(self):
        us = self._as_user()
        menu = self.env["ir.ui.menu"].browse(self._visible_menu_id())
        us._kornte_write({"obs_favourite_menu_ids": [menu.id]})
        self.assertEqual([f["id"] for f in us.kornte_workspace_data()["favourites"]], [menu.id])
        menu.sudo().write({"group_ids": [(6, 0, [self.env.ref("base.group_system").id])]})
        self.assertEqual(us.kornte_workspace_data()["favourites"], [])

    def test_workspace_data_reports_lock_state(self):
        self.assertFalse(self._as_user().kornte_workspace_data()["locked"])
        self._lock()
        self.assertTrue(self._as_user().kornte_workspace_data()["locked"])
