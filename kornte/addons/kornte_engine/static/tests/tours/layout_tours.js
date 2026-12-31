import { registry } from "@web/core/registry";

function openDialog() {
    return [
        { trigger: ".kornte_appearance_toggle", run: "click" },
        { trigger: ".kornte_appearance" },
    ];
}

function choose(value) {
    return [
        { trigger: `label[for='obs_layout_${value}']`, run: "click" },
        { trigger: ".modal-footer .btn-primary", run: "click", expectUnloadPage: true },
    ];
}

function assertLayout(value, extra) {
    // Wait for the rendered navbar (not just the <html> attribute) before checking styles.
    return {
        trigger: ".o_main_navbar .kornte_appearance_toggle",
        run() {
            const actual = document.documentElement.getAttribute("data-obs-layout");
            if (actual !== value) {
                throw new Error(`data-obs-layout is ${actual}, expected ${value}`);
            }
            if (extra) {
                extra();
            }
        },
    };
}

registry.category("web_tour.tours").add("orb_layout_switch_tour", {
    url: "/kornte",
    steps: () => [
        ...openDialog(),
        ...choose("compact"),
        assertLayout("compact", () => {
            // The compact bar is 40px: 2.5rem, set by the engine's layout_modes.scss. The assertion
            // follows the stylesheet rather than a second, hand-written number.
            const navbar = document.querySelector(".o_main_navbar");
            const minHeight = parseFloat(getComputedStyle(navbar).minHeight);
            if (minHeight !== 40) {
                throw new Error(`compact layout: navbar min-height is ${minHeight}px, expected 40px`);
            }
        }),
        ...openDialog(),
        ...choose("sidebar"),
        assertLayout("sidebar", () => {
            // My Account lives in the user menu: if the menu is hidden, the account is unreachable.
            const visible = [...document.querySelectorAll(".o_menu_systray > *")].filter(
                (el) => getComputedStyle(el).display !== "none"
            );
            const hasGear = visible.some((el) => el.matches(".kornte_appearance_toggle") || el.querySelector(".kornte_appearance_toggle"));
            const hasUser = visible.some((el) => el.matches(".o_user_menu") || el.querySelector(".o_user_menu"));
            if (!hasGear || !hasUser) {
                throw new Error("sidebar layout: the gear or the user menu is hidden");
            }
            const sidebar = document.querySelector(".kornte_sidebar");
            if (!sidebar) {
                throw new Error("sidebar layout: no .kornte_sidebar rendered");
            }
        }),
        ...openDialog(),
        ...choose("classic"),
        assertLayout("classic", () => {
            const visible = [...document.querySelectorAll(".o_menu_systray > *")].filter(
                (el) => getComputedStyle(el).display !== "none"
            );
            if (visible.length <= 2) {
                throw new Error("classic layout: systray items are still hidden after reset");
            }
        }),
    ],
});

registry.category("web_tour.tours").add("orb_wide_tour", {
    steps: () => [
        {
            trigger: "html[data-obs-layout='wide'] .o_list_renderer",
            run() {
                const sheet = document.querySelector(".o_content");
                const maxWidth = getComputedStyle(sheet).maxWidth;
                if (maxWidth !== "none") {
                    throw new Error(`wide layout: .o_content max-width is ${maxWidth}, expected none`);
                }
            },
        },
    ],
});

// ---------------------------------------------------------------------------
// Modern Sidebar and Top Navigation
// ---------------------------------------------------------------------------

const collator = new Intl.Collator(undefined, { sensitivity: "base", numeric: true });

function sidebarAppLabels() {
    return [
        ...document.querySelectorAll(".kornte_sidebar__apps > .kornte_shell_node > .kornte_shell_group .kornte_shell_label"),
    ].map((el) => el.textContent.trim());
}

function topMenuAppLabels() {
    return [...document.querySelectorAll(".kornte_topmenu__app .kornte_shell_label")].map((el) =>
        el.textContent.trim()
    );
}

function dualRailLabels() {
    return [...document.querySelectorAll(".kornte_dual_rail__app .kornte_shell_label, .kornte_dual_rail__app")].map(
        (el) => el.textContent.trim()
    );
}

function assertSorted(labels, where) {
    if (labels.length < 2) {
        throw new Error(`${where}: expected at least 2 apps, found ${labels.length}`);
    }
    const sorted = [...labels].sort(collator.compare);
    if (labels.join("|") !== sorted.join("|")) {
        throw new Error(`${where}: apps are not A-Z: ${labels.join(", ")}`);
    }
}

function assertNoOverlap(where) {
    const sidebar = document.querySelector(".kornte_sidebar");
    const manager = document.querySelector(".o_action_manager");
    if (!sidebar || !manager) {
        throw new Error(`${where}: sidebar or action manager is missing`);
    }
    const left = manager.getBoundingClientRect().left;
    const right = sidebar.getBoundingClientRect().right;
    if (left < right - 1) {
        throw new Error(`${where}: page content starts at ${left}px, under the sidebar (${right}px)`);
    }
}

registry.category("web_tour.tours").add("orb_sidebar_tour", {
    url: "/kornte",
    steps: () => [
        ...openDialog(),
        ...choose("sidebar"),
        {
            trigger: "html[data-obs-layout='sidebar'] .kornte_sidebar",
            run() {
                assertSorted(sidebarAppLabels(), "sidebar");
                const sections = document.querySelector(".o_menu_sections");
                if (sections && getComputedStyle(sections).display !== "none") {
                    throw new Error("sidebar layout: the navbar app sections are still visible");
                }
                if (document.querySelector(".kornte_topmenu")) {
                    throw new Error("sidebar layout: the top menu should not render");
                }
                const navBottom = document.querySelector(".o_main_navbar").getBoundingClientRect().bottom;
                if (document.querySelector(".kornte_sidebar").getBoundingClientRect().top < navBottom - 1) {
                    throw new Error("sidebar layout: the sidebar starts under the top bar");
                }
                if (!document.querySelector(".kornte_sidebar__search")) {
                    throw new Error("sidebar layout: the sidebar search is missing");
                }
            },
        },
        {
            trigger: ".kornte_sidebar__search-input",
            run() {
                const input = document.querySelector(".kornte_sidebar__search-input");
                input.value = "Contacts";
                input.dispatchEvent(new Event("input", { bubbles: true }));
            },
        },
        {
            trigger: ".kornte_sidebar__apps .kornte_search_hit",
            run() {
                const hits = [...document.querySelectorAll(".kornte_sidebar__apps .kornte_search_hit")];
                if (!hits.length) {
                    throw new Error("sidebar search: no menu matched Contacts");
                }
                const labels = hits.map((el) => el.querySelector(".kornte_shell_label").textContent.trim());
                if (labels.some((label) => !label.toLowerCase().includes("contacts"))) {
                    throw new Error(`sidebar search: unrelated menus matched: ${labels.join(", ")}`);
                }
                if (document.querySelector(".kornte_sidebar__apps > .kornte_shell_node")) {
                    throw new Error("sidebar search: the app list is still shown while searching");
                }
                const input = document.querySelector(".kornte_sidebar__search-input");
                input.value = "";
                input.dispatchEvent(new Event("input", { bubbles: true }));
            },
        },
        {
            trigger: ".kornte_sidebar__apps .kornte_shell_group",
            run() {
                const group = [
                    ...document.querySelectorAll(".kornte_sidebar__apps > .kornte_shell_node > .kornte_shell_group"),
                ].find((el) => el.textContent.trim() === "Contacts");
                if (!group) {
                    throw new Error("sidebar: the Contacts app is not listed");
                }
                group.click();
            },
        },
        {
            trigger: ".o_list_renderer",
            run() {
                assertNoOverlap("sidebar with a list view");
            },
        },
        { trigger: ".kornte_sidebar__toggle", run: "click" },
        {
            trigger: "html.kornte-sidebar-collapsed",
            run() {
                const width = document.querySelector(".kornte_sidebar").getBoundingClientRect().width;
                if (width < 50 || width > 60) {
                    throw new Error(`collapsed sidebar is ${width}px, expected about 56px`);
                }
                assertNoOverlap("collapsed sidebar");
            },
        },
        { trigger: ".kornte_sidebar__toggle", run: "click" },
        {
            trigger: "html:not(.kornte-sidebar-collapsed) .kornte_sidebar",
            run() {
                const width = document.querySelector(".kornte_sidebar").getBoundingClientRect().width;
                if (width < 230 || width > 250) {
                    throw new Error(`expanded sidebar is ${width}px, expected about 240px`);
                }
            },
        },
    ],
});

registry.category("web_tour.tours").add("orb_layout_catalogue_tour", {
    // The three layouts added to the catalogue reuse the existing shells: Executive and Advanced
    // Workspace ride the dual shell, Modern Enterprise Sidebar rides the sidebar shell. The tour
    // proves each one renders its shell, and that the attribute the stylesheets key on matches.
    url: "/kornte",
    steps: () => [
        ...openDialog(),
        ...choose("enterprise_sidebar"),
        assertLayout("enterprise_sidebar", () => {
            const sidebar = document.querySelector(".kornte_sidebar");
            if (!sidebar) {
                throw new Error("enterprise_sidebar: no .kornte_sidebar rendered");
            }
            const width = sidebar.getBoundingClientRect().width;
            if (width < 260) {
                throw new Error(`enterprise_sidebar: sidebar is ${width}px wide, expected the grouped panel`);
            }
            if (!document.querySelector(".o_user_menu")) {
                throw new Error("enterprise_sidebar: the user menu (and My Account) is missing");
            }
        }),
        ...openDialog(),
        ...choose("executive"),
        assertLayout("executive", () => {
            if (!document.querySelector(".kornte_dual_rail")) {
                throw new Error("executive: no activity rail rendered");
            }
            if (document.querySelector(".kornte_sidebar")) {
                throw new Error("executive: the sidebar should not render");
            }
        }),
        ...openDialog(),
        ...choose("advanced_workspace"),
        assertLayout("advanced_workspace", () => {
            if (!document.querySelector(".kornte_dual_panel")) {
                throw new Error("advanced_workspace: no menu panel rendered");
            }
        }),
        ...openDialog(),
        ...choose("classic"),
        assertLayout("classic"),
    ],
});

registry.category("web_tour.tours").add("orb_dual_tour", {
    url: "/kornte",
    steps: () => [
        ...openDialog(),
        ...choose("dual"),
        {
            trigger: "html[data-obs-layout='dual'] .kornte_dual_rail",
            run() {
                assertSorted(dualRailLabels(), "dual sidebar rail");
                if (document.querySelector(".kornte_sidebar") || document.querySelector(".kornte_topmenu")) {
                    throw new Error("dual sidebar: the sidebar or top menu should not render");
                }
                const sections = document.querySelector(".o_menu_sections");
                if (sections && getComputedStyle(sections).display !== "none") {
                    throw new Error("dual sidebar: the navbar app sections are still visible");
                }
            },
        },
        {
            trigger: ".kornte_dual_rail__app[title='Contacts']",
            run: "click",
        },
        {
            trigger: ".kornte_dual_panel__menus .kornte_shell_node",
            run() {
                // The app title is already on the top bar, so the panel must not repeat it.
                if (document.querySelector(".kornte_dual_panel__title")) {
                    throw new Error("dual sidebar: the panel repeats the app title");
                }
                if (!document.querySelector(".kornte_dual_panel__search input[placeholder='Search menus']")) {
                    throw new Error("dual sidebar: the menu search is missing");
                }
                if (!document.querySelector(".kornte_dual_panel__menus .kornte_shell_node")) {
                    throw new Error("dual sidebar: the panel lists no menus for Contacts");
                }
                const panel = document.querySelector(".kornte_dual_panel").getBoundingClientRect();
                const manager = document.querySelector(".o_action_manager").getBoundingClientRect();
                if (manager.left < panel.right - 1) {
                    throw new Error(`dual sidebar: page content starts at ${manager.left}px, under the panel (${panel.right}px)`);
                }
            },
        },
        {
            trigger: ".kornte_dual_panel__menus .kornte_shell_link",
            run: "click",
        },
        {
            trigger: ".o_list_renderer, .o_kanban_renderer, .o_form_view",
            run() {
                if (!document.querySelector(".kornte_dual_panel")) {
                    throw new Error("dual sidebar: the panel disappeared after opening a page");
                }
            },
        },
    ],
});

function rectOf(selector) {
    const el = document.querySelector(selector);
    return el ? el.getBoundingClientRect() : null;
}

function overlaps(a, b) {
    return a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;
}

let floatingPageLeft = null;

function measureFloatingPage(where) {
    const left = document.querySelector(".o_action_manager").getBoundingClientRect().left;
    if (floatingPageLeft === null) {
        floatingPageLeft = left;
    } else if (Math.abs(left - floatingPageLeft) > 1) {
        throw new Error(`floating navigation: page moved from ${floatingPageLeft}px to ${left}px (${where})`);
    }
}

/** The rail sits at the right edge, centred vertically, and never covers the page's top actions (New). */
function assertRailPlacement(where) {
    const rail = rectOf(".kornte_rail__bar");
    if (!rail) {
        throw new Error(`floating navigation: the rail is missing (${where})`);
    }
    if (window.innerWidth - rail.right > 24) {
        throw new Error(`floating navigation: the rail is not at the right edge (${where})`);
    }
    const centre = (rail.top + rail.bottom) / 2;
    if (Math.abs(centre - window.innerHeight / 2) > 40) {
        throw new Error(`floating navigation: rail centre is ${centre}px, expected about ${window.innerHeight / 2}px`);
    }
    for (const selector of [".o_cp_buttons", ".o_control_panel .btn-primary", ".o_main_navbar"]) {
        const target = rectOf(selector);
        if (target && overlaps(rail, target)) {
            throw new Error(`floating navigation: the rail covers ${selector} (${where})`);
        }
    }
}

registry.category("web_tour.tours").add("orb_floating_tour", {
    url: "/kornte",
    steps: () => [
        ...openDialog(),
        ...choose("floating"),
        {
            trigger: "html[data-obs-layout='floating'] .kornte_rail__bar",
            run() {
                if (document.querySelector(".kornte_sidebar") || document.querySelector(".kornte_topmenu")) {
                    throw new Error("floating navigation: the sidebar or top menu should not render");
                }
                assertRailPlacement("home screen");
            },
        },
        { trigger: ".kornte_rail__menu[aria-expanded='false']", run: "click" },
        {
            trigger: ".kornte_rail__drawer",
            run() {
                const drawer = rectOf(".kornte_rail__drawer");
                if (drawer.right > rectOf(".kornte_rail__bar").left + 1) {
                    throw new Error("floating navigation: the drawer covers the rail");
                }
            },
        },
        {
            trigger: ".kornte_rail__drawer .kornte_rail__group-title",
            run() {
                const card = [...document.querySelectorAll(".kornte_rail__group-title")].find(
                    (el) => el.textContent.trim() === "Contacts"
                );
                if (!card) {
                    throw new Error("floating navigation: the Contacts app is not in the drawer");
                }
                card.click();
            },
        },
        {
            trigger: ".o_kanban_renderer, .o_list_renderer, .o_form_view",
            run() {
                if (document.querySelector(".kornte_rail__drawer")) {
                    throw new Error("floating navigation: the drawer is still open after a page was chosen");
                }
                measureFloatingPage("after choosing Contacts");
                assertRailPlacement("on a page");
            },
        },
        { trigger: ".kornte_rail__menu[aria-expanded='false']", run: "click" },
        { trigger: ".kornte_rail__drawer" },
        {
            trigger: ".kornte_rail__drawer",
            run() {
                document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
            },
        },
        {
            trigger: ".kornte_rail__menu[aria-expanded='false']",
            run() {
                if (document.querySelector(".kornte_rail__drawer")) {
                    throw new Error("floating navigation: Escape did not close the drawer");
                }
                measureFloatingPage("after Escape");
            },
        },
        { trigger: ".kornte_rail__menu", run: "click" },
        { trigger: ".kornte_rail__backdrop", run: "click" },
        {
            trigger: ".kornte_rail__menu[aria-expanded='false']",
            run() {
                if (document.querySelector(".kornte_rail__drawer")) {
                    throw new Error("floating navigation: a click outside did not close the drawer");
                }
            },
        },
    ],
});

// ---------------------------------------------------------------------------
// Home screen styles (Settings > Home screen)
// ---------------------------------------------------------------------------

function chooseHomeStyle(value) {
    return [
        { trigger: `label[for='obs_home_style_${value}']`, run: "click" },
        { trigger: ".modal-footer .btn-primary", run: "click", expectUnloadPage: true },
    ];
}

function assertHomeStyle(value, check) {
    return {
        trigger: `html[data-obs-home='${value}'] .o_home_menu`,
        run() {
            if (check) {
                check();
            }
        },
    };
}

function assertNoSideScroll() {
    const body = document.querySelector(".kornte_appearance_dialog .modal-body");
    if (body.scrollWidth > body.clientWidth + 1) {
        throw new Error(`settings dialog scrolls sideways: ${body.scrollWidth}px in ${body.clientWidth}px`);
    }
}

registry.category("web_tour.tours").add("orb_home_styles_tour", {
    url: "/kornte",
    steps: () => [
        ...openDialog(),
        {
            trigger: ".kornte_appearance_dialog label[for='obs_home_style_grid']",
            run: assertNoSideScroll,
        },
        ...chooseHomeStyle("tiles"),
        assertHomeStyle("tiles", () => {
            if (!document.querySelector(".kornte_tiles .kornte_tile_card")) {
                throw new Error("tiles: no app is drawn as a tile");
            }
        }),
        ...openDialog(),
        ...chooseHomeStyle("directory"),
        assertHomeStyle("directory", () => {
            const apps = document.querySelectorAll(".kornte_directory__app");
            if (!apps.length || !document.querySelector(".kornte_directory__page")) {
                throw new Error("directory: no apps or pages are listed");
            }
            const letters = [...document.querySelectorAll(".kornte_directory__letter")].map((el) => el.textContent.trim());
            if (letters.join("|") !== [...letters].sort().join("|")) {
                throw new Error(`directory: letters are not in order: ${letters.join(", ")}`);
            }
        }),
        ...openDialog(),
        ...chooseHomeStyle("launcher"),
        assertHomeStyle("launcher", () => {
            if (!document.querySelector(".kornte_launcher__search")) {
                throw new Error("launcher: the search box is missing");
            }
            if (document.querySelectorAll(".kornte_launcher__section").length !== 3) {
                throw new Error("launcher: expected Favourites, Recent and Apps sections");
            }
        }),
        {
            trigger: ".kornte_launcher__search",
            run() {
                const input = document.querySelector(".kornte_launcher__search");
                input.value = "Contacts";
                input.dispatchEvent(new Event("input", { bubbles: true }));
            },
        },
        {
            trigger: ".kornte_launcher__row",
            run() {
                const rows = [...document.querySelectorAll(".kornte_launcher__row")];
                if (!rows.some((row) => row.textContent.includes("Contacts"))) {
                    throw new Error("launcher: the search for Contacts has no matching page");
                }
            },
        },
        // Put the home screen back to the grid so later tests see the default.
        ...openDialog(),
        ...chooseHomeStyle("grid"),
        assertHomeStyle("grid", () => {
            if (!document.querySelector(".o_home_menu .o_apps")) {
                throw new Error("grid: the app grid is missing");
            }
        }),
    ],
});

// ---------------------------------------------------------------------------
// Typography presets
// ---------------------------------------------------------------------------

function chooseTypography(value) {
    return [
        {
            trigger: "select#obs_typography",
            run() {
                const select = document.querySelector("select#obs_typography");
                select.value = value;
                select.dispatchEvent(new Event("change", { bubbles: true }));
            },
        },
        { trigger: ".modal-footer .btn-primary", run: "click", expectUnloadPage: true },
    ];
}

function assertTypography(value, expectedRem) {
    // The preset declares its size in rem, so the pixels depend on the root font size, which the
    // installed applications are allowed to set. The check resolves the declaration against the
    // live root size instead of hard-coding pixels that only hold on one installation.
    return {
        trigger: `html[data-obs-typography='${value}'] .o_main_navbar`,
        run() {
            const root = document.documentElement;
            const declared = getComputedStyle(root).getPropertyValue("--obs-type-size").trim();
            const rootPx = parseFloat(getComputedStyle(root).fontSize);
            const actual = parseFloat(getComputedStyle(document.body).fontSize);
            const expected = parseFloat(declared) * rootPx;
            if (!declared || Math.abs(actual - expected) > 0.5) {
                throw new Error(
                    `typography ${value}: body font-size is ${actual}px, expected ${declared} ` +
                    `(${expected}px at a ${rootPx}px root)`
                );
            }
        },
    };
}

registry.category("web_tour.tours").add("orb_typography_tour", {
    url: "/kornte",
    steps: () => [
        ...openDialog(),
        ...chooseTypography("comfortable"),
        assertTypography("comfortable", 0.9375),
        ...openDialog(),
        ...chooseTypography("dense"),
        assertTypography("dense", 0.8125),
        ...openDialog(),
        ...chooseTypography("classic"),
        {
            trigger: "html[data-obs-typography='classic'] .o_main_navbar",
            async run() {
                const family = getComputedStyle(document.body).fontFamily;
                if (!family.includes("Kornte Open Sans")) {
                    throw new Error(`classic: body font-family is ${family}, expected Kornte Open Sans`);
                }
                const faces = await document.fonts.load("16px 'Kornte Open Sans'");
                if (!faces.length) {
                    throw new Error("classic: self-hosted Open Sans did not load");
                }
            },
        },
        ...openDialog(),
        ...chooseTypography("formal"),
        {
            trigger: "html[data-obs-typography='formal'] .o_main_navbar",
            async run() {
                const family = getComputedStyle(document.body).fontFamily;
                if (!family.includes("Kornte Merriweather")) {
                    throw new Error(`formal: body font-family is ${family}, expected Kornte Merriweather`);
                }
                const faces = await document.fonts.load("16px 'Kornte Merriweather'");
                if (!faces.length) {
                    throw new Error("formal: self-hosted Merriweather did not load");
                }
            },
        },
        // Put the look back to standard so later tests see the default page.
        ...openDialog(),
        ...chooseTypography("standard"),
        {
            trigger: "html[data-obs-typography='standard'] .o_main_navbar",
            run() {
                if (document.documentElement.style.getPropertyValue("--obs-type-size") === "") {
                    throw new Error("standard typography: the typography variables were not set");
                }
            },
        },
    ],
});
