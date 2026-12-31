# -*- coding: utf-8 -*-
import os
import re

from kornte.tests import TransactionCase, tagged

from ..models.presets import (
    COLOUR_PRESET_CHOICES,
    COMPANY_DEFAULT,
    DEFAULT_COLOUR_PRESET,
    FIGURE_CHOICES,
    FONT_FAMILY_CHOICES,
    LETTER_SPACING_CHOICES,
    LINE_HEIGHT_CHOICES,
    TEXT_SIZE_CHOICES,
    TYPOGRAPHY_PRESET_CHOICES,
)

TOKENS_FILE = os.path.join(
    os.path.dirname(os.path.dirname(__file__)), "static", "src", "webclient", "tokens", "tokens.js"
)
APPEARANCE_DIALOG_FILE = os.path.join(
    os.path.dirname(os.path.dirname(__file__)), "static", "src", "webclient", "appearance", "appearance_dialog.js"
)


def _js_preset_keys(text, export_name):
    """Keys of a top-level `export const NAME = Object.freeze({ ... })` object in tokens.js."""
    start = text.index(f"export const {export_name} = ")
    end = text.index("\n});", start)
    return re.findall(r"^    (\w+): ", text[start:end], re.M)


@tagged("post_install", "-at_install")
class TestPresets(TransactionCase):
    def setUp(self):
        super().setUp()
        self.user = self.env.user
        self.settings = self.env["res.users.settings"]._find_or_create_for_user(self.user)
        self.params = self.env["ir.config_parameter"].sudo()

    def test_tokens_match_python_choices(self):
        """The JavaScript token file and the Python selections list the same preset keys."""
        with open(TOKENS_FILE, encoding="utf-8") as handle:
            text = handle.read()
        self.assertEqual(
            _js_preset_keys(text, "COLOUR_PRESETS"),
            [key for key, _label in COLOUR_PRESET_CHOICES],
        )
        self.assertEqual(
            _js_preset_keys(text, "TYPOGRAPHY_PRESETS"),
            [key for key, _label in TYPOGRAPHY_PRESET_CHOICES],
        )
        self.assertEqual(len(TYPOGRAPHY_PRESET_CHOICES), 6)
        # Typography fine-tuning: each option list has the same keys in JavaScript and Python.
        for js_name, choices in (
            ("FONT_FAMILIES", FONT_FAMILY_CHOICES),
            ("TEXT_SIZES", TEXT_SIZE_CHOICES),
            ("LINE_HEIGHTS", LINE_HEIGHT_CHOICES),
            ("LETTER_SPACINGS", LETTER_SPACING_CHOICES),
            ("FIGURES", FIGURE_CHOICES),
        ):
            self.assertEqual(_js_preset_keys(text, js_name), [key for key, _label in choices], js_name)
            self.assertEqual(choices[0][0], "preset", js_name)

    def test_company_default_is_used_when_user_keeps_it(self):
        self.params.set_param("kornte_engine.default_theme_preset", "emerald")
        self.params.set_param("kornte_engine.default_typography", "formal")
        self.settings.write({"obs_theme_preset": COMPANY_DEFAULT, "obs_typography": COMPANY_DEFAULT})
        formatted = self.settings._res_users_settings_format()
        self.assertEqual(formatted["obs_effective_theme_preset"], "emerald")
        self.assertEqual(formatted["obs_effective_typography"], "formal")

    def test_user_choice_wins_over_company_default(self):
        self.params.set_param("kornte_engine.default_theme_preset", "emerald")
        self.params.set_param("kornte_engine.default_typography", "formal")
        self.settings.write({"obs_theme_preset": "ocean", "obs_typography": "dense"})
        formatted = self.settings._res_users_settings_format()
        self.assertEqual(formatted["obs_effective_theme_preset"], "ocean")
        self.assertEqual(formatted["obs_effective_typography"], "dense")

    def test_custom_colours_are_not_replaced(self):
        self.params.set_param("kornte_engine.default_theme_preset", "emerald")
        self.settings.write({"obs_theme_preset": "custom"})
        self.assertEqual(self.settings._res_users_settings_format()["obs_effective_theme_preset"], "custom")

    def test_unknown_company_default_falls_back_to_built_in(self):
        self.params.set_param("kornte_engine.default_theme_preset", "not_a_preset")
        self.params.set_param("kornte_engine.default_typography", "not_a_preset")
        self.settings.write({"obs_theme_preset": COMPANY_DEFAULT, "obs_typography": COMPANY_DEFAULT})
        formatted = self.settings._res_users_settings_format()
        self.assertEqual(formatted["obs_effective_theme_preset"], "deep_navy")
        self.assertEqual(formatted["obs_effective_typography"], "standard")

    def test_deep_navy_is_default_and_royal_purple_remains_selectable(self):
        """Deep Navy is the default colour preset while Royal Purple remains available in options."""
        self.assertEqual(DEFAULT_COLOUR_PRESET, "deep_navy")
        preset_keys = [key for key, _label in COLOUR_PRESET_CHOICES]
        self.assertIn("deep_navy", preset_keys)
        self.assertIn("royal_purple", preset_keys)

        with open(TOKENS_FILE, encoding="utf-8") as handle:
            tokens_text = handle.read()
        self.assertIn('export const DEFAULT_COLOUR_PRESET = "deep_navy";', tokens_text)

        with open(APPEARANCE_DIALOG_FILE, encoding="utf-8") as handle:
            dialog_text = handle.read()
        self.assertIn('{ value: "deep_navy", label: _t("Deep Navy") }', dialog_text)
        self.assertIn('{ value: "royal_purple", label: _t("Royal Purple") }', dialog_text)

        # Unset company default resolves to deep_navy
        self.params.set_param("kornte_engine.default_theme_preset", False)
        self.settings.write({"obs_theme_preset": COMPANY_DEFAULT})
        self.assertEqual(self.settings._res_users_settings_format()["obs_effective_theme_preset"], "deep_navy")

        # Royal Purple remains selectable both per-user and as company default
        self.settings.write({"obs_theme_preset": "royal_purple"})
        self.assertEqual(self.settings._res_users_settings_format()["obs_effective_theme_preset"], "royal_purple")
        self.params.set_param("kornte_engine.default_theme_preset", "royal_purple")
        self.settings.write({"obs_theme_preset": COMPANY_DEFAULT})
        self.assertEqual(self.settings._res_users_settings_format()["obs_effective_theme_preset"], "royal_purple")

    def test_new_users_follow_company_default(self):
        self.params.set_param("kornte_engine.default_typography", "comfortable")
        user = self.env["res.users"].create({"name": "Preset Tester", "login": "preset_tester_x"})
        settings = self.env["res.users.settings"]._find_or_create_for_user(user)
        self.assertEqual(settings.obs_typography, COMPANY_DEFAULT)
        self.assertEqual(settings._res_users_settings_format()["obs_effective_typography"], "comfortable")
