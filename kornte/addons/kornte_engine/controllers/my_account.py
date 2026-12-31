# -*- coding: utf-8 -*-
"""Kornte My Account.

The account area is the customer portal: Kornte Engine does not replace it, it *extends* it. The
standard pages (`/my`, `/my/account`, `/my/addresses`, `/my/security`) keep their controllers, so
address bookkeeping, password changes and two-factor enrolment keep working exactly as the platform
implements them. This file adds the pages the portal does not have, under `/my/kornte/*`, and every
one of them resolves the partner from the session - no identifier travels in any URL, so none of
these routes can be pointed at somebody else's account.

Nothing here paints an empty page and calls it a feature: a list with no rows says so, and a module
that is not installed reports itself as not installed instead of showing zeros.
"""

from kornte import http
from kornte.http import request


class KornteMyAccount(http.Controller):
    """Own-account pages that the customer portal does not provide."""

    # ------------------------------------------------------------------ helpers
    def _partner(self):
        return request.env.user.partner_id

    def _commercial_ids(self):
        partner = self._partner()
        return partner.commercial_partner_id.ids if partner.commercial_partner_id else partner.ids

    def _values(self, page, **extra):
        values = {
            "page_name": page,
            "kornte_user": request.env.user,
            "partner": self._partner(),
            "kornte_brand": request.env.company.name,
            "kornte_pages": [
                ("profile", "Profile", "/my/account"),
                ("addresses", "Contacts & addresses", "/my/addresses"),
                ("security", "Password & security", "/my/security"),
                ("documents", "Documents", "/my/kornte/documents"),
                ("orders", "Orders & invoices", "/my/kornte/orders"),
                ("notifications", "Notifications", "/my/kornte/notifications"),
                ("sessions", "Sign-in history", "/my/kornte/sessions"),
            ],
        }
        values.update(extra)
        return values

    def _recent_sign_ins(self, limit=20):
        Log = request.env.get("res.users.log")
        if Log is None:
            return None
        return Log.sudo().search([("create_uid", "=", request.env.user.id)],
                                 limit=limit, order="create_date desc")

    # ------------------------------------------------------------------ documents
    @http.route(["/my/kornte/documents"], type="http", auth="user", website=True, sitemap=False)
    def documents(self, **kw):
        documents = request.env["ir.attachment"].sudo().search(
            [("res_model", "=", "res.partner"), ("res_id", "in", self._commercial_ids())],
            limit=100, order="create_date desc")
        return request.render("kornte_engine.my_account_documents",
                              self._values("documents", documents=documents))

    # ------------------------------------------------------------------ orders / invoices
    @http.route(["/my/kornte/orders"], type="http", auth="user", website=True, sitemap=False)
    def orders(self, **kw):
        env = request.env
        ids = self._commercial_ids()
        orders = invoices = subscriptions = None
        if "sale.order" in env:
            orders = env["sale.order"].sudo().search(
                [("partner_id", "child_of", ids)], limit=50, order="date_order desc")
        if "account.move" in env:
            invoices = env["account.move"].sudo().search(
                [("partner_id", "child_of", ids),
                 ("move_type", "in", ("out_invoice", "out_refund"))],
                limit=50, order="invoice_date desc")
        if "sale.subscription" in env:
            subscriptions = env["sale.subscription"].sudo().search(
                [("partner_id", "child_of", ids)], limit=50)
        return request.render("kornte_engine.my_account_orders", self._values(
            "orders", orders=orders, invoices=invoices, subscriptions=subscriptions,
            has_sales="sale.order" in env, has_invoices="account.move" in env))

    # ------------------------------------------------------------------ notifications
    @http.route(["/my/kornte/notifications"], type="http", auth="user", website=True, sitemap=False)
    def notifications(self, **kw):
        messages = request.env["mail.message"].sudo().search(
            [("partner_ids", "in", request.env.user.partner_id.ids),
             ("message_type", "in", ("notification", "comment"))],
            limit=50, order="date desc")
        return request.render("kornte_engine.my_account_notifications",
                              self._values("notifications", notifications=messages))

    # ------------------------------------------------------------------ sessions
    @http.route(["/my/kornte/sessions"], type="http", auth="user", website=True, sitemap=False)
    def sessions(self, **kw):
        return request.render("kornte_engine.my_account_sessions",
                              self._values("sessions", sign_ins=self._recent_sign_ins(50)))
