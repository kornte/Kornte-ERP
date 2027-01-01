# -*- coding: utf-8 -*-
"""Reusable Kornte security, ACL, menu, and chatter standardisation validator.

Usage (from Kornte shell or tests):
    from .security_standard import run_system_audit
    report = run_system_audit(env)
"""
from collections import defaultdict


SENSITIVE_MODEL_HINTS = (
    "audit",
    "security.event",
    "license",
    "policy",
    "config",
    "setting",
    "key",
    "signing",
    "log",
    "trail",
    "consent",
    "dpia",
    "erasure",
)


def _xmlid_module_map(env, model_name):
    data = env["ir.model.data"].sudo().search([("model", "=", model_name)])
    return {d.res_id: (d.module, f"{d.module}.{d.name}") for d in data}


def audit_privileges(env):
    """Detect fragmented (>1 visible privilege per module) and empty visible privileges."""
    hidden_cat = env.ref("base.module_category_hidden", raise_if_not_found=False)
    priv_map = _xmlid_module_map(env, "res.groups.privilege")
    privs = env["res.groups.privilege"].sudo().search([])
    by_mod = defaultdict(list)
    empty_visible = []
    for p in privs:
        if hidden_cat and p.category_id.id == hidden_cat.id:
            continue
        mod, xmlid = priv_map.get(p.id, ("<unmapped>", f"id:{p.id}"))
        grp_count = env["res.groups"].sudo().search_count([("privilege_id", "=", p.id)])
        entry = {"id": p.id, "xmlid": xmlid, "name": p.name, "group_count": grp_count, "category": p.category_id.name or ""}
        by_mod[mod].append(entry)
        if grp_count == 0:
            empty_visible.append(entry)
    fragmented = {m: items for m, items in sorted(by_mod.items()) if len(items) > 1}
    return {"total_visible": sum(len(v) for v in by_mod.values()), "fragmented_modules": fragmented, "empty_visible": empty_visible}


def audit_broad_acls(env):
    """Flag non-transient models giving base.group_user write/unlink on sensitive models or missing all ACLs."""
    user_grp = env.ref("base.group_user", raise_if_not_found=False)
    broad_sensitive = []
    missing_acl = []
    if user_grp:
        acls = env["ir.model.access"].sudo().search([("group_id", "=", user_grp.id)])
        for a in acls:
            mname = (a.model_id.model or "").lower()
            if (a.perm_write or a.perm_unlink) and any(h in mname for h in SENSITIVE_MODEL_HINTS):
                broad_sensitive.append({
                    "access": a.name,
                    "model": a.model_id.model,
                    "perm_read": a.perm_read,
                    "perm_write": a.perm_write,
                    "perm_create": a.perm_create,
                    "perm_unlink": a.perm_unlink,
                })
    all_models = env["ir.model"].sudo().search([("transient", "=", False)])
    covered_ids = set(env["ir.model.access"].sudo().search([]).mapped("model_id").ids)
    for m in all_models:
        if m.id in covered_ids:
            continue
        cls = env.registry.get(m.model)
        if not cls or getattr(cls, "_abstract", False) or not getattr(cls, "_auto", True):
            continue
        missing_acl.append(m.model)
    return {"broad_sensitive_group_user": sorted(broad_sensitive, key=lambda x: x["model"]), "missing_acl_models": sorted(missing_acl)}


def audit_menus(env):
    """Detect menus containing '&', empty non-action leaf folders, and duplicate sibling action menus."""
    menus = env["ir.ui.menu"].sudo().search([("active", "=", True)])
    has_children = set(m.parent_id.id for m in menus if m.parent_id)
    amp = []
    empty_leaves = []
    by_parent_action = defaultdict(list)
    for m in menus:
        if "&" in (m.name or ""):
            amp.append({"id": m.id, "name": m.name, "complete_name": m.complete_name})
        if not m.action and m.id not in has_children:
            empty_leaves.append({"id": m.id, "name": m.name, "complete_name": m.complete_name})
        if m.action:
            act_key = f"{m.action._name},{m.action.id}"
            by_parent_action[(m.parent_id.id if m.parent_id else 0, act_key)].append(m.name)
    dups = [{"parent_id": k[0], "action": k[1], "names": v} for k, v in by_parent_action.items() if len(v) > 1]
    return {"active_count": len(menus), "ampersand_count": len(amp), "ampersand": amp, "empty_leaves": empty_leaves, "duplicate_sibling_actions": dups}


def audit_chatter(env):
    """Summarize effective chatter opt-in policy and historical row counts (read-only)."""
    cfg = env["kornte.chatter.policy"].sudo().get_effective_config() if "kornte.chatter.policy" in env else {"disabled": True, "enabled_models": []}
    return {
        "effective_config": cfg,
        "mail_message_count": env["mail.message"].sudo().search_count([]),
        "mail_followers_count": env["mail.followers"].sudo().search_count([]),
        "mail_activity_count": env["mail.activity"].sudo().search_count([]),
    }


def run_system_audit(env):
    return {
        "privileges": audit_privileges(env),
        "acls": audit_broad_acls(env),
        "menus": audit_menus(env),
        "chatter": audit_chatter(env),
    }
