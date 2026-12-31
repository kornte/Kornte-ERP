import { NavBar } from "@web/webclient/navbar/navbar";
import { useService, useBus } from "@web/core/utils/hooks";
import { _t } from "@web/core/l10n/translation";
import { useEffect, useRef } from "@kornte/owl";
import { user } from "@web/core/user";
import { ShellTopMenu } from "../shell/shell_menu";

export class EnterpriseNavBar extends NavBar {
    static template = "kornte_engine.EnterpriseNavBar";
    static components = { ...NavBar.components, ShellTopMenu };
    setup() {
        super.setup();
        this.hm = useService("home_menu");
        this.pwa = useService("pwa");
        this.menuAppsRef = useRef("menuApps");
        this.navRef = useRef("nav");
        this._busToggledCallback = () => this._updateMenuAppsIcon();
        useBus(this.env.bus, "HOME-MENU:TOGGLED", this._busToggledCallback);
        useEffect(() => {
            this._updateMenuAppsIcon();
            // The Apps action builds its top menu entries asynchronously in some kornte
            // versions, so apply the small Apps-page-only patch again after render.
            setTimeout(() => this._patchAppsPageTopMenu(), 0);
        });
    }
    /** Top Navigation puts the app tabs on this navbar line. Phones keep the burger menu. */
    get showTopMenu() {
        return !this.env.isSmall && user.settings?.obs_layout === "topnav";
    }
    get hasBackgroundAction() {
        return this.hm.hasBackgroundAction;
    }
    get isInApp() {
        return !this.hm.hasHomeMenu;
    }

    get isAppsPage() {
        const app = this.currentApp || {};
        const appName = (app.name || app.label || "").toString().trim().toLowerCase();
        const appXmlid = (app.xmlid || "").toString().toLowerCase();
        const path = window.location.pathname.toLowerCase();
        const hash = window.location.hash.toLowerCase();

        return (
            appName === "apps" ||
            appName === "app store" ||
            appXmlid.includes("menu_apps") ||
            appXmlid.includes("apps_menu") ||
            path.endsWith("/apps") ||
            hash.includes("menu_id=apps") ||
            hash.includes("app=apps")
        );
    }

    _openAppMenuSidebar() {
        if (this.hm.hasHomeMenu) {
            this.hm.toggle(false);
        } else {
            this.state.isAppMenuSidebarOpened = true;
        }
    }
    _updateMenuAppsIcon() {
        const menuAppsEl = this.menuAppsRef.el;
        menuAppsEl.classList.toggle("o_hidden", !this.isInApp && !this.hasBackgroundAction);
        menuAppsEl.classList.toggle(
            "o_menu_toggle_back",
            !this.isInApp && this.hasBackgroundAction
        );
        if (!this.isScopedApp) {
            const title =
                !this.isInApp && this.hasBackgroundAction ? _t("Previous view") : _t("Home menu");
            menuAppsEl.title = title;
            menuAppsEl.ariaLabel = title;
        }

        const menuBrand = this.navRef.el.querySelector(".o_menu_brand");
        if (menuBrand) {
            menuBrand.classList.toggle("o_hidden", !this.isInApp);
        }

        const menuBrandIcon = this.navRef.el.querySelector(".o_menu_brand_icon");
        if (menuBrandIcon) {
            menuBrandIcon.classList.toggle("o_hidden", !this.isInApp);
        }

        const appSubMenus = this.appSubMenus.el;
        if (appSubMenus) {
            // Keep the Apps toolbar visible in debug mode. Only hide the Apps
            // filter dropdown on the Apps page.
            appSubMenus.classList.toggle("o_hidden", !this.isInApp);
            this._patchAppsPageTopMenu();
        }

        const breadcrumb = this.navRef.el.querySelector(".o_breadcrumb");
        if (breadcrumb) {
            breadcrumb.classList.toggle("o_hidden", !this.isInApp);
        }
    }

    _patchAppsPageTopMenu() {
        const appSubMenus = this.appSubMenus?.el;
        if (!appSubMenus) {
            return;
        }

        const hiddenDropdowns = appSubMenus.querySelectorAll(".o_kornte_apps_filter_dropdown_hidden");

        if (!this.isAppsPage) {
            hiddenDropdowns.forEach((el) => {
                el.classList.remove("o_kornte_apps_filter_dropdown_hidden", "d-none");
            });
            return;
        }

        appSubMenus.classList.remove("o_hidden");

        const directChildren = [...appSubMenus.children];
        const appsFilterDropdown = directChildren.find((el) => {
            const text = (el.textContent || "").replace(/\s+/g, " ").trim();
            return (
                text === "Apps" ||
                text.startsWith("Apps ") ||
                (text.includes("Main Apps") &&
                    (text.includes("Theme Store") || text.includes("Third-Party Apps")))
            );
        });

        if (appsFilterDropdown) {
            appsFilterDropdown.classList.add("o_kornte_apps_filter_dropdown_hidden", "d-none");
        }

    }

    /**
     * @override
     */
    onAllAppsBtnClick() {
        super.onAllAppsBtnClick();
        this.hm.toggle(true);
        this._closeAppMenuSidebar();
    }
}
