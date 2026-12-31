# -*- coding: utf-8 -*-
"""Personal workspace data on res.users.settings (Phase 4).

Profiles, favourites, pins, recents and the landing page are stored here, not in the browser.
Direct writes to these fields are refused. Only the methods below write them, and each one
validates its input on the server. Profiles hold appearance keys only and never grant access.
"""
import uuid

from kornte import _, api, fields, models
from kornte.exceptions import AccessError, UserError

from .presets import COMPANY_DEFAULT

WORKSPACE_VERSION = 1
MAX_PROFILES = 10
MAX_PROFILE_NAME = 40
MAX_FAVOURITES = 20
MAX_PINS = 20
MAX_RECENTS = 10

# Look settings: the keys an administrator can lock (Settings > Look and Feel).
PERSONAL_LOOK_KEYS = (
    "obs_layout",
    "obs_nav_style",
    "obs_typography",
    "obs_type_family",
    "obs_text_size",
    "obs_line_height",
    "obs_letter_spacing",
    "obs_figures",
    "obs_theme_preset",
    "obs_density",
    "obs_radius",
    "obs_app_icon_style",
    "obs_home_style",
)

# Appearance keys a profile may hold. Anything else is rejected.
PROFILE_KEYS = PERSONAL_LOOK_KEYS + ("obs_sidebar_collapsed",)

# Writes to these keys are refused for non-administrators while the look is locked.
# Favourites, pins and recents are personal navigation and stay writable.
LOCK_WRITE_KEYS = PERSONAL_LOOK_KEYS + ("obs_profiles", "obs_active_profile", "obs_landing_menu_id")
LOCK_PARAMETER = "kornte_engine.personalisation_locked"

WORKSPACE_FIELDS = (
    "obs_workspace_version",
    "obs_profiles",
    "obs_active_profile",
    "obs_favourite_menu_ids",
    "obs_pinned_records",
    "obs_recent_records",
    "obs_landing_menu_id",
    "obs_shortcuts",
    "obs_dashboard_widgets",
)


class ResUsersSettingsWorkspace(models.Model):
    _inherit = "res.users.settings"

    obs_workspace_version = fields.Integer(default=WORKSPACE_VERSION, string="Workspace Version")
    obs_profiles = fields.Json(default=list, string="Look Profiles")
    obs_active_profile = fields.Char(string="Active Look Profile")
    obs_favourite_menu_ids = fields.Json(default=list, string="Favourite Menus")
    obs_pinned_records = fields.Json(default=list, string="Pinned Records")
    obs_recent_records = fields.Json(default=list, string="Recent Records")
    obs_landing_menu_id = fields.Integer(string="Landing Menu")
    # Plain preference, not workspace data: written through the normal settings path.
    obs_sidebar_collapsed = fields.Boolean(default=False, string="Sidebar Collapsed")

    # ------------------------------------------------------------------
    # Write guard: workspace fields are written only by the methods below.
    # ------------------------------------------------------------------

    @api.model
    def _is_non_default_workspace_payload(self, vals):
        defaults = {
            "obs_workspace_version": WORKSPACE_VERSION,
            "obs_profiles": [],
            "obs_active_profile": False,
            "obs_favourite_menu_ids": [],
            "obs_pinned_records": [],
            "obs_recent_records": [],
            "obs_landing_menu_id": 0,
            "obs_shortcuts": [],
            "obs_dashboard_widgets": [],
        }
        for key in WORKSPACE_FIELDS:
            if key not in vals:
                continue
            val = vals[key]
            expected = defaults.get(key)
            if val in (False, None, [], 0, "") and expected in (False, [], 0):
                continue
            if val != expected:
                return True
        return False

    @api.model_create_multi
    def create(self, vals_list):
        if any(self._is_non_default_workspace_payload(vals) for vals in vals_list) and not self.env.context.get(
            "kornte_workspace_api"
        ):
            raise UserError(_("Workspace data can only be changed through the workspace settings."))
        return super().create(vals_list)

    def write(self, vals):
        if any(key in vals for key in WORKSPACE_FIELDS) and not self.env.context.get("kornte_workspace_api"):
            raise UserError(_("Workspace data can only be changed through the workspace settings."))
        if any(key in vals for key in LOCK_WRITE_KEYS) and self._kornte_personalisation_locked():
            raise UserError(_("Your organisation has locked personal look settings. Ask an administrator to change them."))
        return super().write(vals)

    # ------------------------------------------------------------------
    # Administrator policy (mandatory organisational settings)
    # ------------------------------------------------------------------

    @api.model
    def _kornte_personalisation_locked(self):
        """True when the company locks look settings and the current user is not an administrator."""
        value = self.env["ir.config_parameter"].sudo().get_param(LOCK_PARAMETER, "False")
        if str(value).strip().lower() not in ("1", "true", "yes", "on"):
            return False
        return not self.env.user.has_group("base.group_system")

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _kornte_check_own(self):
        self.ensure_one()
        if self.user_id != self.env.user:
            raise UserError(_("You can only change your own workspace."))

    def _kornte_write(self, vals):
        return self.with_context(kornte_workspace_api=True).write(vals)

    def _kornte_menu_visible(self, menu_id):
        """True if the current user sees this menu.

        ir.ui.menu.search() does not apply group visibility. The menu loader uses
        _visible_menu_ids(), so this check does the same.
        """
        return bool(menu_id) and menu_id in self.env["ir.ui.menu"]._visible_menu_ids()

    def _kornte_check_menu(self, menu_id):
        """A menu is accepted only if the current user can see it."""
        if not menu_id:
            raise UserError(_("Choose a menu."))
        if not self._kornte_menu_visible(menu_id):
            raise UserError(_("That menu is not available to you."))

    def _kornte_check_record(self, model, res_id):
        """A record is accepted only if the current user can read it."""
        if not model or not res_id or model not in self.env:
            raise UserError(_("That record cannot be used."))
        record = self.env[model].browse(int(res_id))
        if not record.exists():
            raise UserError(_("That record no longer exists."))
        record.check_access("read")
        return record

    def _kornte_validate_profile_data(self, data):
        if not isinstance(data, dict):
            raise UserError(_("A profile must hold a set of appearance values."))
        unknown = set(data) - set(PROFILE_KEYS)
        if unknown:
            raise UserError(_("Profiles can only hold appearance settings. Rejected: %s") % ", ".join(sorted(unknown)))
        clean = {}
        for key in PROFILE_KEYS:
            if key not in data:
                continue
            value = data[key]
            if key == "obs_sidebar_collapsed":
                if not isinstance(value, bool):
                    raise UserError(_("Invalid value for %s.") % key)
                clean[key] = value
                continue
            selection = self._fields[key].selection
            if callable(selection):
                selection = selection(self)
            allowed = {choice for choice, _label in selection}
            if value not in allowed:
                raise UserError(_("Invalid value for %s.") % key)
            clean[key] = value
        return clean

    def _kornte_clean_name(self, name):
        name = (name or "").strip()
        if not name or len(name) > MAX_PROFILE_NAME:
            raise UserError(_("A profile name must be between 1 and %d characters.") % MAX_PROFILE_NAME)
        return name

    def _kornte_profiles(self):
        return list(self.obs_profiles or [])

    def _kornte_find_profile(self, profile_id):
        for profile in self._kornte_profiles():
            if profile["id"] == profile_id:
                return profile
        raise UserError(_("That profile does not exist."))

    def _kornte_appearance_snapshot(self):
        return {key: self[key] for key in PROFILE_KEYS}

    def _kornte_live_records(self, entries):
        """Pinned or recent entries that the user can still read, with names read from the server (FV-5)."""
        live = []
        for entry in entries or []:
            model, res_id = entry.get("model"), entry.get("res_id")
            if not model or not res_id or model not in self.env:
                continue
            record = self.env[model].browse(int(res_id)).exists()
            if not record:
                continue
            try:
                record.check_access("read")
            except AccessError:
                continue
            live.append({"model": model, "res_id": record.id, "name": record.display_name})
        return live

    def kornte_workspace_data(self):
        """Everything the workspace UI shows, filtered and refreshed on the server (FV-5)."""
        self._kornte_check_own()
        menus = self.env["ir.ui.menu"].browse([int(m) for m in (self.obs_favourite_menu_ids or [])]).exists()
        favourites = [{"id": m.id, "name": m.name} for m in menus if self._kornte_menu_visible(m.id)]
        return {
            "locked": self._kornte_personalisation_locked(),
            "profiles": self._kornte_profiles(),
            "active_profile": self.obs_active_profile or False,
            "favourites": favourites,
            "pins": self._kornte_live_records(self.obs_pinned_records),
            "recents": self._kornte_live_records(self.obs_recent_records),
            "landing": self.kornte_workspace_landing_menu(),
            "shortcuts": list(self.obs_shortcuts or []),
        }

    # ------------------------------------------------------------------
    # Profiles
    # ------------------------------------------------------------------

    def kornte_workspace_save_profile(self, name):
        """Save the current look as a new profile. Returns the new profile id."""
        self._kornte_check_own()
        profiles = self._kornte_profiles()
        if len(profiles) >= MAX_PROFILES:
            raise UserError(_("You can keep at most %d profiles.") % MAX_PROFILES)
        profile = {
            "id": uuid.uuid4().hex[:12],
            "name": self._kornte_clean_name(name),
            "data": self._kornte_validate_profile_data(self._kornte_appearance_snapshot()),
        }
        self._kornte_write({"obs_profiles": profiles + [profile]})
        return profile["id"]

    def kornte_workspace_rename_profile(self, profile_id, name):
        self._kornte_check_own()
        self._kornte_find_profile(profile_id)
        new_name = self._kornte_clean_name(name)
        profiles = [dict(p, name=new_name) if p["id"] == profile_id else p for p in self._kornte_profiles()]
        self._kornte_write({"obs_profiles": profiles})

    def kornte_workspace_duplicate_profile(self, profile_id):
        self._kornte_check_own()
        source = self._kornte_find_profile(profile_id)
        profiles = self._kornte_profiles()
        if len(profiles) >= MAX_PROFILES:
            raise UserError(_("You can keep at most %d profiles.") % MAX_PROFILES)
        copy_name = (source["name"] + " (copy)")[:MAX_PROFILE_NAME]
        new_profile = {"id": uuid.uuid4().hex[:12], "name": copy_name, "data": dict(source["data"])}
        self._kornte_write({"obs_profiles": profiles + [new_profile]})
        return new_profile["id"]

    def kornte_workspace_delete_profile(self, profile_id):
        self._kornte_check_own()
        self._kornte_find_profile(profile_id)
        vals = {"obs_profiles": [p for p in self._kornte_profiles() if p["id"] != profile_id]}
        if self.obs_active_profile == profile_id:
            vals["obs_active_profile"] = False
        self._kornte_write(vals)

    def kornte_workspace_switch_profile(self, profile_id):
        """Apply a profile's appearance values and make it the active profile."""
        self._kornte_check_own()
        profile = self._kornte_find_profile(profile_id)
        data = self._kornte_validate_profile_data(profile["data"])
        self.write(data)  # Appearance fields are not workspace fields, so the normal path is correct.
        self._kornte_write({"obs_active_profile": profile_id})

    def kornte_workspace_reset(self):
        """Return the look to the company default and clear the active profile."""
        self._kornte_check_own()
        defaults = self.default_get(list(PROFILE_KEYS))
        defaults.update({"obs_typography": COMPANY_DEFAULT, "obs_theme_preset": COMPANY_DEFAULT})
        self.write({key: defaults[key] for key in PROFILE_KEYS if key in defaults})
        self._kornte_write({"obs_active_profile": False})

    # ------------------------------------------------------------------
    # Favourites, pins, recents, landing page
    # ------------------------------------------------------------------

    def kornte_workspace_toggle_favourite(self, menu_id):
        self._kornte_check_own()
        self._kornte_check_menu(menu_id)
        favourites = list(self.obs_favourite_menu_ids or [])
        if menu_id in favourites:
            favourites.remove(menu_id)
        else:
            if len(favourites) >= MAX_FAVOURITES:
                raise UserError(_("You can keep at most %d favourites.") % MAX_FAVOURITES)
            favourites.append(menu_id)
        self._kornte_write({"obs_favourite_menu_ids": favourites})
        return menu_id in favourites

    def kornte_workspace_toggle_pin(self, model, res_id):
        self._kornte_check_own()
        record = self._kornte_check_record(model, res_id)
        pins = list(self.obs_pinned_records or [])
        entry = {"model": model, "res_id": record.id, "name": record.display_name}
        if any(p["model"] == model and p["res_id"] == record.id for p in pins):
            pins = [p for p in pins if not (p["model"] == model and p["res_id"] == record.id)]
            pinned = False
        else:
            if len(pins) >= MAX_PINS:
                raise UserError(_("You can keep at most %d pinned records.") % MAX_PINS)
            pins.append(entry)
            pinned = True
        self._kornte_write({"obs_pinned_records": pins})
        return pinned

    def kornte_workspace_record_recent(self, model, res_id):
        """Record that the user opened a record. The newest entry comes first, with no duplicates."""
        self._kornte_check_own()
        record = self._kornte_check_record(model, res_id)
        entry = {"model": model, "res_id": record.id, "name": record.display_name}
        others = [
            r for r in (self.obs_recent_records or []) if not (r["model"] == model and r["res_id"] == record.id)
        ]
        self._kornte_write({"obs_recent_records": ([entry] + others)[:MAX_RECENTS]})

    def kornte_workspace_set_landing(self, menu_id):
        """Set the landing menu. False clears it."""
        self._kornte_check_own()
        if not menu_id:
            self._kornte_write({"obs_landing_menu_id": False})
            return
        self._kornte_check_menu(menu_id)
        self._kornte_write({"obs_landing_menu_id": menu_id})

    def kornte_workspace_landing_menu(self):
        """The landing menu if the user can still see it, otherwise False (LP-2)."""
        self._kornte_check_own()
        menu_id = self.obs_landing_menu_id
        return menu_id if self._kornte_menu_visible(menu_id) else False
