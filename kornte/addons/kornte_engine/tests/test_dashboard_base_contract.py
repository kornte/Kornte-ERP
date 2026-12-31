# -*- coding: utf-8 -*-
"""Guard the single-implementation contract of ``kornte.dashboard.base``.

Regression: ``kornte_engine`` shipped a full copy of the dashboard base which, being a second
definition of the same model, replaced the canonical class from ``web`` instead of extending it. The
copy was an older revision without ``_cc_kpi_group``, so ``hr.attendance.overview`` failed with
``object has no attribute '_cc_kpi_group'`` while every other dashboard kept working.
"""
from kornte.tests import tagged

from kornte.tests import common

# The helper set every dashboard needs; if a second definition ever takes the registry entry over
# again, one of these disappears and these tests fail before a user sees a traceback.
REQUIRED_HELPERS = (
    "_cc_kpi",
    "_cc_kpi_group",
    "_cc_link",
    "_cc_button",
    "_cc_filter",
    "_cc_panel",
    "_cc_row",
    "_cc_bar",
    "_cc_dataset",
    "_cc_col",
    "_cc_metric",
    "_cc_alert",
    "_cc_progress",
    "_cc_pct",
    "_cc_dt",
    "_cc_and",
    "_cc_act_model",
    "_cc_act_record",
    "_cc_act_xmlid",
    "_cc_act_url",
    "_cc_prune_inaccessible",
    "_cc_require_dashboard_access",
    "_cc_build",
)


@tagged("post_install", "-at_install", "kornte_engine")
class TestDashboardBaseContract(common.TransactionCase):

    def test_base_provides_the_whole_helper_set(self):
        base = self.env["kornte.dashboard.base"]
        missing = [name for name in REQUIRED_HELPERS if not hasattr(base, name)]
        self.assertFalse(missing, "kornte.dashboard.base is missing helpers: %s" % missing)

    def test_canonical_implementation_comes_from_web(self):
        base_class = self.env["kornte.dashboard.base"].__class__
        modules = [klass.__module__ for klass in base_class.__mro__]
        self.assertTrue(
            any(module.startswith("kornte.addons.web.") for module in modules),
            "The canonical dashboard base from web is not in the MRO: %s" % modules,
        )

    def test_every_dashboard_model_inherits_a_complete_base(self):
        dashboard_models = [
            model_name for model_name in self.env.registry
            if self.env.registry[model_name]._auto
            and "kornte.dashboard.base" in (getattr(self.env[model_name].__class__, "_inherit", []) or [])
        ]
        if not dashboard_models:
            # _inherit is not kept on the registry class; fall back to the AbstractModel check.
            dashboard_models = [
                model_name for model_name in self.env.registry
                if "kornte.dashboard.base" in self.env[model_name]._inherits or False
            ]
        for model_name in dashboard_models:
            model = self.env[model_name]
            missing = [name for name in REQUIRED_HELPERS if not hasattr(model, name)]
            self.assertFalse(missing, "%s is missing dashboard helpers: %s" % (model_name, missing))

    def test_spec_shape_of_a_real_dashboard(self):
        model = self.env["kornte.calendar.overview"]
        spec = model.kornte_dashboard({})
        self.assertIn("header", spec)
        self.assertIn("sections", spec)
        self.assertIn("currency", spec)
        self.assertTrue(isinstance(spec["sections"], list))
