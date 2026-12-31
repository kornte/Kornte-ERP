# -*- coding: utf-8 -*-
"""Phase 4 browser tests: profiles, favourites, pins, recents, landing page, lock, phone size.

Each tour drives the UI; the assertions here check what the server stored.
Tours live in static/tests/tours/workspace_tours.js.
"""
from kornte.tests import HttpCase, tagged


@tagged("post_install", "-at_install")
class TestWorkspaceUi(HttpCase):
    def setUp(self):
        super().setUp()
        self.admin = self.env.ref("base.user_admin")
        self.admin.password = "admin"
        self.settings = self.env["res.users.settings"]._find_or_create_for_user(self.admin)
        self.admin_settings = self.settings.with_user(self.admin)

    def test_profiles_tour(self):
        """Save, rename, duplicate and delete a profile from the settings dialog (UI-1)."""
        self.start_tour("/kornte", "orb_workspace_profiles_tour", login="admin", timeout=300)
        self.settings.invalidate_recordset()
        self.assertEqual([p["name"] for p in self.settings.obs_profiles], ["Tour look renamed"])

    def test_switch_profile_tour(self):
        """Applying a profile changes the look after the reload."""
        self.settings.obs_layout = "wide"
        self.admin_settings.kornte_workspace_save_profile("Wide look")
        self.settings.obs_layout = "classic"
        self.start_tour("/kornte", "orb_workspace_switch_tour", login="admin", timeout=300)
        self.settings.invalidate_recordset()
        self.assertEqual(self.settings.obs_layout, "wide")
        self.assertTrue(self.settings.obs_active_profile)

    def test_favourite_tour(self):
        """A star in the sidebar adds the menu to the favourites group (UI-2)."""
        self.settings.obs_layout = "sidebar"
        self.start_tour("/kornte", "orb_workspace_favourites_tour", login="admin", timeout=300)
        self.settings.invalidate_recordset()
        self.assertEqual(len(self.settings.obs_favourite_menu_ids), 1)

    def test_pin_and_recent_tours(self):
        """Pin a record from the cog menu; opening it records it as recent; the sidebar lists both (UI-2, FV-4)."""
        partner = self.env["res.partner"].create({"name": "Kornte Tour Partner"})
        self.settings.obs_layout = "sidebar"
        self.start_tour(
            f"/kornte/action-base.action_partner_form/{partner.id}",
            "orb_workspace_pin_tour",
            login="admin",
            timeout=300,
        )
        self.settings.invalidate_recordset()
        self.assertEqual(
            [(p["model"], p["res_id"]) for p in self.settings.obs_pinned_records],
            [("res.partner", partner.id)],
        )
        self.assertIn(partner.id, [r["res_id"] for r in self.settings.obs_recent_records])
        self.start_tour("/kornte", "orb_workspace_nav_tour", login="admin", timeout=300)

    def test_landing_page_tour(self):
        """The saved landing page opens after sign-in on the home page (UI-3, LP-1)."""
        self.admin_settings.kornte_workspace_set_landing(self.env.ref("base.menu_action_res_users").id)
        self.start_tour("/kornte", "orb_workspace_landing_tour", login="admin", timeout=300)

    def test_lock_tour_for_regular_user(self):
        """Under the administrator lock, a regular user sees the look controls disabled."""
        user = self.env["res.users"].create({
            "name": "Workspace Lock User",
            "login": "workspace_lock_user",
            "password": "workspace_lock_user",
            "group_ids": [(6, 0, [self.env.ref("base.group_user").id])],
        })
        self.env["ir.config_parameter"].sudo().set_param("kornte_engine.personalisation_locked", "True")
        self.start_tour("/kornte", "orb_workspace_lock_tour", login=user.login, timeout=300)


@tagged("post_install", "-at_install")
class TestWorkspacePhoneUi(HttpCase):
    browser_size = "390x844"

    def setUp(self):
        super().setUp()
        self.admin = self.env.ref("base.user_admin")
        self.admin.password = "admin"

    def test_phone_settings_dialog(self):
        """On a phone-sized screen the Workspace section is usable and does not scroll sideways (RS-3)."""
        self.start_tour("/kornte", "orb_workspace_phone_tour", login="admin", timeout=300)
