/**
 * Menu components for the navigation layouts: Modern Sidebar, Top Navigation,
 * Dual Sidebar and Floating Navigation.
 *
 * All of them read the menu service tree, so they only show menus the current
 * user can open. Hiding a menu is presentation only; the server still checks
 * access when an action is opened. Apps are sorted A-Z. Menus inside an app
 * keep kornte's order.
 */
import { Component, onMounted, onPatched, onWillUnmount, onWillUpdateProps, useExternalListener, useRef, useState } from "@kornte/owl";
import { _t } from "@web/core/l10n/translation";
import { rpc } from "@web/core/network/rpc";
import { user } from "@web/core/user";
import { useBus, useService } from "@web/core/utils/hooks";
import { firstActionMenu, hasOpenableMenu, searchMenus } from "./menu_search.js";

export { firstActionMenu, hasOpenableMenu };

const RECENT_LIMIT = 5;
/** Top bar: widths used for apps that are not rendered yet, and for the More button before it is measured. */
const TOP_FALLBACK_WIDTH = 140;
const TOP_MORE_WIDTH = 120;
/** Top bar in icon mode: estimate for an app shown as an icon, until it is measured. */
const TOP_ICON_WIDTH = 60;
/** Floating rail: how many app icons it shows. The current app is always among them. */
const RAIL_LIMIT = 7;
const collator = new Intl.Collator(undefined, { sensitivity: "base", numeric: true });

function byName(a, b) {
    return collator.compare(a.name || "", b.name || "");
}

/** Apps sorted A-Z, keeping only apps that have at least one openable menu. */
export function visibleApps(menuService) {
    return [...menuService.getMenuAsTree("root").childrenTree]
        .filter((app) => hasOpenableMenu(app))
        .sort(byName);
}

export class ShellMenuNode extends Component {
    static template = "kornte_engine.ShellMenuNode";
    static props = {
        node: Object,
        onSelect: Function,
        isApp: { type: Boolean, optional: true },
        isCurrentApp: { type: Boolean, optional: true },
        open: { type: Boolean, optional: true },
    };

    setup() {
        this.state = useState({ open: Boolean(this.props.open) });
        this.workspace = useService("kornte_workspace");
        useBus(this.env.bus, "KORNTE_WORKSPACE:UPDATE", () => this.render());
        onWillUpdateProps((nextProps) => {
            if ("open" in nextProps && nextProps.open !== undefined) {
                this.state.open = Boolean(nextProps.open);
            }
        });
    }

    /** Favourite toggle, shown on menus that open a page. */
    get canFavourite() {
        return Boolean(this.props.node.actionID) && !this.hasChildren && !this.props.isApp;
    }

    get isFavourite() {
        return this.workspace.state.favourites.some((f) => f.id === this.props.node.id);
    }

    get favouriteLabel() {
        return this.isFavourite ? _t("Remove from favourites") : _t("Add to favourites");
    }

    onFavouriteClick(ev) {
        ev.stopPropagation();
        this.workspace.toggleFavourite(this.props.node.id);
    }

    get hasChildren() {
        return (this.props.node.childrenTree || []).some(hasOpenableMenu);
    }

    get visibleChildren() {
        return (this.props.node.childrenTree || []).filter(hasOpenableMenu);
    }

    /** Group header: toggles its children. For an app header it also opens the app's first page. */
    onGroupClick() {
        if (this.props.isApp) {
            const isCollapsed = typeof document !== "undefined" && document.documentElement?.classList.contains("kornte-sidebar-collapsed");
            if (!this.props.isCurrentApp || isCollapsed) {
                this.state.open = true;
                const target = firstActionMenu(this.props.node);
                if (target) {
                    this.props.onSelect(target, true);
                }
            } else {
                this.state.open = !this.state.open;
            }
        } else {
            this.state.open = !this.state.open;
        }
    }

    onLeafClick() {
        this.props.onSelect(this.props.node, Boolean(this.props.isApp));
    }
}
ShellMenuNode.components = { ShellMenuNode };

/** Vertical app list with each app's menus. Used as the Modern Sidebar layout. */
export class ShellSidebar extends Component {
    static template = "kornte_engine.ShellSidebar";
    static components = { ShellMenuNode };
    static props = {};

    setup() {
        this.menuService = useService("menu");
        this.workspace = useService("kornte_workspace");
        useBus(this.env.bus, "KORNTE_WORKSPACE:UPDATE", () => this.render());
        this.apps = visibleApps(this.menuService);
        // The collapsed state is a user setting, so it follows the user across devices.
        this.state = useState({ collapsed: Boolean(user.settings.obs_sidebar_collapsed), query: "" });
        this.syncRootClass();
        useBus(this.env.bus, "MENUS:APP-CHANGED", () => this.render());
    }

    get favourites() {
        return this.workspace.state.favourites;
    }

    get pins() {
        return this.workspace.state.pins;
    }

    get recents() {
        return this.workspace.state.recents.slice(0, RECENT_LIMIT);
    }

    get hasWorkspaceItems() {
        return this.favourites.length + this.pins.length + this.recents.length > 0;
    }

    openFavourite(favourite) {
        this.workspace.openMenu(favourite.id);
    }

    openRecord(entry) {
        this.workspace.openRecord(entry.model, entry.res_id);
    }

    get currentAppId() {
        return this.menuService.getCurrentApp()?.id;
    }

    get currentApp() {
        return this.menuService.getCurrentApp();
    }

    /** Menus of the current app, shown without the app's own title (the top bar already shows it). */
    get currentChildren() {
        return (this.currentApp?.childrenTree || []).filter(hasOpenableMenu);
    }

    get isSearching() {
        return this.state.query.trim() !== "";
    }

    /** Pages of every app whose name matches the search. */
    get searchResults() {
        return searchMenus(this.apps, this.state.query);
    }

    onSearchInput(ev) {
        this.state.query = ev.target.value;
    }

    onSearchKeydown(ev) {
        if (ev.key === "Escape") {
            this.state.query = "";
        } else if (ev.key === "Enter" && this.searchResults.length) {
            this.onHitClick(this.searchResults[0]);
        }
    }

    onHitClick(hit) {
        this.state.query = "";
        this.menuService.selectMenu(hit.menu);
    }

    syncRootClass() {
        document.documentElement.classList.toggle("kornte-sidebar-collapsed", this.state.collapsed);
    }

    async toggleCollapsed() {
        this.state.collapsed = !this.state.collapsed;
        if (this.state.collapsed) {
            // The search field is hidden when collapsed, so a leftover query must not keep filtering the list.
            this.state.query = "";
        }
        this.syncRootClass();
        const value = this.state.collapsed;
        user.settings.obs_sidebar_collapsed = value;
        try {
            await rpc("/web/dataset/call_kw/res.users.settings/set_res_users_settings", {
                model: "res.users.settings",
                method: "set_res_users_settings",
                args: [[user.settings.id]],
                kwargs: { new_settings: { obs_sidebar_collapsed: value }, context: user.context },
            });
        } catch (error) {
            console.warn("The sidebar state could not be saved.", error);
        }
    }

    onSelect(menu) {
        this.state.query = "";
        this.menuService.selectMenu(menu);
    }
}

/** Number of pages (menus with an action) under a menu. */
export function countPages(menu) {
    const own = menu.actionID ? 1 : 0;
    return (menu.childrenTree || []).filter(hasOpenableMenu).reduce((sum, child) => sum + countPages(child), own);
}

/** Columns for a menu panel: a long list of pages is split into columns. */
export function panelColumns(pages) {
    if (pages > 24) {
        return 3;
    }
    if (pages > 10) {
        return 2;
    }
    return 1;
}

function sameIds(a, b) {
    if (a === b) {
        return true;
    }
    if (!a || !b || a.length !== b.length) {
        return false;
    }
    return a.every((id, index) => id === b[index]);
}

/**
 * Top Navigation: one button per app with its menus in a panel. Apps that do not fit
 * in the bar are measured and moved under a More menu, in A-Z order.
 */
export class ShellTopMenu extends Component {
    static template = "kornte_engine.ShellTopMenu";
    static components = { ShellMenuNode };
    static props = {};
    setup() {
        this.menuService = useService("menu");
        this.apps = visibleApps(this.menuService);
        this.hasOpenableMenu = hasOpenableMenu;
        this.rootRef = useRef("root");
        this.listRef = useRef("list");
        // Widths measured with labels, and widths measured as icons only.
        this.widths = new Map();
        this.iconWidths = new Map();
        this.moreWidth = TOP_MORE_WIDTH;
        // iconMode: labels are hidden so that more apps fit. visibleIds is null while every app fits in the bar.
        this.state = useState({ openAppId: null, moreOpen: false, visibleIds: null, iconMode: false });
        useBus(this.env.bus, "MENUS:APP-CHANGED", () => this.render());
        onMounted(() => {
            this.observer = new ResizeObserver(() => this.fit());
            this.observer.observe(this.rootRef.el);
            this.fit();
        });
        // Each render changes what is on screen, so the bar is measured again after it.
        onPatched(() => this.fit());
        onWillUnmount(() => this.observer?.disconnect());
        // Close an open panel on an outside click or Escape.
        useExternalListener(window, "click", (ev) => {
            if ((this.state.openAppId !== null || this.state.moreOpen) && !this.rootRef.el?.contains(ev.target)) {
                this.close();
            }
        });
        useExternalListener(window, "keydown", (ev) => {
            if (ev.key === "Escape") {
                this.close();
            }
        });
    }
    close() {
        this.state.openAppId = null;
        this.state.moreOpen = false;
    }
    /**
     * Measures the rendered apps and decides how the bar shows them: with labels when they all fit,
     * as icons when that is enough, and otherwise icons plus a More menu for the apps that do not fit.
     * Widths of apps that are not rendered come from the last measurement.
     */
    fit() {
        const root = this.rootRef.el;
        const list = this.listRef.el;
        if (!root || !list) {
            return;
        }
        // The DOM shows the mode of the last render, so measurements go to that mode's cache.
        const domIconMode = root.classList.contains("kornte_topmenu--icons");
        const cache = domIconMode ? this.iconWidths : this.widths;
        for (const item of list.querySelectorAll(":scope > li[data-app-id]")) {
            cache.set(Number(item.dataset.appId), item.getBoundingClientRect().width);
        }
        const more = root.querySelector(".kornte_topmenu__more");
        if (more) {
            this.moreWidth = more.getBoundingClientRect().width;
        }
        const available = root.clientWidth;
        const fullWidths = this.apps.map((app) => this.widths.get(app.id) ?? TOP_FALLBACK_WIDTH);
        const iconWidths = this.apps.map((app) => this.iconWidths.get(app.id) ?? TOP_ICON_WIDTH);
        const sum = (widths) => widths.reduce((total, width) => total + width, 0);
        let iconMode = false;
        let ids = null;
        if (sum(fullWidths) <= available) {
            iconMode = false;
        } else if (sum(iconWidths) <= available) {
            iconMode = true;
        } else {
            iconMode = true;
            let room = available - this.moreWidth;
            ids = [];
            for (let index = 0; index < this.apps.length; index++) {
                if (iconWidths[index] > room) {
                    break;
                }
                room -= iconWidths[index];
                ids.push(this.apps[index].id);
            }
        }
        if (iconMode !== this.state.iconMode) {
            this.state.iconMode = iconMode;
        }
        if (!sameIds(ids, this.state.visibleIds)) {
            this.state.visibleIds = ids;
        }
    }

    isShown(app) {
        return this.state.visibleIds === null || this.state.visibleIds.includes(app.id);
    }
    get overflowApps() {
        return this.apps.filter((app) => !this.isShown(app));
    }
    get overflowHasCurrent() {
        return this.overflowApps.some((app) => app.id === this.currentAppId);
    }
    get currentAppId() {
        return this.menuService.getCurrentApp()?.id;
    }
    /** Columns of a menu panel, as a CSS custom property. */
    panelStyle(app) {
        return `--cols: ${panelColumns(countPages(app))}`;
    }
    /** Panels of apps in the right half open to the left, so they stay on screen. */
    panelClass(app) {
        return this.apps.indexOf(app) >= this.apps.length / 2 ? "kornte_topmenu__panel--end" : "";
    }
    togglePanel(app) {
        this.state.moreOpen = false;
        this.state.openAppId = this.state.openAppId === app.id ? null : app.id;
    }
    toggleMore() {
        this.state.openAppId = null;
        this.state.moreOpen = !this.state.moreOpen;
    }
    openApp(app) {
        this.close();
        const target = firstActionMenu(app);
        if (target) {
            this.menuService.selectMenu(target);
        }
    }
    onSelect(menu) {
        this.close();
        this.menuService.selectMenu(menu);
    }
}

/**
 * Dual Sidebar: a narrow rail of app buttons, and beside it a panel with the
 * menus of the current app.
 */
export class ShellDual extends Component {
    static template = "kornte_engine.ShellDual";
    static components = { ShellMenuNode };
    static props = {};

    setup() {
        this.menuService = useService("menu");
        this.apps = visibleApps(this.menuService);
        this.state = useState({ query: "" });
        useBus(this.env.bus, "MENUS:APP-CHANGED", () => {
            this.state.query = "";
            this.render();
        });
    }

    /** Pages of every app whose name matches the search, with the menus above them as a path. */
    get searchResults() {
        return searchMenus(this.apps, this.state.query);
    }

    get isSearching() {
        return this.state.query.trim() !== "";
    }

    onSearchInput(ev) {
        this.state.query = ev.target.value;
    }

    onSearchKeydown(ev) {
        if (ev.key === "Escape") {
            this.state.query = "";
        } else if (ev.key === "Enter" && this.searchResults.length) {
            this.onHitClick(this.searchResults[0]);
        }
    }

    onHitClick(hit) {
        this.state.query = "";
        this.menuService.selectMenu(hit.menu);
    }

    get currentApp() {
        return this.menuService.getCurrentApp();
    }

    get currentAppId() {
        return this.currentApp?.id;
    }

    get panelChildren() {
        return (this.currentApp?.childrenTree || []).filter(hasOpenableMenu);
    }

    get emptyText() {
        return _t("Choose an app to see its menus.");
    }

    openApp(app) {
        const target = firstActionMenu(app);
        if (target) {
            this.menuService.selectMenu(target);
        }
    }

    onSelect(menu) {
        this.state.query = "";
        this.menuService.selectMenu(menu);
    }
}

/**
 * Floating Navigation: a slim rail of app icons on the right edge of the screen. It widens to
 * show app names while it has the pointer or focus. The page is not moved, and the rail never covers
 * the top-left actions such as New. The grid button opens every app's menus in a drawer beside the rail.
 * Both close after a page is chosen, on a click outside, or on Escape.
 */
export class ShellFloating extends Component {
    static template = "kornte_engine.ShellFloating";
    static components = { ShellMenuNode };
    static props = {};
    setup() {
        this.menuService = useService("menu");
        this.apps = visibleApps(this.menuService);
        this.hasOpenableMenu = hasOpenableMenu;
        this.state = useState({ open: false });
        this.label = _t("All apps");
        useBus(this.env.bus, "MENUS:APP-CHANGED", () => this.render());
        // Escape closes the drawer. The listener is attached in the capture phase on the document,
        // so it still fires when another handler (the global hotkey service, a focused field) stops
        // the event before it reaches the window.
        const closeOnEscape = (ev) => {
            if (ev.key === "Escape" && this.state.open) {
                ev.stopPropagation();
                this.close();
            }
        };
        useExternalListener(document, "keydown", closeOnEscape, { capture: true });
        useExternalListener(window, "keydown", closeOnEscape);
    }
    get currentAppId() {
        return this.menuService.getCurrentApp()?.id;
    }
    /** The first apps, plus the current app when it is further along. */
    get dockApps() {
        const first = this.apps.slice(0, RAIL_LIMIT);
        const current = this.apps.find((app) => app.id === this.currentAppId);
        if (current && !first.includes(current) && first.length) {
            first[first.length - 1] = current;
        }
        return first;
    }
    toggle() {
        this.state.open = !this.state.open;
    }
    close() {
        this.state.open = false;
    }
    openApp(app) {
        this.close();
        const target = firstActionMenu(app);
        if (target) {
            this.menuService.selectMenu(target);
        }
    }
    onSelect(menu) {
        this.close();
        this.menuService.selectMenu(menu);
    }
}
