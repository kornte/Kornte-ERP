# -*- coding: utf-8 -*-
"""Phase 5 server tests: palette access, shortcuts, chatter settings (docs/SPEC_PHASE5_INTERACTION.md)."""
import os
import re

from kornte.exceptions import AccessError, UserError, ValidationError
from kornte.tests import HttpCase, TransactionCase, tagged

from ..models.interaction_settings import canonical_keys


@tagged("post_install", "-at_install")
class TestInteraction(TransactionCase):
    def setUp(self):
        super().setUp()
        self.admin = self.env.ref("base.user_admin")
        self.admin_settings = self.env["res.users.settings"]._find_or_create_for_user(self.admin)
        self.user = self.env["res.users"].create({
            "name": "Interaction User", "login": "interaction_user",
            "group_ids": [(6, 0, [self.env.ref("base.group_user").id])],
        })
        self.settings = self.env["res.users.settings"]._find_or_create_for_user(self.user).with_user(self.user)

    def assertDenied(self, func, *args):
        try:
            func(*args)
        except (UserError, AccessError, ValidationError):
            return
        self.fail("The call was not refused")

    def assertRaisesInvalid(self, func):
        """A bad value is refused by a validation error or by the field's own type check."""
        try:
            func()
        except (ValidationError, ValueError):
            return
        self.fail("The invalid value was accepted")

    # --- shortcuts (SC-1 to SC-4) -----------------------------------------

    def test_shortcut_storage(self):
        """A shortcut is stored on the user's settings as command plus canonical keys (SC-1)."""
        self.assertEqual(self.settings.kornte_shortcut_save("kornte.toggle_sidebar", "Alt+B"), "alt+b")
        self.assertEqual(self.settings.obs_shortcuts, [{"command": "kornte.toggle_sidebar", "keys": "alt+b"}])
        self.assertTrue(self.settings.kornte_shortcut_remove("kornte.toggle_sidebar"))
        self.assertFalse(self.settings.obs_shortcuts)

    def test_chatter_activities_default_hidden(self):
        """Chatter activities are hidden by default; the eye control saves the user's choice (CH-2)."""
        defaults = self.env["res.users.settings"].default_get(["obs_chatter_activities"])
        self.assertFalse(defaults.get("obs_chatter_activities"))

    def test_shortcut_toggle_chatter(self):
        """The chatter command is on the whitelist and can be saved as a shortcut (CH-1, SC-1)."""
        self.assertEqual(self.settings.kornte_shortcut_save("kornte.toggle_chatter", "Alt+C"), "alt+c")
        self.assertEqual(self.settings.obs_shortcuts, [{"command": "kornte.toggle_chatter", "keys": "alt+c"}])
        self.assertTrue(self.settings.kornte_shortcut_remove("kornte.toggle_chatter"))

    def test_shortcut_resaving_replaces_the_keys(self):
        """Saving again for the same command replaces its keys rather than adding a second entry."""
        self.settings.kornte_shortcut_save("kornte.toggle_sidebar", "control+alt+b")
        self.settings.kornte_shortcut_save("kornte.toggle_sidebar", "control+alt+x")
        self.assertEqual(self.settings.obs_shortcuts, [{"command": "kornte.toggle_sidebar", "keys": "alt+control+x"}])

    def test_shortcut_unknown_command_rejected(self):
        self.assertDenied(self.settings.kornte_shortcut_save, "kornte.delete_everything", "control+alt+x")

    def test_shortcut_reserved_keys_rejected(self):
        """Browser and system keys cannot be bound (SC-2). Ctrl+Shift+F stays removed (SC-3)."""
        for keys in ("control+t", "Control+Shift+F", "control+k", "f5", "alt+f4", "control+f12", "control+1"):
            with self.subTest(keys=keys):
                self.assertDenied(self.settings.kornte_shortcut_save, "kornte.open_settings", keys)

    def test_shortcut_requires_ctrl_or_alt(self):
        for keys in ("b", "shift+b", "shift+f1"):
            with self.subTest(keys=keys):
                self.assertDenied(self.settings.kornte_shortcut_save, "kornte.open_settings", keys)

    def test_shortcut_unique(self):
        """Two commands cannot share a key combination (SC-4)."""
        self.settings.kornte_shortcut_save("kornte.toggle_sidebar", "control+alt+b")
        self.assertDenied(self.settings.kornte_shortcut_save, "kornte.go_home", "Alt+Control+B")
        self.assertEqual(len(self.settings.obs_shortcuts), 1)

    def test_shortcut_canonical_form(self):
        self.assertEqual(canonical_keys("Control+Alt+Shift+X"), "alt+control+shift+x")
        self.assertEqual(canonical_keys(" control + x "), "control+x")

    def test_shortcut_only_own_settings(self):
        """A user cannot write another user's shortcuts (WS-3 applies to shortcuts too)."""
        self.assertDenied(self.admin_settings.with_user(self.user).kornte_shortcut_save, "kornte.go_home", "control+alt+h")

    def test_workspace_data_includes_shortcuts(self):
        self.settings.kornte_shortcut_save("kornte.go_home", "control+alt+g")
        self.assertEqual(self.settings.kornte_workspace_data()["shortcuts"],
                         [{"command": "kornte.go_home", "keys": "alt+control+g"}])

    # --- palette access checks (CP-3) -------------------------------------

    def test_palette_command_access(self):
        """Opening a favourite or a recent record from the palette is checked on the server."""
        hidden_group = self.env["res.groups"].create({"name": "Phase 5 hidden group"})
        hidden_menu = self.env["ir.ui.menu"].create({"name": "Hidden for palette test", "group_ids": [(6, 0, [hidden_group.id])]})
        self.assertDenied(self.settings.kornte_palette_check_menu, hidden_menu.id)
        self.assertDenied(self.settings.kornte_palette_check_menu, False)
        param = self.env["ir.config_parameter"].sudo().search([], limit=1)
        self.assertDenied(self.settings.kornte_palette_check_record, "ir.config_parameter", param.id)
        self.assertTrue(self.settings.kornte_palette_check_record("res.partner", self.user.partner_id.id))

    def test_palette_check_is_own_settings_only(self):
        self.assertDenied(self.admin_settings.with_user(self.user).kornte_palette_check_record, "res.partner", self.user.partner_id.id)

    # --- chatter presentation (CH-1, CH-4) -------------------------------

    def test_chatter_settings_validation(self):
        """Width is limited to 320 to 720 px. Density and position take their listed values only."""
        self.settings.obs_chatter_width = 320
        self.settings.obs_chatter_width = 720
        for width in (319, 721, 0):
            with self.subTest(width=width):
                self.assertRaisesInvalid(lambda: setattr(self.settings, "obs_chatter_width", width))
        self.assertRaisesInvalid(lambda: setattr(self.settings, "obs_chatter_density", "huge"))
        self.assertRaisesInvalid(lambda: setattr(self.settings, "obs_chatter_position", "left"))
        self.settings.write({"obs_chatter_density": "compact", "obs_chatter_position": "bottom"})
        self.assertEqual(self.settings.obs_chatter_density, "compact")
        self.assertEqual(self.settings.obs_chatter_position, "bottom")

    # --- static checks ----------------------------------------------------

    def _addon_js_files(self):
        root = os.path.join(os.path.dirname(__file__), "..", "static", "src")
        for dirpath, _dirs, files in os.walk(root):
            for name in files:
                if name.endswith((".js", ".xml")):
                    path = os.path.join(dirpath, name)
                    with open(path, encoding="utf-8") as handle:
                        yield path, handle.read()

    def test_palette_is_core(self):
        """Kornte adds commands to the core Ctrl+K palette. It builds no palette of its own (CP-1)."""
        for path, text in self._addon_js_files():
            with self.subTest(path=path):
                self.assertNotIn("control+k", text.lower())
                self.assertIsNone(re.search(r"ev\.key\.toLowerCase\(\)\s*===\s*[\"']k[\"']", text))
                for marker in ("o_enterprise_command_palette", "o_enterprise_command_panel", "makePalette", "o_enterprise_command_"):
                    self.assertNotIn(marker, text, "Kornte code must not build a second command palette")

    def test_ctrl_shift_f_is_not_bound(self):
        """SC-3: no Ctrl+Shift+F binding anywhere in the addon."""
        for path, text in self._addon_js_files():
            with self.subTest(path=path):
                self.assertNotIn("shift+f\"", text.lower())
                self.assertNotIn("shift+f'", text.lower())


@tagged("post_install", "-at_install")
class TestInteractionUi(HttpCase):
    """Browser test for the core palette commands (tours in static/tests/tours/interaction_tours.js)."""

    def setUp(self):
        super().setUp()
        self.admin = self.env.ref("base.user_admin")
        self.admin.password = "admin"
        self.settings = self.env["res.users.settings"]._find_or_create_for_user(self.admin)
        self.admin_settings = self.settings.with_user(self.admin)

    def test_palette_commands_tour(self):
        """Kornte commands appear in the core palette, with the saved shortcut, and run from there."""
        contacts = self.env.ref("contacts.menu_contacts")
        self.admin_settings.kornte_workspace_toggle_favourite(contacts.id)
        self.admin_settings.kornte_shortcut_save("kornte.toggle_sidebar", "control+alt+b")
        self.start_tour("/kornte", "orb_palette_commands_tour", login="admin", timeout=300)

    def test_saved_shortcut_runs_its_command(self):
        """A saved key combination runs its command in the browser (SC-1)."""
        self.admin_settings.kornte_shortcut_save("kornte.open_settings", "control+alt+o")
        self.start_tour("/kornte", "orb_shortcut_tour", login="admin", timeout=300)

    def test_palette_switch_look_and_layout(self):
        """Switching a saved look and changing the layout both run from the palette (CP-2)."""
        self.admin_settings.obs_layout = "wide"
        self.admin_settings.kornte_workspace_save_profile("Wide look")
        self.admin_settings.obs_layout = "classic"
        self.start_tour("/kornte", "orb_palette_look_tour", login="admin", timeout=300)
        self.admin_settings.invalidate_recordset()
        self.assertEqual(self.admin_settings.obs_layout, "classic")

    def test_palette_recent_record(self):
        """A recent record opens from the palette, after the server checks that it can be read (CP-2, CP-4)."""
        partner = self.env["res.partner"].create({"name": "Palette Recent Partner", "phone": "+254700000104"})
        self.admin_settings.kornte_workspace_record_recent("res.partner", partner.id)
        self.start_tour("/kornte", "orb_palette_recent_tour", login="admin", timeout=300)


@tagged("post_install", "-at_install")
class TestChatterUi(HttpCase):
    """CH-1 and CH-2: the chatter settings apply in the browser and the chatter keeps working."""

    def setUp(self):
        super().setUp()
        self.admin = self.env.ref("base.user_admin")
        self.admin.password = "admin"
        self.settings = self.env["res.users.settings"]._find_or_create_for_user(self.admin)

    def _set_chatter(self, position, width, density):
        """Each test starts from known values, because the settings persist between tests."""
        self.settings.write({"obs_chatter_position": position, "obs_chatter_width": width, "obs_chatter_density": density})

    def test_chatter_settings_tour(self):
        """The dialog changes position, width, and density; the chatter still posts a log note (CH-1, CH-2)."""
        self._set_chatter("side", 420, "comfortable")
        self.settings.obs_chatter_activities = False
        partner = self.env["res.partner"].create({"name": "Chatter Check Partner", "phone": "+254700000105"})
        self.start_tour(f"/kornte/res.partner/{partner.id}", "orb_chatter_settings_tour", login="admin", timeout=300)
        self.settings.invalidate_recordset()
        # The tour shows the activities with the eye control, which saves the choice.
        self.assertTrue(self.settings.obs_chatter_activities)
        self.assertEqual(self.settings.obs_chatter_position, "bottom")
        self.assertEqual(self.settings.obs_chatter_width, 500)
        self.assertEqual(self.settings.obs_chatter_density, "compact")

    def test_chatter_splitter_drag_saves_width(self):
        """Dragging the splitter saves a pixel width within the allowed range (CH-1)."""
        self._set_chatter("side", 420, "comfortable")
        partner = self.env["res.partner"].create({"name": "Chatter Splitter Partner", "phone": "+254700000106"})
        self.start_tour(f"/kornte/res.partner/{partner.id}", "orb_chatter_splitter_tour", login="admin", timeout=300)
        self.settings.invalidate_recordset()
        # The chatter is dragged to 500 px. The form keeps its minimum, so the saved width is 500 +/- rounding.
        self.assertTrue(490 <= self.settings.obs_chatter_width <= 505, self.settings.obs_chatter_width)

    def test_chatter_splitter_double_click_resets(self):
        """Double-clicking the splitter resets the saved width to 420 px (CH-1)."""
        self._set_chatter("side", 500, "comfortable")
        partner = self.env["res.partner"].create({"name": "Chatter Reset Partner", "phone": "+254700000107"})
        self.start_tour(f"/kornte/res.partner/{partner.id}", "orb_chatter_reset_tour", login="admin", timeout=300)
        self.settings.invalidate_recordset()
        self.assertEqual(self.settings.obs_chatter_width, 420)

    def test_chatter_shortcut_toggles_position(self):
        """The saved shortcut for kornte.toggle_chatter switches side to bottom in the browser (CH-1, SC-1)."""
        self._set_chatter("side", 420, "comfortable")
        admin_settings = self.settings.with_user(self.admin)
        admin_settings.kornte_shortcut_save("kornte.toggle_chatter", "alt+c")
        self.start_tour("/kornte", "orb_chatter_shortcut_tour", login="admin", timeout=300)
        self.settings.invalidate_recordset()
        self.assertEqual(self.settings.obs_chatter_position, "bottom")
        admin_settings.kornte_shortcut_remove("kornte.toggle_chatter")
