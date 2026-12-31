# -*- coding: utf-8 -*-
"""Seed the layout catalogue and retire the layouts that are no longer offered."""

from kornte import SUPERUSER_ID, api

#: Retired layout -> the layout the user is moved to. Both retired layouts left the workspace without
#: usable navigation (a second navbar in one case, no applications at all in the other).
RETIRED = {
    "topnav": "classic",
    "minimal": "classic",
}


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    env["kornte.ui.layout"]._seed_catalogue()
    settings = env["res.users.settings"].sudo()
    for retired, replacement in RETIRED.items():
        stale = settings.search([("obs_layout", "=", retired)])
        if stale:
            stale.write({"obs_layout": replacement})
