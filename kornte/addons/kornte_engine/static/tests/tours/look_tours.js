/** @kornte-module **/

import { registry } from "@web/core/registry";

/**
 * Phase 7 (TS-2): the look settings that had no tour. The home screen style is included. Each select is changed in the appearance
 * dialog, saved (the page reloads), and the matching attribute on <html> is checked.
 */
const LOOK_CASES = [
    { key: "obs_density", value: "compact", attr: "data-obs-density" },
    { key: "obs_radius", value: "square", attr: "data-obs-radius" },
    { key: "obs_nav_style", value: "flat", attr: "data-obs-nav" },
    { key: "obs_app_icon_style", value: "circle", attr: "data-obs-app-icons" },
];

function openDialog() {
    return [
        { trigger: ".kornte_appearance_toggle", run: "click" },
        { trigger: ".kornte_appearance" },
    ];
}

function chooseSelect(key, value, attr) {
    return [
        {
            trigger: `select#${key}`,
            run() {
                const select = document.querySelector(`select#${key}`);
                select.value = value;
                select.dispatchEvent(new Event("change", { bubbles: true }));
            },
        },
        { trigger: ".modal-footer .btn-primary", run: "click", expectUnloadPage: true },
        {
            trigger: `html[${attr}='${value}'] .o_main_navbar`,
            run() {
                const actual = document.documentElement.getAttribute(attr);
                if (actual !== value) {
                    throw new Error(`${attr} is ${actual}, expected ${value}`);
                }
            },
        },
    ];
}

/**
 * The home screen style is a set of cards, not a select. The card's label is clicked, then the
 * dialog is saved and the data-obs-home attribute is checked, as for the selects above.
 */
function chooseHomeStyle(value, attr) {
    return [
        { trigger: `label[for='obs_home_style_${value}']`, run: "click" },
        { trigger: ".modal-footer .btn-primary", run: "click", expectUnloadPage: true },
        {
            trigger: `html[${attr}='${value}'] .o_main_navbar`,
            run() {
                const actual = document.documentElement.getAttribute(attr);
                if (actual !== value) {
                    throw new Error(`${attr} is ${actual}, expected ${value}`);
                }
            },
        },
    ];
}

registry.category("web_tour.tours").add("orb_look_keys_tour", {
    url: "/kornte",
    steps: () => [
        ...LOOK_CASES.flatMap((item) => [...openDialog(), ...chooseSelect(item.key, item.value, item.attr)]),
        ...openDialog(),
        ...chooseHomeStyle("tiles", "data-obs-home"),
    ],
});
