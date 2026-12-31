# -*- coding: utf-8 -*-
"""Dashboard widgets (Phase 6, DB-1 to DB-5).

Widgets are a registry: each key has one builder method here and one renderer in
``static/src/webclient/dashboard``. Every builder reads through the ORM as the current user, so a
widget shows only what that user can already read (DB-2). A widget the user cannot read shows a
clear "no access" state, not a hidden panel (DB-3, hiding is not access control).

A user's own choice is stored on their settings (DB-4). A user with no choice gets the company
default (DB-5), which is the published default if one exists, otherwise ``DEFAULT_WIDGETS``.
"""
from datetime import timedelta

from kornte import _, api, fields, models
from kornte.exceptions import ValidationError

# (key, label). The label is shown in the customise panel and on the widget card.
WIDGETS = (
    ("recent_records", "Recent records"),
    ("pinned_records", "Pinned records"),
    ("favourite_menus", "Favourite menus"),
    ("my_activities", "My activities"),
    ("new_partners", "New contacts (last 7 days)"),
    ("config_changes", "Configuration changes"),
)
WIDGET_KEYS = tuple(key for key, _label in WIDGETS)
WIDGET_LABELS = dict(WIDGETS)
DEFAULT_WIDGETS = ("recent_records", "my_activities", "new_partners")
MAX_USER_WIDGETS = len(WIDGET_KEYS)
NO_ACCESS = "no_access"
OK = "ok"


class KornteProUserSettingsDashboard(models.Model):
    _inherit = "res.users.settings"

    obs_dashboard_widgets = fields.Json(default=list, string="Dashboard Widgets")

    # --- company default and layout ------------------------------------------

    @api.model
    def _kornte_admin_published_payload(self):
        import json
        raw = self.env["ir.config_parameter"].sudo().get_param("kornte_admin.published_config")
        if not raw:
            return {"policies": [], "dashboard_widgets": []}
        try:
            data = json.loads(raw)
        except (TypeError, ValueError):
            return {"policies": [], "dashboard_widgets": []}
        return {"policies": data.get("policies", []), "dashboard_widgets": data.get("dashboard_widgets", [])}

    @api.model
    def _kornte_company_dashboard_default(self, published=None):
        if published is None:
            published = self._kornte_admin_published_payload()
        keys = [key for key in published["dashboard_widgets"] if key in WIDGET_KEYS]
        return keys or list(DEFAULT_WIDGETS)

    def _kornte_dashboard_layout(self, company_default=None):
        self.ensure_one()
        keys = []
        for key in self.obs_dashboard_widgets or []:
            if key in WIDGET_KEYS and key not in keys:
                keys.append(key)
        if keys:
            return keys
        return list(company_default) if company_default else self._kornte_company_dashboard_default()

    # --- widget builders ------------------------------------------------------
    # Each returns {"state": "ok" | "no_access", "items": [...]}. Items are plain dicts for the browser.

    def _kornte_widget_recent_records(self):
        return {"state": OK, "items": self._kornte_live_records(self.obs_recent_records)[:8]}

    def _kornte_widget_pinned_records(self):
        return {"state": OK, "items": self._kornte_live_records(self.obs_pinned_records)[:8]}

    def _kornte_widget_favourite_menus(self):
        menus = self.env["ir.ui.menu"].browse([int(m) for m in (self.obs_favourite_menu_ids or [])]).exists()
        items = [{"id": menu.id, "name": menu.name} for menu in menus if self._kornte_menu_visible(menu.id)]
        return {"state": OK, "items": items[:8]}

    def _kornte_widget_my_activities(self):
        activities = self.env["mail.activity"]
        if not activities.has_access("read"):
            return {"state": NO_ACCESS, "items": []}
        today = fields.Date.context_today(self)
        mine = [("user_id", "=", self.env.user.id)]
        items = [
            {"label": _("Overdue"), "value": activities.search_count(mine + [("date_deadline", "<", today)])},
            {"label": _("Due today"), "value": activities.search_count(mine + [("date_deadline", "=", today)])},
            {"label": _("Planned later"), "value": activities.search_count(mine + [("date_deadline", ">", today)])},
        ]
        return {"state": OK, "items": items}

    def _kornte_widget_new_partners(self):
        partners = self.env["res.partner"]
        if not partners.has_access("read"):
            return {"state": NO_ACCESS, "items": []}
        since = fields.Datetime.now() - timedelta(days=7)
        domain = [("create_date", ">=", since)]
        recent = partners.search(domain, order="create_date desc, id desc", limit=5)
        return {"state": OK, "items": [
            {"label": _("Created in the last 7 days"), "value": partners.search_count(domain)},
        ] + [{"label": partner.display_name, "model": "res.partner", "res_id": partner.id} for partner in recent]}

    def _kornte_widget_config_changes(self):
        # Configuration history is an administrator-only dashboard widget. Check the
        # group explicitly, then use sudo for the read so ACL changes in dependent apps
        # cannot hide the audit trail from an authorised system administrator.
        if not self.env.user.has_group("base.group_system"):
            return {"state": NO_ACCESS, "items": []}
        if "kornte_admin.config.audit" not in self.env:
            return {"state": NO_ACCESS, "items": []}
        audit = self.env["kornte_admin.config.audit"].sudo()
        items = [
            {"label": "%s: %s" % (row.action.capitalize(), row.user_id.name or ""), "value": row.version_no or None,
             "when": fields.Datetime.to_string(row.date)}
            for row in audit.search([], limit=5)
        ]
        return {"state": OK, "items": items}

    def _kornte_widget_states(self, keys):
        states = []
        for key in keys:
            builder = getattr(self, "_kornte_widget_%s" % key)
            result = builder()
            states.append({"key": key, "label": WIDGET_LABELS[key], "state": result["state"], "items": result["items"]})
        return states

    # --- browser API ----------------------------------------------------------

    def kornte_dashboard_data(self):
        self._kornte_check_own()
        layout = self._kornte_dashboard_layout()
        return {
            "widgets": self._kornte_widget_states(layout),
            "available": [{"key": key, "label": label} for key, label in WIDGETS],
            "selected": layout,
            "is_default": not bool(self.obs_dashboard_widgets),
        }

    def kornte_dashboard_save(self, keys):
        self._kornte_check_own()
        if not isinstance(keys, list) or any(not isinstance(key, str) for key in keys):
            raise ValidationError(_("Choose dashboard widgets from the list."))
        if len(set(keys)) != len(keys) or any(key not in WIDGET_KEYS for key in keys):
            raise ValidationError(_("Choose each dashboard widget once, from the list."))
        if len(keys) > MAX_USER_WIDGETS:
            raise ValidationError(_("Too many widgets."))
        self._kornte_write({"obs_dashboard_widgets": list(keys)})
        return self.kornte_dashboard_data()

    def kornte_dashboard_reset(self):
        self._kornte_check_own()
        self._kornte_write({"obs_dashboard_widgets": []})
        return self.kornte_dashboard_data()

