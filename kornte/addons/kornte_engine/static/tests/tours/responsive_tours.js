/** @kornte-module **/

import { registry } from "@web/core/registry";

/**
 * Phase 7 (RS-1, RS-2): one tour per viewport. Each tour checks the navbar, one list, one form,
 * and the chatter, and fails if the page scrolls sideways (scrollWidth > clientWidth).
 */

function assertViewport(width) {
    return {
        trigger: ".o_main_navbar",
        run() {
            if (window.innerWidth !== width) {
                throw new Error(`viewport is ${window.innerWidth}px wide, expected ${width}px`);
            }
        },
    };
}

function assertNoOverflow(label) {
    return {
        trigger: ".o_main_navbar",
        run() {
            const root = document.documentElement;
            if (root.scrollWidth > root.clientWidth) {
                throw new Error(`${label}: page scrolls sideways (scrollWidth ${root.scrollWidth} > clientWidth ${root.clientWidth})`);
            }
        },
    };
}

/**
 * On small screens kornte replaces the view buttons with a dropdown (.o_cp_switch_buttons).
 * The partner action opens as kanban there, so the phone tour switches to the list first.
 */
function switchToListOnSmall() {
    return [
        { trigger: ".o_cp_switch_buttons button", run: "click" },
        {
            trigger: ".dropdown-item",
            run() {
                const item = [...document.querySelectorAll(".dropdown-item")].find(
                    (el) => el.textContent.trim() === "List"
                );
                if (!item) {
                    throw new Error("List entry not found in the view switcher");
                }
                item.click();
            },
        },
    ];
}

function makeSteps(width, small) {
    return () => [
        assertViewport(width),
        assertNoOverflow("home"),
        ...(small ? switchToListOnSmall() : []),
        // one list view
        { trigger: ".o_list_renderer" },
        assertNoOverflow("list"),
        // one form view, opened from the list
        { trigger: ".o_data_row .o_data_cell", run: "click" },
        { trigger: ".o_form_view" },
        assertNoOverflow("form"),
        // chatter is rendered and has a size
        {
            trigger: ".o-mail-Chatter",
            run() {
                const chatter = document.querySelector(".o-mail-Chatter");
                if (!chatter || chatter.getBoundingClientRect().width <= 0) {
                    throw new Error("chatter is not visible");
                }
            },
        },
        assertNoOverflow("form with chatter"),
    ];
}

const VIEWPORTS = [
    { name: "orb_responsive_desktop_tour", width: 1440, small: false },
    { name: "orb_responsive_tablet_tour", width: 1024, small: false },
    { name: "orb_responsive_mobile_tour", width: 390, small: true },
];

for (const { name, width, small } of VIEWPORTS) {
    registry.category("web_tour.tours").add(name, {
        url: "/kornte/action-base.action_partner_form",
        steps: makeSteps(width, small),
    });
}
