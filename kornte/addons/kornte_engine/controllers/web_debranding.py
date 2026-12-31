# -*- coding: utf-8 -*-
"""Branded backend aliases for the platform `/kornte` web client route."""
from werkzeug.utils import redirect

from kornte import http


NATIVE_BACKEND_ROOT = "/kornte"


def _backend_target(path):
    target = NATIVE_BACKEND_ROOT
    if path:
        target = "%s/%s" % (target, path)
    query = http.request.httprequest.query_string.decode()
    return "%s?%s" % (target, query) if query else target


class KornteWebDebranding(http.Controller):
    """Keep branded aliases aligned with the platform's native backend endpoint.

    The runtime serves the client under `/kornte` (including action deep links). Previous
    branding code assumed an unavailable `/kornte` native endpoint, leaving a white
    browser screen and causing deep-link tours to 404. Both historic branded aliases
    now resolve to the native endpoint without duplicating the web client.
    """

    @http.route(["/kornte", "/kornte/<path:path>"], type="http", auth="user", website=False, sitemap=False)
    def kornte_backend_alias(self, path=None, **kw):
        return redirect(_backend_target(path), code=302)

    # The configurable /admin alias is owned by kornte_admin. This module owns
    # only the historic /kornte compatibility route used by Kornte deep links.
