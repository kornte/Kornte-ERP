from kornte.tests import HttpCase, tagged


@tagged("post_install", "-at_install")
class TestLayoutUi(HttpCase):
    """Browser tours for the workspace layouts.

    They open the Contacts app by name, so ``contacts`` must be installed on the database under test
    (it is part of the standard platform). The rendering, persistence and catalogue behaviour that
    does not need a browser is covered without that dependency in ``test_ui_layout``.

    Running them needs ``websocket-client`` in the Python environment and a Chrome binary; without
    both, Odoo skips every tour and the suite looks greener than it is.
    """

    def test_layout_switch_on_home(self):
        """Gear -> pick a layout -> save -> reload -> the page shows that layout."""
        admin = self.env.ref("base.user_admin")
        admin.password = "admin"
        self.start_tour("/kornte", "orb_layout_switch_tour", login="admin", timeout=300)
        settings = self.env["res.users.settings"]._find_or_create_for_user(admin)
        settings.invalidate_recordset()
        self.assertEqual(settings.obs_layout, "classic")

    def test_wide_layout_on_list(self):
        """Wide Workspace removes the content max-width on a list view."""
        admin = self.env.ref("base.user_admin")
        admin.password = "admin"
        settings = self.env["res.users.settings"]._find_or_create_for_user(admin)
        settings.obs_layout = "wide"
        self.start_tour(
            "/kornte/action-base.action_partner_form", "orb_wide_tour", login="admin", timeout=300
        )

    def test_home_styles_tour(self):
        """Settings > Home screen: each style is applied on the home screen and the search works."""
        admin = self.env.ref("base.user_admin")
        admin.password = "admin"
        self.start_tour("/kornte", "orb_home_styles_tour", login="admin", timeout=300)
        settings = self.env["res.users.settings"]._find_or_create_for_user(admin)
        settings.invalidate_recordset()
        self.assertEqual(settings.obs_home_style, "grid")

    def test_layout_and_home_choices_are_implemented(self):
        """Only implemented layouts and home styles are offered: the server choices match the client lists."""
        fields = self.env["res.users.settings"]._fields
        layouts = [value for value, _label in fields["obs_layout"].selection]
        homes = [value for value, _label in fields["obs_home_style"].selection]
        # Every catalogue code must be storable; the two retired codes stay in the column's
        # vocabulary so old rows keep loading, but they are never offered (see test_ui_layout).
        self.assertEqual(
            sorted(layouts),
            sorted(["classic", "compact", "sidebar", "dual", "floating", "wide", "executive",
                    "enterprise_sidebar", "advanced_workspace", "minimal", "topnav"]),
        )
        self.assertEqual(homes, ["grid", "tiles", "launcher", "directory"])

    def _login_admin(self):
        admin = self.env.ref("base.user_admin")
        admin.password = "admin"
        return admin

    def test_sidebar_layout_tour(self):
        """Modern Sidebar: A-Z apps, navigation, no overlap with content, collapse and expand."""
        self._login_admin()
        self.start_tour("/kornte", "orb_sidebar_tour", login="admin", timeout=300)

    def test_layout_catalogue_tour(self):
        """The layouts added to the catalogue render their shell and can be selected from the UI."""
        self._login_admin()
        self.start_tour("/kornte", "orb_layout_catalogue_tour", login="admin", timeout=300)

    def test_dual_layout_tour(self):
        """Dual Sidebar: rail apps A-Z, app click fills the panel, page does not sit under the panel."""
        self._login_admin()
        self.start_tour("/kornte", "orb_dual_tour", login="admin", timeout=300)

    def test_floating_layout_tour(self):
        """Floating Navigation: overlay opens, closes after a page is chosen or on Escape, page does not move."""
        self._login_admin()
        self.start_tour("/kornte", "orb_floating_tour", login="admin", timeout=300)

    def test_typography_tour(self):
        """Typography presets change the body font size, and standard resets it."""
        self._login_admin()
        self.start_tour("/kornte", "orb_typography_tour", login="admin", timeout=300)
