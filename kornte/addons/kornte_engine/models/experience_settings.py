# -*- coding: utf-8 -*-
"""System-wide, industry-neutral enterprise experience settings."""

from kornte import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    enterprise_focus_mode = fields.Boolean(
        string="Focus mode",
        config_parameter="kornte_engine.experience.focus_mode",
        default=True,
        help="Allow users to hide surrounding navigation and concentrate on the current workspace.",
    )
    enterprise_density = fields.Selection(
        selection=[
            ("comfortable", "Comfortable"),
            ("compact", "Compact"),
        ],
        string="Default interface density",
        config_parameter="kornte_engine.experience.density",
        default="comfortable",
    )
    enterprise_keyboard_shortcuts = fields.Boolean(
        string="Keyboard productivity shortcuts",
        config_parameter="kornte_engine.experience.keyboard_shortcuts",
        default=True,
        help="Enable framework-level navigation and productivity shortcuts.",
    )
    enterprise_extension_sdk = fields.Boolean(
        string="Frontend extension registry",
        config_parameter="kornte_engine.experience.extension_sdk",
        default=True,
        help="Expose stable registries that installed applications can use for commands and workspace contributions.",
    )





    enterprise_workspace_engine = fields.Boolean(
        string="Workspace contribution engine",
        config_parameter="kornte_engine.experience.workspace_engine",
        default=True,
    )
    enterprise_unified_search = fields.Boolean(
        string="Unified search providers",
        config_parameter="kornte_engine.experience.unified_search",
        default=True,
    )
    enterprise_notification_center = fields.Boolean(
        string="Enterprise notification providers",
        config_parameter="kornte_engine.experience.notification_center",
        default=True,
    )
    enterprise_context_actions = fields.Boolean(
        string="Context action providers",
        config_parameter="kornte_engine.experience.context_actions",
        default=True,
    )


    enterprise_layout_designer = fields.Boolean(
        string="No-code layout profiles",
        config_parameter="kornte_engine.experience.layout_designer",
        default=True,
        help="Allow system administrators to create reversible field-layout profiles without editing application source views.",
    )

    enterprise_extension_manager = fields.Boolean(
        string="Extension manager",
        config_parameter="kornte_engine.experience.extension_manager",
        default=True,
        help="Manage and health-check framework extensions from one administration workspace.",
    )
