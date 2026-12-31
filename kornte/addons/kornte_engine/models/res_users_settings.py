# -*- coding: utf-8 -*-
# Part of the platform. See LICENSE file for full copyright and licensing details.

from kornte import api, fields, models

from .presets import (
    COLOUR_PRESET_CHOICES,
    COMPANY_DEFAULT,
    DEFAULT_COLOUR_PRESET,
    DEFAULT_TYPOGRAPHY_PRESET,
    FIGURE_CHOICES,
    FONT_FAMILY_CHOICES,
    LETTER_SPACING_CHOICES,
    LINE_HEIGHT_CHOICES,
    TEXT_SIZE_CHOICES,
    TYPOGRAPHY_PRESET_CHOICES,
)


class ResUsersSettings(models.Model):
    _inherit = 'res.users.settings'

    homemenu_config = fields.Json(string="Home Menu Configuration", readonly=True)
    color_scheme = fields.Selection(
        [("system", "System"), ("light", "Light"), ("dark", "Dark")],
        default="system", required=True, string="Appearance",
    )
    obs_theme_preset = fields.Selection(
        [(COMPANY_DEFAULT, "Company default")] + COLOUR_PRESET_CHOICES + [("custom", "Custom")],
        default=COMPANY_DEFAULT, required=True, string="Colour Preset",
        help="Company default uses the colour preset chosen in Settings. Custom sets the colours below by hand.",
    )
    obs_type_family = fields.Selection(
        FONT_FAMILY_CHOICES, default="preset", required=True, string="Font Family",
        help="Typeface for the whole interface. \"Follow the preset\" keeps the typography preset's face.",
    )
    obs_text_size = fields.Selection(
        TEXT_SIZE_CHOICES, default="preset", required=True, string="Text Size",
    )
    obs_line_height = fields.Selection(
        LINE_HEIGHT_CHOICES, default="preset", required=True, string="Line Height",
    )
    obs_letter_spacing = fields.Selection(
        LETTER_SPACING_CHOICES, default="preset", required=True, string="Letter Spacing",
    )
    obs_figures = fields.Selection(
        FIGURE_CHOICES, default="preset", required=True, string="Figures",
        help="Tabular figures keep numbers in columns aligned.",
    )
    obs_home_bg_color = fields.Char(string="Home Screen Colour", default="#0B1D3A")
    obs_home_bg_gradient = fields.Char(
        string="Home Screen Gradient",
        default="linear-gradient(135deg, #0A192F 0%, #112A4E 52%, #071324 100%)",
    )
    obs_icon_gradient_start = fields.Char(string="Icon Background Start", default="#1E40AF")
    obs_icon_gradient_end = fields.Char(string="Icon Background End", default="#0B1D3A")
    obs_topnav_bg_color = fields.Char(string="Top Navigation Background", default="#0B1D3A")
    obs_topnav_text_color = fields.Char(string="Top Navigation Text", default="#FFFFFF")
    obs_topnav_hover_color = fields.Char(string="Top Navigation Hover", default="#16335E")
    obs_topnav_border_color = fields.Char(string="Top Navigation Border", default="#08152B")

    # The stored value. The catalogue in kornte.ui.layout decides what is *offered*; this selection is
    # the column's vocabulary, so it must contain every catalogue code plus the two retired ones
    # (existing rows keep loading, and the migration in migrations/1.0.6 moves them on).
    obs_layout = fields.Selection(
        [
            ("classic", "Classic Enterprise"),
            ("compact", "Compact Workspace"),
            ("sidebar", "Modern Sidebar"),
            ("dual", "Dual Sidebar"),
            ("floating", "Floating Navigation"),
            ("wide", "Wide Canvas"),
            ("executive", "Executive Workspace"),
            ("enterprise_sidebar", "Modern Enterprise Sidebar"),
            ("advanced_workspace", "Advanced Workspace"),
            # Retired: kept for stored rows only, never offered.
            ("minimal", "Minimal Workspace (retired)"),
            ("topnav", "Top Navigation (retired)"),
        ],
        default="classic", required=True, string="Workspace Layout",
    )
    obs_nav_style = fields.Selection(
        [("standard", "Standard"), ("compact", "Compact"), ("flat", "Flat")],
        default="standard", required=True, string="Navigation Style",
    )
    obs_typography = fields.Selection(
        [(COMPANY_DEFAULT, "Company default")] + TYPOGRAPHY_PRESET_CHOICES,
        default=COMPANY_DEFAULT, required=True, string="Typography",
        help="Font, size, line height and figure style for the whole interface.",
    )
    # Deprecated: replaced by obs_typography in migration 1.7. Kept in the model so kornte
    # does not drop the stored columns on upgrade. Not shown in the UI.
    obs_font_family = fields.Char(string="Font (deprecated)")
    obs_font_size = fields.Char(string="Font size (deprecated)")
    obs_effective_theme_preset = fields.Char(compute="_compute_obs_effective", string="Effective colour preset")
    obs_effective_typography = fields.Char(compute="_compute_obs_effective", string="Effective typography")
    obs_density = fields.Selection(
        [("comfortable", "Comfortable"), ("compact", "Compact")],
        default="comfortable", required=True, string="Density",
    )
    obs_radius = fields.Selection(
        [("square", "Square"), ("subtle", "Subtle"), ("rounded", "Rounded")],
        default="rounded", required=True, string="Corner Radius",
    )
    obs_app_icon_style = fields.Selection(
        [("rounded", "Rounded"), ("circle", "Circle"), ("square", "Square"), ("flat", "Flat")],
        default="rounded", required=True, string="App Icon Style",
    )
    obs_home_style = fields.Selection(
        [
            ("grid", "Grid"),
            ("tiles", "Tiles"),
            ("launcher", "Launcher"),
            ("directory", "Directory"),
        ],
        default="grid", required=True, string="Home Screen Style",
        help="How the home screen lists the apps. Every style lists the same apps and menus.",
    )

    @api.model
    def _kornte_company_default(self, key, choices, fallback):
        """Company default from the system parameters. Unknown values fall back to the built-in default."""
        value = self.env["ir.config_parameter"].sudo().get_param(key) or fallback
        return value if value in dict(choices) else fallback

    @api.depends("obs_theme_preset", "obs_typography")
    @api.depends_context("uid")
    def _compute_obs_effective(self):
        for settings in self:
            # A locked look always follows the company colour and typography presets.
            locked = settings._kornte_personalisation_locked()
            colour = settings.obs_theme_preset
            if colour == COMPANY_DEFAULT or locked:
                colour = self._kornte_company_default(
                    "kornte_engine.default_theme_preset", COLOUR_PRESET_CHOICES, DEFAULT_COLOUR_PRESET
                )
            typography = settings.obs_typography
            if typography == COMPANY_DEFAULT or locked:
                typography = self._kornte_company_default(
                    "kornte_engine.default_typography", TYPOGRAPHY_PRESET_CHOICES, DEFAULT_TYPOGRAPHY_PRESET
                )
            settings.obs_effective_theme_preset = colour
            settings.obs_effective_typography = typography

    @api.model
    def _format_settings(self, fields_to_format):
        res = super()._format_settings(fields_to_format)
        # The browser always receives concrete presets, even when the user follows the company default.
        if len(self) == 1:
            res["obs_effective_theme_preset"] = self.obs_effective_theme_preset
            res["obs_effective_typography"] = self.obs_effective_typography
        return res

    def write(self, vals):
        # An empty colour scheme means "keep the current one".
        if "color_scheme" in vals and not vals["color_scheme"]:
            vals = {key: value for key, value in vals.items() if key != "color_scheme"}
        return super().write(vals)

    # ------------------------------------------------------------------
    # Settings save from the web client.
    #
    # `set_res_users_settings` in base is an instance method (`self.ensure_one()`), but the client
    # calls it on the model: `call_kw/res.users.settings/set_res_users_settings`. That call arrives
    # here with an empty recordset and raised "Expected singleton", so pressing Save in the settings
    # dialog changed nothing - the dialog reloaded and showed the old choices. Resolving the calling
    # user's own settings row first fixes the save; instance-level calls keep working unchanged.
    # ------------------------------------------------------------------
    def set_res_users_settings(self, new_settings):
        if not self:
            return self._find_or_create_for_user(self.env.user).set_res_users_settings(new_settings)
        return super().set_res_users_settings(new_settings)
