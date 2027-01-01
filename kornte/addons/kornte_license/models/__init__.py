# -*- coding: utf-8 -*-
from . import kornte_license_revocation
from . import kornte_license_app_registry
from . import kornte_license_installation
from . import kornte_license_user_policy
from . import kornte_license_generator

# --- Licensing implementation transferred from kornte_engine ---
from . import installation_identity
from . import license_local
from . import license_activation_client
from . import runtime_trial
from . import ultra_licensing_bridge
from . import runtime_enforcement
from . import service_api
from . import dependency_lifecycle
from . import security_event_service
from . import app_ownership

# --- Absorbed from the retired kornte_internal_activator addon ---
from . import internal_activator
from . import internal_activator_license
