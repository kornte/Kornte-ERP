/** @kornte-module **/
import { session } from "@web/session";

function applyChatterConfig(cfg) {
    const normalized = {
        disabled: cfg?.disabled !== undefined ? Boolean(cfg.disabled) : true,
        enabled_models: Array.isArray(cfg?.enabled_models) ? cfg.enabled_models : [],
        tracking_models: Array.isArray(cfg?.tracking_models) ? cfg.tracking_models : [],
        autosub_models: Array.isArray(cfg?.autosub_models) ? cfg.autosub_models : [],
        activity_models: Array.isArray(cfg?.activity_models) ? cfg.activity_models : [],
    };
    window.__kornteChatterConfig = normalized;
    if (document.body) {
        document.body.classList.toggle("o-we-system-chatter-disabled", normalized.disabled);
    }
    document.dispatchEvent(new CustomEvent("kornte:chatter-config-updated", { detail: normalized }));
}

// Seed immediately from session_info() so frame 1 renders with zero flicker.
applyChatterConfig(session?.kornte_chatter_config || { disabled: true, enabled_models: [] });

async function applySystemChatterSetting() {
    if (document.body && window.__kornteChatterConfig) {
        document.body.classList.toggle("o-we-system-chatter-disabled", Boolean(window.__kornteChatterConfig.disabled));
    }
    try {
        const response = await fetch("/kornte_engine/chatter/config", { credentials: "same-origin" });
        if (response.ok) {
            applyChatterConfig(await response.json());
        }
    } catch (_error) {}
}

if (document.body) {
    applySystemChatterSetting();
} else {
    document.addEventListener("DOMContentLoaded", applySystemChatterSetting, { once: true });
}
