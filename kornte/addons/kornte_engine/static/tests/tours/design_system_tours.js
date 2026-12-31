/** @kornte-module **/

import { registry } from "@web/core/registry";

// Exercise the supported app-specific presentation extension without changing
// business logic or installing a second component framework.
registry.category("kornte_engine.form_sections").add("kornte_ui_test_section", {
    icon: "fa-check",
    description: "A shared section supplied by the Kornte Pro extension point.",
    collapsible: true,
    collapsed: false,
});

registry.category("web_tour.tours").add("kornte_design_system_form_tour", {
    steps: () => [
        { trigger: ".o_form_view .kornte_form_section" },
        {
            trigger: ".kornte_form_section__title",
            run() {
                const section = document.querySelector(".o_form_view .kornte_form_section");
                const title = section?.querySelector(".kornte_form_section__title");
                const description = section?.querySelector(".kornte_form_section__description");
                const icon = section?.querySelector(".kornte_form_section__icon .fa-check");
                const fieldWidgets = section?.querySelectorAll(".kornte_form_section__body .o_field_widget");
                const sectionCount = document.querySelectorAll(".o_form_view .kornte_form_section").length;
                const rootStyle = getComputedStyle(document.documentElement);
                if (title?.textContent.trim() !== "Kornte UI verification") {
                    throw new Error("The shared form section did not preserve its native title.");
                }
                if (!description || !icon || !fieldWidgets || fieldWidgets.length < 3 || sectionCount < 2) {
                    throw new Error("Section extension metadata, nested sections, or native field widgets are missing.");
                }
                if (!rootStyle.getPropertyValue("--kornte-ui-accent").trim()) {
                    throw new Error("Kornte Pro design tokens were not loaded.");
                }
            },
        },
        { trigger: ".o_form_view .o_notebook .nav-link" },
        { trigger: ".o-mail-Form-chatter" },
        { trigger: ".kornte_form_section__toggle", run: "click" },
        {
            trigger: ".kornte_form_section.is-collapsed .kornte_form_section__body[aria-hidden='true']",
            run() {
                const body = document.querySelector(".kornte_form_section__body");
                if (getComputedStyle(body).display !== "none") {
                    throw new Error("The accessible section toggle did not collapse its content.");
                }
            },
        },
        { trigger: ".kornte_form_section__toggle", run: "click" },
        {
            trigger: ".kornte_form_section:not(.is-collapsed) .kornte_form_section__body[aria-hidden='false']",
        },
    ],
});

registry.category("web_tour.tours").add("kornte_design_system_list_tour", {
    steps: () => [
        { trigger: ".o_list_view .o_list_renderer .o_list_table" },
        {
            trigger: ".o_list_view .o_list_renderer .o_list_table > thead > tr > th",
            run() {
                const table = document.querySelector(".o_list_view .o_list_table");
                const row = table?.querySelector("tbody tr.o_data_row");
                const token = getComputedStyle(document.documentElement)
                    .getPropertyValue("--kornte-ui-table-head-bg")
                    .trim();
                if (!row || !token) {
                    throw new Error("The native Kornte list table or Kornte table tokens are missing.");
                }
            },
        },
    ],
});

registry.category("web_tour.tours").add("kornte_design_system_activity_tour", {
    steps: () => [
        { trigger: ".o-mail-Form-chatter .o-mail-ActivityList" },
        { trigger: ".o-mail-ActivityList > .d-flex", run: "click" },
        {
            trigger: ".o-mail-Activity",
            run() {
                const activity = document.querySelector(".o-mail-Activity");
                if (!activity) {
                    throw new Error("The standard planned activity did not render in chatter.");
                }
                if (getComputedStyle(activity).borderTopStyle !== "solid") {
                    throw new Error("The shared activity styling did not apply.");
                }
            },
        },
    ],
});

registry.category("web_tour.tours").add("kornte_design_system_product_relations_tour", {
    steps: () => [
        { trigger: ".o_form_view" },
        {
            trigger: ".o-form-buttonbox .oe_stat_button",
            run() {
                const button = document.querySelector(".o-form-buttonbox .oe_stat_button");
                if (!button) {
                    throw new Error("The standard product smart button is missing.");
                }
            },
        },
        {
            trigger: ".o_notebook .nav-link",
            run() {
                const tab = [...document.querySelectorAll(".o_notebook .nav-link")].find((node) =>
                    node.textContent.includes("Attributes & Variants")
                );
                if (!tab) {
                    throw new Error("The standard product variants notebook tab is missing.");
                }
                tab.click();
            },
        },
        {
            trigger: ".o_field_x2many .o_list_renderer .o_list_table",
            run() {
                const table = document.querySelector(".o_field_x2many .o_list_renderer .o_list_table");
                if (!table?.querySelector("tbody tr.o_data_row")) {
                    throw new Error("The native relational list did not render its existing attribute line.");
                }
            },
        },
        { trigger: ".o_form_button_edit", run: "click" },
        {
            trigger: ".o_field_x2many .o_list_renderer",
            run() {
                const renderer = document.querySelector(".o_field_x2many .o_list_renderer");
                const addLine = renderer?.querySelector(".o_field_x2many_list_row_add a, .o_list_button_add");
                if (!addLine) {
                    throw new Error("The editable native x2many list lost its Add line action.");
                }
            },
        },
    ],
});

registry.category("web_tour.tours").add("kornte_design_system_light_tokens_tour", {
    steps: () => [
        { trigger: ".o_form_view .kornte_form_section" },
        {
            trigger: ".kornte_form_section__title",
            run() {
                const probe = document.createElement("div");
                probe.style.backgroundColor = "var(--kornte-ui-surface)";
                document.body.append(probe);
                const rgb = getComputedStyle(probe).backgroundColor.match(/\d+/g)?.map(Number);
                probe.remove();
                if (!rgb || Math.min(...rgb.slice(0, 3)) < 220) {
                    throw new Error("Kornte Pro light surface tokens did not resolve in light mode.");
                }
            },
        },
    ],
});

registry.category("web_tour.tours").add("kornte_design_system_dark_tokens_tour", {
    steps: () => [
        { trigger: "body.o_web_client" },
        {
            trigger: ".o_form_view .kornte_form_section",
            run() {
                const darkBundle = [...document.styleSheets].some((sheet) =>
                    /web\.assets_web_dark/.test(sheet.href || "")
                );
                const probe = document.createElement("div");
                probe.style.backgroundColor = "var(--kornte-ui-surface)";
                document.body.append(probe);
                const rgb = getComputedStyle(probe).backgroundColor.match(/\d+/g)?.map(Number);
                probe.remove();
                if (!darkBundle || !rgb || Math.max(...rgb.slice(0, 3)) > 80) {
                    throw new Error("Kornte Pro dark design tokens did not resolve in the dark asset bundle.");
                }
            },
        },
    ],
});

registry.category("web_tour.tours").add("kornte_design_system_mobile_form_tour", {
    steps: () => [
        { trigger: ".o_form_view .kornte_form_section" },
        {
            trigger: ".kornte_form_section__title",
            run() {
                const section = document.querySelector(".kornte_form_section");
                const sheet = document.querySelector(".o_form_sheet");
                const sectionRect = section.getBoundingClientRect();
                const sheetRect = sheet?.getBoundingClientRect();
                if (!sheetRect || sectionRect.left < sheetRect.left - 1 || sectionRect.right > sheetRect.right + 1) {
                    throw new Error("The responsive form section overflows its Kornte sheet.");
                }
            },
        },
        { trigger: ".o-mail-Form-chatter" },
    ],
});
