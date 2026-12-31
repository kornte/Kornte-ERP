# -*- coding: utf-8 -*-
from kornte import http
from kornte.http import request


class EnterpriseExperienceController(http.Controller):
    @http.route(['/kornte_engine/experience/config'], type='jsonrpc', auth='user', methods=['POST'], csrf=False)
    def experience_config(self):
        params = request.env['ir.config_parameter'].sudo()

        def enabled(key, default=True):
            value = params.get_param(key, '1' if default else '0')
            return str(value).strip().lower() in {'1', 'true', 'yes', 'on'}

        density = params.get_param('kornte_engine.experience.density', 'comfortable')
        if density not in {'comfortable', 'compact'}:
            density = 'comfortable'
        return {
            'focus_mode': enabled('kornte_engine.experience.focus_mode'),
            'keyboard_shortcuts': enabled('kornte_engine.experience.keyboard_shortcuts'),
            'extension_sdk': enabled('kornte_engine.experience.extension_sdk'),
            'workspace_engine': enabled('kornte_engine.experience.workspace_engine'),
            'unified_search': enabled('kornte_engine.experience.unified_search'),
            'notification_center': enabled('kornte_engine.experience.notification_center'),
            'context_actions': enabled('kornte_engine.experience.context_actions'),
            'ai_workspace': enabled('kornte_engine.experience.ai_workspace'),
            'ai_shortcut': enabled('kornte_engine.experience.ai_shortcut'),
            'extension_manager': enabled('kornte_engine.experience.extension_manager'),
            'density': density,
        }
