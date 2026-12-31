# SPDX-License-Identifier: LicenseRef-KPL-1
# -*- coding: utf-8 -*-
"""Authorized Multi-Category Global Search Controller for Kornte ERP.

SECURITY INVARIANTS:
- Strictly `auth='user'`; anonymous access is rejected.
- NEVER calls `.sudo()` when searching business records or attachments — every
  query runs under the caller's actual ORM environment so ACLs, company scoping,
  and record rules are enforced server-side.
- Models that are uninstalled, inaccessible, or missing optional fields are
  gracefully skipped without leaking model existence or error tracebacks.
"""

from __future__ import annotations

import logging

from kornte import http
from kornte.exceptions import AccessError
from kornte.http import request

_logger = logging.getLogger(__name__)

MAX_QUERY_LEN = 120
DEFAULT_PER_CATEGORY = 6
MAX_PER_CATEGORY = 15

BUSINESS_RECORD_MODELS = (
    ("sale.order", "Sales Order", "fa-shopping-cart"),
    ("purchase.order", "Purchase Order", "fa-truck"),
    ("account.move", "Invoice / Entry", "fa-file-text-o"),
    ("crm.lead", "CRM Opportunity", "fa-bullseye"),
    ("project.task", "Task", "fa-check-square-o"),
    ("stock.picking", "Inventory Transfer", "fa-exchange"),
    ("mrp.production", "Manufacturing Order", "fa-industry"),
    ("helpdesk.ticket", "Support Ticket", "fa-life-ring"),
    ("kornte.ess.request", "ESS Request", "fa-id-badge"),
)


def _safe_can_read(env, model_name: str) -> bool:
    if model_name not in env.registry:
        return False
    try:
        Model = env[model_name]
        if hasattr(Model, "has_access"):
            return bool(Model.has_access("read"))
        Model.check_access_rights("read", raise_exception=True)
        return True
    except (AccessError, Exception):
        return False


def _search_model(env, model_name: str, domain, fields_list: list[str], limit: int, order: str = ""):
    try:
        return env[model_name].search_read(domain, fields_list, limit=limit, order=order or None)
    except AccessError:
        return []
    except Exception as exc:
        _logger.debug("Global search skipped model %s: %s", model_name, exc)
        return []


class KornteGlobalSearchController(http.Controller):
    @http.route(["/kornte_engine/global_search"], type="jsonrpc", auth="user", methods=["POST"], csrf=False)
    def global_search(self, query: str = "", category: str = "all", limit: int = DEFAULT_PER_CATEGORY):
        env = request.env
        clean_q = (query or "").strip()[:MAX_QUERY_LEN]
        cat = (category or "all").strip().lower()
        per_cat = max(1, min(MAX_PER_CATEGORY, int(limit or DEFAULT_PER_CATEGORY)))

        if not clean_q:
            return {"query": "", "category": cat, "results": [], "counts": {}, "categories": []}

        results: list[dict] = []
        counts: dict[str, int] = {}

        def _append(item_cat: str, item_cat_label: str, rows: list[dict]):
            if not rows:
                return
            counts[item_cat] = counts.get(item_cat, 0) + len(rows)
            for row in rows:
                row["category"] = item_cat
                row["category_label"] = item_cat_label
                results.append(row)

        # 1. Employees (hr.employee)
        if cat in ("all", "employees") and _safe_can_read(env, "hr.employee"):
            emp_fields = ["id", "name"]
            M = env["hr.employee"]
            for opt in ("job_title", "work_email", "department_id"):
                if opt in M._fields:
                    emp_fields.append(opt)
            dom = ["|", ("name", "ilike", clean_q), ("work_email", "ilike", clean_q)] if "work_email" in M._fields else [("name", "ilike", clean_q)]
            rows = _search_model(env, "hr.employee", dom, emp_fields, per_cat, order="name asc")
            _append("employees", "Employees", [
                {
                    "model": "hr.employee",
                    "res_id": r["id"],
                    "title": r.get("name") or f"Employee #{r['id']}",
                    "subtitle": " · ".join(
                        p for p in (
                            r.get("job_title") or "",
                            (r["department_id"][1] if isinstance(r.get("department_id"), (list, tuple)) and len(r["department_id"]) > 1 else ""),
                            r.get("work_email") or "",
                        ) if p
                    ),
                    "icon": "fa-user-o",
                }
                for r in rows
            ])

        # 2. Customers, Vendors & Contacts (res.partner)
        if cat in ("all", "customers", "vendors", "contacts") and _safe_can_read(env, "res.partner"):
            P = env["res.partner"]
            has_cust = "customer_rank" in P._fields
            has_supp = "supplier_rank" in P._fields
            p_fields = ["id", "display_name", "name"]
            for opt in ("email", "phone", "city", "is_company"):
                if opt in P._fields:
                    p_fields.append(opt)
            if has_cust:
                p_fields.append("customer_rank")
            if has_supp:
                p_fields.append("supplier_rank")

            base_dom = ["|", "|", ("name", "ilike", clean_q), ("email", "ilike", clean_q), ("ref", "ilike", clean_q)] if "ref" in P._fields else ["|", ("name", "ilike", clean_q), ("email", "ilike", clean_q)]
            seen_partner_ids: set[int] = set()

            def _partner_item(r, default_icon):
                sub = " · ".join(p for p in (r.get("email") or "", r.get("phone") or "", r.get("city") or "") if p)
                return {
                    "model": "res.partner",
                    "res_id": r["id"],
                    "title": r.get("display_name") or r.get("name") or f"Contact #{r['id']}",
                    "subtitle": sub,
                    "icon": "fa-building-o" if r.get("is_company") else default_icon,
                }

            if cat in ("all", "customers") and has_cust:
                c_rows = _search_model(env, "res.partner", ["&", ("customer_rank", ">", 0)] + base_dom, p_fields, per_cat, order="name asc")
                if c_rows:
                    seen_partner_ids.update(r["id"] for r in c_rows)
                    _append("customers", "Customers", [_partner_item(r, "fa-briefcase") for r in c_rows])

            if cat in ("all", "vendors") and has_supp:
                v_rows = _search_model(env, "res.partner", ["&", ("supplier_rank", ">", 0)] + base_dom, p_fields, per_cat, order="name asc")
                if v_rows:
                    seen_partner_ids.update(r["id"] for r in v_rows)
                    _append("vendors", "Vendors", [_partner_item(r, "fa-truck") for r in v_rows])

            if cat in ("all", "contacts"):
                k_dom = list(base_dom)
                if cat == "all" and seen_partner_ids:
                    k_dom = ["&", ("id", "not in", list(seen_partner_ids))] + k_dom
                k_rows = _search_model(env, "res.partner", k_dom, p_fields, per_cat, order="name asc")
                if k_rows:
                    _append("contacts", "Contacts", [_partner_item(r, "fa-address-book-o") for r in k_rows])

        # 3. Products (product.template)
        if cat in ("all", "products") and _safe_can_read(env, "product.template"):
            PT = env["product.template"]
            pt_fields = ["id", "name"]
            for opt in ("default_code", "list_price", "type"):
                if opt in PT._fields:
                    pt_fields.append(opt)
            dom = ["|", ("name", "ilike", clean_q), ("default_code", "ilike", clean_q)] if "default_code" in PT._fields else [("name", "ilike", clean_q)]
            rows = _search_model(env, "product.template", dom, pt_fields, per_cat, order="name asc")
            _append("products", "Products", [
                {
                    "model": "product.template",
                    "res_id": r["id"],
                    "title": r.get("name") or f"Product #{r['id']}",
                    "subtitle": " · ".join(
                        p for p in (
                            f"[{r['default_code']}]" if r.get("default_code") else "",
                            (r.get("type") or "").replace("_", " ").title(),
                        ) if p
                    ),
                    "icon": "fa-cube",
                }
                for r in rows
            ])

        # 4. Documents (ir.attachment — excluding web bundles & system view assets)
        if cat in ("all", "documents") and _safe_can_read(env, "ir.attachment"):
            dom = [
                ("name", "ilike", clean_q),
                ("type", "=", "binary"),
                ("res_model", "not in", ["ir.ui.view", "ir.asset", "ir.module.module"]),
                ("url", "not like", "/web/assets/%"),
            ]
            rows = _search_model(env, "ir.attachment", dom, ["id", "name", "mimetype", "res_model"], per_cat, order="write_date desc")
            _append("documents", "Documents", [
                {
                    "model": "ir.attachment",
                    "res_id": r["id"],
                    "title": r.get("name") or f"Document #{r['id']}",
                    "subtitle": " · ".join(p for p in (r.get("mimetype") or "", r.get("res_model") or "Attachment") if p),
                    "icon": "fa-file-o",
                }
                for r in rows
            ])

        # 5. Authorized Business Records across installed enterprise modules
        if cat in ("all", "records"):
            rec_rows: list[dict] = []
            for model_name, label, icon in BUSINESS_RECORD_MODELS:
                if len(rec_rows) >= per_cat * 2:
                    break
                if not _safe_can_read(env, model_name):
                    continue
                M = env[model_name]
                search_field = "name" if "name" in M._fields else ("display_name" if "display_name" in M._fields else None)
                if not search_field:
                    continue
                flds = ["id", search_field]
                for opt in ("state", "partner_id", "date_order", "invoice_date"):
                    if opt in M._fields:
                        flds.append(opt)
                rows = _search_model(env, model_name, [(search_field, "ilike", clean_q)], flds, min(4, per_cat))
                for r in rows:
                    partner_name = r["partner_id"][1] if isinstance(r.get("partner_id"), (list, tuple)) and len(r["partner_id"]) > 1 else ""
                    state_txt = str(r.get("state") or "").replace("_", " ").title()
                    rec_rows.append({
                        "model": model_name,
                        "res_id": r["id"],
                        "title": r.get(search_field) or f"{label} #{r['id']}",
                        "subtitle": " · ".join(p for p in (label, partner_name, state_txt) if p),
                        "icon": icon,
                    })
            _append("records", "Business Records", rec_rows)

        return {
            "query": clean_q,
            "category": cat,
            "results": results,
            "counts": counts,
            "total": len(results),
        }
