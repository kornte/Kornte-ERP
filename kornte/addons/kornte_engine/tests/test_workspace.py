# -*- coding: utf-8 -*-
"""Phase 4 server tests: profiles, favourites, pins, recents, landing page (docs/SPEC_PHASE4_PERSONAL_WORKSPACES.md)."""
from kornte.exceptions import AccessError, UserError
from kornte.tests import TransactionCase, tagged

from ..models.workspace_settings import MAX_FAVOURITES, MAX_PROFILES, MAX_RECENTS


@tagged("post_install", "-at_install")
class TestWorkspace(TransactionCase):
    def setUp(self):
        super().setUp()
        self.admin = self.env.ref("base.user_admin")
        self.settings = self.env["res.users.settings"]._find_or_create_for_user(self.admin)
        self.user = self.env["res.users"].create({
            "name": "Workspace User", "login": "workspace_user",
            "group_ids": [(6, 0, [self.env.ref("base.group_user").id])],
        })
        self.user_settings = self.env["res.users.settings"]._find_or_create_for_user(self.user)

    def assertDenied(self, func, *args):
        """The call must be refused, with either a UserError or an AccessError."""
        try:
            func(*args)
        except (UserError, AccessError):
            return
        self.fail("The call was not refused")

    def _visible_menus(self):
        """Menus the workspace user can see, using the same rule as the menu loader."""
        menus = self.env["ir.ui.menu"].with_user(self.user)
        visible = menus._visible_menu_ids()
        return menus.browse(sorted(visible))

    def _menu(self):
        """A visible menu that opens an action."""
        return self._visible_menus().filtered(lambda m: m.action)[:1]

    def _hidden_menu(self):
        group = self.env["res.groups"].create({"name": "Phase 4 hidden group"})
        return self.env["ir.ui.menu"].create({"name": "Hidden for workspace test", "group_ids": [(6, 0, [group.id])]})

    # --- storage and write guard (WS-1, WS-3, WS-4) -------------------------

    def test_workspace_storage_on_settings(self):
        """Fresh settings have empty workspace data and version 1 (WS-1, WS-2, WS-4)."""
        self.assertEqual(self.user_settings.obs_workspace_version, 1)
        self.assertFalse(self.user_settings.obs_profiles or [])
        self.assertFalse(self.user_settings.obs_favourite_menu_ids or [])
        self.assertFalse(self.user_settings.obs_pinned_records or [])

    def test_direct_write_to_workspace_fields_is_refused(self):
        """The core settings API cannot bypass validation (WS-1)."""
        with self.assertRaises(UserError):
            self.user_settings.with_user(self.user).write({"obs_profiles": [{"id": "x", "name": "x", "data": {}}]})
        with self.assertRaises(UserError):
            self.user_settings.with_user(self.user).write({"obs_favourite_menu_ids": [1]})

    def test_user_cannot_change_other_users_workspace(self):
        """Another user cannot save, read, or write this user's workspace (WS-3)."""
        other = self.env["res.users"].create({
            "name": "Other", "login": "workspace_other",
            "group_ids": [(6, 0, [self.env.ref("base.group_user").id])],
        })
        self.assertDenied(lambda: self.user_settings.with_user(other).kornte_workspace_save_profile("Mine"))
        self.assertDenied(lambda: self.user_settings.with_user(other).kornte_workspace_toggle_favourite(self._menu().id))

    # --- profiles (PF-1 to PF-8) -------------------------------------------

    def test_profile_lifecycle(self):
        """Save, rename, duplicate, switch, delete (PF-4, PF-5)."""
        s = self.user_settings.with_user(self.user)
        s.write({"obs_layout": "wide", "obs_density": "compact"})
        pid = s.kornte_workspace_save_profile("Analyst")
        self.assertEqual(s.obs_profiles[0]["data"]["obs_layout"], "wide")
        s.kornte_workspace_rename_profile(pid, "Analyst v2")
        self.assertEqual(s.obs_profiles[0]["name"], "Analyst v2")
        copy_id = s.kornte_workspace_duplicate_profile(pid)
        self.assertEqual(len(s.obs_profiles), 2)
        self.assertEqual(s.obs_profiles[1]["name"], "Analyst v2 (copy)")
        s.write({"obs_layout": "classic"})
        s.kornte_workspace_switch_profile(copy_id)
        self.assertEqual(s.obs_layout, "wide")
        self.assertEqual(s.obs_active_profile, copy_id)
        s.kornte_workspace_delete_profile(copy_id)
        self.assertEqual(len(s.obs_profiles), 1)
        self.assertFalse(s.obs_active_profile)

    def test_profile_name_validation(self):
        """Names are 1 to 40 characters after trimming (PF-1)."""
        s = self.user_settings.with_user(self.user)
        with self.assertRaises(UserError):
            s.kornte_workspace_save_profile("   ")
        with self.assertRaises(UserError):
            s.kornte_workspace_save_profile("x" * 41)
        s.kornte_workspace_save_profile("  Trimmed  ")
        self.assertEqual(s.obs_profiles[0]["name"], "Trimmed")

    def test_profile_rejects_unknown_keys(self):
        """Only appearance keys are accepted (PF-2)."""
        s = self.user_settings.with_user(self.user)
        with self.assertRaises(UserError):
            s._kornte_validate_profile_data({"obs_layout": "wide", "group_ids": [1]})
        with self.assertRaises(UserError):
            s._kornte_validate_profile_data({"company_id": 1})

    def test_profile_rejects_invalid_choice(self):
        """Values must be real choices of their field (PF-3)."""
        s = self.user_settings.with_user(self.user)
        with self.assertRaises(UserError):
            s._kornte_validate_profile_data({"obs_layout": "not_a_layout"})
        clean = s._kornte_validate_profile_data({"obs_layout": "wide"})
        self.assertEqual(clean, {"obs_layout": "wide"})

    def test_profile_limit(self):
        """At most MAX_PROFILES profiles (PF-7)."""
        s = self.user_settings.with_user(self.user)
        for index in range(MAX_PROFILES):
            s.kornte_workspace_save_profile(f"P{index}")
        with self.assertRaises(UserError):
            s.kornte_workspace_save_profile("one too many")

    def test_reset_returns_to_defaults(self):
        """Reset clears the active profile and returns the look to the defaults (PF-6)."""
        s = self.user_settings.with_user(self.user)
        s.write({"obs_layout": "dual", "obs_typography": "formal"})
        pid = s.kornte_workspace_save_profile("Temp")
        s.kornte_workspace_switch_profile(pid)
        s.kornte_workspace_reset()
        self.assertEqual(s.obs_layout, "classic")
        self.assertEqual(s.obs_typography, "company")
        self.assertFalse(s.obs_active_profile)

    def test_profile_grants_nothing(self):
        """Switching a profile does not change groups, companies or menus (PF-8)."""
        s = self.user_settings.with_user(self.user)
        groups_before = set(self.user.group_ids.ids)
        companies_before = set(self.user.company_ids.ids)
        pid = s.kornte_workspace_save_profile("Plain")
        s.kornte_workspace_switch_profile(pid)
        self.user.invalidate_recordset()
        self.assertEqual(set(self.user.group_ids.ids), groups_before)
        self.assertEqual(set(self.user.company_ids.ids), companies_before)

    # --- favourites, pins, recents (FV-1 to FV-4) ---------------------------

    def test_favourite_access_check(self):
        """Only menus the user can see can be favourites (FV-1)."""
        s = self.user_settings.with_user(self.user)
        menu = self._menu()
        self.assertTrue(s.kornte_workspace_toggle_favourite(menu.id))
        self.assertFalse(s.kornte_workspace_toggle_favourite(menu.id))
        with self.assertRaises(UserError):
            s.kornte_workspace_toggle_favourite(self._hidden_menu().id)

    def test_favourite_limit(self):
        """At most MAX_FAVOURITES favourites (FV-1)."""
        s = self.user_settings.with_user(self.user)
        menus = self._visible_menus()
        self.assertGreater(len(menus), MAX_FAVOURITES, "The test database needs more visible menus")
        for menu in menus[:MAX_FAVOURITES]:
            s.kornte_workspace_toggle_favourite(menu.id)
        with self.assertRaises(UserError):
            s.kornte_workspace_toggle_favourite(menus[MAX_FAVOURITES].id)

    def test_pin_requires_read_access(self):
        """Pins need read access to the record (FV-2)."""
        s = self.user_settings.with_user(self.user)
        partner = self.env["res.partner"].create({"name": "Pin target", "phone": "+254700000110"})
        self.assertTrue(s.kornte_workspace_toggle_pin("res.partner", partner.id))
        self.assertEqual(s.obs_pinned_records[0]["res_id"], partner.id)
        self.assertFalse(s.kornte_workspace_toggle_pin("res.partner", partner.id))
        # Configuration parameters are restricted to administrators.
        param = self.env["ir.config_parameter"].sudo().create({"key": "kornte_engine.phase4_test", "value": "x"})
        self.assertDenied(lambda: s.kornte_workspace_toggle_pin("ir.config_parameter", param.id))

    def test_recent_requires_read_access(self):
        """Recents are recorded only for readable records (FV-4)."""
        s = self.user_settings.with_user(self.user)
        param = self.env["ir.config_parameter"].sudo().create({"key": "kornte_engine.phase4_recent", "value": "y"})
        self.assertDenied(lambda: s.kornte_workspace_record_recent("ir.config_parameter", param.id))
        self.assertFalse(s.obs_recent_records)

    def test_recents_order_and_limit(self):
        """Newest first, no duplicates, at most MAX_RECENTS (FV-3)."""
        s = self.user_settings.with_user(self.user)
        partners = self.env["res.partner"].create(
            [{"name": f"Recent {i}", "phone": "+2547000002%02d" % i}
             for i in range(MAX_RECENTS + 2)])
        for partner in partners:
            s.kornte_workspace_record_recent("res.partner", partner.id)
        self.assertEqual(len(s.obs_recent_records), MAX_RECENTS)
        self.assertEqual(s.obs_recent_records[0]["res_id"], partners[-1].id)
        s.kornte_workspace_record_recent("res.partner", partners[-2].id)
        self.assertEqual(s.obs_recent_records[0]["res_id"], partners[-2].id)
        ids = [(r["model"], r["res_id"]) for r in s.obs_recent_records]
        self.assertEqual(len(ids), len(set(ids)))

    # --- landing page (LP-1, LP-2) ------------------------------------------

    def test_landing_access_check(self):
        """The landing menu must be visible to the user (LP-1)."""
        s = self.user_settings.with_user(self.user)
        s.kornte_workspace_set_landing(self._menu().id)
        self.assertEqual(s.kornte_workspace_landing_menu(), self._menu().id)
        with self.assertRaises(UserError):
            s.kornte_workspace_set_landing(self._hidden_menu().id)

    def test_landing_fallback(self):
        """If the landing menu is hidden later, the setting falls back to False without an error (LP-2)."""
        s = self.user_settings.with_user(self.user)
        menu = self._menu()
        s.kornte_workspace_set_landing(menu.id)
        self.assertEqual(s.kornte_workspace_landing_menu(), menu.id)
        restricted = self.env["res.groups"].create({"name": "Phase 4 later restriction"})
        menu.sudo().write({"group_ids": [(6, 0, [restricted.id])]})
        self.assertFalse(s.kornte_workspace_landing_menu())
