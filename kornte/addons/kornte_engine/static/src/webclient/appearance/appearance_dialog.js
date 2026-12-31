/**
 * Settings dialog, opened from the top-navigation gear button.
 * Saves the user's appearance settings, then reloads so the page
 * picks up the new attributes and the light or dark bundle.
 */
import { Component, useState } from "@kornte/owl";
import { browser } from "@web/core/browser/browser";
import { cookie } from "@web/core/browser/cookie";
import { Dialog } from "@web/core/dialog/dialog";
import { _t } from "@web/core/l10n/translation";
import { rpc } from "@web/core/network/rpc";
import { registry } from "@web/core/registry";
import { session } from "@web/session";
import { user } from "@web/core/user";
import { useBus, useService } from "@web/core/utils/hooks";
import { WorkspaceSection } from "../workspace/workspace_section";
import { typographyVariables } from "./appearance_service";
import { DEFAULT_TYPOGRAPHY_PRESET, TYPOGRAPHY_PRESETS } from "../tokens/tokens";

/** Sections and fields shown in the dialog. Labels are translated when the dialog opens. */
// Controls that stay editable under the administrator's look lock.
const UNLOCKED_FIELDS = ["color_scheme", "obs_chatter_position", "obs_chatter_width", "obs_chatter_density"];

/**
 * Layout choices, straight from the server catalogue delivered in the session. A layout that has
 * been retired server-side never reaches this list, so it cannot be selected by an out-of-date tab.
 */
function layoutOptions() {
    const catalogue = (session.kornte && session.kornte.layouts) || [];
    return catalogue.map((layout) => ({
        value: layout.code,
        thumb: layout.css_class.replace("kornte-layout-", ""),
        label: layout.name,
        description: layout.summary || "",
    }));
}

function sections() {
    return [
        {
            title: _t("Appearance"),
            layout: "three",
            fields: [
                {
                    name: "color_scheme", type: "radio", label: _t("Colour mode"),
                    options: [
                        { value: "system", label: _t("System") },
                        { value: "light", label: _t("Light") },
                        { value: "dark", label: _t("Dark") },
                    ],
                },
                {
                    name: "obs_theme_preset", type: "select", label: _t("Colour preset"),
                    options: [
                        { value: "company", label: _t("Company default") },
                        { value: "deep_navy", label: _t("Deep Navy") },
                        { value: "royal_purple", label: _t("Royal Purple") },
                        { value: "emerald", label: _t("Emerald") },
                        { value: "ocean", label: _t("Ocean") },
                        { value: "slate", label: _t("Slate") },
                        { value: "sunset", label: _t("Sunset") },
                        { value: "custom", label: _t("Custom") },
                    ],
                },
                {
                    name: "obs_nav_style", type: "select", label: _t("Top bar style"),
                    options: [
                        { value: "standard", label: _t("Standard") },
                        { value: "compact", label: _t("Compact") },
                        { value: "flat", label: _t("Flat") },
                    ],
                },
            ],
        },
        {
            title: _t("Workspace layout"),
            fields: [
                {
                    name: "obs_layout", type: "cards", label: _t("Layout"),
                    // The catalogue is the model's (kornte.ui.layout). The web client shows what the
                    // server says exists, in the server's order, with the server's names: no layout
                    // can be offered here that has no stylesheet, and none can quietly disappear.
                    options: layoutOptions(),
                },
            ],
        },
        {
            title: _t("Home screen"),
            fields: [
                {
                    name: "obs_home_style", type: "cards", label: _t("Home screen style"),
                    options: [
                        { value: "grid", thumb: "home-grid", label: _t("Grid"), description: _t("Apps as icons in a grid.") },
                        { value: "tiles", thumb: "home-tiles", label: _t("Tiles"), description: _t("Large coloured tiles with the app name.") },
                        { value: "launcher", thumb: "home-launcher", label: _t("Launcher"), description: _t("Search, with your favourites and recent pages.") },
                        { value: "directory", thumb: "home-directory", label: _t("Directory"), description: _t("Every app in A-Z order, with its menus listed.") },
                    ],
                },
            ],
        },
        {
            title: _t("Colours"),
            fields: [
                { name: "obs_topnav_bg_color", type: "color", label: _t("Top bar background"), custom: true },
                { name: "obs_topnav_text_color", type: "color", label: _t("Top bar text"), custom: true },
                { name: "obs_topnav_hover_color", type: "color", label: _t("Top bar hover"), custom: true },
                { name: "obs_topnav_border_color", type: "color", label: _t("Top bar border"), custom: true },
                { name: "obs_home_bg_color", type: "color", label: _t("Home screen colour"), custom: true },
                { name: "obs_icon_gradient_start", type: "color", label: _t("App icon gradient start"), custom: true },
                { name: "obs_icon_gradient_end", type: "color", label: _t("App icon gradient end"), custom: true },
            ],
        },
        {
            title: _t("Typography"),
            preview: true,
            fields: [
                {
                    name: "obs_typography", type: "select", label: _t("Typography preset"),
                    options: [
                        { value: "company", label: _t("Company default") },
                        { value: "standard", label: _t("Standard") },
                        { value: "dense", label: _t("Dense data") },
                        { value: "comfortable", label: _t("Comfortable") },
                        { value: "large", label: _t("Large and clear") },
                        { value: "classic", label: _t("Classic sans") },
                        { value: "formal", label: _t("Formal serif") },
                    ],
                },
                {
                    name: "obs_type_family", type: "select", label: _t("Font family"),
                    options: [
                        { value: "preset", label: _t("Follow the preset") },
                        { value: "system", label: _t("System font") },
                        { value: "open_sans", label: _t("Open Sans") },
                        { value: "inter", label: _t("Inter") },
                        { value: "roboto", label: _t("Roboto") },
                        { value: "source_sans", label: _t("Source Sans 3") },
                        { value: "merriweather", label: _t("Merriweather (serif)") },
                    ],
                },
                {
                    name: "obs_text_size", type: "select", label: _t("Text size"),
                    options: [
                        { value: "preset", label: _t("Follow the preset") },
                        { value: "small", label: _t("Small") },
                        { value: "medium", label: _t("Medium") },
                        { value: "large", label: _t("Large") },
                        { value: "x_large", label: _t("Extra large") },
                    ],
                },
                {
                    name: "obs_line_height", type: "select", label: _t("Line height"),
                    options: [
                        { value: "preset", label: _t("Follow the preset") },
                        { value: "tight", label: _t("Tight") },
                        { value: "normal", label: _t("Normal") },
                        { value: "relaxed", label: _t("Relaxed") },
                    ],
                },
                {
                    name: "obs_letter_spacing", type: "select", label: _t("Letter spacing"),
                    options: [
                        { value: "preset", label: _t("Follow the preset") },
                        { value: "tight", label: _t("Tight") },
                        { value: "normal", label: _t("Normal") },
                        { value: "wide", label: _t("Wide") },
                    ],
                },
                {
                    name: "obs_figures", type: "select", label: _t("Figures"),
                    options: [
                        { value: "preset", label: _t("Follow the preset") },
                        { value: "tabular", label: _t("Tabular (figures line up in columns)") },
                        { value: "lining", label: _t("Lining") },
                        { value: "proportional", label: _t("Proportional") },
                    ],
                },
            ],
        },
        {
            title: _t("Layout details"),
            fields: [
                {
                    name: "obs_density", type: "select", label: _t("Density"),
                    options: [
                        { value: "comfortable", label: _t("Comfortable") },
                        { value: "compact", label: _t("Compact") },
                    ],
                },
                {
                    name: "obs_radius", type: "select", label: _t("Corner radius"),
                    options: [
                        { value: "square", label: _t("Square") },
                        { value: "subtle", label: _t("Subtle") },
                        { value: "rounded", label: _t("Rounded") },
                    ],
                },
            ],
        },
        {
            // Chatter presentation is the user's own choice. It is not part of the administrator's look lock.
            title: _t("Chatter"),
            fields: [
                {
                    name: "obs_chatter_position", type: "radio", label: _t("Position"),
                    options: [
                        { value: "side", label: _t("Side") },
                        { value: "bottom", label: _t("Bottom") },
                        { value: "hidden", label: _t("Hidden (Off)") },
                    ],
                },
                { name: "obs_chatter_width", type: "number", label: _t("Width (px)"), min: 320, max: 720 },
                {
                    name: "obs_chatter_density", type: "select", label: _t("Density"),
                    options: [
                        { value: "comfortable", label: _t("Comfortable") },
                        { value: "compact", label: _t("Compact") },
                    ],
                },
            ],
        },
        {
            title: _t("Apps"),
            fields: [
                {
                    name: "obs_app_icon_style", type: "select", label: _t("App icon style"),
                    options: [
                        { value: "rounded", label: _t("Rounded") },
                        { value: "circle", label: _t("Circle") },
                        { value: "square", label: _t("Square") },
                        { value: "flat", label: _t("Flat") },
                    ],
                },
            ],
        },
    ];
}

export class AppearanceDialog extends Component {
    static template = "kornte_engine.AppearanceDialog";
    static components = { Dialog, WorkspaceSection };
    static props = { close: Function };

    setup() {
        this.workspace = useService("kornte_workspace");
        useBus(this.env.bus, "KORNTE_WORKSPACE:UPDATE", () => this.render());
        this.sections = sections();
        const values = {};
        for (const section of this.sections) {
            for (const field of section.fields) {
                values[field.name] = user.settings[field.name];
            }
        }
        this.state = useState({ values, busy: false, error: "" });
        this.labels = { title: _t("Settings"), save: _t("Save"), cancel: _t("Cancel"), preview: _t("Preview") };
    }

    close() {
        this.props.close();
    }

    /**
     * Inline CSS variables for the preview, built from the draft choices with the same function the page
     * uses. The company default preset is used for "Company default", as the page does.
     */
    get previewStyle() {
        const values = this.state.values;
        const presetKey = values.obs_typography === "company"
            ? user.settings.obs_effective_typography || DEFAULT_TYPOGRAPHY_PRESET
            : values.obs_typography;
        const variables = typographyVariables(presetKey, { family: "system-ui, sans-serif", size: "0.9375rem", lineHeight: "1.5" }, {
            font: values.obs_type_family,
            size: values.obs_text_size,
            lineHeight: values.obs_line_height,
            tracking: values.obs_letter_spacing,
            figures: values.obs_figures,
        });
        return Object.entries(variables).map(([name, value]) => `${name}: ${value}`).join("; ");
    }

    /** Sample text for the preview: a sentence with figures and a short line, so every option shows. */
    get previewText() {
        return _t("Invoice 2026-0412 for 1,250.00 was paid on 3 October. Tabular figures keep totals aligned.");
    }

    /** Under the administrator's lock, every look control is read-only except the colour mode. */
    isLocked(field) {
        return this.workspace.state.locked && !UNLOCKED_FIELDS.includes(field.name);
    }

    async save() {
        if (this.state.busy) {
            return;
        }
        this.state.busy = true;
        this.state.error = "";
        try {
            await rpc("/web/dataset/call_kw/res.users.settings/set_res_users_settings", {
                model: "res.users.settings",
                method: "set_res_users_settings",
                args: [[user.settings.id]],
                kwargs: { new_settings: this.state.values, context: user.context },
            });
        } catch (error) {
            this.state.busy = false;
            this.state.error = error?.data?.message || error?.message || _t("The settings could not be saved.");
            return;
        }
        if (this.state.values.color_scheme) {
            const scheme = this.state.values.color_scheme === "system"
                ? (browser.matchMedia("(prefers-color-scheme:dark)").matches ? "dark" : "light")
                : this.state.values.color_scheme;
            cookie.set("color_scheme", scheme);
        }
        browser.location.reload();
    }
}

export class AppearanceSystray extends Component {
    static template = "kornte_engine.AppearanceSystray";
    static props = {};

    setup() {
        this.dialog = useService("dialog");
        this.label = _t("Settings");
    }

    open() {
        this.dialog.add(AppearanceDialog, {});
    }
}

registry.category("systray").add("kornte_engine.appearance", { Component: AppearanceSystray }, { sequence: 10 });
