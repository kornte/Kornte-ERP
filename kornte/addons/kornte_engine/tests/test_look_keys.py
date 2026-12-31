# -*- coding: utf-8 -*-
"""Phase 7 (TS-2): tour for the look keys that had only Python coverage.

obs_density, obs_radius, obs_nav_style, obs_app_icon_style and obs_home_style are changed in the appearance
dialog, saved, and checked on <html> after the reload (static/tests/tours/look_tours.js).
"""
from kornte.tests import HttpCase, tagged


@tagged("post_install", "-at_install")
class TestLookKeysUi(HttpCase):
    def test_look_keys_tour(self):
        admin = self.env.ref("base.user_admin")
        admin.password = "admin"
        self.start_tour("/kornte", "orb_look_keys_tour", login="admin", timeout=300)
        settings = self.env["res.users.settings"]._find_or_create_for_user(admin)
        settings.invalidate_recordset()
        self.assertEqual(settings.obs_density, "compact")
        self.assertEqual(settings.obs_radius, "square")
        self.assertEqual(settings.obs_nav_style, "flat")
        self.assertEqual(settings.obs_app_icon_style, "circle")
        self.assertEqual(settings.obs_home_style, "tiles")
