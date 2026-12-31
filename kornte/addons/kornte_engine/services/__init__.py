# -*- coding: utf-8 -*-
"""Kornte Engine platform services.

Licensing services (activation files, lease documents, vaults, device
fingerprints, entitlements, ownership registry) live in ``kornte_license``.
Kornte Engine is free and only keeps a read-only, never-blocking bridge so that
installations which *do* run ``kornte_license`` can still show entitlement data.
"""
from . import licensing_bridge
