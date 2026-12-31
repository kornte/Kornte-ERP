/**
 * Per-user appearance: workspace layout, navigation style, typography, density,
 * corner radius and app icons.
 *
 * Values come from `user.settings`. Enumerated values are written as data
 * attributes on <html>, and appearance.scss turns them into CSS. Typography
 * token values come from tokens/tokens.js and are written as CSS custom
 * properties. Changes are saved from the settings dialog and applied after a
 * reload. Default values add no rules.
 */
import { registry } from "@web/core/registry";
import { session } from "@web/session";
import { user } from "@web/core/user";
import {
    DEFAULT_TYPOGRAPHY_PRESET,
    FIGURES,
    FONT_FAMILIES,
    LETTER_SPACINGS,
    LINE_HEIGHTS,
    TEXT_SIZES,
    TYPOGRAPHY_PRESETS,
} from "../tokens/tokens";

/**
 * The layouts this installation offers, from the server catalogue (`session.kornte.layouts`).
 * This list used to be written out here as well, which meant a layout added on the server was
 * silently replaced by "classic" in the browser: the client's copy rejected it. The catalogue is now
 * the only source, and a value the server does not offer falls back to the default.
 */
function catalogueLayoutCodes() {
    const layouts = (session.kornte && session.kornte.layouts) || [];
    if (!layouts.length) {
        return ["classic"];
    }
    return layouts.map((layout) => layout.code);
}

const OPTION_VALUES = Object.freeze({
    obs_layout: catalogueLayoutCodes(),
    obs_nav_style: ["standard", "compact", "flat"],
    obs_typography: Object.keys(TYPOGRAPHY_PRESETS),
    obs_type_family: Object.keys(FONT_FAMILIES),
    obs_text_size: Object.keys(TEXT_SIZES),
    obs_line_height: Object.keys(LINE_HEIGHTS),
    obs_letter_spacing: Object.keys(LETTER_SPACINGS),
    obs_figures: Object.keys(FIGURES),
    obs_density: ["comfortable", "compact"],
    obs_radius: ["square", "subtle", "rounded"],
    obs_app_icon_style: ["rounded", "circle", "square", "flat"],
    obs_home_style: ["grid", "tiles", "launcher", "directory"],
});

const DEFAULTS = Object.freeze({
    obs_layout: "classic",
    obs_nav_style: "standard",
    obs_typography: DEFAULT_TYPOGRAPHY_PRESET,
    obs_type_family: "preset",
    obs_text_size: "preset",
    obs_line_height: "preset",
    obs_letter_spacing: "preset",
    obs_figures: "preset",
    obs_density: "comfortable",
    obs_radius: "rounded",
    obs_app_icon_style: "rounded",
    obs_home_style: "grid",
});

const ATTRIBUTE_NAMES = Object.freeze({
    obs_layout: "data-obs-layout",
    obs_nav_style: "data-obs-nav",
    obs_typography: "data-obs-typography",
    obs_type_family: "data-obs-font",
    obs_text_size: "data-obs-text-size",
    obs_line_height: "data-obs-line-height",
    obs_letter_spacing: "data-obs-letter-spacing",
    obs_figures: "data-obs-figures",
    obs_density: "data-obs-density",
    obs_radius: "data-obs-radius",
    obs_app_icon_style: "data-obs-app-icons",
    obs_home_style: "data-obs-home",
});

/** The value the server resolved for this user, or the user's own choice if the server sent none. */
function resolved(settings, field) {
    if (field === "obs_typography") {
        return settings.obs_effective_typography || settings.obs_typography;
    }
    return settings[field];
}

/** Returns { attribute: value } for the given settings. Unknown values fall back to the default. */
export function appearanceAttributes(settings = {}) {
    const attributes = {};
    for (const [field, attribute] of Object.entries(ATTRIBUTE_NAMES)) {
        const value = resolved(settings, field);
        attributes[attribute] = OPTION_VALUES[field].includes(value) ? value : DEFAULTS[field];
    }
    return attributes;
}

/**
 * CSS custom properties for the typography preset, with the user's fine-tuning on top.
 * `choices` holds the detailed option keys (font, size, lineHeight, tracking, figures). "preset" or a
 * missing key keeps the preset's value. Where the preset keeps the page default (null), the value is
 * read from the page itself, so "standard" agrees with what kornte renders.
 */
export function typographyVariables(presetKey, pageDefaults, choices = {}) {
    const preset = TYPOGRAPHY_PRESETS[presetKey] || TYPOGRAPHY_PRESETS[DEFAULT_TYPOGRAPHY_PRESET];
    const pick = (table, key, fallback) => (key && table[key]) || fallback;
    return {
        "--obs-type-family": pick(FONT_FAMILIES, choices.font, preset.family || pageDefaults.family),
        "--obs-type-size": pick(TEXT_SIZES, choices.size, preset.size || pageDefaults.size),
        "--obs-type-line-height": pick(LINE_HEIGHTS, choices.lineHeight, preset.lineHeight || pageDefaults.lineHeight),
        "--obs-type-tracking": pick(LETTER_SPACINGS, choices.tracking, preset.tracking || "normal"),
        "--obs-type-numerals": pick(FIGURES, choices.figures, preset.numerals || "normal"),
    };
}

/** True when any fine-tuning option differs from the preset, so the typography rules apply. */
export function hasTypographyChoices(attributes) {
    return ["data-obs-font", "data-obs-text-size", "data-obs-line-height", "data-obs-letter-spacing", "data-obs-figures"]
        .some((attribute) => attributes[attribute] && attributes[attribute] !== "preset");
}

function pageTypographyDefaults() {
    const style = getComputedStyle(document.body);
    return { family: style.fontFamily, size: style.fontSize, lineHeight: style.lineHeight };
}

export function applyAppearance(settings = user.settings, root = document.documentElement) {
    const attributes = appearanceAttributes(settings);
    // Read the page defaults first. The typography rules in appearance.scss depend on
    // the attribute and the variables, so they must be set after the defaults are read.
    const choices = {
        font: attributes["data-obs-font"],
        size: attributes["data-obs-text-size"],
        lineHeight: attributes["data-obs-line-height"],
        tracking: attributes["data-obs-letter-spacing"],
        figures: attributes["data-obs-figures"],
    };
    const variables = typographyVariables(attributes["data-obs-typography"], pageTypographyDefaults(), choices);
    for (const [name, value] of Object.entries(variables)) {
        root.style.setProperty(name, value);
    }
    for (const [attribute, value] of Object.entries(attributes)) {
        root.setAttribute(attribute, value);
    }
    root.toggleAttribute("data-obs-type-custom", hasTypographyChoices(attributes));
}

export const kornteAppearanceService = {
    start() {
        applyAppearance();
        return {};
    },
};

registry.category("services").add("kornte_appearance", kornteAppearanceService);
