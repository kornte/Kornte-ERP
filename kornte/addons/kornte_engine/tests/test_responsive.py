# -*- coding: utf-8 -*-
"""Phase 7 responsive checks (RS-1, RS-2).

Each class runs the same tour at one viewport. HttpCase.browser_size sets the emulated
device size (Kornte kornte/tests/common.py, browser_size default 1366x768).
"""
from kornte.tests import HttpCase, tagged


def _run_responsive(test, tour_name):
    """Shared body for each viewport class. Logs in as admin and runs the tour."""
    admin = test.env.ref("base.user_admin")
    admin.password = "admin"
    # Known record for the list-to-form step (the first partner row).
    test.env["res.partner"].create({"name": "Responsive Check Partner", "phone": "+254700000109"})
    test.start_tour("/kornte/action-base.action_partner_form", tour_name, login="admin", timeout=300)


@tagged("post_install", "-at_install")
class TestResponsiveDesktop(HttpCase):
    """1440x900: desktop."""
    browser_size = "1440x900"

    def test_responsive_tour(self):
        _run_responsive(self, "orb_responsive_desktop_tour")


@tagged("post_install", "-at_install")
class TestResponsiveTablet(HttpCase):
    """1024x768: tablet landscape."""
    browser_size = "1024x768"

    def test_responsive_tour(self):
        _run_responsive(self, "orb_responsive_tablet_tour")


@tagged("post_install", "-at_install")
class TestResponsiveMobile(HttpCase):
    """390x844: phone."""
    browser_size = "390x844"

    def test_responsive_tour(self):
        _run_responsive(self, "orb_responsive_mobile_tour")
