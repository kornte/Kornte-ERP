import { _t } from "@web/core/l10n/translation";
import { hasTouch, isIosApp, isMacOS } from "@web/core/browser/feature_detection";
import { useHotkey } from "@web/core/hotkeys/hotkey_hook";
import { user } from "@web/core/user";
import { useBus, useService } from "@web/core/utils/hooks";
import { firstActionMenu, hasOpenableMenu, visibleApps } from "../shell/shell_menu";
import { filterOpenableApps } from "../shell/menu_search.js";
import { useSortable } from "@web/core/utils/sortable_owl";

import {
    Component,
    useExternalListener,
    onMounted,
    onPatched,
    onWillUpdateProps,
    useState,
    useRef,
} from "@kornte/owl";

/**
 * Home screen styles, chosen in Settings. Each one lists the same apps and menus.
 * The default is the grid. The value comes from the user's settings and is checked here.
 */
export const HOME_STYLES = Object.freeze(["grid", "tiles", "launcher", "directory"]);
const SEARCH_LIMIT = 40;

/**
 * Light display-label cleanup for the visual app launcher grid.
 * Preserves authentic application names (e.g. Time Off, Timesheets, Manufacturing,
 * Maintenance, Appointments, Subscriptions, Recruitment, Dashboards, Point of Sale)
 * and trims only internal/vendor prefixes. Full menu name is always shown on hover.
 */
export const LAUNCHER_SHORT_LABELS = Object.freeze({
    "sign.menu_document": "Sign",
});

const LAUNCHER_NAME_MAP = Object.freeze({
    "sign plus": "Sign",
    "ultra events": "Events",
    "facility operations": "Facilities",
    "kornte trade": "Trade",
    "kornte saas": "SaaS",
    "wp studio": "WordPress",
    "shopify studio": "Shopify",
    "amazon studio": "Amazon",
    "k-properties": "Properties",
    "k-construction": "Construction",
    "k-school": "School",
    "k-tours": "Tours",
});

export function formatLauncherLabel(app) {
    const raw = String(app?.label || app?.name || "").trim();
    if (!raw) {
        return "";
    }
    if (app?.xmlid && LAUNCHER_SHORT_LABELS[app.xmlid]) {
        return LAUNCHER_SHORT_LABELS[app.xmlid];
    }
    const mapped = LAUNCHER_NAME_MAP[raw.toLowerCase()];
    if (mapped) {
        return mapped;
    }
    return raw;
}

/**
 * Pages (menus with an action) under a menu, in kornte's order. Group headings are kept with a
 * depth, so the directory can show them. Each entry: { key, name, menu, depth, isGroup }.
 */
export function flattenPages(menu, depth = 0, out = []) {
    for (const child of menu.childrenTree || []) {
        if (!hasOpenableMenu(child)) {
            continue;
        }
        if (child.actionID) {
            out.push({ key: child.id, name: child.name, menu: child, depth, isGroup: false });
        } else {
            out.push({ key: child.id, name: child.name, menu: null, depth, isGroup: true });
        }
        flattenPages(child, depth + 1, out);
    }
    return out;
}

class FooterComponent extends Component {
    static template = "kornte_engine.HomeMenu.CommandPalette.Footer";
    static props = {
        //prop added by the command palette
        switchNamespace: { type: Function, optional: true },
    };

    setup() {
        this.controlKey = isMacOS() ? "COMMAND" : "CONTROL";
    }
}
/**
 * Home menu
 *
 * This component handles the display and navigation between the different
 * available applications and menus.
 * @extends Component
 */
export class HomeMenu extends Component {
    static template = "kornte_engine.HomeMenu";
    static props = {
        apps: {
            type: Array,
            element: {
                type: Object,
                shape: {
                    actionID: Number,
                    href: String,
                    appID: Number,
                    id: Number,
                    label: String,
                    parents: String,
                    webIcon: {
                        type: [
                            Boolean,
                            String,
                            {
                                type: Object,
                                optional: 1,
                                shape: {
                                    iconClass: String,
                                    color: String,
                                    backgroundColor: String,
                                },
                            },
                        ],
                        optional: true,
                    },
                    webIconData: { type: String, optional: 1 },
                    xmlid: String,
                },
            },
        },
        reorderApps: { type: Function },
    };

    /**
     * @param {Object} props
     * @param {Object[]} props.apps application icons
     * @param {number} props.apps[].actionID
     * @param {number} props.apps[].id
     * @param {string} props.apps[].label
     * @param {string} props.apps[].parents
     * @param {(boolean|string|Object)} props.apps[].webIcon either:
     *      - boolean: false (no webIcon)
     *      - string: path to kornte icon file
     *      - Object: customized icon (background, class and color)
     * @param {string} [props.apps[].webIconData]
     * @param {string} props.apps[].xmlid
     * @param {function} props.reorderApps
     */
    setup() {
        this.command = useService("command");
        this.menus = useService("menu");
        this.homeMenuService = useService("home_menu");
        this.ui = useService("ui");
        this.workspace = useService("kornte_workspace");
        this.state = useState({
            focusedIndex: null,
            isIosApp: isIosApp(),
            query: "",
            tileCategory: "All",
            activeLetter: "",
        });
        useBus(this.env.bus, "KORNTE_WORKSPACE:UPDATE", () => this.render());
        this.inputRef = useRef("input");
        this.launcherRef = useRef("launcher");
        this.rootRef = useRef("root");
        this.pressTimer;

        if (!this.env.isSmall) {
            this._registerHotkeys();
        }

        useSortable({
            enable: this._enableAppsSorting,
            // Params
            ref: this.rootRef,
            elements: ".o_draggable",
            cursor: "move",
            delay: 500,
            tolerance: 10,
            // Hooks
            onWillStartDrag: (params) => this._sortStart(params),
            onDrop: (params) => this._sortAppDrop(params),
        });

        onWillUpdateProps(() => {
            // State is reset on each remount
            this.state.focusedIndex = null;
        });

        onMounted(() => {
            if (!hasTouch()) {
                this._focusInput();
            }
        });

        onPatched(() => {
            if (this.state.focusedIndex !== null && !this.env.isSmall) {
                const selectedItem = document.querySelector(".o_home_menu .o_menuitem.o_focused");
                // When TAB is managed externally the class o_focused disappears.
                if (selectedItem) {
                    // Center window on the focused item
                    selectedItem.scrollIntoView({ block: "center" });
                }
            }
        });
    }

    //--------------------------------------------------------------------------
    // Getters
    //--------------------------------------------------------------------------

    /**
     * @returns {Object[]}
     */
    get displayedApps() {
        return filterOpenableApps(this.props.apps, this.menus.getMenuAsTree("root"));
    }

    /**
     * Concise single-word caption for grid/launcher UI without modifying technical names.
     */
    getLauncherLabel(app) {
        return formatLauncherLabel(app);
    }

    /** The style chosen in Settings. Unknown values fall back to the grid. */
    get homeStyle() {
        const style = user.settings?.obs_home_style;
        return HOME_STYLES.includes(style) ? style : "grid";
    }

    /** Apps with at least one page, A-Z, each with its pages in kornte's order. */
    get appSections() {
        return visibleApps(this.menus).map((app) => ({
            id: app.id,
            name: app.name,
            app,
            webIconData: app.webIconData,
            pages: flattenPages(app),
        }));
    }

    /** Pages that match the launcher's search text, by page name or app name. */
    get searchResults() {
        const query = this.state.query.trim().toLowerCase();
        if (!query) {
            return [];
        }
        const hits = [];
        for (const section of this.appSections) {
            for (const page of section.pages) {
                if (page.isGroup) {
                    continue;
                }
                if (page.name.toLowerCase().includes(query) || section.name.toLowerCase().includes(query)) {
                    hits.push({ key: page.key, name: page.name, appName: section.name, menu: page.menu });
                }
                if (hits.length >= SEARCH_LIMIT) {
                    return hits;
                }
            }
        }
        return hits;
    }

    /** Apps grouped under their first letter, for the directory. */
    get directoryGroups() {
        const groups = [];
        for (const section of this.appSections) {
            const first = (section.name || "#").charAt(0).toUpperCase();
            const letter = /[A-Z]/.test(first) ? first : "#";
            let group = groups.find((g) => g.letter === letter);
            if (!group) {
                group = { letter, sections: [] };
                groups.push(group);
            }
            group.sections.push(section);
        }
        return groups;
    }

    /** Classify apps into readable business categories for Tiles & Launcher without modifying app metadata. */
    getAppCategory(app) {
        const key = `${app?.xmlid || ""} ${app?.name || ""} ${app?.label || ""}`.toLowerCase();
        if (/(admin|setting|system|licens|studio|security|developer|module|apps)/.test(key)) {
            return "Platform";
        }
        if (/(account|invoic|financ|expense|payroll|asset|budget|tax|pos|point of sale)/.test(key)) {
            return "Finance";
        }
        if (/(crm|sales|subscript|ecommerce|website|market|event|survey|appointment|contact|partner)/.test(key)) {
            return "Growth";
        }
        if (/(employee|hr|recruit|time off|timesheet|attendance|biometric|ess|self-service|appraisal|skill|learn)/.test(key)) {
            return "People";
        }
        if (/(inventory|stock|purchase|manufactur|mrp|mainten|fleet|quality|repair|barcode|plm|iot|facility)/.test(key)) {
            return "Operations";
        }
        if (/(discuss|mail|calendar|note|document|knowledge|project|helpdesk|sign|dashboard|board|ai|copilot)/.test(key)) {
            return "Workspace";
        }
        return "Business";
    }

    getAppPageCount(app) {
        const tree = this.menus.getMenuAsTree("root");
        const children = tree?.childrenTree || [];
        const match = children.find((c) => String(c.id) === String(app.id));
        if (!match) {
            return 0;
        }
        return flattenPages(match).filter((p) => !p.isGroup).length;
    }

    get tileCategories() {
        const seen = new Set(["All"]);
        for (const app of this.displayedApps) {
            seen.add(this.getAppCategory(app));
        }
        return [...seen];
    }

    get filteredTileApps() {
        const q = this.state.query.trim().toLowerCase();
        const cat = this.state.tileCategory || "All";
        return this.displayedApps.filter((app) => {
            if (cat !== "All" && this.getAppCategory(app) !== cat) {
                return false;
            }
            if (!q) {
                return true;
            }
            return `${app.label || ""} ${app.name || ""}`.toLowerCase().includes(q);
        });
    }

    get filteredDirectoryGroups() {
        const q = this.state.query.trim().toLowerCase();
        if (!q) {
            return this.directoryGroups;
        }
        const out = [];
        for (const group of this.directoryGroups) {
            const matchingSections = [];
            for (const sec of group.sections) {
                const appHit = (sec.name || "").toLowerCase().includes(q);
                const pages = appHit
                    ? sec.pages
                    : sec.pages.filter((p) => !p.isGroup && (p.name || "").toLowerCase().includes(q));
                if (appHit || pages.length) {
                    matchingSections.push({ ...sec, pages });
                }
            }
            if (matchingSections.length) {
                out.push({ letter: group.letter, sections: matchingSections });
            }
        }
        return out;
    }

    get directoryLetters() {
        return this.directoryGroups.map((g) => g.letter);
    }

    setTileCategory(cat) {
        this.state.tileCategory = cat;
    }

    clearQuery() {
        this.state.query = "";
    }

    jumpToLetter(letter) {
        this.state.activeLetter = letter;
        const target = this.rootRef.el?.querySelector(`[data-dir-letter="${letter}"]`);
        if (target) {
            target.scrollIntoView({ behavior: "smooth", block: "start" });
        }
    }

    isFavourite(menuId) {
        return (this.workspace.state.favourites || []).some((f) => String(f.id) === String(menuId));
    }

    async toggleFavourite(menu, ev) {
        ev?.stopPropagation?.();
        ev?.preventDefault?.();
        const id = menu?.id;
        if (!id) {
            return;
        }
        if (typeof this.workspace.toggleFavourite === "function") {
            await this.workspace.toggleFavourite(id);
        }
    }

    get favourites() {
        return this.workspace.state.favourites;
    }

    get recents() {
        return this.workspace.state.recents.slice(0, 8);
    }

    get launcherPlaceholder() {
        return _t("Search apps and pages");
    }

    /**
     * @returns {number}
     */
    get maxIconNumber() {
        const w = window.innerWidth;
        if (w < 576) {
            return 3;
        } else if (w < 768) {
            return 4;
        } else if (w < 992) {
            return 6;
        } else if (w < 1200) {
            return 8;
        } else {
            return 12;
        }
    }

    //--------------------------------------------------------------------------
    // Private
    //--------------------------------------------------------------------------

    /**
     * @private
     * @param {Object} menu
     * @returns {Promise}
     */
    _openMenu(menu) {
        return this.menus.selectMenu(menu);
    }

    /**
     * Update this.state.focusedIndex if not null.
     * @private
     * @param {string} cmd
     */
    _updateFocusedIndex(cmd) {
        const nbrApps = this.displayedApps.length;
        const lastIndex = nbrApps - 1;
        const focusedIndex = this.state.focusedIndex;
        if (lastIndex < 0) {
            return;
        }
        if (focusedIndex === null) {
            this.state.focusedIndex = 0;
            return;
        }
        const lineNumber = Math.ceil(nbrApps / this.maxIconNumber);
        const currentLine = Math.ceil((focusedIndex + 1) / this.maxIconNumber);
        let newIndex;
        switch (cmd) {
            case "previousElem":
                newIndex = focusedIndex - 1;
                break;
            case "nextElem":
                newIndex = focusedIndex + 1;
                break;
            case "previousColumn":
                if (focusedIndex % this.maxIconNumber) {
                    // app is not the first one on its line
                    newIndex = focusedIndex - 1;
                } else {
                    newIndex =
                        focusedIndex + Math.min(lastIndex - focusedIndex, this.maxIconNumber - 1);
                }
                break;
            case "nextColumn":
                if (focusedIndex === lastIndex || (focusedIndex + 1) % this.maxIconNumber === 0) {
                    // app is the last one on its line
                    newIndex = (currentLine - 1) * this.maxIconNumber;
                } else {
                    newIndex = focusedIndex + 1;
                }
                break;
            case "previousLine":
                if (currentLine === 1) {
                    newIndex = focusedIndex + (lineNumber - 1) * this.maxIconNumber;
                    if (newIndex > lastIndex) {
                        newIndex = lastIndex;
                    }
                } else {
                    // we go to the previous line on same column
                    newIndex = focusedIndex - this.maxIconNumber;
                }
                break;
            case "nextLine":
                if (currentLine === lineNumber) {
                    newIndex = focusedIndex % this.maxIconNumber;
                } else {
                    // we go to the next line on the closest column
                    newIndex =
                        focusedIndex + Math.min(this.maxIconNumber, lastIndex - focusedIndex);
                }
                break;
        }
        // if newIndex is out of bounds -> normalize it
        if (newIndex < 0) {
            newIndex = lastIndex;
        } else if (newIndex > lastIndex) {
            newIndex = 0;
        }
        this.state.focusedIndex = newIndex;
    }

    _focusInput() {
        if (this.env.isSmall) {
            return;
        }
        // The launcher has its own visible search box. Other styles use the hidden one.
        const target = this.homeStyle === "launcher" && this.launcherRef.el ? this.launcherRef.el : this.inputRef.el;
        if (target) {
            target.focus({ preventScroll: true });
        }
    }

    /** Opens a page from any style: the launcher, the directory and the search results. */
    openPage(menu) {
        this._openMenu(menu);
    }

    openFavourite(favourite) {
        this.workspace.openMenu(favourite.id);
    }

    openRecord(entry) {
        this.workspace.openRecord(entry.model, entry.res_id);
    }

    /** Enter in the launcher opens the first result. */
    onLauncherKeydown(ev) {
        if (ev.key === "Enter" && this.searchResults.length) {
            ev.preventDefault();
            this.openPage(this.searchResults[0].menu);
        }
    }

    _enableAppsSorting() {
        // Alphabetical order is enforced by the home menu service, so users
        // cannot override it by dragging apps around.
        return false;
    }

    //--------------------------------------------------------------------------
    // Handlers
    //--------------------------------------------------------------------------

    /**
     * @param {Object} params
     * @param {HTMLElement} params.element
     * @param {HTMLElement} params.previous
     */
    _sortAppDrop({ element, previous }) {
        const order = this.props.apps.map((app) => app.xmlid);
        const elementId = element.children[0].dataset.menuXmlid;
        const elementIndex = order.indexOf(elementId);
        // first remove dragged element
        order.splice(elementIndex, 1);
        if (previous) {
            const prevIndex = order.indexOf(previous.children[0].dataset.menuXmlid);
            // insert dragged element after previous element
            order.splice(prevIndex + 1, 0, elementId);
        } else {
            // insert dragged element at beginning if no previous element
            order.splice(0, 0, elementId);
        }
        // apply new order
        this.props.reorderApps(order);
        user.setUserSettings("homemenu_config", JSON.stringify(order));
    }

    /**
     * @param {Object} params
     * @param {HTMLElement} params.element
     */
    _sortStart({ element, addClass }) {
        addClass(element.children[0], "o_dragged_app");
    }

    /**
     * @private
     * @param {Object} app
     */
    _onAppClick(app) {
        this._openMenu(app);
    }

    /**
     * @private
     */
    _registerHotkeys() {
        const hotkeys = [
            ["ArrowDown", () => this._updateFocusedIndex("nextLine")],
            ["ArrowRight", () => this._updateFocusedIndex("nextColumn")],
            ["ArrowUp", () => this._updateFocusedIndex("previousLine")],
            ["ArrowLeft", () => this._updateFocusedIndex("previousColumn")],
            ["Tab", () => this._updateFocusedIndex("nextElem")],
            ["shift+Tab", () => this._updateFocusedIndex("previousElem")],
            [
                "Enter",
                () => {
                    const menu = this.displayedApps[this.state.focusedIndex];
                    if (menu) {
                        this._openMenu(menu);
                    }
                },
            ],
            ["Escape", () => this.homeMenuService.toggle(false)],
        ];
        hotkeys.forEach((hotkey) => {
            useHotkey(...hotkey, {
                allowRepeat: true,
            });
        });
        useExternalListener(window, "keydown", this._onKeydownFocusInput);
    }

    _onKeydownFocusInput() {
        if (
            document.activeElement !== this.inputRef.el &&
            this.ui.activeElement === document &&
            !["TEXTAREA", "INPUT"].includes(document.activeElement.tagName)
        ) {
            this._focusInput();
        }
    }

    _onInputSearch() {
        const onClose = () => {
            this._focusInput();
            if (this.inputRef.el) {
                this.inputRef.el.value = "";
            }
        };
        const searchValue = this.compositionStart ? "/" : `/${this.inputRef.el.value.trim()}`;
        this.compositionStart = false;
        this.command.openMainPalette({ searchValue, FooterComponent }, onClose);
    }

    _onInputBlur() {
        if (hasTouch()) {
            return;
        }
        // if we blur search input to focus on body (eg. click on any
        // non-interactive element) restore focus to avoid IME input issue
        setTimeout(() => {
            if (document.activeElement === document.body && this.ui.activeElement === document) {
                this._focusInput();
            }
        }, 0);
    }

    _onCompositionStart() {
        this.compositionStart = true;
    }
}
