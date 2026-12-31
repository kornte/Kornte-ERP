/** @kornte-module **/
/**
 * Kornte Pro — Layout-Aware Responsive Smart Button Capacity
 *
 * Extends native web.Form.ButtonBox strictly via Owl `patch()` without altering
 * slot names, access-right visibility (`isVisible`), click handlers, or live counts.
 * Adapts visible smart button capacity cleanly when workspace sidebars narrow the
 * main header area (e.g. Dual Sidebar, Modern Sidebar) so overflow items fold neatly
 * into the native "More" menu with zero horizontal scroll across all 8 layouts.
 */

import { onWillRender } from "@kornte/owl";
import { patch } from "@web/core/utils/patch";
import { useService } from "@web/core/utils/hooks";
import { ButtonBox } from "@web/views/form/button_box/button_box";

function computeMaxVisibleButtons(uiSize) {
    const html = document.documentElement;
    const layout = html?.getAttribute("data-obs-layout") || "classic";
    const sidebarCollapsed = html?.classList.contains("kornte-sidebar-collapsed");
    const vw = window.innerWidth || 1366;

    // Preserve native mobile/small behaviour (0 inline -> unified More trigger)
    if (uiSize <= 1 || vw < 768) {
        return 0;
    }

    // Estimate effective workspace width after accounting for active layout chrome
    let effectiveWidth = vw;
    if (layout === "dual" && vw >= 992) {
        effectiveWidth -= sidebarCollapsed ? 64 : 330;
    } else if (layout === "sidebar" && vw >= 992) {
        effectiveWidth -= sidebarCollapsed ? 56 : 240;
    }

    if (effectiveWidth >= 1640) {
        return 7;
    }
    if (effectiveWidth >= 1380) {
        return 6;
    }
    if (effectiveWidth >= 1140) {
        return 5;
    }
    if (effectiveWidth >= 920) {
        return 4;
    }
    return 3;
}

patch(ButtonBox.prototype, {
    setup() {
        const ui = useService("ui");
        onWillRender(() => {
            const maxVisibleButtons = computeMaxVisibleButtons(ui.size);
            const allVisibleButtons = Object.entries(this.props.slots)
                .filter(([, slot]) => this.isSlotVisible(slot))
                .map(([slotName]) => slotName);
            if (allVisibleButtons.length <= maxVisibleButtons) {
                this.visibleButtons = allVisibleButtons;
                this.additionalButtons = [];
                this.isFull = allVisibleButtons.length === maxVisibleButtons;
            } else {
                const splitIndex = Math.max(maxVisibleButtons - 1, 0);
                this.visibleButtons = allVisibleButtons.slice(0, splitIndex);
                this.additionalButtons = allVisibleButtons.slice(splitIndex);
                this.isFull = true;
            }
        });
    },
});
