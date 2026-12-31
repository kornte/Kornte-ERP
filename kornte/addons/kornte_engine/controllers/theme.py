# -*- coding: utf-8 -*-
import json

from kornte.http import Controller, Response, request, route


class KornteThemeController(Controller):
    @route(["/kornte_engine/chatter/config"], type="http", auth="user", methods=["GET"], csrf=False)
    def chatter_config(self, **kwargs):
        env = request.env
        if "kornte.chatter.policy" in env:
            payload = env["kornte.chatter.policy"].sudo().get_effective_config()
        else:
            raw = env["ir.config_parameter"].sudo().get_param("kornte_engine.disable_chatter", "True")
            disabled = str(raw or "").strip().lower() in ("1", "true", "yes", "on")
            payload = {
                "disabled": disabled,
                "enabled_models": [],
                "tracking_models": [],
                "autosub_models": [],
                "activity_models": [],
            }
        return Response(
            json.dumps(payload),
            headers=[
                ("Content-Type", "application/json; charset=utf-8"),
                ("Cache-Control", "no-store"),
            ],
        )
