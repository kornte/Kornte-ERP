import { Dropdown } from "@web/core/dropdown/dropdown";
import { DropdownGroup } from "@web/core/dropdown/dropdown_group";
import { DropdownItem } from "@web/core/dropdown/dropdown_item";
import { CheckBox } from "@web/core/checkbox/checkbox";
import { registry } from "@web/core/registry";
import { user, userBus } from "@web/core/user";
import { session } from "@web/session";

import { Component, onWillUnmount, useState } from "@kornte/owl";
import { imageUrl } from "@web/core/utils/urls";

const userMenuRegistry = registry.category("user_menuitems");

export class UserMenu extends Component {
    static template = "web.UserMenu";
    static components = { DropdownGroup, Dropdown, DropdownItem, CheckBox };
    static props = {};

    setup() {
        this.userName = user.name;
        this.dbName = session.db;
        this.state = useState({
            avatarKey: user.writeDate || String(Date.now()),
        });
        const onAvatarUpdated = (ev) => {
            const detail = ev?.detail || ev || {};
            if (!detail.partnerId || detail.partnerId === user.partnerId) {
                this.state.avatarKey = detail.writeDate || String(Date.now());
            }
        };
        userBus.addEventListener("AVATAR_UPDATED", onAvatarUpdated);
        onWillUnmount(() => {
            userBus.removeEventListener("AVATAR_UPDATED", onAvatarUpdated);
        });
        // Subscribe to cross-tab server bus notifications when bus_service is available
        const busService = this.env.services?.bus_service;
        if (busService && typeof busService.subscribe === "function") {
            const onBusAvatar = (payload) => {
                if (payload && payload.partner_id === user.partnerId) {
                    const key = payload.write_date || String(Date.now());
                    user.writeDate = key;
                    this.state.avatarKey = key;
                }
            };
            busService.subscribe("kornte.avatar_updated", onBusAvatar);
        }
    }

    get source() {
        return imageUrl("res.partner", user.partnerId, "avatar_128", {
            unique: this.state.avatarKey,
        });
    }

    getElements() {
        const sortedItems = userMenuRegistry
            .getAll()
            .map((element) => element(this.env))
            .filter((element) => (element.show ? element.show() : true))
            .sort((x, y) => {
                const xSeq = x.sequence ? x.sequence : 100;
                const ySeq = y.sequence ? y.sequence : 100;
                return xSeq - ySeq;
            });
        return sortedItems;
    }
}

export const systrayItem = {
    Component: UserMenu,
};
registry.category("systray").add("web.user_menu", systrayItem, { sequence: 0 });
