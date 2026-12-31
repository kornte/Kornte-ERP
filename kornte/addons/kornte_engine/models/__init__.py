# -*- coding: utf-8 -*-
# Part of the platform. See LICENSE file for full copyright and licensing details.

from . import ir_http
from . import ir_model
from . import acl_consolidation
# Load res.users.settings before res.users because res.users exposes related fields
# pointing to the custom theme fields defined on res.users.settings.
from . import res_users_settings
from . import workspace_settings
from . import dashboard
from . import interaction_settings

from . import experience_settings
from . import branding_settings
from . import chatter_policy
from . import mail_mail
from . import mail_render_mixin


from . import res_config_settings_upgrade_cleanup


from . import layout_designer
from . import ui_layout
from . import ui_session

from . import extension_manager
from . import kornte_dashboard_base
from . import parent_acl_registry
