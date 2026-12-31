/** @kornte-module **/
// Kornte Pro — the drawer button of a narrow screen.
//
// Below 992 px the shell renders its sidebar, or the panel of its dual layout, off-canvas:
// scss/kornte_responsive.scss slides it out of the screen.  Something has to slide it back, and
// that is all this file does — one button, one backdrop, two classes on <html>:
//
//     html.kornte_mobile                  the screen is narrow: the button may be shown
//     html.kornte_mobile_drawer_layout    the layout keeps its menu in a drawer (sidebar, dual)
//     html.kornte_mobile_nav_open         the drawer is open
//
// The top-menu layout scrolls sideways on its own and the floating layout keeps its own dock, so
// neither of them is given a button.  Closing the drawer, leaving the narrow screen, changing the
// page or pressing Escape all end with the class removed, so a desk session is never left holding
// a phone state.

const MOBILE_QUERY = "(max-width: 991.98px)";
const MOBILE_CLASS = "kornte_mobile";
const DRAWER_LAYOUT_CLASS = "kornte_mobile_drawer_layout";
const OPEN_CLASS = "kornte_mobile_nav_open";
const DRAWER_LAYOUTS = ["sidebar", "dual"];

function root() {
    return document.documentElement;
}

function drawerLayout() {
    const layout = root().dataset.obsLayout || "";
    return DRAWER_LAYOUTS.includes(layout);
}

function isMobile() {
    return window.matchMedia(MOBILE_QUERY).matches;
}

function closeDrawer() {
    root().classList.remove(OPEN_CLASS);
    syncButton();
}

function openDrawer() {
    root().classList.add(OPEN_CLASS);
    syncButton();
}

function toggleDrawer() {
    if (root().classList.contains(OPEN_CLASS)) {
        closeDrawer();
    } else {
        openDrawer();
    }
}

function syncButton() {
    const button = document.querySelector(".kornte_mobile_toggle");
    if (button) {
        button.setAttribute("aria-expanded", root().classList.contains(OPEN_CLASS) ? "true" : "false");
    }
}

function ensureChrome() {
    if (isMobile() && drawerLayout()) {
        if (!document.querySelector(".kornte_mobile_toggle")) {
            const button = document.createElement("button");
            button.type = "button";
            button.className = "kornte_mobile_toggle";
            button.setAttribute("aria-label", "Applications menu");
            button.setAttribute("title", "Applications menu");
            button.setAttribute("aria-expanded", "false");
            button.innerHTML = '<i class="fa fa-bars" aria-hidden="true"></i>';
            button.addEventListener("click", (event) => {
                event.preventDefault();
                event.stopPropagation();
                toggleDrawer();
            });
            document.body.appendChild(button);
        }
        if (!document.querySelector(".kornte_mobile_backdrop")) {
            const backdrop = document.createElement("div");
            backdrop.className = "kornte_mobile_backdrop";
            backdrop.addEventListener("click", closeDrawer);
            document.body.appendChild(backdrop);
        }
    }
    syncButton();
}

function applyScreenState() {
    const mobile = isMobile();
    root().classList.toggle(MOBILE_CLASS, mobile);
    root().classList.toggle(DRAWER_LAYOUT_CLASS, mobile && drawerLayout());
    if (!mobile || !drawerLayout()) {
        root().classList.remove(OPEN_CLASS);
    }
    ensureChrome();
}

function start() {
    if (!document.body) {
        return;
    }
    applyScreenState();

    const query = window.matchMedia(MOBILE_QUERY);
    query.addEventListener("change", applyScreenState);

    // The drawer closes as soon as the page behind it changes, and on Escape.
    document.addEventListener("click", (event) => {
        if (!root().classList.contains(OPEN_CLASS)) {
            return;
        }
        const target = event.target instanceof Element ? event.target : null;
        const inside = target && target.closest(".kornte_sidebar, .kornte_dual_panel, .kornte_mobile_toggle");
        if (inside && target.closest("a, .kornte_shell_link, .kornte_shell_group, .kornte_dual_rail__app")) {
            closeDrawer();
            return;
        }
        if (!inside) {
            closeDrawer();
        }
    });
    document.addEventListener("keydown", (event) => {
        if (event.key === "Escape") {
            closeDrawer();
        }
    });
    window.addEventListener("hashchange", closeDrawer);

    // Views are rebuilt when a menu is picked: keep the button in the document and honest.
    new MutationObserver(() => {
        if (isMobile() && drawerLayout()) {
            ensureChrome();
        }
    }).observe(document.body, { childList: true });
}

if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start);
} else {
    start();
}
