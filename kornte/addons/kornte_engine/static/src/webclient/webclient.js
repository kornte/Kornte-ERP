import { WebClient } from "@web/webclient/webclient";
import { user } from "@web/core/user";
import { useService } from "@web/core/utils/hooks";
import { EnterpriseNavBar } from "./navbar/navbar";
import { ShellDual, ShellFloating, ShellSidebar } from "./shell/shell_menu";

/**
 * Which shell renders for which layout. The shell components are shared: a layout chooses one of
 * them and then draws its own skin through `html[data-obs-layout="…"]` in the stylesheets. Adding a
 * layout therefore means adding a code to the catalogue and a skin, never a second navigation
 * implementation.
 */
export const LAYOUT_SHELLS = {
    sidebar: ["sidebar", "enterprise_sidebar"],
    dual: ["dual", "executive", "advanced_workspace"],
    floating: ["floating"],
};

function shellFor(layout) {
    for (const [shell, codes] of Object.entries(LAYOUT_SHELLS)) {
        if (codes.includes(layout)) {
            return shell;
        }
    }
    return null;
}

export class WebClientEnterprise extends WebClient {
    static components = {
        ...WebClient.components,
        NavBar: EnterpriseNavBar,
        ShellSidebar,
        ShellDual,
        ShellFloating,
    };
    setup() {
        super.setup();
        this.hm = useService("home_menu");
    }
    _loadDefaultApp() {
        return this.hm.toggle(true);
    }
    get shellLayout() {
        return user.settings?.obs_layout;
    }
    get activeShell() {
        return shellFor(this.shellLayout);
    }
    // Phones keep the burger menu; the navigation layouts are for desktop and tablet widths.
    get showSidebar() {
        return !this.env.isSmall && this.activeShell === "sidebar";
    }
    get showDual() {
        return !this.env.isSmall && this.activeShell === "dual";
    }
    get showFloating() {
        return !this.env.isSmall && this.activeShell === "floating";
    }
}
