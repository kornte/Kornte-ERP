/**
 * "Pin record" in the control-panel cog menu of form views (Phase 4, UI-2).
 * Pinning is refused by the server unless the user can read the record.
 */
import { Component } from "@kornte/owl";
import { DropdownItem } from "@web/core/dropdown/dropdown_item";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useBus, useService } from "@web/core/utils/hooks";

export class PinRecordItem extends Component {
    static template = "kornte_engine.PinRecordItem";
    static components = { DropdownItem };
    static props = {};

    setup() {
        this.action = useService("action");
        this.workspace = useService("kornte_workspace");
        useBus(this.env.bus, "KORNTE_WORKSPACE:UPDATE", () => this.render());
    }

    /** The open record, or null when the current view is not a saved record. */
    get record() {
        const props = this.action.currentController?.props || {};
        if (!props.resModel || typeof props.resId !== "number") {
            return null;
        }
        return { model: props.resModel, id: props.resId };
    }

    get isPinned() {
        const record = this.record;
        return Boolean(record) && this.workspace.state.pins.some((p) => p.model === record.model && p.res_id === record.id);
    }

    get label() {
        return this.isPinned ? _t("Unpin record") : _t("Pin record");
    }

    async onSelected() {
        const record = this.record;
        if (record) {
            await this.workspace.togglePin(record.model, record.id);
        }
    }
}

export const pinRecordItem = {
    Component: PinRecordItem,
    groupNumber: 30,
    isDisplayed: ({ config }) => config.actionType === "ir.actions.act_window" && config.viewType === "form",
};

registry.category("cogMenu").add("kornte-pin-record", pinRecordItem, { sequence: 15 });
