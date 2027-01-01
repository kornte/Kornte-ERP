# -*- coding: utf-8 -*-
# SPDX-License-Identifier: LicenseRef-KPL-1
"""Internal activation control - absorbed from the retired
``kornte_internal_activator`` addon.

The module itself no longer exists; its models, security, views and behaviour
now live in ``kornte_license``, which is the single authoritative licensing
module. Config-parameter keys are preserved verbatim so that databases that
were activated by the old addon stay activated.
"""

from kornte import api, models

from .internal_activator import PARAM_ENABLED, is_internal_activation_enabled


class KornteLocalLicenseInternalActivation(models.Model):
    """Keeps the internal-activation override travelling with the license model."""

    _inherit = "kornte.local.license"

    @api.model
    def _is_internal_activator_active(self):
        return is_internal_activation_enabled(self.env)

    @api.model
    def _is_marketplace_present(self):
        if "kornte.license.installation" in self.env:
            return True
        if "ir.module.module" in self.env:
            return bool(self.env["ir.module.module"].sudo().search_count([
                ("name", "=", "kornte_marketplace"),
                ("state", "=", "installed"),
            ]))
        return False

    @api.model
    def _is_main_licensing_platform(self):
        if self._is_internal_activator_active():
            return True
        if hasattr(super(), "_is_main_licensing_platform"):
            return super()._is_main_licensing_platform()
        return False

    def _compute_display_status(self):
        if hasattr(super(), "_compute_display_status"):
            super()._compute_display_status()
        if self._is_internal_activator_active() and not self._is_marketplace_present():
            for rec in self:
                if "display_status" in rec._fields:
                    rec.display_status = "active"
                if "display_status_label" in rec._fields:
                    rec.display_status_label = "Active (Internal Full Activation)"
                if "display_status_next_step" in rec._fields:
                    rec.display_status_next_step = (
                        "Activated by the internal activation control in kornte_license. "
                        "All KPL-1 apps, seats, ESS seats, crons and RPC endpoints are active."
                    )

    @api.model
    def _seat_policy(self):
        policy = super()._seat_policy() if hasattr(super(), "_seat_policy") else {}
        if self._is_internal_activator_active() and not self._is_marketplace_present():
            return {
                **(policy if isinstance(policy, dict) else {}),
                "status": "Internal Full Activation (unlimited internal seats)",
                "capacity": -1,
                "blocked": False,
                "edition": "internal_full_activation",
                "unlimited": True,
            }
        return policy

    @api.model
    def _ess_seat_policy(self):
        if hasattr(super(), "_ess_seat_policy"):
            policy = super()._ess_seat_policy()
        else:
            policy = {
                "status": "ESS seat policy not available",
                "capacity": -1,
                "blocked": False,
                "tier": "not_applicable",
                "unlimited": True,
            }
        if self._is_internal_activator_active() and not self._is_marketplace_present():
            return {
                **(policy if isinstance(policy, dict) else {}),
                "status": "Internal Full Activation (unlimited ESS seats)",
                "capacity": -1,
                "blocked": False,
                "tier": "unlimited",
                "unlimited": True,
            }
        return policy
