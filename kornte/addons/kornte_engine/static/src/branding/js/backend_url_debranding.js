/** @kornte-module **/

/*
 * Safe browser-title fallback for Kornte Pro.
 *
 * URL aliasing (/admin -> /kornte) is owned by kornte_admin as an HTTP 302 redirect.
 * Never proxy history.pushState/replaceState or rewrite /kornte or /kornte links
 * to /admin in the browser, because /admin returns 404 when kornte_admin is not
 * installed.
 */
(function () {
    "use strict";

    if (window.__kornteBackendUrlDebrandingLoaded) {
        return;
    }
    window.__kornteBackendUrlDebrandingLoaded = true;

    const brandedTitle = String(window.__kornteProBrandTitle || "Kornte ERP").trim() || "Kornte ERP";

    function brandTitle() {
        if (window.__kornteTitleGuardLoaded) {
            return;
        }
        if (!document.title || /\bkornte\b/i.test(document.title)) {
            document.title = brandedTitle;
        }
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", brandTitle, { once: true });
    } else {
        brandTitle();
    }
})();
