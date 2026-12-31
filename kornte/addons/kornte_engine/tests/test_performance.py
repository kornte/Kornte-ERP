# -*- coding: utf-8 -*-
"""Phase 7 performance records (PF-2).

These tests run the perf tours. Each tour logs one KORNTE_PERF line to the run log, and
scripts/perf_report.py turns those lines into docs/PERF_PHASE7.md. The tests only prove that
the measurement runs; they do not set a time budget, because timings depend on the host.
"""
from kornte.tests import HttpCase, tagged


@tagged("post_install", "-at_install")
class TestPerformanceRecords(HttpCase):
    browser_size = "1440x900"

    def setUp(self):
        super().setUp()
        admin = self.env.ref("base.user_admin")
        admin.password = "admin"
        self.env["res.partner"].create({"name": "Perf Check Partner", "phone": "+254700000108"})

    def test_perf_home(self):
        self.start_tour("/kornte", "orb_perf_home_tour", login="admin", timeout=300)

    def test_perf_list_and_form(self):
        self.start_tour(
            "/kornte/action-base.action_partner_form", "orb_perf_form_tour", login="admin", timeout=300
        )
