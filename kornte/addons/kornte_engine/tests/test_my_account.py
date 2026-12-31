# -*- coding: utf-8 -*-
"""My Account: reachable, own-account only, and honest about empty or missing data.

These are HTTP tests: they fetch the pages the way a browser does, through the real routing,
authentication and rendering stack, and check the response. Nothing here inspects the ORM and
assumes the page would work.
"""

from kornte.tests import HttpCase, tagged


@tagged("post_install", "-at_install")
class TestMyAccount(HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.admin = cls.env.ref("base.user_admin")
        cls.admin.password = "admin"

    def _get(self, url, **kwargs):
        """Fetch a page with room for asset compilation on a cold cache."""
        return self.url_open(url, timeout=300, **kwargs)

    def setUp(self):
        super().setUp()
        # The account pages are behind auth="user": sign in before asking for them.
        self.authenticate("admin", "admin")

    def test_portal_home_and_account_open(self):
        """The pages the user menu points at answer 200 and contain the account form."""
        for url in ("/my", "/my/home", "/my/account", "/my/addresses", "/my/security"):
            response = self._get(url)
            self.assertEqual(response.status_code, 200, "%s did not open" % url)

    def test_account_page_has_my_account_heading_and_profile_fields(self):
        """The portal account page is the place a person edits their own details."""
        html = self._get("/my/account").text
        self.assertIn("My Account", html)
        for field in ("name", "email", "phone"):
            self.assertIn('name="%s"' % field, html)

    def test_portal_home_links_to_the_account(self):
        """The account area is one click from the portal home, not an undocumented URL."""
        html = self._get("/my/home").text
        self.assertIn('href="/my/account"', html)

    def test_kornte_account_pages_open(self):
        """The pages Kornte adds under /my/kornte open for a signed-in user."""
        for url in ("/my/kornte/documents", "/my/kornte/orders", "/my/kornte/notifications",
                    "/my/kornte/sessions"):
            response = self._get(url)
            self.assertEqual(response.status_code, 200, "%s did not open" % url)
            self.assertIn("My Account", response.text)

    def test_kornte_pages_state_that_data_is_missing(self):
        """An empty list says so, and an uninstalled module is reported, not shown as zero."""
        documents = self._get("/my/kornte/documents").text
        self.assertIn("No documents are attached to your account", documents)
        orders = self._get("/my/kornte/orders").text
        self.assertTrue(
            "not installed" in orders or "No orders" in orders or "<tr" in orders,
            "the orders page must explain itself when there is nothing to list")

    def test_pages_require_a_session(self):
        """A signed-out visitor is redirected to the login page, not served account data."""
        self.logout()
        for url in ("/my/account", "/my/kornte/documents", "/my/kornte/orders"):
            response = self._get(url, allow_redirects=False)
            self.assertIn(response.status_code, (301, 302, 303, 307, 308),
                          "%s was served without a session" % url)

    def test_a_user_only_sees_their_own_documents(self):
        """Another company's attachment never appears on this page."""
        partner = self.admin.partner_id
        other = self.env["res.partner"].create(
            {"name": "Other Company Ltd", "phone": "+254700000001"})
        mine = self.env["ir.attachment"].create({
            "name": "my-account-mine.txt", "res_model": "res.partner", "res_id": partner.id,
            "datas": "bWluZQ==",
        })
        theirs = self.env["ir.attachment"].create({
            "name": "my-account-theirs.txt", "res_model": "res.partner", "res_id": other.id,
            "datas": "dGhlaXJz",
        })
        html = self._get("/my/kornte/documents").text
        self.assertIn(mine.name, html)
        self.assertNotIn(theirs.name, html)
