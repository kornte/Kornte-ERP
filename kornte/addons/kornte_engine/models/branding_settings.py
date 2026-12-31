# -*- coding: utf-8 -*-
from kornte import fields, models

class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"
    kornte_disable_chatter = fields.Boolean(string="Disable chatter system-wide", config_parameter="kornte_engine.disable_chatter", default=True, help="Keep chatter, automatic field tracking, and auto-followers OFF by default across all forms. Explicitly opt in individual models via Chatter Policies. Existing messages and activities remain stored.")
    kornte_screen_lock_enabled = fields.Boolean(string="Enable screen lock", config_parameter="kornte_engine.screen_lock_enabled", default=True, help="Show the screen lock in the backend systray and allow users to set or change their local PIN.")
    kornte_screen_lock_timeout = fields.Integer(string="Auto-lock after (seconds)", config_parameter="kornte_engine.screen_lock_timeout", default=0, help="Automatically lock the screen after this many seconds of inactivity. Set to 0 to disable auto-lock.")


