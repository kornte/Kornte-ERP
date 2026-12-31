import { test } from "node:test";
import assert from "node:assert/strict";
import { filterOpenableApps, firstActionMenu, hasOpenableMenu, searchMenus } from "../../static/src/webclient/shell/menu_search.js";

const page = (id, name) => ({ id, name, actionID: id, childrenTree: [] });
const group = (id, name, children) => ({ id, name, actionID: false, childrenTree: children });
const apps = [
    {
        id: 1, name: "Contacts", actionID: false,
        childrenTree: [
            page(11, "Contacts"),
            group(12, "Configuration", [page(121, "Tags"), page(122, "Contact Titles")]),
        ],
    },
    {
        id: 2, name: "Sales", actionID: false,
        childrenTree: [
            group(21, "Orders", [page(211, "Quotations"), page(212, "Sales Orders")]),
            page(22, "Contacts report"),
        ],
    },
    { id: 3, name: "Empty app", actionID: false, childrenTree: [group(31, "Nothing", [])] },
];

test("a menu is openable when it or a descendant has an action", () => {
    assert.equal(hasOpenableMenu(page(1, "x")), true);
    assert.equal(hasOpenableMenu(group(2, "g", [page(3, "p")])), true);
    assert.equal(hasOpenableMenu(group(4, "g", [group(5, "h", [])])), false);
});

test("the app launcher hides entries with no openable menu pages", () => {
    const launcherApps = apps.map(({ id, name }) => ({ id, label: name }));
    const visible = filterOpenableApps(launcherApps, { childrenTree: apps });
    assert.deepEqual(visible.map((app) => app.label), ["Contacts", "Sales"]);
});

test("firstActionMenu finds the first page under an app that has no action", () => {
    assert.equal(firstActionMenu(apps[0]).id, 11);
    assert.equal(firstActionMenu(apps[2]), null);
});

test("search covers every app and returns pages only", () => {
    const hits = searchMenus(apps, "tags").map((h) => h.menu.id);
    assert.deepEqual(hits, [121]);
    const all = searchMenus(apps, "contact").map((h) => h.menu.name);
    assert.ok(all.includes("Contacts"));
    assert.ok(all.includes("Contact Titles"));
    assert.ok(all.includes("Contacts report"));
    assert.ok(!all.includes("Configuration"), "groups are not returned");
});

test("exact matches come first, then prefixes, then other matches", () => {
    const names = searchMenus(apps, "contacts").map((h) => h.name);
    assert.deepEqual(names, ["Contacts", "Contacts report"]);
    const broader = searchMenus(apps, "a").map((h) => h.name);
    const firstContains = broader.findIndex((n) => !n.toLowerCase().startsWith("a"));
    const lastStarts = broader.map((n) => n.toLowerCase().startsWith("a")).lastIndexOf(true);
    assert.ok(firstContains === -1 || lastStarts < firstContains, "prefix matches come before the rest");
});

test("each hit carries the menus above it as a path", () => {
    const hit = searchMenus(apps, "sales orders")[0];
    assert.equal(hit.name, "Sales Orders");
    assert.equal(hit.path, "Sales › Orders");
    const top = searchMenus(apps, "contacts report")[0];
    assert.equal(top.path, "Sales");
});

test("matching is case-insensitive and ignores surrounding spaces", () => {
    assert.equal(searchMenus(apps, "  QUOTATIONS ").length, 1);
});

test("an empty or blank query returns nothing", () => {
    assert.deepEqual(searchMenus(apps, ""), []);
    assert.deepEqual(searchMenus(apps, "   "), []);
    assert.deepEqual(searchMenus(undefined, "x"), []);
});

test("results are capped", () => {
    const many = [{ id: 9, name: "Big", childrenTree: Array.from({ length: 100 }, (_, i) => page(900 + i, `Item ${i}`)) }];
    assert.equal(searchMenus(many, "item").length, 60);
    assert.equal(searchMenus(many, "item", 5).length, 5);
});
