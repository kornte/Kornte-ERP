# -*- coding: utf-8 -*-
"""The layout catalogue: one list, one owner, and nothing offered that is not delivered."""

import re
from pathlib import Path

from kornte.exceptions import UserError
from kornte.tests import TransactionCase, tagged

from ..models.ui_layout import (
    AVAILABLE_CODES,
    CONTRAST_PAIRS,
    LAYOUT_CATALOGUE,
    LAYOUT_PALETTE,
    LOCKED_CODES,
    contrast_ratio,
)

MODULE_ROOT = Path(__file__).resolve().parents[1]


def _stylesheet_text():
    parts = []
    for path in sorted((MODULE_ROOT / "static" / "src").rglob("*.scss")):
        parts.append(path.read_text(encoding="utf-8"))
    return "\n".join(parts)


@tagged("post_install", "-at_install")
class TestUiLayoutCatalogue(TransactionCase):
    def setUp(self):
        super().setUp()
        self.Layout = self.env["kornte.ui.layout"]
        self.Layout._seed_catalogue()

    def test_catalogue_is_seeded(self):
        """Every layout in the code catalogue exists as a row, in the catalogue's order."""
        code = self.Layout.search([("code", "not in", list(LOCKED_CODES))])
        self.assertEqual(sorted(code.mapped("code")), sorted(AVAILABLE_CODES))
        self.assertEqual([layout.code for layout in self.Layout._selectable()],
                         [layout.code for layout in code.sorted(lambda l: (l.sequence, l.code))])

    def test_retired_layouts_are_never_offered(self):
        """topnav and minimal stay in the database but never reach a selection list."""
        for name in LOCKED_CODES:
            layout = self.Layout.with_context(active_test=False).search([("code", "=", name)])
            self.assertTrue(layout, "the retired layout should still exist for old rows")
            self.assertNotIn(name, self.Layout._selectable().mapped("code"))
            self.assertNotIn(name, [item["code"] for item in self.Layout._selectable_payload()])

    def test_every_offered_layout_has_a_stylesheet(self):
        """A layout may not be offered unless the bundles contain rules for it."""
        css = _stylesheet_text()
        missing = [code for code in AVAILABLE_CODES
                   if 'data-obs-layout="%s"' % code not in css]
        self.assertFalse(missing, "no stylesheet rules for: %s" % ", ".join(missing))

    def test_palette_tokens_are_in_the_stylesheet(self):
        """The colours the tests check for contrast are the colours the interface uses."""
        css = _stylesheet_text().upper()
        missing = sorted({value.upper() for theme in LAYOUT_PALETTE.values()
                          for value in theme.values() if value.upper() not in css})
        self.assertFalse(missing, "palette values missing from the stylesheets: %s" % missing)

    def test_palette_meets_wcag_aa(self):
        """Every text/background pair in the palette reaches 4.5:1 in both themes."""
        for theme, tokens in LAYOUT_PALETTE.items():
            for foreground, background in CONTRAST_PAIRS:
                ratio = contrast_ratio(tokens[foreground], tokens[background])
                self.assertGreaterEqual(
                    round(ratio, 2), 4.5,
                    "%s: %s on %s is %.2f:1" % (theme, foreground, background, ratio))

    def test_apply_to_me_persists(self):
        """Applying a layout writes the user's own setting, and only that."""
        layout = self.Layout.search([("code", "=", "executive")])
        layout.action_apply_to_me()
        settings = self.env["res.users.settings"]._find_or_create_for_user(self.env.user)
        settings.invalidate_recordset()
        self.assertEqual(settings.obs_layout, "executive")
        other = self.env["res.users.settings"].search(
            [("user_id", "!=", self.env.user.id)], limit=1)
        if other:
            other.invalidate_recordset()
            self.assertNotEqual(other.obs_layout, "executive")

    def test_retired_layout_cannot_be_applied(self):
        """Asking for a retired layout by ORM is refused with a message, not silently ignored."""
        self.Layout._seed_catalogue()
        retired = self.Layout.with_context(active_test=False).search([("code", "=", "topnav")])
        with self.assertRaises(UserError):
            retired.action_apply_to_me()

    def test_reset_uses_the_installation_default(self):
        """Reset returns to the default set in Settings, not to a hard-coded value."""
        self.env["ir.config_parameter"].sudo().set_param("kornte_engine.default_layout", "dual")
        layout = self.Layout.search([("code", "=", "classic")])
        layout.action_reset_to_default()
        settings = self.env["res.users.settings"]._find_or_create_for_user(self.env.user)
        settings.invalidate_recordset()
        self.assertEqual(settings.obs_layout, "dual")

    def test_session_payload_is_what_the_dialog_shows(self):
        """The web client's choices come from the catalogue, with names and previews."""
        payload = self.Layout._selectable_payload()
        self.assertEqual([item["code"] for item in payload], list(AVAILABLE_CODES))
        for item in payload:
            self.assertEqual(item["css_class"], "kornte-layout-%s" % item["code"].replace("_", "-"))
            self.assertTrue(item["name"])
            self.assertTrue(item["summary"])

    def test_preview_is_generated_for_every_layout(self):
        """Each layout has a structural preview; none is empty or a placeholder string."""
        for layout in self.Layout._selectable():
            html = layout.preview_html
            self.assertIn("kui-preview", html)
            self.assertIn(layout.code, html)

    def test_preview_shows_the_layout_structure(self):
        """The preview draws a rail where the layout has one, and does not where it has not."""
        sidebar = self.Layout.search([("code", "=", "sidebar")]).preview_html
        classic = self.Layout.search([("code", "=", "classic")]).preview_html
        self.assertIn("kui-preview-rail", sidebar)
        self.assertNotIn("kui-preview-rail", classic)
        self.assertIn("kui-preview-aside", self.Layout.search(
            [("code", "=", "executive")]).preview_html)

    def test_seeding_is_idempotent(self):
        """Running the seed again changes nothing and duplicates nothing."""
        count = self.Layout.with_context(active_test=False).search_count([])
        self.Layout._seed_catalogue()
        self.Layout._seed_catalogue()
        self.assertEqual(
            self.Layout.with_context(active_test=False).search_count([]), count)

    def test_default_layout_setting_only_accepts_catalogue_codes(self):
        """The Settings selection is built from the catalogue, so it cannot offer a retired layout."""
        options = [code for code, _label in
                   self.env["res.config.settings"]._kornte_default_layout_selection()]
        self.assertEqual(options, list(AVAILABLE_CODES))

    def test_catalogue_matches_the_stored_selection(self):
        """The stored column accepts every catalogue code; no code is silently unstorable."""
        stored = [value for value, _label in
                  self.env["res.users.settings"]._fields["obs_layout"].selection]
        for code in AVAILABLE_CODES:
            self.assertIn(code, stored)
        for code in LOCKED_CODES:
            self.assertIn(code, stored, "retired codes must stay storable for old rows")

    def test_layout_definition_is_unique(self):
        """Two rows cannot describe the same layout code."""
        with self.assertRaises(Exception):
            with self.env.cr.savepoint():
                self.Layout.create({"code": "classic", "name": "Duplicate", "family": "classic"})

    def test_settings_dialog_can_save(self):
        """The client saves with a model-level call; it must persist, not raise "Expected singleton".

        This is the defect that made the appearance dialog's Save button do nothing: base declares
        `set_res_users_settings` as an instance method, while the web client calls it on the model.
        """
        empty = self.env["res.users.settings"]
        result = empty.set_res_users_settings({"obs_layout": "advanced_workspace"})
        self.assertEqual(result["obs_layout"], "advanced_workspace")
        settings = self.env["res.users.settings"]._find_or_create_for_user(self.env.user)
        settings.invalidate_recordset()
        self.assertEqual(settings.obs_layout, "advanced_workspace")

    def test_settings_dialog_save_ignores_unknown_keys(self):
        """An out-of-date browser tab cannot write a field the model does not have."""
        result = self.env["res.users.settings"].set_res_users_settings(
            {"obs_layout": "dual", "obs_not_a_field": 1})
        self.assertEqual(result["obs_layout"], "dual")
        self.assertNotIn("obs_not_a_field", result)

    def test_css_class_is_derived_from_the_code(self):
        """The class the stylesheets key on comes from the code, never from a free-text field."""
        pattern = re.compile(r"^kornte-layout-[a-z-]+$")
        for layout in self.Layout._selectable():
            self.assertTrue(pattern.match(layout.css_class), layout.css_class)
