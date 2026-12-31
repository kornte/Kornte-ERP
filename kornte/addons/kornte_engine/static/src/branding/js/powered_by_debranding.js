/** @kornte-module **/

(function () {
    "use strict";
    if (window.__korntePoweredByDebrandingLoaded) return;
    window.__korntePoweredByDebrandingLoaded = true;

    const COMPANY_URL = "https://kornte.com";
    const COMPANY_LABEL = "Kornte";
    const PLATFORM_SUBDOMAIN_RE = /^https?:\/\/(account|id|licensing|license|api|saas|paas|marketplace|repo)\.kornte\.com(\/|$)/i;

    function updateLinks(root) {
        const scope = root && root.querySelectorAll ? root : document;
        for (const link of scope.querySelectorAll("a[href*='kornte.com'], a[href*='kornte.ultrademark.com']")) {
            const rawHref = link.getAttribute("href") || "";
            if (link.dataset.korntePlatformLink === "1" || PLATFORM_SUBDOMAIN_RE.test(rawHref)) {
                continue;
            }
            const text = (link.textContent || "").trim().toLowerCase();
            const containerText = (link.closest("p, div, footer, small, span, li")?.textContent || "").toLowerCase();
            if (containerText.includes("powered by") || /kornte\.ultrademark\.com/i.test(rawHref)) {
                link.href = COMPANY_URL;
                link.target = "_blank";
                link.rel = "noopener noreferrer";
                if (!text || text.includes("kornte") || containerText.includes("powered by")) {
                    link.textContent = COMPANY_LABEL;
                }
            }
        }
    }


    function hideWebsiteSlogan(root) {
        const scope = root && root.querySelectorAll ? root : document;
        scope.querySelectorAll('a, span, small, p, div, footer').forEach((el) => {
            const text = (el.textContent || '').replace(/\s+/g, ' ').trim();
            if (/^(the\s*)?#1\s*open\s*source\s*ecommerce$/i.test(text)) {
                el.style.setProperty('display', 'none', 'important');
                el.setAttribute('aria-hidden', 'true');
            }
        });
    }

    function apply(root) {
        try {
            updateLinks(root || document);
            hideWebsiteSlogan(root || document);
        } catch (e) {}
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", () => apply(document));
    } else {
        apply(document);
    }
    window.addEventListener("load", () => apply(document));

    if (window.MutationObserver) {
        new MutationObserver((mutations) => {
            for (const mutation of mutations) {
                for (const node of mutation.addedNodes || []) {
                    if (node.nodeType === Node.ELEMENT_NODE) apply(node);
                }
            }
        }).observe(document.documentElement, { childList: true, subtree: true });
    }
})();
