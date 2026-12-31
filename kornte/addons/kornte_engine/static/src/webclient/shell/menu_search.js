/**
 * Menu helpers for the navigation layouts. No kornte imports, so the Node tests can load this file.
 *
 * A menu "page" is a menu with an action. Groups and apps may have no action of their own.
 */

export function hasOpenableMenu(menu) {
    return Boolean(menu.actionID) || (menu.childrenTree || []).some(hasOpenableMenu);
}

/** Keep app launchers in sync with the server-filtered tree: no app without an actionable page. */
export function filterOpenableApps(apps, menuTree) {
    if (!Array.isArray(apps) || !menuTree) {
        return Array.isArray(apps) ? apps : [];
    }
    const treeApps = menuTree.childrenTree || menuTree.children || [];
    const availableIds = new Set(
        treeApps.filter(hasOpenableMenu).map((app) => String(app.id))
    );
    return apps.filter((app) => availableIds.has(String(app.id)));
}

/** The first menu under `menu` (depth-first) with an action. Apps often have no action of their own. */
export function firstActionMenu(menu) {
    if (menu.actionID) {
        return menu;
    }
    for (const child of menu.childrenTree || []) {
        const found = firstActionMenu(child);
        if (found) {
            return found;
        }
    }
    return null;
}

/**
 * Pages whose name contains `query`, searched across every app. Each hit carries `path`, the names of
 * the menus above it (app first), so two pages with the same name can be told apart.
 * Results are ordered: exact name, then names that start with the query, then the rest. Each group keeps
 * the menu order. Matching is case-insensitive and ignores surrounding spaces.
 */
export function searchMenus(apps, query, limit = 60) {
    const needle = String(query || "").trim().toLowerCase();
    if (!needle) {
        return [];
    }
    const exact = [];
    const startsWith = [];
    const contains = [];
    const add = (menu, trail) => {
        const name = (menu.name || "").trim();
        const lower = name.toLowerCase();
        if (menu.actionID && lower.includes(needle)) {
            const hit = { menu, name, path: trail.join(" › ") };
            if (lower === needle) {
                exact.push(hit);
            } else if (lower.startsWith(needle)) {
                startsWith.push(hit);
            } else {
                contains.push(hit);
            }
        }
    };
    const walk = (menu, trail) => {
        for (const child of menu.childrenTree || []) {
            if (!hasOpenableMenu(child)) {
                continue;
            }
            add(child, trail);
            walk(child, [...trail, (child.name || "").trim()]);
        }
    };
    for (const app of apps || []) {
        if (!hasOpenableMenu(app)) {
            continue;
        }
        add(app, []);
        walk(app, [(app.name || "").trim()]);
    }
    return [...exact, ...startsWith, ...contains].slice(0, limit);
}
