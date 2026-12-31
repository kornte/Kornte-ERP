/** @kornte-module **/
import { Component, onMounted, onWillUnmount, useRef, useState } from "@kornte/owl";
import { rpc } from "@web/core/network/rpc";
import { useService } from "@web/core/utils/hooks";
import { user } from "@web/core/user";
import { searchMenus, firstActionMenu } from "../shell/menu_search.js";

const RECENT_KEY_PREFIX = "kornte_global_search_recent_v1_";
const MAX_RECENTS = 6;
const CATEGORIES = [
    { id: "all", label: "All" },
    { id: "apps", label: "Apps" },
    { id: "employees", label: "Employees" },
    { id: "customers", label: "Customers" },
    { id: "vendors", label: "Vendors" },
    { id: "contacts", label: "Contacts" },
    { id: "products", label: "Products" },
    { id: "documents", label: "Documents" },
    { id: "records", label: "Records" },
];

export function splitHighlight(text, query) {
    const raw = String(text || "");
    const q = String(query || "").trim();
    if (!q || !raw) {
        return [{ text: raw, match: false }];
    }
    const lowerRaw = raw.toLowerCase();
    const lowerQ = q.toLowerCase();
    const parts = [];
    let cursor = 0;
    let idx = lowerRaw.indexOf(lowerQ, cursor);
    while (idx !== -1) {
        if (idx > cursor) {
            parts.push({ text: raw.slice(cursor, idx), match: false });
        }
        parts.push({ text: raw.slice(idx, idx + q.length), match: true });
        cursor = idx + q.length;
        idx = lowerRaw.indexOf(lowerQ, cursor);
    }
    if (cursor < raw.length) {
        parts.push({ text: raw.slice(cursor), match: false });
    }
    return parts.length ? parts : [{ text: raw, match: false }];
}

export class GlobalSearchTrigger extends Component {
    static template = "kornte_engine.GlobalSearchTrigger";
    static props = {};

    setup() {
        this.action = useService("action");
        this.menu = useService("menu");
        this.inputRef = useRef("input");
        this.listRef = useRef("list");
        this._debounceTimer = null;
        this._reqSeq = 0;

        this.state = useState({
            open: false,
            query: "",
            category: "all",
            loading: false,
            error: "",
            serverResults: [],
            counts: {},
            activeIndex: 0,
            recents: this._loadRecents(),
        });

        this.categories = CATEGORIES;
        this._onGlobalKeydown = (ev) => {
            const key = (ev.key || "").toLowerCase();
            if ((ev.ctrlKey || ev.metaKey) && ev.shiftKey && key === "f") {
                ev.preventDefault();
                this.openSearch();
            } else if ((ev.ctrlKey || ev.metaKey) && key === "k" && !ev.target.closest("input, textarea, [contenteditable='true']")) {
                // Keep native command palette accessible via Ctrl+K on menus, but allow
                // opening spotlight search from non-input views with Ctrl+Shift+K or Ctrl+/.
            } else if ((ev.ctrlKey || ev.metaKey) && key === "/") {
                ev.preventDefault();
                this.openSearch();
            } else if (key === "escape" && this.state.open) {
                ev.preventDefault();
                this.closeSearch();
            }
        };

        onMounted(() => window.addEventListener("keydown", this._onGlobalKeydown));
        onWillUnmount(() => {
            window.removeEventListener("keydown", this._onGlobalKeydown);
            clearTimeout(this._debounceTimer);
        });
    }

    get _recentStorageKey() {
        const uid = user?.userId || user?.uid || "default";
        return `${RECENT_KEY_PREFIX}${uid}`;
    }

    _loadRecents() {
        try {
            const raw = window.localStorage.getItem(this._recentStorageKey);
            const parsed = raw ? JSON.parse(raw) : [];
            return Array.isArray(parsed) ? parsed.slice(0, MAX_RECENTS) : [];
        } catch {
            return [];
        }
    }

    _saveRecent(label) {
        const clean = String(label || "").trim();
        if (!clean) {
            return;
        }
        const next = [clean, ...this.state.recents.filter((r) => r.toLowerCase() !== clean.toLowerCase())].slice(0, MAX_RECENTS);
        this.state.recents = next;
        try {
            window.localStorage.setItem(this._recentStorageKey, JSON.stringify(next));
        } catch {
            // Storage quota / privacy mode fallback ignored cleanly.
        }
    }

    clearRecents() {
        this.state.recents = [];
        try {
            window.localStorage.removeItem(this._recentStorageKey);
        } catch {
            // ignore
        }
    }

    openSearch() {
        this.state.open = true;
        this.state.error = "";
        this.state.activeIndex = 0;
        this.state.recents = this._loadRecents();
        setTimeout(() => this.inputRef.el?.focus(), 20);
    }

    closeSearch() {
        this.state.open = false;
        this.state.error = "";
        clearTimeout(this._debounceTimer);
    }

    onBackdropClick(ev) {
        if (ev.target === ev.currentTarget) {
            this.closeSearch();
        }
    }

    setCategory(catId) {
        this.state.category = catId;
        this.state.activeIndex = 0;
        if (this.state.query.trim()) {
            this._runServerSearch(this.state.query.trim(), catId);
        }
        setTimeout(() => this.inputRef.el?.focus(), 10);
    }

    useRecent(term) {
        this.state.query = term;
        this.state.activeIndex = 0;
        this._runServerSearch(term, this.state.category);
        setTimeout(() => this.inputRef.el?.focus(), 10);
    }

    onInput(ev) {
        const q = ev.target.value;
        this.state.query = q;
        this.state.activeIndex = 0;
        this.state.error = "";
        clearTimeout(this._debounceTimer);
        const trimmed = q.trim();
        if (!trimmed) {
            this.state.serverResults = [];
            this.state.counts = {};
            this.state.loading = false;
            return;
        }
        if (this.state.category === "apps") {
            this.state.loading = false;
            return;
        }
        this.state.loading = true;
        this._debounceTimer = setTimeout(() => this._runServerSearch(trimmed, this.state.category), 180);
    }

    async _runServerSearch(query, category) {
        if (category === "apps") {
            this.state.serverResults = [];
            this.state.loading = false;
            return;
        }
        const seq = ++this._reqSeq;
        this.state.loading = true;
        this.state.error = "";
        try {
            const resp = await rpc("/kornte_engine/global_search", {
                query,
                category: category || "all",
                limit: 6,
            });
            if (seq !== this._reqSeq) {
                return;
            }
            this.state.serverResults = Array.isArray(resp?.results) ? resp.results : [];
            this.state.counts = resp?.counts || {};
            this.state.loading = false;
        } catch (err) {
            if (seq !== this._reqSeq) {
                return;
            }
            this.state.loading = false;
            this.state.error = "Unable to complete search right now. Try again.";
            console.warn("Kornte global search error:", err);
        }
    }

    get appMatches() {
        const q = this.state.query.trim();
        if (!q || (this.state.category !== "all" && this.state.category !== "apps")) {
            return [];
        }
        const root = this.menu.getMenuAsTree("root");
        const apps = root?.childrenTree || [];
        return searchMenus(apps, q, 8).map((hit) => ({
            kind: "menu",
            key: `menu_${hit.menu.id}`,
            menu: hit.menu,
            category: "apps",
            category_label: "Apps",
            title: hit.name,
            subtitle: hit.path || "Application",
            icon: "fa-th-large",
        }));
    }

    get allItems() {
        const menuHits = this.appMatches;
        const srvHits = this.state.category === "apps"
            ? []
            : this.state.serverResults.map((r) => ({
                  ...r,
                  kind: "record",
                  key: `${r.model}_${r.res_id}_${r.category}`,
              }));
        return [...menuHits, ...srvHits];
    }

    get groupedSections() {
        const groups = [];
        for (const item of this.allItems) {
            let grp = groups.find((g) => g.category === item.category);
            if (!grp) {
                grp = { category: item.category, label: item.category_label || item.category, items: [] };
                groups.push(grp);
            }
            grp.items.push(item);
        }
        return groups;
    }

    getCategoryCount(catId) {
        if (catId === "all") {
            const srvSum = Object.values(this.state.counts || {}).reduce((a, b) => a + b, 0);
            return this.appMatches.length + srvSum;
        }
        if (catId === "apps") {
            return this.appMatches.length;
        }
        return (this.state.counts && this.state.counts[catId]) || 0;
    }

    isActiveItem(key) {
        const list = this.allItems;
        return list[this.state.activeIndex]?.key === key;
    }

    highlight(text) {
        return splitHighlight(text, this.state.query);
    }

    onInputKeydown(ev) {
        const items = this.allItems;
        if (ev.key === "ArrowDown") {
            ev.preventDefault();
            if (items.length) {
                this.state.activeIndex = (this.state.activeIndex + 1) % items.length;
                this._scrollActive();
            }
        } else if (ev.key === "ArrowUp") {
            ev.preventDefault();
            if (items.length) {
                this.state.activeIndex = (this.state.activeIndex - 1 + items.length) % items.length;
                this._scrollActive();
            }
        } else if (ev.key === "Enter") {
            ev.preventDefault();
            const chosen = items[this.state.activeIndex];
            if (chosen) {
                this.selectItem(chosen);
            }
        }
    }

    _scrollActive() {
        setTimeout(() => {
            this.listRef.el?.querySelector(".kgs_item.is-active")?.scrollIntoView({ block: "nearest" });
        }, 0);
    }

    selectItem(item) {
        this._saveRecent(this.state.query.trim() || item.title);
        this.closeSearch();
        if (item.kind === "menu") {
            const target = firstActionMenu(item.menu) || item.menu;
            if (target?.id) {
                this.menu.selectMenu(target);
            }
        } else if (item.model && item.res_id) {
            this.action.doAction({
                type: "ir.actions.act_window",
                res_model: item.model,
                res_id: item.res_id,
                views: [[false, "form"]],
                target: "current",
            });
        }
    }
}
