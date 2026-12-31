# -*- coding: utf-8 -*-
"""Interaction settings on res.users.settings (Phase 5).

Shortcuts are personal workspace data. They are written only through the methods below,
which validate the command and the key combination on the server.
Chatter presentation (width, density, position) is a plain preference with server-side validation.
"""
import re

from kornte import _, api, fields, models
from kornte.exceptions import UserError, ValidationError

# Commands a user can bind a shortcut to. The browser registers the same ids.
SHORTCUT_COMMANDS = (
    "kornte.toggle_sidebar",
    "kornte.open_settings",
    "kornte.go_home",
    "kornte.toggle_chatter",
)

# Canonical modifier order. The core hotkey service builds keys in this order, so a stored
# combination matches the key that is pressed.
MODIFIERS = ("alt", "control", "shift", "meta")
KEY_PATTERN = re.compile(r"^(?:[a-z0-9]|f(?:[1-9]|1[0-2]))$")

# Combinations that browsers, operating systems or the core interface reserve.
# Ctrl+Shift+F is removed for good (SPEC_PHASE5 SC-3). Ctrl+K belongs to the core palette.
RESERVED_KEYS = frozenset(
    {
        "control+t", "control+w", "control+n", "control+q", "control+r", "control+s",
        "control+p", "control+o", "control+l", "control+h", "control+d", "control+j",
        "control+u", "control+f", "control+g", "control+k", "control+shift+t",
        "control+shift+w", "control+shift+n", "control+shift+q", "control+shift+r",
        "control+shift+i", "control+shift+j", "control+shift+f", "control+shift+delete",
        "alt+f4", "control+f4", "control+f5", "control+f11", "control+f12",
        "alt+left", "alt+right", "alt+home",
    }
    | {f"control+{n}" for n in range(1, 10)}
    | {"f5", "f11", "f12"}
)

CHATTER_MIN_WIDTH = 320
CHATTER_MAX_WIDTH = 720
CHATTER_DENSITY = [("comfortable", "Comfortable"), ("compact", "Compact")]
CHATTER_POSITION = [("side", "Side"), ("bottom", "Bottom"), ("hidden", "Hidden")]


def canonical_keys(keys):
    """Return the canonical form of a key combination, such as 'control+alt+b'.

    Raises UserError when the combination is not allowed. A combination needs one key
    and at least one of control or alt, so it cannot clash with typing.
    """
    if not isinstance(keys, str):
        raise UserError(_("Choose a key combination."))
    parts = [part.strip().lower() for part in keys.split("+") if part.strip()]
    mods = [part for part in parts if part in MODIFIERS]
    others = [part for part in parts if part not in MODIFIERS]
    if len(others) != 1 or len(set(parts)) != len(parts):
        raise UserError(_("Use one key with modifiers, for example Ctrl+Alt+B."))
    key = others[0]
    if not KEY_PATTERN.match(key):
        raise UserError(_("That key cannot be used in a shortcut."))
    if not ({"control", "alt"} & set(mods)):
        raise UserError(_("A shortcut needs Ctrl or Alt."))
    canon = "+".join([m for m in MODIFIERS if m in mods] + [key])
    if canon in RESERVED_KEYS:
        raise UserError(_("%s is reserved by the browser or the system.") % canon.replace("+", " + ").title())
    return canon


class ResUsersSettingsInteraction(models.Model):
    _inherit = "res.users.settings"

    obs_shortcuts = fields.Json(default=list, string="Shortcuts")
    obs_chatter_width = fields.Integer(default=420, string="Chatter Width (px)")
    obs_chatter_density = fields.Selection(CHATTER_DENSITY, default="comfortable", required=True, string="Chatter Density")
    obs_chatter_position = fields.Selection(CHATTER_POSITION, default="side", required=True, string="Chatter Position")
    # Chatter activities stay hidden until the user shows them (decision: keep the existing default).
    obs_chatter_activities = fields.Boolean(default=False, string="Show Chatter Activities")

    @api.constrains("obs_chatter_width")
    def _check_chatter_width(self):
        for settings in self:
            if not CHATTER_MIN_WIDTH <= settings.obs_chatter_width <= CHATTER_MAX_WIDTH:
                raise ValidationError(
                    _("Chatter width must be between %(min)s and %(max)s pixels.",
                      min=CHATTER_MIN_WIDTH, max=CHATTER_MAX_WIDTH)
                )

    # ------------------------------------------------------------------
    # Shortcuts
    # ------------------------------------------------------------------

    def kornte_shortcut_save(self, command, keys):
        """Bind a key combination to a command. Each combination is used by one command only."""
        self._kornte_check_own()
        if command not in SHORTCUT_COMMANDS:
            raise UserError(_("That command cannot have a shortcut."))
        canon = canonical_keys(keys)
        kept = []
        for item in self.obs_shortcuts or []:
            if item.get("command") == command:
                continue
            if item.get("keys") == canon:
                raise UserError(_("%s is already used by another command.") % canon)
            kept.append(item)
        kept.append({"command": command, "keys": canon})
        self._kornte_write({"obs_shortcuts": kept})
        return canon

    def kornte_shortcut_remove(self, command):
        self._kornte_check_own()
        kept = [item for item in self.obs_shortcuts or [] if item.get("command") != command]
        self._kornte_write({"obs_shortcuts": kept})
        return True

    # ------------------------------------------------------------------
    # Command palette access checks. Each command checks access when it runs (CP-3).
    # ------------------------------------------------------------------

    def kornte_palette_check_menu(self, menu_id):
        self._kornte_check_own()
        self._kornte_check_menu(menu_id)
        return True

    def kornte_palette_check_record(self, model, res_id):
        self._kornte_check_own()
        self._kornte_check_record(model, res_id)
        return True
