# -*- coding: utf-8 -*-
"""Session payload: the interface preferences the web client needs, and nothing else."""

from kornte import models


class IrHttp(models.AbstractModel):
    _inherit = "ir.http"

    def session_info(self):
        info = super().session_info()
        settings = self.env["res.users.settings"]._find_or_create_for_user(self.env.user)
        layouts = self.env["kornte.ui.layout"]._selectable()
        # A user still carrying a retired layout is resolved to the default instead of being left
        # with a class that no longer has a stylesheet.
        layout = settings.obs_layout or "classic"
        if layout not in layouts.mapped("code"):
            layout = "classic"
            settings.sudo().write({"obs_layout": layout})
        info["kornte"] = {
            "layout": layout,
            "layouts": self.env["kornte.ui.layout"]._selectable_payload(),
            "density": settings.obs_density,
            "radius": settings.obs_radius,
            "home_style": settings.obs_home_style,
            "colour_scheme": settings.color_scheme,
            "app_icon_style": settings.obs_app_icon_style,
        }
        return info
