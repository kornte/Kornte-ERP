# -*- coding: utf-8 -*-
# SPDX-License-Identifier: LicenseRef-KPL-1
"""The shared dashboard base is defined once, in ``web``.

This file used to carry a second, full copy of ``kornte.dashboard.base`` taken from the per-app
command-centre template. Because a second definition of an existing model takes over the registry
entry instead of extending it, that copy *replaced* the canonical class in ``web`` — and being an
older revision it was missing ``_cc_kpi_group``. Every dashboard of the suite therefore looked fine
except the ones that group key figures, e.g. ``hr.attendance.overview``:

    'hr.attendance.overview' object has no attribute '_cc_kpi_group'

The copy is gone. The canonical implementation lives in ``web/models/kornte_dashboard_base.py`` and
this model only extends it, so there is exactly one authoritative implementation of the dashboard
contract (helpers, permission pruning, currency handling, error handling).

Additions that genuinely belong to the engine can be put here as methods of this extension; nothing
that already exists in ``web`` should be re-implemented.
"""
from kornte import models


class KornteDashboardBase(models.AbstractModel):
    _name = "kornte.dashboard.base"
    _inherit = ["kornte.dashboard.base"]
    _description = "Kornte Framework Dashboard Base (engine extension)"
