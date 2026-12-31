# -*- coding: utf-8 -*-
"""Community dark mode trigger.

Kornte Community never asks the browser for ``web.assets_web_dark``: ``ir.http.color_scheme()``
answers "light", and the preference that flips it ships with the paid edition. The browser cookie
``color_scheme`` (set by the user, or by ``static/src/js/dark_scheme.js`` when the operating system
asks for a dark colour scheme) is honoured here instead, so the native dark bundle is served and
every screen of this application — back office, portal and website — is dark.
"""
from kornte import api, models
from kornte.http import request


class IrHttp(models.AbstractModel):
    _inherit = "ir.http"

    @api.model
    def color_scheme(self):
        if request:
            for name in ("color_scheme", "orb_sign_theme"):
                cookie = request.cookies.get(name)
                if cookie in ("light", "dark"):
                    return cookie
            if getattr(request, "env", None) and getattr(request.env, "user", None):
                try:
                    scheme = request.env.user.sudo().res_users_settings_id.color_scheme
                    if scheme in ("light", "dark"):
                        return scheme
                except Exception:
                    pass
            sec_ch = getattr(getattr(request, "httprequest", None), "headers", {}).get("Sec-CH-Prefers-Color-Scheme")
            if sec_ch in ("light", "dark"):
                return sec_ch
        parent_fn = getattr(super(), "color_scheme", None)
        return parent_fn() if callable(parent_fn) else "light"

    @api.model
    def session_info(self):
        info = super().session_info()
        try:
            if "kornte.chatter.policy" in self.env:
                info["kornte_chatter_config"] = self.env["kornte.chatter.policy"].sudo().get_effective_config()
        except Exception:
            info["kornte_chatter_config"] = {
                "disabled": True,
                "enabled_models": [],
                "tracking_models": [],
                "autosub_models": [],
                "activity_models": [],
            }
        return info

    @api.model
    def check_kornte_rpc_entitlement(self, model_name, method_name):
        """Kept for backward compatibility with older integrations.

        Kornte Engine is a free core application and no longer enforces premium
        entitlements.  Licence enforcement, when a customer uses ``kornte_license``,
        happens inside that module.  This helper therefore always allows the call, so
        no engine functionality can ever be blocked by a licensing state.
        """
        return True
