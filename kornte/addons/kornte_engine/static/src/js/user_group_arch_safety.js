/** @kornte-module **/
// Compatibility fix for platform builds that interpolate raw category names
// into the access-rights widget's XML. Keep labels and group data unchanged.
import "@web/webclient/res_user_group_ids_field/res_user_group_ids_field";
import { registry } from "@web/core/registry";
import { patch } from "@web/core/utils/patch";
import { escape } from "@web/core/utils/strings";

const userGroupsField = registry.category("fields").get("res_user_group_ids");
patch(userGroupsField.component.prototype, {
    getCategoryArch(category) {
        return `<group string="${escape(category.name)}">${category.privileges
            .map((privilege) => this.getPrivilegeArch(privilege)).join("")}</group>`;
    },
});
