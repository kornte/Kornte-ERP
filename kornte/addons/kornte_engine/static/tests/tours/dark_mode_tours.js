/** @kornte-module **/

import { registry } from "@web/core/registry";

function darkBundleReady() {
    return {
        trigger: "body.o_web_client",
        run() {
            const darkCss = [...document.styleSheets].some((sheet) => /web\.assets_web_dark/.test(sheet.href || ""));
            if (!darkCss) throw new Error("The dark-mode asset bundle is not loaded.");
        },
    };
}

registry.category("web_tour.tours").add("orb_dark_form_tour", {
    steps: () => [darkBundleReady(), { trigger: ".o_form_view" }, { trigger: ".o-mail-Form-chatter" }],
});
registry.category("web_tour.tours").add("orb_dark_views_tour", {
    steps: () => [darkBundleReady(), { trigger: ".o_kanban_view, .o_list_view" }],
});
registry.category("web_tour.tours").add("orb_dark_calendar_tour", {
    steps: () => [darkBundleReady(), { trigger: ".o_calendar_view" }],
});
registry.category("web_tour.tours").add("orb_dark_chart_tour", {
    steps: () => [darkBundleReady(), { trigger: ".o_graph_view" }],
});
registry.category("web_tour.tours").add("orb_dark_launcher_tour", {
    steps: () => [darkBundleReady(), { trigger: "body.o_web_client" }],
});
registry.category("web_tour.tours").add("orb_dark_directory_tour", {
    steps: () => [darkBundleReady(), { trigger: "body.o_web_client" }],
});
