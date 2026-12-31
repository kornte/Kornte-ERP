# -*- coding: utf-8 -*-
"""The authoritative layout catalogue.

Kornte Engine owns the interface: which layouts exist, what each one is structurally, and the
colours its states use. Other modules may *read* this, none of them may define a competing list.

Two layouts that used to be offered are gone on purpose:

* **Top Navigation** duplicated the navbar inside the workspace and left two competing navigation
  bars once the client's own navbar rendered.
* **Minimal** removed navigation entirely - it looked calm on a screenshot and stranded users with
  no way to move between applications.

**Floating** survives only in its re-architected form: a docked rail that carries the real menu
tree, not a decorative floating header. **Wide** is genuinely full width now instead of a
max-width change.
"""

from kornte import _, api, fields, models
from kornte.exceptions import AccessError, UserError

#: Every layout the interface offers, with the family it belongs to and whether it is premium.
LAYOUT_CATALOGUE = [
    {
        "code": "classic",
        "name": "Classic Enterprise",
        "family": "classic",
        "summary": "Top navbar with section menus - the familiar Kornte workspace.",
        "sequence": 10,
        "is_premium": False,
    },
    {
        "code": "compact",
        "name": "Compact Workspace",
        "family": "compact",
        "summary": "Denser rows and a slimmer bar, for data-heavy screens.",
        "sequence": 20,
        "is_premium": False,
    },
    {
        "code": "sidebar",
        "name": "Modern Sidebar",
        "family": "sidebar",
        "summary": "Left navigation panel with search, full-width page headers and clear active states.",
        "sequence": 30,
        "is_premium": False,
    },
    {
        "code": "dual",
        "name": "Dual Sidebar",
        "family": "dual",
        "summary": "Icon rail plus a labelled panel - navigation stays visible while you work.",
        "sequence": 40,
        "is_premium": False,
    },
    {
        "code": "floating",
        "name": "Floating Workspace",
        "family": "floating",
        "summary": "Docked navigation rail that expands on demand and carries the full menu tree.",
        "sequence": 50,
        "is_premium": False,
    },
    {
        "code": "wide",
        "name": "Wide Canvas",
        "family": "wide",
        "summary": "Edge-to-edge content with no page max-width, for wide tables and dashboards.",
        "sequence": 60,
        "is_premium": False,
    },
    {
        "code": "executive",
        "name": "Executive Workspace",
        "family": "dual",
        "summary": "Command bar with a slim activity rail: today's work on the left, decisions on the right.",
        "sequence": 70,
        "is_premium": False,
    },
    {
        "code": "enterprise_sidebar",
        "name": "Modern Enterprise Sidebar",
        "family": "sidebar",
        "summary": "Grouped, searchable sidebar with a sticky page header and a context panel.",
        "sequence": 80,
        "is_premium": False,
    },
    {
        "code": "advanced_workspace",
        "name": "Advanced Workspace",
        "family": "dual",
        "summary": "Two-level navigation with a persistent utility strip for actions and quick search.",
        "sequence": 90,
        "is_premium": False,
    },
]

#: Layouts that were removed from the interface. They are seeded as rows so that the catalogue can
#: report how many users still carry one, and so that an administrator sees *why* it is gone instead
#: of wondering where it went. They are never offered.
RETIRED_LAYOUTS = {
    "topnav": {
        "name": "Top Navigation (retired)",
        "summary": "Drew a second row of applications inside the workspace, leaving two competing "
                   "navigation bars. Replaced by Dual Sidebar.",
        "sequence": 900,
    },
    "minimal": {
        "name": "Minimal Workspace (retired)",
        "summary": "Hid the applications, leaving no way to move between them. Replaced by Compact "
                   "Workspace.",
        "sequence": 910,
    },
}

#: Layouts that are no longer offered. They stay in `obs_layout`'s selection so existing rows keep
#: loading; the migration in migrations/1.0.6 moves those users to a layout that still exists.
LOCKED_CODES = ("topnav", "minimal")

#: System setting: the layout a new user starts on.
DEFAULT_LAYOUT_PARAM = "kornte_engine.default_layout"
AVAILABLE_CODES = tuple(layout["code"] for layout in LAYOUT_CATALOGUE)

#: Layout colours. The stylesheet repeats these values; the tests check that it does, and that every
#: text/background pair below meets WCAG AA. Keeping them in Python is what makes contrast testable.
LAYOUT_PALETTE = {
    "light": {
        "surface": "#FFFFFF",
        "surface_alt": "#F3F6FA",
        "ink": "#0F172A",
        "muted": "#475569",
        "nav_bg": "#142641",
        "nav_ink": "#E6EDF7",
        "nav_hover_bg": "#1E3A5F",
        "nav_active_bg": "#00B394",
        "nav_active_ink": "#04231D",
        "nav_disabled_ink": "#8FA3BF",
        "focus_ring": "#00B394",
        "border": "#DCE4EE",
    },
    "dark": {
        "surface": "#0F172A",
        "surface_alt": "#111C31",
        "ink": "#F1F5F9",
        "muted": "#A9B8CC",
        "nav_bg": "#0B1526",
        "nav_ink": "#E6EDF7",
        "nav_hover_bg": "#1B2C47",
        "nav_active_bg": "#14B8A6",
        "nav_active_ink": "#04231D",
        "nav_disabled_ink": "#7C8DA6",
        "focus_ring": "#2DD4BF",
        "border": "#243349",
    },
}

#: The pairs that must be legible, as (foreground, background) token names per state.
CONTRAST_PAIRS = (
    ("nav_ink", "nav_bg"),
    ("nav_ink", "nav_hover_bg"),
    ("nav_active_ink", "nav_active_bg"),
    ("nav_disabled_ink", "nav_bg"),
    ("ink", "surface"),
    ("muted", "surface"),
    ("ink", "surface_alt"),
)


def relative_luminance(hex_colour):
    hex_colour = (hex_colour or "").lstrip("#")
    if len(hex_colour) == 3:
        hex_colour = "".join(char * 2 for char in hex_colour)
    channels = []
    for index in (0, 2, 4):
        value = int(hex_colour[index:index + 2], 16) / 255.0
        channels.append(value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4)
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def contrast_ratio(foreground, background):
    lighter, darker = sorted((relative_luminance(foreground), relative_luminance(background)),
                             reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    kornte_default_layout = fields.Selection(
        selection="_kornte_default_layout_selection", string="Default interface layout",
        config_parameter=DEFAULT_LAYOUT_PARAM, default="classic",
        help="The layout a user starts on. Every user can change it in the appearance dialog.")

    @api.model
    def _kornte_default_layout_selection(self):
        return [(layout.code, layout.name)
                for layout in self.env["kornte.ui.layout"]._selectable()]


class KornteUiLayout(models.Model):
    """One layout an administrator or user can select. Seeded; not invented per session."""

    _name = "kornte.ui.layout"
    _description = "Interface Layout"
    _order = "sequence, code"

    code = fields.Char(required=True, index=True)
    name = fields.Char(required=True, translate=True)
    family = fields.Selection(
        [("classic", "Classic"), ("compact", "Compact"), ("sidebar", "Sidebar"),
         ("dual", "Dual sidebar"), ("floating", "Floating"), ("wide", "Wide"),
         ("premium", "Premium")],
        required=True, default="classic",
    )
    summary = fields.Char(translate=True)
    description = fields.Text(translate=True)
    sequence = fields.Integer(default=50)
    # Reserved for entitlement-based tiering. Nothing is gated today: every layout in the catalogue
    # is delivered by this module and offered to every user, so the flag stays False.
    is_premium = fields.Boolean(string="Premium layout", default=False)
    available = fields.Boolean(
        default=True,
        help="Unavailable layouts stay in the database for existing users but are never offered.",
    )
    css_class = fields.Char(compute="_compute_css_class")
    active = fields.Boolean(default=True)
    usage_count = fields.Integer(compute="_compute_usage_count")
    preview_html = fields.Html(
        compute="_compute_preview_html", sanitize=False,
        help="Structural preview of this layout, drawn with the real stylesheet.")

    _code_unique = models.Constraint(
        "unique(code)", "Each layout code is defined once.")

    @api.depends("code")
    def _compute_css_class(self):
        for layout in self:
            layout.css_class = "kornte-layout-%s" % (layout.code or "").replace("_", "-")

    def _compute_preview_html(self):
        for layout in self:
            layout.preview_html = layout._build_preview()

    def _build_preview(self):
        """A small, honest mock: the layout's own regions, drawn with its own CSS class.

        It is a preview of structure - where navigation, headers and content sit - not a screenshot
        of the user's data.
        """
        self.ensure_one()
        code = self.code
        rail = code in ("sidebar", "dual", "enterprise_sidebar", "floating", "advanced_workspace",
                        "executive")
        topbar = code in ("classic", "compact", "wide", "advanced_workspace", "executive")
        four_columns = code in ("executive", "advanced_workspace")
        rows = "".join(
            '<div class="kui-preview-row"><span></span><span></span><span></span></div>'
            for _ in range(3))
        parts = []
        if rail:
            parts.append('<div class="kui-preview-rail"><i></i><i></i><i></i><i></i></div>')
        inner = []
        if topbar:
            inner.append('<div class="kui-preview-top"><span></span><span></span><span></span></div>')
        inner.append('<div class="kui-preview-title">Application header — full width</div>')
        inner.append('<div class="kui-preview-body">%s</div>' % rows)
        parts.append('<div class="kui-preview-canvas">%s</div>' % "".join(inner))
        if four_columns:
            parts.append('<div class="kui-preview-aside"><span></span><span></span></div>')
        return '<div class="kui-preview %s" data-layout="%s">%s</div>' % (
            self.css_class, code, "".join(parts))

    def _compute_usage_count(self):
        Settings = self.env["res.users.settings"].sudo()
        for layout in self:
            layout.usage_count = Settings.search_count([("obs_layout", "=", layout.code)])

    # ------------------------------------------------------------------ selection
    @api.model
    def _selectable(self):
        """Layouts a user may choose: available, and never a retired layout."""
        return self.sudo().search([
            ("available", "=", True), ("active", "=", True),
            ("code", "not in", list(LOCKED_CODES)),
        ])

    def _assert_selectable(self):
        self.ensure_one()
        if self.code in LOCKED_CODES:
            raise UserError(_("The '%s' layout has been retired and cannot be selected.", self.name))
        if not (self.available and self.active):
            raise UserError(_("The '%s' layout is not available on this installation.", self.name))

    def action_apply_to_me(self):
        """Apply this layout to the calling user. Own account only, by construction."""
        self.ensure_one()
        self._assert_selectable()
        settings = self.env["res.users.settings"]._find_or_create_for_user(self.env.user)
        settings.write({"obs_layout": self.code})
        return True

    def action_apply_to_users(self):
        """Apply this layout company-wide (managers only)."""
        self.ensure_one()
        self._assert_selectable()
        if not (self.env.su or self.env.user.has_group("base.group_system")):
            raise AccessError(_("Only administrators may apply a layout for everybody."))
        self._assert_selectable()
        self.env["res.users.settings"].sudo().search([]).write({"obs_layout": self.code})
        self.env["kornte.admin.audit"].sudo().log(
            category="configuration", action="ui.layout.applied", severity="notice",
            summary=_("Layout '%s' applied to all users", self.name),
            model_name=self._name, res_id=self.id, res_name=self.name,
        ) if "kornte.admin.audit" in self.env else None
        return True

    def action_reset_to_default(self):
        """Reset the calling user's layout to the installation default."""
        self.ensure_one()
        settings = self.env["res.users.settings"]._find_or_create_for_user(self.env.user)
        settings.write({"obs_layout": self._default_code()})
        return True

    @api.model
    def _default_code(self):
        """The installation's default layout, as set in Settings > Interface."""
        code = self.env["ir.config_parameter"].sudo().get_param(DEFAULT_LAYOUT_PARAM, "classic")
        catalogue = self._selectable().mapped("code")
        return code if code in catalogue else "classic"

    @api.model
    def _selectable_payload(self):
        """What the web client needs: the catalogue, without retired layouts."""
        return [
            {"code": layout.code, "name": layout.name, "family": layout.family,
             "summary": layout.summary, "premium": layout.is_premium,
             "css_class": layout.css_class}
            for layout in self._selectable()
        ]

    @api.model
    def _seed_catalogue(self):
        """Create or update the catalogue rows. Retired codes are made unavailable."""
        Layout = self.sudo()
        for entry in LAYOUT_CATALOGUE:
            values = {
                "name": entry["name"],
                "family": entry["family"],
                "summary": entry["summary"],
                "sequence": entry["sequence"],
                "is_premium": entry["is_premium"],
                "available": True,
            }
            existing = Layout.search([("code", "=", entry["code"])], limit=1)
            if existing:
                existing.write(values)
            else:
                existing = Layout.create(dict(values, code=entry["code"]))
            existing.active = True
        for code in LOCKED_CODES:
            meta = RETIRED_LAYOUTS[code]
            retired = Layout.with_context(active_test=False).search([("code", "=", code)], limit=1)
            values = {
                "name": meta["name"],
                "summary": meta["summary"],
                "sequence": meta["sequence"],
                "family": "classic",
                "available": False,
                "is_premium": False,
            }
            if retired:
                retired.write(values)
            else:
                retired = Layout.with_context(active_test=False).create(
                    dict(values, code=code, active=False))
            retired.active = False
        return True
