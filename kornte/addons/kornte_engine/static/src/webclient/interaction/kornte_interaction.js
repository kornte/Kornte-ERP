/** @kornte-module **/

/**
 * Kornte commands in the core Ctrl+K palette, and the keyboard shortcuts a user has set
 * (docs/SPEC_PHASE5_INTERACTION.md, CP-1 to CP-4 and SC-1 to SC-4).
 *
 * There is no second palette. Commands are added with the core command_provider registry.
 * Every command that opens a favourite or a recent record checks access on the server first.
 * Shortcuts are stored on res.users.settings and are validated there.
 */

import { DefaultCommandItem } from "@web/core/commands/command_palette";
import { registry } from "@web/core/registry";
import { _t } from "@web/core/l10n/translation";
import { rpc } from "@web/core/network/rpc";
import { browser } from "@web/core/browser/browser";
import { user } from "@web/core/user";
import { AppearanceDialog } from "../appearance/appearance_dialog";

const SETTINGS_RPC = "/web/dataset/call_kw/res.users.settings";
const WORKSPACE_UPDATE = "KORNTE_WORKSPACE:UPDATE";

// The layouts the UI offers. Only implemented layouts appear here (same list as appearance_service.js).
const LAYOUTS = [
    ["classic", _t("Classic Enterprise")],
    ["compact", _t("Compact Workspace")],
    ["wide", _t("Wide Workspace")],
    ["minimal", _t("Minimal Workspace")],
    ["sidebar", _t("Modern Sidebar")],
    ["topnav", _t("Top Navigation")],
    ["dual", _t("Dual Sidebar")],
    ["floating", _t("Floating Navigation")],
];

const SHORTCUT_LABELS = {
    "kornte.toggle_sidebar": _t("Toggle the apps sidebar"),
    "kornte.open_settings": _t("Open settings"),
    "kornte.go_home": _t("Go to the home screen"),
    "kornte.toggle_chatter": _t("Move the chatter to the side or bottom"),
};

/** "alt+control+b" -> "Ctrl+Alt+B". The stored form uses the core hotkey order. */
function prettyKeys(keys) {
    const names = { control: "Ctrl", alt: "Alt", shift: "Shift", meta: "Meta" };
    const parts = keys.split("+");
    const mods = ["control", "alt", "shift", "meta"].filter((mod) => parts.includes(mod));
    const key = parts.find((part) => !names[part]) || "";
    return [...mods.map((mod) => names[mod]), key.toUpperCase()].join("+");
}

/** Shows a server refusal (access, lock, validation) to the user. */
function errorMessage(error) {
    return error?.data?.message || error?.message || _t("The command could not be run.");
}

let api = null;

const kornteInteractionService = {
    dependencies: ["command", "dialog", "hotkey", "menu", "action", "notification", "kornte_workspace", "chatterPosition"],

    start(env, services) {
        const { dialog, hotkey, menu, action, notification, kornte_workspace: workspace, chatterPosition } = services;
        let shortcutRemovers = [];

        async function attempt(task) {
            try {
                await task();
            } catch (error) {
                notification.add(errorMessage(error), { type: "danger" });
            }
        }

        async function setLayout(layoutId) {
            await rpc(`${SETTINGS_RPC}/set_res_users_settings`, {
                model: "res.users.settings",
                method: "set_res_users_settings",
                args: [[user.settings.id]],
                kwargs: { new_settings: { obs_layout: layoutId }, context: user.context },
            });
            browser.location.reload();
        }

        async function openFavourite(menuId) {
            await rpc(`${SETTINGS_RPC}/kornte_palette_check_menu`, {
                model: "res.users.settings",
                method: "kornte_palette_check_menu",
                args: [[user.settings.id], menuId],
                kwargs: { context: user.context },
            });
            const target = menu.getMenu(menuId);
            if (target) {
                menu.selectMenu(target);
            }
        }

        async function openRecent(model, resId) {
            await rpc(`${SETTINGS_RPC}/kornte_palette_check_record`, {
                model: "res.users.settings",
                method: "kornte_palette_check_record",
                args: [[user.settings.id], model, resId],
                kwargs: { context: user.context },
            });
            await action.doAction({
                type: "ir.actions.act_window",
                res_model: model,
                res_id: resId,
                views: [[false, "form"]],
                target: "current",
            });
        }

        /** The actions behind the shortcut commands. The palette and the hotkeys call the same functions. */
        const shortcutActions = {
            "kornte.toggle_sidebar": () => {
                document.querySelector(".kornte_sidebar__toggle")?.click();
            },
            "kornte.open_settings": () => {
                dialog.add(AppearanceDialog, {});
            },
            "kornte.go_home": () => {
                browser.location.href = "/kornte";
            },
            "kornte.toggle_chatter": () => chatterPosition.toggle(),
        };

        /** Palette items for the current user's workspace. Built each time the palette opens. */
        function paletteItems() {
            const state = workspace.state;
            const items = [];
            const push = (name, run, category = "actions") =>
                items.push({ Component: DefaultCommandItem, action: () => attempt(run), category, name, props: {} });

            for (const [layoutId, label] of LAYOUTS) {
                if (user.settings?.obs_layout !== layoutId) {
                    push(_t("Layout: %s", label), () => setLayout(layoutId));
                }
            }
            for (const profile of state.profiles || []) {
                push(_t("Switch look: %s", profile.name), () => workspace.switchProfile(profile.id).then(() => browser.location.reload()));
            }
            for (const fav of state.favourites || []) {
                push(_t("Open favourite: %s", fav.name), () => openFavourite(fav.id));
            }
            for (const rec of (state.recents || []).slice(0, 10)) {
                push(_t("Open recent: %s", rec.name), () => openRecent(rec.model, rec.res_id));
            }
            for (const command of Object.keys(SHORTCUT_LABELS)) {
                const binding = (state.shortcuts || []).find((item) => item.command === command);
                const suffix = binding ? ` (${prettyKeys(binding.keys)})` : "";
                push(`${SHORTCUT_LABELS[command]}${suffix}`, () => shortcutActions[command]());
            }
            for (const entry of registry.category("kornte_engine.commands").getAll()) {
                push(entry.name || _t("Command"), async () => {
                    if (typeof entry.run === "function") {
                        return entry.run(env);
                    }
                    if (entry.action) {
                        return action.doAction(entry.action);
                    }
                }, entry.category && registry.category("command_categories").contains(entry.category) ? entry.category : "actions");
            }
            return items;
        }

        /** Registers the keyboard shortcuts from the current settings. Called after every workspace refresh. */
        function registerShortcuts() {
            shortcutRemovers.forEach((remove) => remove());
            shortcutRemovers = [];
            for (const binding of workspace.state.shortcuts || []) {
                const run = shortcutActions[binding.command];
                if (!run) {
                    continue;
                }
                shortcutRemovers.push(
                    hotkey.add(binding.keys, () => attempt(async () => run()), { global: true })
                );
            }
        }

        // Command recents lived in browser localStorage for the removed second palette. Nothing reads them now.
        localStorage.removeItem("kornte_engine.command_recents");

        env.bus.addEventListener(WORKSPACE_UPDATE, registerShortcuts);
        registerShortcuts();

        api = { paletteItems };
        return {};
    },
};

registry.category("services").add("kornte_interaction", kornteInteractionService);

// The core palette asks each provider for its items when it opens.
registry.category("command_provider").add("kornte_engine", {
    provide: () => (api ? api.paletteItems() : []),
});
