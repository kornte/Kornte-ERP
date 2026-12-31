/**
 * Personal workspace client (Phase 4).
 *
 * One service holds the user's favourites, pinned records, recent records, look
 * profiles and landing page. Every change goes through the server methods in
 * models/workspace_settings.py, which check access and validate input. The
 * browser only renders what the server returns.
 *
 * - Recents: recorded when a form view opens (ACTION_MANAGER:UPDATE). The server
 *   checks read access; a refused record is ignored without an error.
 * - Landing page: opened once after the web client starts on the home page.
 * - Look changes take effect after a reload, as in the settings dialog.
 */
import { reactive } from "@kornte/owl";
import { browser } from "@web/core/browser/browser";
import { rpc } from "@web/core/network/rpc";
import { registry } from "@web/core/registry";
import { user } from "@web/core/user";

const MODEL = "res.users.settings";

function emptyState() {
    return {
        loaded: false,
        locked: false,
        profiles: [],
        active_profile: false,
        favourites: [],
        pins: [],
        recents: [],
        landing: false,
    };
}

/** Calls a method on the current user's settings record. `params` follow the record id. */
async function callSettings(method, params = []) {
    return rpc(`/web/dataset/call_kw/${MODEL}/${method}`, {
        model: MODEL,
        method,
        args: [[user.settings.id], ...params],
        kwargs: { context: user.context },
    });
}

/**
 * Home-page actions work on the native backend route and the optional branded alias.
 */
function isHomePath(pathname) {
    return /\/(kornte|admin)\/?$/.test(pathname);
}

export const kornteWorkspaceService = {
    dependencies: ["action", "menu"],

    start(env, { action, menu }) {
        const state = reactive(emptyState());
        let lastRecorded = null;

        async function refresh() {
            try {
                Object.assign(state, await callSettings("kornte_workspace_data"), { loaded: true });
                // Readiness marker: the palette and the tours wait for the workspace data.
                document.body.dataset.kornteWorkspace = "ready";
            } catch (error) {
                console.warn("Kornte workspace data could not be loaded.", error);
            }
            // Components that show the workspace re-render on this event.
            // Components that show the workspace listen for this event and re-render.
            env.bus.trigger("KORNTE_WORKSPACE:UPDATE");
            return state;
        }

        async function change(method, params = []) {
            // Errors are shown by the caller. The state is refreshed afterwards either way.
            try {
                return await callSettings(method, params);
            } finally {
                await refresh();
            }
        }

        function openMenu(menuId) {
            const target = menu.getMenu(menuId);
            if (target) {
                menu.selectMenu(target);
            }
        }

        function openRecord(model, resId) {
            return action.doAction({
                type: "ir.actions.act_window",
                res_model: model,
                res_id: resId,
                views: [[false, "form"]],
                target: "current",
            });
        }

        function onActionUpdate({ detail }) {
            const props = detail?.componentProps || {};
            const key = props.resModel && typeof props.resId === "number" ? `${props.resModel}:${props.resId}` : null;
            if (!key || key === lastRecorded) {
                lastRecorded = key;
                return;
            }
            lastRecorded = key;
            callSettings("kornte_workspace_record_recent", [props.resModel, props.resId])
                .then(refresh)
                .catch(() => {
                    // Recording is best-effort. A record the user cannot read is simply not recorded.
                });
        }

        function openLandingOnHome() {
            if (!isHomePath(browser.location.pathname)) {
                return;
            }
            if (state.landing) {
                openMenu(state.landing);
            }
        }

        env.bus.addEventListener("ACTION_MANAGER:UPDATE", onActionUpdate);
        env.bus.addEventListener("WEB_CLIENT_READY", () => {
            refresh().then(openLandingOnHome);
        }, { once: true });
        refresh();

        return {
            state,
            refresh,
            openMenu,
            openRecord,

            toggleFavourite(menuId) {
                return change("kornte_workspace_toggle_favourite", [menuId]);
            },
            togglePin(model, resId) {
                return change("kornte_workspace_toggle_pin", [model, resId]);
            },
            setLanding(menuId) {
                return change("kornte_workspace_set_landing", [menuId || false]);
            },
            saveProfile(name) {
                return change("kornte_workspace_save_profile", [name]);
            },
            renameProfile(profileId, name) {
                return change("kornte_workspace_rename_profile", [profileId, name]);
            },
            duplicateProfile(profileId) {
                return change("kornte_workspace_duplicate_profile", [profileId]);
            },
            deleteProfile(profileId) {
                return change("kornte_workspace_delete_profile", [profileId]);
            },
            switchProfile(profileId) {
                return change("kornte_workspace_switch_profile", [profileId]);
            },
            resetLook() {
                return change("kornte_workspace_reset");
            },
        };
    },
};

registry.category("services").add("kornte_workspace", kornteWorkspaceService);
