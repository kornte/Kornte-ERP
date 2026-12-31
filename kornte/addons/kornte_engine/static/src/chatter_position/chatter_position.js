/** @kornte-module **/

import { registry } from "@web/core/registry";
import { patch } from "@web/core/utils/patch";
import { _t } from "@web/core/l10n/translation";
import { FormController } from "@web/views/form/form_controller";
import { FormRenderer } from "@web/views/form/form_renderer";
import { rpc } from "@web/core/network/rpc";
import { user } from "@web/core/user";
import { session } from "@web/session";
import { onMounted, onPatched } from "@kornte/owl";

function getChatterConfig() {
    if (window.__kornteChatterConfig) {
        return window.__kornteChatterConfig;
    }
    const sc = session?.kornte_chatter_config;
    if (sc && typeof sc === "object") {
        return sc;
    }
    return { disabled: true, enabled_models: [], activity_models: [] };
}

function isChatterDisabledForModel(resModel) {
    const cfg = getChatterConfig();
    if (!cfg.disabled) {
        return false;
    }
    if (resModel && Array.isArray(cfg.enabled_models) && cfg.enabled_models.includes(resModel)) {
        return false;
    }
    return true;
}

function isChatterDisabledForRenderer(renderer) {
    const resModel = renderer?.dataset?.kornteModel || "";
    return isChatterDisabledForModel(resModel);
}

// The position, width and density are the user's settings (res.users.settings), not browser state.
let chatterPosition = user.settings?.obs_chatter_position === 'bottom'
    ? 'bottom'
    : (user.settings?.obs_chatter_position === 'hidden' ? 'hidden' : 'sided');
let notifyError = () => {};

// Side-layout width of the chatter, in pixels. The range matches the setting validation
// (obs_chatter_width). The default is used when the user double-clicks the splitter.
const CHATTER_MIN_WIDTH = 320;
const CHATTER_MAX_WIDTH = 720;
const DEFAULT_CHATTER_WIDTH = 420;
const SPLITTER_PX = 5;
// Toggle / reset CSS transition duration (must match chatter_position.scss).
const TOGGLE_TRANSITION_MS = 180;
// Hard pixel floors mirroring the CSS rules. The chatter min keeps
// Send Message + Log Note on a single row; the form sheet min keeps the
// form usable.
const MIN_CHATTER_PX = 240;
const MIN_SHEET_PX = 320;

function updateBodyClass() {
    if (!document.body) return;
    document.body.classList.toggle('chatter-bottom', chatterPosition === 'bottom');
    document.body.classList.toggle('chatter-side', chatterPosition === 'sided');
    document.body.classList.toggle('chatter-hidden', chatterPosition === 'hidden');
    document.body.classList.toggle('o-chatter-density-compact', user.settings?.obs_chatter_density === 'compact');
}

function currentChatterWidth() {
    return user.settings?.obs_chatter_width || DEFAULT_CHATTER_WIDTH;
}

/** Writes settings through the same method the settings dialog uses. */
async function saveSettings(values) {
    await rpc("/web/dataset/call_kw/res.users.settings/set_res_users_settings", {
        model: "res.users.settings",
        method: "set_res_users_settings",
        args: [[user.settings.id]],
        kwargs: { new_settings: values, context: user.context },
    });
    Object.assign(user.settings, values);
}

function persistChatterWidth(px) {
    const width = Math.round(Math.min(CHATTER_MAX_WIDTH, Math.max(CHATTER_MIN_WIDTH, px)));
    if (width === currentChatterWidth()) return;
    saveSettings({ obs_chatter_width: width }).catch((error) => {
        notifyError(error?.data?.message || error?.message || _t("The chatter width could not be saved."));
    });
}

function applyLayoutToDOM() {
    const renderers = document.querySelectorAll('.o_form_renderer');
    renderers.forEach(renderer => {
        const isDisabled = isChatterDisabledForRenderer(renderer);
        renderer.classList.toggle('o-kornte-chatter-off', isDisabled);
        renderer.classList.toggle('o-kornte-chatter-optin', !isDisabled && getChatterConfig().disabled);
        const sheetBg = renderer.querySelector('.o_form_sheet_bg');
        const chatter = renderer.querySelector('.o-mail-Form-chatter');

        if (isDisabled || chatterPosition === 'hidden') {
            renderer.classList.remove('flex-column');
            renderer.style.removeProperty('flex-direction');
            renderer.style.removeProperty('flex-wrap');
            if (sheetBg) {
                sheetBg.style.setProperty('width', '100%', 'important');
                sheetBg.style.setProperty('max-width', '100%', 'important');
                sheetBg.style.setProperty('flex', '1 1 100%', 'important');
            }
            if (chatter) {
                chatter.style.setProperty('display', 'none', 'important');
            }
            const splitter = renderer.querySelector('.o-chatter-splitter');
            if (splitter) splitter.style.display = 'none';
        } else if (chatterPosition === 'bottom') {
            renderer.style.setProperty('flex-direction', 'column', 'important');
            renderer.style.setProperty('flex-wrap', 'nowrap', 'important');
            if (sheetBg) {
                sheetBg.style.setProperty('width', '100%', 'important');
                sheetBg.style.setProperty('max-width', '100%', 'important');
                sheetBg.style.removeProperty('flex');
            }
            if (chatter) {
                chatter.style.removeProperty('display');
                chatter.style.setProperty('width', '100%', 'important');
                chatter.style.setProperty('max-width', '100%', 'important');
            }
            const splitter = renderer.querySelector('.o-chatter-splitter');
            if (splitter) splitter.style.display = 'none';
        } else {
            // Native kornte re-adds 'flex-column' on the renderer when the
            // viewport drops below the xxl breakpoint, which collapses the
            // side layout. Remove it so the user's preference wins.
            renderer.classList.remove('flex-column');
            renderer.style.removeProperty('flex-direction');
            renderer.style.removeProperty('flex-wrap');
            if (sheetBg) {
                sheetBg.style.removeProperty('width');
                sheetBg.style.removeProperty('max-width');
                sheetBg.style.removeProperty('flex');
            }
            if (chatter) {
                chatter.style.removeProperty('display');
                chatter.style.removeProperty('width');
                chatter.style.removeProperty('max-width');
            }
        }
    });

    document.querySelectorAll('.o_form_view').forEach(fv => {
        if (isSystemDisabled || chatterPosition === 'bottom' || chatterPosition === 'hidden') {
            fv.classList.remove('o_xxl_form_view');
        }
    });
}

function triggerLayoutReflow() {
    // Force kornte's list renderer / form controller / chatter components
    // to recompute their cached widths. They listen to the window resize
    // event via ResizeObserver and useEffect hooks.
    window.dispatchEvent(new Event('resize'));
    requestAnimationFrame(() => {
        window.dispatchEvent(new Event('resize'));
    });
}

function withToggleTransition(fn) {
    document.body.classList.add('chatter-toggling');
    fn();
    setTimeout(() => {
        document.body.classList.remove('chatter-toggling');
        triggerLayoutReflow();
    }, TOGGLE_TRANSITION_MS);
}

async function toggleChatterPosition() {
    const next = chatterPosition === 'bottom' ? 'sided' : (chatterPosition === 'hidden' ? 'sided' : 'bottom');
    try {
        await saveSettings({ obs_chatter_position: next === 'bottom' ? 'bottom' : 'side' });
    } catch (error) {
        notifyError(error?.data?.message || error?.message || _t("The chatter position could not be saved."));
        return;
    }
    document.body.classList.add('chatter-toggling');
    chatterPosition = next;
    updateBodyClass();
    applyLayoutToDOM();
    updateAllToggleButtons();

    if (chatterPosition === 'sided') {
        // Inject splitters and apply the saved ratio.
        document.querySelectorAll('.o_form_renderer').forEach(renderer => {
            // Drop the inline styles set in bottom mode and the
            // 'flex-column' class kornte re-injects below the xxl breakpoint.
            renderer.classList.remove('flex-column');
            renderer.style.removeProperty('flex-direction');
            renderer.style.removeProperty('flex-wrap');
            const sheetBg = renderer.querySelector('.o_form_sheet_bg');
            const chatter = renderer.querySelector('.o-mail-Form-chatter');
            if (sheetBg) {
                sheetBg.style.removeProperty('width');
                sheetBg.style.removeProperty('max-width');
            }
            if (chatter) {
                chatter.style.removeProperty('width');
                chatter.style.removeProperty('max-width');
            }
            injectSplitter(renderer);
            applyChatterWidth(renderer, currentChatterWidth());
        });
        // Force the form view into xxl mode so kornte lays it out horizontally.
        document.querySelectorAll('.o_form_view').forEach(fv => {
            fv.classList.add('o_xxl_form_view');
        });
    } else {
        // Drop the splitters in bottom mode.
        document.querySelectorAll('.o-chatter-splitter').forEach(s => s.remove());
        document.querySelectorAll('.o_form_view').forEach(fv => {
            fv.classList.remove('o_xxl_form_view');
        });
    }

    setTimeout(() => {
        document.body.classList.remove('chatter-toggling');
        triggerLayoutReflow();
    }, TOGGLE_TRANSITION_MS);
}

// Init
if (document.body) {
    updateBodyClass();
} else {
    document.addEventListener('DOMContentLoaded', updateBodyClass);
}

// Patch FormController — stamps active resModel on renderer DOM and manages
// o_xxl_form_view depending on the chosen chatter position and opt-in policy.
patch(FormController.prototype, {
    setup() {
        super.setup();
        const stampModel = () => {
            const root = this.rootRef?.el || document;
            const resModel = this.props?.resModel || "";
            if (!resModel) return;
            const renderers = root.classList?.contains('o_form_renderer')
                ? [root]
                : root.querySelectorAll('.o_form_renderer');
            renderers.forEach(r => {
                r.dataset.kornteModel = resModel;
                const isDisabled = isChatterDisabledForModel(resModel);
                r.classList.toggle('o-kornte-chatter-off', isDisabled);
                r.classList.toggle('o-kornte-chatter-optin', !isDisabled && getChatterConfig().disabled);
            });
        };
        onMounted(stampModel);
        onPatched(stampModel);
    },
    get className() {
        const result = super.className;
        if (result && typeof result === 'object') {
            const isDisabled = isChatterDisabledForModel(this.props?.resModel);
            if (isDisabled || chatterPosition === 'bottom' || chatterPosition === 'hidden') {
                // Strip xxl so the form falls back to a single-column layout.
                for (const key of Object.keys(result)) {
                    if (key.includes('xxl_form_view')) {
                        delete result[key];
                    }
                }
            } else {
                // Force xxl so the side layout works at any viewport size.
                result["o_xxl_form_view h-100"] = true;
            }
        }
        return result;
    },
});

// Patch FormRenderer — force the chatter layout depending on the chosen
// position and per-model opt-in policy (returns "NONE" when disabled so
// chatter is not even mounted or queried over RPC).
patch(FormRenderer.prototype, {
    mailLayout(hasAttachmentContainer) {
        const resModel = this.props?.record?.resModel || "";
        if (isChatterDisabledForModel(resModel) || chatterPosition === 'hidden') {
            return "NONE";
        }
        const hasFile = typeof this.hasFile === 'function' ? this.hasFile() : false;
        const hasChatter = !!this.mailStore;

        if (chatterPosition === 'bottom') {
            if (hasChatter) {
                return (hasAttachmentContainer && hasFile) ? "COMBO" : "BOTTOM_CHATTER";
            }
            return "NONE";
        }

        // Side mode: force SIDE_CHATTER or COMBO.
        if (hasChatter) {
            if (hasAttachmentContainer && hasFile) {
                return "COMBO";
            }
            return "SIDE_CHATTER";
        }
        return "NONE";
    },
});

// Inline styles needed before the asset bundle is rendered (e.g. on
// the very first paint, while the static CSS is still loading).
const style = document.createElement('style');
style.id = 'chatter-position-styles';
style.textContent = `
    body.chatter-hidden .o-mail-Form-chatter,
    body.chatter-hidden .o-chatter,
    body.chatter-hidden .o-mail-Chatter {
        display: none !important;
    }
    body.chatter-hidden .o_form_renderer {
        --o-form-view-sheet-width: 100% !important;
    }
    body.chatter-hidden .o_form_sheet_bg {
        width: 100% !important;
        max-width: 100% !important;
        flex: 1 1 100% !important;
    }
    body.chatter-hidden .o-chatter-splitter {
        display: none !important;
    }
    body.chatter-bottom .o_form_renderer {
        flex-direction: column !important;
        flex-wrap: nowrap !important;
        height: auto !important;
        min-height: 100% !important;
        overflow-x: hidden !important;
    }
    body.chatter-bottom .o_form_sheet_bg {
        flex: 1 1 auto !important;
        width: 100% !important;
        max-width: 100% !important;
    }
    body.chatter-bottom .o-mail-Form-chatter {
        flex: 0 0 auto !important;
        width: 100% !important;
        max-width: 100% !important;
    }
    body.chatter-bottom .o_form_view_container,
    body.chatter-bottom .o_content {
        overflow-x: hidden !important;
    }
    body.o-chatter-density-compact .o-mail-Chatter .o-mail-Message {
        padding-top: 0.25rem !important;
        padding-bottom: 0.25rem !important;
    }
    .o-chatter-position-toggle {
        cursor: pointer;
        transition: color 0.2s;
    }
    .o-chatter-position-toggle:hover {
        color: var(--o-main-text-color) !important;
    }

    /* ---- Splitter (side mode) ---- */
    body.chatter-side .o_form_renderer {
        flex-wrap: nowrap !important;
    }
    .o-chatter-splitter {
        flex: 0 0 5px;
        cursor: col-resize;
        background: var(--o-border-color, #dee2e6);
        transition: background 0.15s;
        position: relative;
        z-index: 10;
        align-self: stretch;
    }
    .o-chatter-splitter:hover,
    .o-chatter-splitter.active {
        background: var(--o-main-color, #0B1D3A);
    }
    .o-chatter-splitter::after {
        content: '\\2807';
        position: absolute;
        top: 50%;
        left: 50%;
        transform: translate(-50%, -50%);
        color: var(--o-text-muted, #888);
        font-size: 14px;
        pointer-events: none;
    }
    .o-chatter-splitter:hover::after,
    .o-chatter-splitter.active::after {
        color: white;
    }
    body.chatter-resizing {
        cursor: col-resize !important;
        user-select: none !important;
    }
    body.chatter-resizing * {
        cursor: col-resize !important;
        user-select: none !important;
    }
`;
document.head.appendChild(style);

// ====================================================
// Toggle button injected into the chatter topbar
// ====================================================

function updateAllToggleButtons() {
    document.querySelectorAll('.o-chatter-position-toggle').forEach(btn => {
        const icon = btn.querySelector('i');
        if (icon) {
            icon.className = chatterPosition === 'bottom' ? 'fa fa-columns' : 'fa fa-arrows-v';
        }
        btn.title = chatterPosition === 'bottom'
            ? _t("Move chatter to the side")
            : _t("Move chatter to the bottom");
    });
}

function injectToggleButton(topbar) {
    const renderer = topbar.closest('.o_form_renderer');
    if (isChatterDisabledForRenderer(renderer)) return;
    if (chatterPosition === 'hidden') return;
    if (topbar.querySelector('.o-chatter-position-toggle')) return;

    // Locate the search button by its icon class (oi-search) rather
    // than its aria-label, so the selector works in every language.
    const searchBtn = Array.from(topbar.querySelectorAll('button')).find(
        btn => btn.querySelector('i.oi-search')
    );
    if (!searchBtn) return;

    const toggleBtn = document.createElement('button');
    toggleBtn.className = 'o-chatter-position-toggle btn btn-link text-action px-1';
    toggleBtn.title = chatterPosition === 'bottom'
        ? _t("Move chatter to the side")
        : _t("Move chatter to the bottom");

    const icon = document.createElement('i');
    icon.className = chatterPosition === 'bottom' ? 'fa fa-columns' : 'fa fa-arrows-v';
    icon.setAttribute('role', 'img');
    toggleBtn.appendChild(icon);

    toggleBtn.addEventListener('click', (e) => {
        e.preventDefault();
        e.stopPropagation();
        toggleChatterPosition();
    });

    const hideBtn = document.createElement('button');
    hideBtn.className = 'o-chatter-hide-toggle btn btn-link text-action px-1';
    hideBtn.title = _t("Turn off chatter");

    const hideIcon = document.createElement('i');
    hideIcon.className = 'fa fa-times';
    hideIcon.setAttribute('role', 'img');
    hideBtn.appendChild(hideIcon);

    hideBtn.addEventListener('click', async (e) => {
        e.preventDefault();
        e.stopPropagation();
        try {
            await saveSettings({ obs_chatter_position: 'hidden' });
        } catch (error) {
            notifyError(error?.data?.message || error?.message || _t("The chatter position could not be saved."));
            return;
        }
        document.body.classList.add('chatter-toggling');
        chatterPosition = 'hidden';
        updateBodyClass();
        applyLayoutToDOM();
        setTimeout(() => {
            document.body.classList.remove('chatter-toggling');
            triggerLayoutReflow();
        }, TOGGLE_TRANSITION_MS);
    });

    searchBtn.parentNode.insertBefore(toggleBtn, searchBtn);
    searchBtn.parentNode.insertBefore(hideBtn, searchBtn);
}

// ====================================================
// Draggable splitter (side mode only)
// ====================================================

function injectSplitter(renderer) {
    if (renderer.querySelector('.o-chatter-splitter')) return;
    const sheetBg = renderer.querySelector('.o_form_sheet_bg');
    const chatter = renderer.querySelector('.o-mail-Form-chatter');
    if (!sheetBg || !chatter) return;

    const splitter = document.createElement('div');
    splitter.className = 'o-chatter-splitter';
    splitter.title = _t("Drag to resize — double-click to reset");
    sheetBg.after(splitter);

    splitter.addEventListener('dblclick', (e) => {
        if (chatterPosition !== 'sided') return;
        e.preventDefault();
        e.stopPropagation();
        withToggleTransition(() => {
            applyChatterWidth(renderer, DEFAULT_CHATTER_WIDTH);
            persistChatterWidth(DEFAULT_CHATTER_WIDTH);
        });
    });

    if (chatterPosition === 'sided') {
        applyChatterWidth(renderer, currentChatterWidth());
    }

    let isDragging = false;

    splitter.addEventListener('mousedown', (e) => {
        if (chatterPosition !== 'sided') return;
        e.preventDefault();
        isDragging = true;
        splitter.classList.add('active');
        document.body.classList.add('chatter-resizing');

        const onMouseMove = (ev) => {
            if (!isDragging) return;
            const rect = renderer.getBoundingClientRect();
            // The chatter sits to the right of the splitter, so its width is the distance to the right edge.
            applyChatterWidth(renderer, rect.right - ev.clientX - SPLITTER_PX / 2);
        };

        const onMouseUp = () => {
            isDragging = false;
            splitter.classList.remove('active');
            document.body.classList.remove('chatter-resizing');
            document.removeEventListener('mousemove', onMouseMove);
            document.removeEventListener('mouseup', onMouseUp);

            const chatter = renderer.querySelector('.o-mail-Form-chatter');
            if (chatter) {
                persistChatterWidth(chatter.getBoundingClientRect().width);
            }
        };

        document.addEventListener('mousemove', onMouseMove);
        document.addEventListener('mouseup', onMouseUp);
    });
}

/** Sets the chatter column to `px` wide. The form keeps MIN_SHEET_PX, the chatter keeps MIN_CHATTER_PX. */
function applyChatterWidth(renderer, px) {
    const sheetBg = renderer.querySelector('.o_form_sheet_bg');
    const chatter = renderer.querySelector('.o-mail-Form-chatter');
    if (!sheetBg || !chatter) return;

    let width = Math.min(CHATTER_MAX_WIDTH, Math.max(CHATTER_MIN_WIDTH, px));
    const total = renderer.getBoundingClientRect().width;
    if (total > 0) {
        width = Math.max(MIN_CHATTER_PX, Math.min(width, total - MIN_SHEET_PX - SPLITTER_PX));
    }
    width = Math.round(width);
    const sheetWidth = `calc(100% - ${width + SPLITTER_PX}px)`;

    sheetBg.style.setProperty('flex', `0 0 ${sheetWidth}`, 'important');
    sheetBg.style.setProperty('max-width', sheetWidth, 'important');
    sheetBg.style.setProperty('width', sheetWidth, 'important');
    sheetBg.style.setProperty('overflow-y', 'auto', 'important');

    chatter.style.setProperty('flex', `0 0 ${width}px`, 'important');
    chatter.style.setProperty('max-width', `${width}px`, 'important');
    chatter.style.setProperty('width', `${width}px`, 'important');
}

// Observer — re-applies the layout when kornte re-renders forms (e.g. when
// the user navigates between records or resizes the window).
const observer = new MutationObserver(() => {
    document.querySelectorAll('.o_form_renderer').forEach(renderer => {
        const isDisabled = isChatterDisabledForRenderer(renderer);
        renderer.classList.toggle('o-kornte-chatter-off', isDisabled);
        renderer.classList.toggle('o-kornte-chatter-optin', !isDisabled && getChatterConfig().disabled);
        if (isDisabled || chatterPosition === 'hidden' || chatterPosition === 'bottom') {
            const splitter = renderer.querySelector('.o-chatter-splitter');
            if (splitter) splitter.style.display = 'none';
            if (isDisabled || chatterPosition === 'hidden') {
                const chatter = renderer.querySelector('.o-mail-Form-chatter');
                if (chatter) chatter.style.setProperty('display', 'none', 'important');
                const sheetBg = renderer.querySelector('.o_form_sheet_bg');
                if (sheetBg) {
                    sheetBg.style.setProperty('width', '100%', 'important');
                    sheetBg.style.setProperty('max-width', '100%', 'important');
                    sheetBg.style.setProperty('flex', '1 1 100%', 'important');
                }
            }
        } else {
            // Strip flex-column re-injected by kornte on viewport resize.
            renderer.classList.remove('flex-column');
            injectSplitter(renderer);
            const splitter = renderer.querySelector('.o-chatter-splitter');
            if (splitter) splitter.style.display = '';
            applyChatterWidth(renderer, currentChatterWidth());
        }
    });
    if (chatterPosition !== 'hidden') {
        document.querySelectorAll('.o-mail-Chatter-topbar').forEach(topbar => {
            injectToggleButton(topbar);
        });
    }
});

document.addEventListener("kornte:chatter-config-updated", () => applyLayoutToDOM());

if (document.body) {
    observer.observe(document.body, { childList: true, subtree: true });
} else {
    document.addEventListener('DOMContentLoaded', () => {
        observer.observe(document.body, { childList: true, subtree: true });
    });
}

// Public service so other modules can read or toggle the position.
registry.category("services").add("chatterPosition", {
    dependencies: ["notification"],
    start(env, { notification }) {
        notifyError = (message) => notification.add(message, { type: "danger" });
        return {
            getPosition: () => chatterPosition,
            toggle: toggleChatterPosition,
            hide: async () => {
                await saveSettings({ obs_chatter_position: 'hidden' });
                chatterPosition = 'hidden';
                updateBodyClass();
                applyLayoutToDOM();
            },
            show: async (pos = 'side') => {
                await saveSettings({ obs_chatter_position: pos === 'bottom' ? 'bottom' : 'side' });
                chatterPosition = pos === 'bottom' ? 'bottom' : 'sided';
                updateBodyClass();
                applyLayoutToDOM();
            },
        };
    },
});
