import { registry } from "@web/core/registry";
import { user } from "@web/core/user";
import { COLOUR_PRESETS, DEFAULT_COLOUR_PRESET } from "../tokens/tokens";

const serviceRegistry = registry.category("services");

function cleanColor(value, fallback) {
    if (typeof value !== "string") {
        return fallback;
    }
    const color = value.trim();
    if (/^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$/.test(color)) {
        return color;
    }
    if (/^(rgb|rgba|hsl|hsla)\(/i.test(color)) {
        return color;
    }
    return fallback;
}

function cleanBackground(value, fallback) {
    if (typeof value !== "string") {
        return fallback;
    }
    const background = value.trim();
    if (/^linear-gradient\(/i.test(background) || /^radial-gradient\(/i.test(background)) {
        return background;
    }
    return cleanColor(background, fallback);
}

function normalizedText(el) {
    return (el.textContent || "").replace(/\s+/g, " ").trim().toLowerCase();
}

function hidekornteUserMenuLinks() {
    // Automatic on install: hide only external Help links if present.
    // Standard My Account (/my/home & Kornte platform account integration),
    // Shortcuts, Online, My Preferences/Profile, Log out, and custom items stay intact.
    const candidates = document.querySelectorAll(
        ".o_user_menu *, .o_user_menu_mobile *, .o_menu_systray .dropdown-menu *, .o-dropdown--menu *"
    );
    candidates.forEach((el) => {
        if (!(el instanceof HTMLElement)) {
            return;
        }
        const text = normalizedText(el);
        const title = (el.getAttribute("title") || "").toLowerCase();
        const isHelp = text === "help" || text === "kornte help" || title === "help";
        if (isHelp) {
            const row =
                el.closest(".dropdown-item, .o-dropdown-item, .o-dropdown--item, li, a, button") || el;
            row.classList.add("d-none", "kornte-hidden-kornte-link");
            row.setAttribute("aria-hidden", "true");
            row.style.setProperty("display", "none", "important");
        }
    });
}

function ensureFullscreenToggle() {
    const systray = document.querySelector(".o_main_navbar .o_menu_systray");
    if (!systray || systray.querySelector(".kornte_fullscreen_toggle")) {
        return;
    }
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "btn border-0 px-2 kornte_fullscreen_toggle";
    btn.title = "Toggle fullscreen";
    btn.setAttribute("aria-label", "Toggle fullscreen");
    btn.innerHTML = '<i class="fa fa-expand" aria-hidden="true"></i>';
    btn.addEventListener("click", async (ev) => {
        ev.preventDefault();
        ev.stopPropagation();
        try {
            if (!document.fullscreenElement) {
                await document.documentElement.requestFullscreen();
                btn.innerHTML = '<i class="fa fa-compress" aria-hidden="true"></i>';
            } else {
                await document.exitFullscreen();
                btn.innerHTML = '<i class="fa fa-expand" aria-hidden="true"></i>';
            }
        } catch (error) {
            console.warn("Kornte fullscreen toggle failed", error);
        }
    });
    document.addEventListener("fullscreenchange", () => {
        btn.innerHTML = document.fullscreenElement
            ? '<i class="fa fa-compress" aria-hidden="true"></i>'
            : '<i class="fa fa-expand" aria-hidden="true"></i>';
    });
    systray.prepend(btn);
}

function applyBrandCleanup() {
    // General backend branding cleanup outside the user menu.
    document.querySelectorAll(".o_brand_promotion, .o_sub_menu_footer, .o_enterprise_label").forEach((el) => {
        el.classList.add("d-none");
    });
    hidekornteUserMenuLinks();
}

function childLabel(el) {
    const clone = el.cloneNode(true);
    clone.querySelectorAll(".badge, .o_badge, .fa, i, svg").forEach((n) => n.remove());
    return (clone.textContent || "").replace(/\s+/g, " ").trim();
}

function sortChildrenByText(container, selector, options = {}) {
    if (!container || container.dataset.kornteSorting === "1") {
        return;
    }
    let children = [...container.children].filter((el) => !selector || el.matches(selector));
    children = children.filter((el) => childLabel(el));
    if (children.length < 2) {
        return;
    }
    const pinned = [];
    const normal = [];
    for (const el of children) {
        const label = childLabel(el).toLowerCase();
        if (options.pinAll && label === "all") {
            pinned.push(el);
        } else {
            normal.push(el);
        }
    }
    const sortedNormal = [...normal].sort((a, b) =>
        childLabel(a).localeCompare(childLabel(b), undefined, {
            sensitivity: "base",
            numeric: true,
        })
    );
    const sorted = [...pinned, ...sortedNormal];
    const changed = sorted.some((el, idx) => el !== children[idx]);
    if (!changed) {
        return;
    }
    container.dataset.kornteSorting = "1";
    sorted.forEach((el) => container.appendChild(el));
    delete container.dataset.kornteSorting;
}

function sortBackendSidebars() {
    // Settings sidebar blocks, e.g. General Settings, Inventory, Invoicing, Fleet.
    document.querySelectorAll(
        ".settings_tab, .o_setting_container .settings_tab, .o_settings_container .settings_tab, " +
        ".o_base_settings .settings_tab, .o_base_settings .settings, .o_setting_search"
    ).forEach((container) => {
        sortChildrenByText(container, ":scope > .tab, :scope > a, :scope > div, :scope > button");
    });

    // Extra robust pass for framework variants with left settings/app sidebars.
    document.querySelectorAll(
        "aside .list-group, aside nav, .o_form_view .o_setting_container > .settings_tab, " +
        ".o_control_panel .o_cp_sidebar, .o_app_settings_sidebar, .o_apps_sidebar, " +
        ".o_web_settings_dashboard .list-group, .o_menu_sections .dropdown-menu"
    ).forEach((container) => {
        sortChildrenByText(container, ":scope > a, :scope > button, :scope > div, :scope > li");
    });

    // Apps page categories: keep All first, sort the remaining categories alphabetically.
    document.querySelectorAll(
        ".o_search_panel_section .list-group, .o_search_panel_category .list-group, " +
        ".o_search_panel .list-group, .o_apps .o_search_panel .list-group, " +
        ".o_kanban_renderer .o_search_panel .list-group"
    ).forEach((container) => {
        sortChildrenByText(container, ":scope > a, :scope > button, :scope > div, :scope > li", { pinAll: true });
    });
}

export const kornteThemeOptionsService = {
    start() {
        const settings = user.settings || {};
        // The server resolves "company" to the company default, so this is always a real preset.
        const selected = settings.obs_effective_theme_preset || settings.obs_theme_preset || DEFAULT_COLOUR_PRESET;
        const defaultPreset = COLOUR_PRESETS[DEFAULT_COLOUR_PRESET] || COLOUR_PRESETS.deep_navy;
        const preset = selected === "custom" ? defaultPreset : (COLOUR_PRESETS[selected] || defaultPreset);
        const root = document.documentElement;
        const topBg = selected === "custom" ? cleanColor(settings.obs_topnav_bg_color, preset.top) : preset.top;
        const topText = selected === "custom" ? cleanColor(settings.obs_topnav_text_color, preset.text) : preset.text;
        const topHover = selected === "custom" ? cleanColor(settings.obs_topnav_hover_color, preset.hover) : preset.hover;
        const topBorder = selected === "custom" ? cleanColor(settings.obs_topnav_border_color, preset.border) : preset.border;
        const homeBg = selected === "custom" ? cleanBackground(settings.obs_home_bg_gradient || settings.obs_home_bg_color, preset.home) : preset.home;
        const iconStart = selected === "custom" ? cleanColor(settings.obs_icon_gradient_start, preset.iconStart) : preset.iconStart;
        const iconEnd = selected === "custom" ? cleanColor(settings.obs_icon_gradient_end, preset.iconEnd) : preset.iconEnd;

        root.style.setProperty("--obs-topnav-bg", topBg);
        root.style.setProperty("--obs-topnav-color", topText);
        root.style.setProperty("--obs-topnav-hover-bg", topHover);
        root.style.setProperty("--obs-topnav-border", topBorder);
        root.style.setProperty("--obs-home-bg", homeBg);
        root.style.setProperty("--obs-icon-bg", `linear-gradient(135deg, ${iconStart} 0%, ${iconEnd} 100%)`);
        root.style.setProperty("--homeMenu-bg-image", "none");
        root.style.setProperty("--homeMenuCaption-color", topText);

        document.body.classList.add("obs_brand_clean", "obs_theme_ready");
        // Run the passes once per frame, not once per DOM mutation. A pass that finds
        // nothing to change makes no DOM edits, so the observer does not loop.
        let frameQueued = false;
        const runPasses = () => {
            frameQueued = false;
            applyBrandCleanup();
            ensureFullscreenToggle();
            sortBackendSidebars();
        };
        const schedulePasses = () => {
            if (!frameQueued) {
                frameQueued = true;
                requestAnimationFrame(runPasses);
            }
        };
        schedulePasses();
        const observer = new MutationObserver(schedulePasses);
        observer.observe(document.body, { childList: true, subtree: true });
        return {
            stop: () => {
                observer.disconnect();
                frameQueued = false;
            },
        };
    },
};

serviceRegistry.add("kornte_theme_options", kornteThemeOptionsService);
