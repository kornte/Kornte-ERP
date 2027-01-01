# -*- coding: utf-8 -*-
from . import services
from . import models
from .hooks import post_init_hook, uninstall_hook
from .services.entitlement_authority import install as _install_entitlement_authority

_install_entitlement_authority()
