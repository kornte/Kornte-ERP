/** @kornte-module **/

import { registry } from "@web/core/registry";

const ready = () => ({ trigger: ".o-mail-Form-chatter .o-mail-Chatter-topbar" });
const openAppearance = () => [
    { trigger: ".kornte_appearance_toggle", run: "click" },
    { trigger: ".kornte_appearance" },
];

registry.category("web_tour.tours").add("orb_chatter_settings_tour", {
    steps: () => [
        ready(),
        { trigger: ".o-we-chatter-activities-toggle", run: "click" },
        ...openAppearance(),
        { trigger: "input#obs_chatter_position_bottom", run: "click" },
        { trigger: "input#obs_chatter_width", run: "edit 500" },
        { trigger: "select#obs_chatter_density", run: "select compact" },
        { trigger: ".modal-footer button.btn-primary", run: "click" },
    ],
});

registry.category("web_tour.tours").add("orb_chatter_splitter_tour", {
    steps: () => [
        { trigger: ".o-chatter-splitter", run() {
            const split = document.querySelector(".o-chatter-splitter");
            const renderer = document.querySelector(".o_form_renderer");
            const x = renderer.getBoundingClientRect().right - 503;
            const y = split.getBoundingClientRect().top + 10;
            split.dispatchEvent(new MouseEvent("mousedown", { bubbles: true, clientX: x, clientY: y }));
            document.dispatchEvent(new MouseEvent("mousemove", { bubbles: true, clientX: x, clientY: y }));
            document.dispatchEvent(new MouseEvent("mouseup", { bubbles: true, clientX: x, clientY: y }));
        } },
    ],
});

registry.category("web_tour.tours").add("orb_chatter_reset_tour", {
    steps: () => [
        { trigger: ".o-chatter-splitter", run() { document.querySelector(".o-chatter-splitter").dispatchEvent(new MouseEvent("dblclick", { bubbles: true })); } },
    ],
});

registry.category("web_tour.tours").add("orb_chatter_shortcut_tour", {
    steps: () => [
        { trigger: "body[data-kornte-workspace='ready']" },
        { trigger: "body", run() {
            document.body.dispatchEvent(new KeyboardEvent("keydown", { key: "c", altKey: true, bubbles: true }));
        } },
        { trigger: "body.chatter-bottom" },
    ],
});
