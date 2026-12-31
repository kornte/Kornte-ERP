/**
 * Browser tours for the Phase 4 personal workspace UI.
 * Server state is checked by the Python tests in tests/test_workspace_ui.py.
 */
import { registry } from "@web/core/registry";

function openSettings() {
    return [
        { trigger: ".kornte_appearance_toggle", run: "click" },
        { trigger: ".kornte_workspace" },
    ];
}

registry.category("web_tour.tours").add("orb_workspace_profiles_tour", {
    url: "/kornte",
    steps: () => [
        ...openSettings(),
        { trigger: ".kornte_workspace input[aria-label='Name for the current look']", run: "edit Tour look" },
        { trigger: ".kornte_workspace button:contains('Save current look as profile')", run: "click" },
        { trigger: ".kornte_workspace__profiles li:contains('Tour look')" },
        { trigger: "button[aria-label='Rename Tour look']", run: "click" },
        { trigger: "input[aria-label='New name for Tour look']", run: "edit Tour look renamed" },
        { trigger: ".kornte_workspace button:contains('Save name')", run: "click" },
        { trigger: "button[aria-label='Duplicate Tour look renamed']", run: "click" },
        { trigger: ".kornte_workspace__profiles li:contains('Tour look renamed (copy)')" },
        { trigger: "button[aria-label='Delete Tour look renamed (copy)']", run: "click" },
        { trigger: ".kornte_workspace__profiles li:contains('Tour look renamed')" },
    ],
});

registry.category("web_tour.tours").add("orb_workspace_switch_tour", {
    steps: () => [
        ...openSettings(),
        { trigger: "button[aria-label='Apply Wide look']", run: "click", expectUnloadPage: true },
        { trigger: "html[data-obs-layout='wide']" },
    ],
});

registry.category("web_tour.tours").add("orb_workspace_favourites_tour", {
    url: "/kornte",
    steps: () => [
        { trigger: ".kornte_sidebar" },
        // Opening the Settings app shows its menus; each leaf menu has a star.
        { trigger: ".kornte_shell_group[title='Settings']", run: "click" },
        { trigger: ".kornte_shell_row .kornte_shell_star:not(.is-on)", run: "click" },
        { trigger: ".kornte_workspace_nav .kornte_shell_link" },
        { trigger: ".kornte_shell_star.is-on" },
    ],
});

registry.category("web_tour.tours").add("orb_workspace_pin_tour", {
    steps: () => [
        { trigger: ".o_form_view" },
        { trigger: ".o_cp_action_menus .dropdown-toggle", run: "click" },
        { trigger: ".o_kornte_pin_record:contains('Pin record')", run: "click" },
        // Wait until the pin is saved and listed in the workspace nav, so the menu is reopened with fresh state.
        { trigger: ".kornte_workspace_nav__title:contains('Pinned')" },
        { trigger: ".o_cp_action_menus .dropdown-toggle", run: "click" },
        { trigger: ".o_kornte_pin_record:contains('Unpin record')" },
    ],
});

registry.category("web_tour.tours").add("orb_workspace_nav_tour", {
    url: "/kornte",
    steps: () => [
        { trigger: ".kornte_workspace_nav .kornte_shell_link[title='Kornte Tour Partner']" },
    ],
});

registry.category("web_tour.tours").add("orb_workspace_landing_tour", {
    url: "/kornte",
    steps: () => [{ trigger: ".o_list_view" }],
});

registry.category("web_tour.tours").add("orb_workspace_lock_tour", {
    url: "/kornte",
    steps: () => [
        ...openSettings(),
        { trigger: ".kornte_workspace .alert-info:contains('locked')" },
        { trigger: "select#kornte_landing_menu:disabled" },
        {
            // The layout cards hide their radios, so the visible card label is the step's target.
            trigger: "label[for='obs_layout_wide']",
            run() {
                const input = document.getElementById("obs_layout_wide");
                if (!input || !input.disabled) {
                    throw new Error("the Wide layout card is not disabled under the administrator's lock");
                }
            },
        },
        { trigger: "input[name='color_scheme'][value='dark']:not(:disabled)" },
    ],
});

registry.category("web_tour.tours").add("orb_workspace_phone_tour", {
    url: "/kornte",
    steps: () => [
        { trigger: ".kornte_appearance_toggle", run: "click" },
        { trigger: ".kornte_workspace button:contains('Save current look as profile')" },
        {
            trigger: ".kornte_workspace",
            run: () => {
                if (document.documentElement.scrollWidth > window.innerWidth + 1) {
                    throw new Error("The settings dialog causes horizontal scrolling on a phone-sized screen.");
                }
            },
        },
    ],
});
