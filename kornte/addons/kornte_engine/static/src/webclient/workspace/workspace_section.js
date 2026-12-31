/**
 * "Workspace" section of the settings dialog (Phase 4, UI-1 and UI-3).
 * Profiles and the landing page. Every action is checked by the server; the
 * lock notice reflects the administrator's policy as the server reports it.
 */
import { Component, onWillStart, useState } from "@kornte/owl";
import { browser } from "@web/core/browser/browser";
import { _t } from "@web/core/l10n/translation";
import { useBus, useService } from "@web/core/utils/hooks";

const MAX_PROFILES = 10;
const collator = new Intl.Collator(undefined, { sensitivity: "base", numeric: true });

/** Visible menus that open a page, as "App / Menu" labels, sorted A-Z (system-wide ordering rule). */
export function landingOptions(menuService) {
    const options = [];
    const walk = (menus, trail) => {
        for (const menu of menus || []) {
            const path = [...trail, menu.name];
            if (menu.actionID) {
                options.push({ id: menu.id, label: path.join(" / ") });
            }
            walk(menu.childrenTree, path);
        }
    };
    walk(menuService.getMenuAsTree("root").childrenTree, []);
    return options.sort((a, b) => collator.compare(a.label, b.label));
}

export class WorkspaceSection extends Component {
    static template = "kornte_engine.WorkspaceSection";
    static props = {};

    setup() {
        this.workspace = useService("kornte_workspace");
        useBus(this.env.bus, "KORNTE_WORKSPACE:UPDATE", () => this.render());
        this.menu = useService("menu");
        this.state = useState({
            name: "",
            renameId: null,
            renameValue: "",
            landingId: "0",
            busy: false,
            error: "",
        });
        this.maxProfiles = MAX_PROFILES;
        onWillStart(async () => {
            await this.workspace.refresh();
            this.state.landingId = String(this.workspace.state.landing || 0);
        });
    }

    get locked() {
        return this.workspace.state.locked;
    }

    get profiles() {
        return this.workspace.state.profiles;
    }

    get menuOptions() {
        return landingOptions(this.menu);
    }

    get canSave() {
        return !this.locked && !this.state.busy && this.state.name.trim() && this.profiles.length < MAX_PROFILES;
    }

    /** Runs one server action. Shows the server's message on failure. */
    async run(action) {
        if (this.state.busy) {
            return false;
        }
        this.state.busy = true;
        this.state.error = "";
        try {
            await action();
            return true;
        } catch (error) {
            this.state.error = error?.data?.message || error?.message || _t("The change could not be saved.");
            return false;
        } finally {
            this.state.busy = false;
        }
    }

    async saveProfile() {
        const name = this.state.name.trim();
        if (await this.run(() => this.workspace.saveProfile(name))) {
            this.state.name = "";
        }
    }

    startRename(profile) {
        this.state.renameId = profile.id;
        this.state.renameValue = profile.name;
    }

    async commitRename(profileId) {
        const name = this.state.renameValue.trim();
        if (await this.run(() => this.workspace.renameProfile(profileId, name))) {
            this.state.renameId = null;
        }
    }

    duplicateProfile(profile) {
        return this.run(() => this.workspace.duplicateProfile(profile.id));
    }

    deleteProfile(profile) {
        return this.run(() => this.workspace.deleteProfile(profile.id));
    }

    async switchProfile(profile) {
        // The look is applied on reload, the same as the settings save.
        if (await this.run(() => this.workspace.switchProfile(profile.id))) {
            browser.location.reload();
        }
    }

    async resetLook() {
        if (await this.run(() => this.workspace.resetLook())) {
            browser.location.reload();
        }
    }

    saveLanding() {
        const menuId = parseInt(this.state.landingId, 10) || false;
        return this.run(() => this.workspace.setLanding(menuId));
    }
}
