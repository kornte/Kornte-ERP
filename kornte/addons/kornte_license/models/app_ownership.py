# -*- coding: utf-8 -*-
"""Central Application Ownership Registry (Directive Section 5).

Distinguishes all 5 authoritative ownership classes decoupled from technical module names:
1. ``core_platform``     — Core Kornte platform modules (LGPL-3, addons in kornte/addons).
2. ``kornte_developed``  — Kornte-developed / Kornte-operated products (incl. ``field_service``).
3. ``kornte_premium``    — Premium Kornte commercial applications (KPL-1).
4. ``oca_community``     — Unmodified OCA community modules (AGPL-3).
5. ``third_party``       — External vendor / third-party modules.
"""

import ast
from pathlib import Path

from kornte import api, fields, models, _
from kornte.modules.module import get_module_path

from ..services.asset_ownership_policy import (
    ASSET_OWNERSHIP_CLASSIFICATIONS,
    classify_asset_ownership,
    is_restricted_platform_asset,
)
from ..services.canonical_registry import (
    BOOTSTRAP_EXEMPT_MODULES,
    CANONICAL_KPL1_MODULES,
    KORNTE_OPERATED_OSS_MODULES,
)


OWNERSHIP_CLASSES = [
    ("core_platform", "Core Platform Application"),
    ("kornte_developed", "Kornte-Developed Application"),
    ("kornte_premium", "Premium Kornte Application"),
    ("oca_community", "OCA Community Application"),
    ("third_party", "Third-Party Application"),
]


class KornteAppOwnership(models.Model):
    _name = "kornte.app.ownership"
    _description = "Central Application Ownership & Provenance Registry"
    _order = "ownership_class, module_name"
    _rec_name = "module_name"

    module_name = fields.Char(string="Technical Module", required=True, index=True)
    display_title = fields.Char(string="Application Name", required=True)
    module_id = fields.Many2one("ir.module.module", string="Installed Registry Record", ondelete="set null", index=True)
    module_state = fields.Selection(related="module_id.state", string="Install State", readonly=True)
    version = fields.Char(string="Version")
    is_application = fields.Boolean(string="Launcher App", default=False, index=True)
    ownership_class = fields.Selection(OWNERSHIP_CLASSES, string="Ownership Class", required=True, index=True)
    is_kornte_product = fields.Boolean(string="Kornte Product", default=True, index=True,
                                       help="Authoritative Kornte product flag independent of technical module namespace.")
    owner_entity = fields.Char(string="Legal Owner / Maintainer", required=True, default="Ultra Demark Technologies Ltd")
    source_provenance = fields.Selection([
        ("kornte_original", "Kornte Original Source"),
        ("kornte_fork_oss", "Kornte Product w/ Preserved Upstream OSS Attribution"),
        ("core_upstream", "Core Platform Open-Source (LGPL-3)"),
        ("oca_upstream", "OCA Community Upstream"),
        ("vendor_third_party", "Third-Party Vendor"),
    ], string="Source Provenance", required=True, default="kornte_original")
    upstream_repo = fields.Char(string="Upstream Reference")
    declared_license = fields.Char(string="Manifest License")
    canonical_license = fields.Char(string="Canonical License")
    manifest_tamper_warning = fields.Boolean(string="Manifest Mismatch", default=False, index=True)
    requires_kornte_engine = fields.Boolean(string="Requires Kornte Engine", default=False, index=True)
    has_direct_kornte_engine_dep = fields.Boolean(string="Direct kornte_engine Dep", default=False)
    spdx_aligned = fields.Boolean(string="SPDX Aligned", default=True)
    dependency_summary = fields.Text(string="Declared Dependencies")
    verified = fields.Boolean(string="Provenance Verified", default=True)
    asset_classification = fields.Selection(
        ASSET_OWNERSHIP_CLASSIFICATIONS,
        string="Commercial Ownership Class",
        compute="_compute_commercial_ownership",
        store=True,
        index=True,
    )
    is_customer_licensable = fields.Boolean(
        string="Customer-Licensable Product",
        compute="_compute_commercial_ownership",
        store=True,
        index=True,
        help="False for internal Ultrademark-owned platform assets (PaaS, SaaS, Kornte Engine, Marketplace, Ultra-License).",
    )
    last_synced_at = fields.Datetime(string="Last Synced", readonly=True)
    notes = fields.Text(string="Audit Notes")

    @api.depends("module_name", "ownership_class")
    def _compute_commercial_ownership(self):
        for rec in self:
            if is_restricted_platform_asset(rec.module_name):
                rec.asset_classification = "internal_platform_asset"
                rec.is_customer_licensable = False
            elif rec.ownership_class == "core_platform":
                rec.asset_classification = "infrastructure_dependency"
                rec.is_customer_licensable = False
            else:
                rec.asset_classification = classify_asset_ownership(rec.module_name)
                rec.is_customer_licensable = rec.asset_classification in ("customer_app", "customer_bundle")

    _module_name_unique = models.Constraint(
        "UNIQUE(module_name)",
        "Each technical module may appear only once in the Central Application Ownership Registry.",
    )

    @api.model
    def _classify_module_record(self, mod_name, manifest_dict, mod_path_str, raw_head=""):
        declared_lic = (manifest_dict.get("license") or "LGPL-3").strip()
        deps = list(manifest_dict.get("depends") or [])
        author = (manifest_dict.get("author") or "").strip()
        is_core = "/kornte/addons/" in (mod_path_str or "").replace("\\", "/")

        if mod_name == "field_service" or mod_name in KORNTE_OPERATED_OSS_MODULES:
            return {
                "ownership_class": "kornte_developed",
                "is_kornte_product": True,
                "owner_entity": "Ultra Demark Technologies Ltd (Kornte Product; upstream attribution preserved)",
                "source_provenance": "kornte_fork_oss",
                "upstream_repo": "https://github.com/OCA/field-service (commit 3c002624, branch 16.0)",
                "canonical_license": "AGPL-3",
                "requires_kornte_engine": False,
                "manifest_tamper_warning": False,
                "notes": (
                    "Classified as a Kornte-operated product regardless of shared fsm.* technical namespace. "
                    "Upstream OCA/field-service AGPL-3 attribution preserved. Legacy Camptocamp sign wizard "
                    "replaced clean-room in v5.0."
                ),
            }

        if mod_name in CANONICAL_KPL1_MODULES:
            tamper = declared_lic.upper() != "KPL-1"
            is_bootstrap = mod_name in BOOTSTRAP_EXEMPT_MODULES
            return {
                "ownership_class": "kornte_developed" if is_bootstrap else "kornte_premium",
                "is_kornte_product": True,
                "owner_entity": "Ultra Demark Technologies Ltd",
                "source_provenance": "kornte_original",
                "upstream_repo": False,
                "canonical_license": "KPL-1",
                "requires_kornte_engine": not is_bootstrap,
                "manifest_tamper_warning": tamper,
                "notes": (
                    "WARNING: Manifest license does not match canonical KPL-1 classification!"
                    if tamper else (
                        "Platform bootstrap / control-plane module." if is_bootstrap
                        else "Enforced server-side via Kornte Engine canonical KPL-1 registry."
                    )
                ),
            }

        if is_core:
            return {
                "ownership_class": "core_platform",
                "is_kornte_product": True,
                "owner_entity": "Kornte Core Platform (Open Source)",
                "source_provenance": "core_upstream",
                "upstream_repo": False,
                "canonical_license": declared_lic or "LGPL-3",
                "requires_kornte_engine": False,
                "manifest_tamper_warning": False,
                "notes": "Core LGPL-3 platform module — unconditionally exempt from KPL-1 licensing.",
            }

        if "oca" in author.lower() or "community association" in author.lower():
            return {
                "ownership_class": "oca_community",
                "is_kornte_product": False,
                "owner_entity": author or "OCA",
                "source_provenance": "oca_upstream",
                "upstream_repo": manifest_dict.get("website") or False,
                "canonical_license": declared_lic,
                "requires_kornte_engine": False,
                "manifest_tamper_warning": False,
                "notes": "Community open-source module — exempt from KPL-1 licensing.",
            }

        return {
            "ownership_class": "third_party",
            "is_kornte_product": False,
            "owner_entity": author or "External Vendor",
            "source_provenance": "vendor_third_party",
            "upstream_repo": manifest_dict.get("website") or False,
            "canonical_license": declared_lic,
            "requires_kornte_engine": False,
            "manifest_tamper_warning": False,
            "notes": "Third-party extension module.",
        }

    @api.model
    def sync_registry_from_modules(self):
        """Synchronize all discovered Kornte modules into ``kornte.app.ownership``."""
        Module = self.env["ir.module.module"].sudo()
        existing = {rec.module_name: rec for rec in self.sudo().search([])}
        now = fields.Datetime.now()
        created = 0
        updated = 0

        for mod in Module.search([]):
            mpath = get_module_path(mod.name) or ""
            manifest = {}
            raw_head = ""
            if mpath:
                mf = Path(mpath) / "__manifest__.py"
                if mf.is_file():
                    raw = mf.read_text(encoding="utf-8", errors="ignore")
                    raw_head = (raw.splitlines()[0] if raw else "").strip()
                    try:
                        manifest = ast.literal_eval(raw)
                    except Exception:
                        manifest = {}
            meta = self._classify_module_record(mod.name, manifest, mpath, raw_head)
            deps = list(manifest.get("depends") or [])
            spdx_ok = True
            if meta["canonical_license"] == "KPL-1" and "SPDX-License-Identifier" in raw_head:
                spdx_ok = "KPL-1" in raw_head

            vals = {
                "module_name": mod.name,
                "display_title": manifest.get("name") or mod.shortdesc or mod.name,
                "module_id": mod.id,
                "version": manifest.get("version") or mod.latest_version or "",
                "is_application": bool(manifest.get("application", mod.application)),
                "declared_license": manifest.get("license") or mod.license or "",
                "has_direct_kornte_engine_dep": "kornte_engine" in deps or mod.name == "kornte_engine",
                "spdx_aligned": spdx_ok,
                "dependency_summary": ", ".join(deps),
                "last_synced_at": now,
                "verified": not meta["manifest_tamper_warning"],
                **meta,
            }
            rec = existing.get(mod.name)
            if rec:
                rec.write(vals)
                updated += 1
            else:
                self.sudo().create(vals)
                created += 1

        return {"created": created, "updated": updated, "total": created + updated}

    def action_sync_registry(self):
        res = self.sync_registry_from_modules()
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "type": "success",
                "title": _("Ownership Registry Synced"),
                "message": _(
                    "Verified %(total)d modules (%(created)d created, %(updated)d updated).",
                    total=res["total"], created=res["created"], updated=res["updated"],
                ),
                "sticky": False,
            },
        }
