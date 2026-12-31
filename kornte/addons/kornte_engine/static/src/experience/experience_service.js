/** @kornte-module **/

import { registry } from "@web/core/registry";
import { rpc } from "@web/core/network/rpc";

// Extension registries. Commands added here appear in the core Ctrl+K palette through
// static/src/webclient/interaction/kornte_interaction.js (SPEC_PHASE5 CP-1).
export const enterpriseCommandRegistry = registry.category("kornte_engine.commands");
export const enterpriseWorkspaceRegistry = registry.category("kornte_engine.workspace_items");
export const enterpriseSearchProviderRegistry = registry.category("kornte_engine.search_providers");
export const enterpriseNotificationProviderRegistry = registry.category("kornte_engine.notification_providers");
export const enterpriseContextActionRegistry = registry.category("kornte_engine.context_actions");

const experienceService = {
    dependencies: ["command"],
    async start(env, { command }) {
        let config = {};
        try {
            config = await rpc("/kornte_engine/experience/config", {});
        } catch {
            config = { focus_mode: true, density: "comfortable" };
        }
        document.body.classList.toggle("o_enterprise_density_compact", config.density === "compact");
        document.body.classList.toggle("o_enterprise_density_comfortable", config.density !== "compact");

        const focusToggle = () => {
            if (!config.focus_mode) return;
            document.body.classList.toggle("o_enterprise_focus_mode");
        };
        if (config.focus_mode) {
            window.addEventListener("keydown", (ev) => {
                const target = ev.target;
                const editing = target instanceof HTMLInputElement || target instanceof HTMLTextAreaElement || target?.isContentEditable;
                if (!editing && ev.altKey && ev.key.toLowerCase() === "f") {
                    ev.preventDefault();
                    focusToggle();
                }
            });
        }
        return {
            config,
            // The one command palette is the core Ctrl+K palette.
            openCommandPalette: () => command.openMainPalette(),
            toggleFocusMode: focusToggle,
            commandRegistry: enterpriseCommandRegistry,
            workspaceRegistry: enterpriseWorkspaceRegistry,
            searchProviderRegistry: enterpriseSearchProviderRegistry,
            notificationProviderRegistry: enterpriseNotificationProviderRegistry,
            contextActionRegistry: enterpriseContextActionRegistry,
        };
    },
};
registry.category("services").add("enterprise_experience", experienceService);
