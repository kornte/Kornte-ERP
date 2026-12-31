# -*- coding: utf-8 -*-
from datetime import timedelta

from kornte import fields
from kornte.tests import HttpCase, tagged


@tagged("post_install", "-at_install")
class TestDarkMode(HttpCase):
    def setUp(self):
        super().setUp()
        admin = self.env.ref("base.user_admin")
        self.env["res.users.settings"]._find_or_create_for_user(admin).color_scheme = "dark"
        self.partner = self.env["res.partner"].create({"name": "Dark Mode Check", "phone": "+254700000101"})

    def test_dark_mode_form_surfaces(self):
        """Form, dropdown, chatter, user menu and dialogs are dark with readable text."""
        self.start_tour(f"/kornte/res.partner/{self.partner.id}", "orb_dark_form_tour", login="admin", timeout=300)

    def test_dark_mode_views(self):
        """Kanban and list views are dark with readable text."""
        self.start_tour("/kornte/action-contacts.action_contacts", "orb_dark_views_tour", login="admin", timeout=300)

    def test_dark_mode_calendar_and_chart(self):
        """Calendar view and its event popover, and a chart view, are dark with readable text.

        Needs the calendar and fleet apps installed in the test database.
        """
        admin = self.env.ref("base.user_admin")
        now = fields.Datetime.now()
        self.env["calendar.event"].create({
            "name": "Dark mode check event",
            "start": now,
            "stop": now + timedelta(hours=1),
            "user_id": admin.id,
            "partner_ids": [(4, admin.partner_id.id)],
        })
        self.start_tour("/kornte/action-calendar.action_calendar_event", "orb_dark_calendar_tour", login="admin", timeout=300)
        self.start_tour("/kornte/action-fleet.fleet_costs_reporting_action", "orb_dark_chart_tour", login="admin", timeout=300)

    def test_dark_mode_home_styles(self):
        """The launcher and directory home styles use dark cards with readable text, not light panels."""
        settings = self.env["res.users.settings"]._find_or_create_for_user(self.env.ref("base.user_admin"))
        settings.obs_home_style = "launcher"
        self.start_tour("/kornte", "orb_dark_launcher_tour", login="admin", timeout=300)
        settings.obs_home_style = "directory"
        self.start_tour("/kornte", "orb_dark_directory_tour", login="admin", timeout=300)
