/** @kornte-module **/

import { registry } from "@web/core/registry";

/**
 * Phase 7 (PF-2): style recalculation timing. Each measurement forces a full style recalc by
 * toggling a body class (dirtying the style tree) and reading computed style on every element.
 * Results are logged as "KORNTE_PERF ..." lines in the run log; scripts/perf_report.py parses them.
 */

function measure(page) {
    const elements = document.querySelectorAll("*");
    const samples = [];
    for (let i = 0; i < 5; i++) {
        document.body.classList.toggle("orb_perf_probe");
        const t0 = performance.now();
        let sink = 0;
        for (const el of elements) {
            sink += getComputedStyle(el).display.length;
        }
        samples.push(performance.now() - t0);
        document.body.classList.toggle("orb_perf_probe");
    }
    samples.sort((a, b) => a - b);
    const median = samples[Math.floor(samples.length / 2)];
    const width = window.innerWidth;
    console.log(
        `KORNTE_PERF page=${page} width=${width} nodes=${elements.length} median_ms=${median.toFixed(2)} samples=${samples.map((s) => s.toFixed(2)).join(",")}`
    );
    return { nodes: elements.length, median };
}

registry.category("web_tour.tours").add("orb_perf_home_tour", {
    url: "/kornte",
    steps: () => [
        {
            trigger: ".o_main_navbar",
            run() {
                measure("home");
            },
        },
    ],
});

registry.category("web_tour.tours").add("orb_perf_form_tour", {
    url: "/kornte/action-base.action_partner_form",
    steps: () => [
        { trigger: ".o_list_renderer" },
        {
            trigger: ".o_list_renderer",
            run() {
                measure("list");
            },
        },
        { trigger: ".o_data_row .o_data_cell", run: "click" },
        { trigger: ".o_form_view" },
        {
            trigger: ".o_form_view",
            run() {
                measure("form");
            },
        },
    ],
});
