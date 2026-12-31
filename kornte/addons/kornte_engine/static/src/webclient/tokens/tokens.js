/**
 * Design tokens: the one JavaScript source for colour and typography presets.
 *
 * The Python selections in models/presets.py must list the same keys. The test
 * tests/test_presets.py checks that, so the two lists cannot drift apart.
 *
 * Colour presets are applied as CSS custom properties on <html>. Typography
 * presets set font variables, and appearance.scss reads them. Nothing else
 * hard-codes these values.
 */

export const COLOUR_PRESETS = Object.freeze({
    deep_navy: {
        home: "linear-gradient(135deg, #0A192F 0%, #112A4E 52%, #071324 100%)",
        top: "#0B1D3A",
        text: "#FFFFFF",
        hover: "#16335E",
        border: "#08152B",
        iconStart: "#1E40AF",
        iconEnd: "#0B1D3A",
    },
    royal_purple: {
        home: "linear-gradient(135deg, #55006B 0%, #650078 52%, #4A005F 100%)",
        top: "#55006B",
        text: "#FFFFFF",
        hover: "#6D0085",
        border: "#55006B",
        iconStart: "#04965D",
        iconEnd: "#03445D",
    },
    emerald: {
        home: "linear-gradient(135deg, #064E3B 0%, #047857 55%, #022C22 100%)",
        top: "#064E3B",
        text: "#FFFFFF",
        hover: "#047857",
        border: "#022C22",
        iconStart: "#10B981",
        iconEnd: "#065F46",
    },
    ocean: {
        home: "linear-gradient(135deg, #083344 0%, #0369A1 55%, #0F172A 100%)",
        top: "#083344",
        text: "#FFFFFF",
        hover: "#0369A1",
        border: "#0F172A",
        iconStart: "#06B6D4",
        iconEnd: "#1E3A8A",
    },
    sunset: {
        home: "linear-gradient(135deg, #7C2D12 0%, #C2410C 48%, #4C0519 100%)",
        top: "#7C2D12",
        text: "#FFFFFF",
        hover: "#C2410C",
        border: "#4C0519",
        iconStart: "#F97316",
        iconEnd: "#BE123C",
    },
    slate: {
        home: "linear-gradient(135deg, #0F172A 0%, #334155 55%, #020617 100%)",
        top: "#0F172A",
        text: "#FFFFFF",
        hover: "#334155",
        border: "#020617",
        iconStart: "#64748B",
        iconEnd: "#1E293B",
    },
});

/**
 * Typography presets for an ERP. A null value keeps the kornte default, so the
 * "standard" preset adds no rules at all.
 *   family:       CSS font-family stack. Self-hosted families first (static/fonts/kornte), then system fallbacks.
 *   size:         body font size
 *   lineHeight:   body line height
 *   tracking:     letter spacing
 *   numerals:     font-variant-numeric, so figures in columns line up
 */
export const TYPOGRAPHY_PRESETS = Object.freeze({
    standard: { family: null, size: null, lineHeight: null, tracking: null, numerals: null },
    dense: { family: null, size: "0.8125rem", lineHeight: "1.35", tracking: null, numerals: "tabular-nums" },
    comfortable: { family: null, size: "0.9375rem", lineHeight: "1.6", tracking: null, numerals: null },
    large: { family: null, size: "1rem", lineHeight: "1.65", tracking: "0.01em", numerals: null },
    classic: {
        family: "'Kornte Open Sans', Arial, Helvetica, sans-serif",
        size: null,
        lineHeight: null,
        tracking: null,
        numerals: "tabular-nums",
    },
    formal: {
        family: "'Kornte Merriweather', Georgia, Cambria, 'Times New Roman', serif",
        size: null,
        lineHeight: "1.55",
        tracking: null,
        numerals: "lining-nums",
    },
});

/*
 * Fine-tuning for the typography settings. Each option is layered over the preset: "preset" keeps the
 * preset's value, and any other key replaces it. Families are self-hosted (static/fonts/kornte) and fall
 * back to system fonts. Keys match the Python choices in models/presets.py (checked by tests/test_presets.py).
 */
export const FONT_FAMILIES = Object.freeze({
    preset: null,
    system: "system-ui, -apple-system, 'Segoe UI', Helvetica, Arial, sans-serif",
    open_sans: "'Kornte Open Sans', Arial, Helvetica, sans-serif",
    inter: "'Kornte Inter', system-ui, Arial, sans-serif",
    roboto: "'Kornte Roboto', Arial, Helvetica, sans-serif",
    source_sans: "'Kornte Source Sans 3', Arial, Helvetica, sans-serif",
    merriweather: "'Kornte Merriweather', Georgia, Cambria, 'Times New Roman', serif",
});

export const TEXT_SIZES = Object.freeze({
    preset: null,
    small: "0.8125rem",
    medium: "0.9375rem",
    large: "1rem",
    x_large: "1.125rem",
});

export const LINE_HEIGHTS = Object.freeze({
    preset: null,
    tight: "1.3",
    normal: "1.5",
    relaxed: "1.75",
});

export const LETTER_SPACINGS = Object.freeze({
    preset: null,
    tight: "-0.01em",
    normal: "normal",
    wide: "0.02em",
});

export const FIGURES = Object.freeze({
    preset: null,
    tabular: "tabular-nums",
    lining: "lining-nums",
    proportional: "proportional-nums",
});

export const DEFAULT_COLOUR_PRESET = "deep_navy";
export const DEFAULT_TYPOGRAPHY_PRESET = "standard";
