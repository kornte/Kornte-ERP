# Kornte Pro: Phase 2 Report (Layouts and Navigation)

Status: **partially complete.** Eight of the ten layouts are built and verified in a browser. Deferred: Command Center and Custom Layout Builder. Also not started: most of the sidebar manager (spec section 4).

## 1. What changed

### Cleanup (confirmed in Phase 1)
- Removed `MIXED_CONTENT_FIX.md`, `README_MERGE_NOTES.md`.
- Removed dead assets: `branding/js/pos_debranding.js`, `branding/js/settings_page_order.js`, `core/notebook/notebook.scss`, `scss/kornte_enterprise_fields.scss`, `views/kanban/kanban_view.scss`, `views/list/list_controller.scss`, `website_debranding/js/powered_by_debranding.js`, `@types/main.d.ts`.
- Removed `static/tests/` (8 hoot files that imported a module that does not exist).
- Removed the Preferences block (`views/res_users_views.xml`, `models/res_users.py`) and its manifest and import entries.
- Fixed the screen-lock heading that read "Kornte Kornte ERP Locked".

### Per-user appearance settings
- `models/res_users_settings.py`: `obs_layout` with eight values, plus the nav, font, density, radius and app-icon fields. Empty colour-scheme writes are ignored.
- `static/src/webclient/appearance/`:
  - `appearance_service.js`: writes the chosen values as `data-obs-*` attributes on `<html>`. Unknown values fall back to the default.
  - `appearance_dialog.js` and `.xml`: the gear dialog. It lists only implemented layouts. It saves through `set_res_users_settings`, then reloads.
  - `appearance.scss`: CSS hooks. Each rule matches only a non-default value.
- Gear button in the top bar, registered in the systray at sequence 10.

### Layouts
| Layout | Effect | Status |
|---|---|---|
| Classic Enterprise | Default. No extra rules. | Built, tested |
| Compact Workspace | Top bar 36 px high; tighter control-panel and content padding. | Built, tested |
| Wide Workspace | Removes the max-width on action, content and form containers. | Built, tested (list view) |
| Minimal Workspace | Top bar keeps only the apps button, title, settings gear and user menu. | Built, tested |
| Modern Sidebar | Fixed left sidebar listing permitted apps (A-Z) and their menus. Collapses to icons. | Built, tested |
| Top Navigation | Horizontal bar of apps (A-Z), each with a dropdown of its menus. Navbar app sections are hidden. | Built, tested |
| Dual Sidebar | A narrow rail of app buttons (A-Z). The current app's menus are in a panel beside it. | Built, tested |
| Floating Navigation | A round button under the top bar opens the app menu as an overlay. The page does not move. | Built, tested |
| Command Center | Needs the dashboard engine. | Deferred (Phase 6) |
| Custom Builder | Needs the admin scopes. | Deferred (Phase 6) |

### Modern Sidebar and Top Navigation
- `static/src/webclient/shell/shell_menu.js` and `shell_menu.xml`: `ShellSidebar`, `ShellTopMenu`, and a recursive `ShellMenuNode`. They read the menu service tree, so only menus the user can open are shown.
- Apps are sorted A-Z with `Intl.Collator` (base sensitivity, numeric). Menus inside an app keep kornte's own order, since the A-Z rule covers apps, categories and settings tabs.
- Opening an app goes to its first menu that has an action (`selectMenu` does nothing for an app without one).
- The sidebar collapse state is stored in browser local storage.
- `shell/shell.xml` inserts the navigation components before the action container. `webclient.js` shows each one only for its layout and only when the screen is not phone-sized.
- `shell/shell.scss` uses the colour-preset variables, so the navigation follows the chosen colours.

### Dual Sidebar and Floating Navigation
- `shell_menu.js` adds `ShellDual` and `ShellFloating`. `ShellSidebar` takes an `overlay` flag and an `onClose` callback, so Floating reuses the same app list.
- Dual Sidebar: clicking a rail button opens that app's first page and fills the panel with its menus. The panel shows "Choose an app" until an app is opened.
- Floating Navigation: the overlay closes after a page is chosen, on a click on the backdrop, and on Escape. Choosing an app header only expands it, so the overlay stays open. The collapse state is not used in overlay mode.
- `shell.scss`: `.kornte_dual_rail`, `.kornte_dual_panel`, `.kornte_float__toggle`, `.kornte_float__backdrop`, `.kornte_sidebar--overlay`, and a page margin for Dual. `.o_menu_sections` is hidden for both.
- Below 768 px, all navigation layouts are hidden and the burger menu is used.

### Other fixes
- `theme_options_service.js`: DOM passes run once per animation frame, not on every DOM mutation.

## 2. Test results

the supported platform runtime, PostgreSQL 17, headless Chromium, database `orb_ui` with `web, base_setup, mail, kornte_engine`, plus `contacts` for the A-Z test.

| Check | Result |
|---|---|
| Module update | Pass. No errors in the log. |
| Backend asset bundle compiles (JS, SCSS, templates) | Pass. |
| Server-side save and defaults | Pass. Defaults: classic, standard, comfortable. Invalid layouts are rejected. |
| Browser: gear opens dialog, pick Compact, save, reload | Pass. Top bar 36 px after reload. |
| Browser: pick Minimal | Pass. Gear and user menu stay visible. |
| Browser: back to Classic | Pass. |
| Browser: Wide layout on the Contacts list | Pass. `.o_content` max-width is `none`. |
| Browser: Modern Sidebar (`orb_sidebar_tour`) | Pass. Apps in A-Z order. Navbar sections hidden. Clicking Contacts opens its list. Page content starts to the right of the sidebar. Collapse gives about 56 px; expand gives about 240 px. |
| Browser: Top Navigation (`orb_topnav_tour`) | Pass. Apps in A-Z order. Sidebar absent. Caret opens the dropdown; a page opens and the dropdown closes. |
| Browser: Dual Sidebar (`orb_dual_tour`) | Pass. Rail in A-Z order. Sidebar and top menu absent. Clicking Contacts fills the panel with its menus. Page content starts to the right of the panel. A page opens from the panel. |
| Browser: Floating Navigation (`orb_floating_tour`) | Pass. Overlay opens and the page's left edge does not move. Choosing an app header keeps it open. Choosing a page closes it. Escape closes it. |

Run the tests with (the venv holds the kornte dependencies; `--log-level=test` prints the per-test results):

```
/home/user/.cache/venv/bin/python kornte-bin -c kornte.conf -d <db> -u kornte_engine --test-enable --test-tags /kornte_engine --log-level=test --stop-after-init
```

Result: `0 failed, 0 error(s) of 6 tests`.

## 3. Defects found and fixed during testing

- **Minimal layout hid the settings gear and the user menu.** Both are direct children of `.o_menu_systray`, so `:has()` did not match them. Fixed by excluding the element itself as well as any element that contains it.
- **Top Navigation used a helper that was not visible to its template.** Fixed by exposing it on the component.

## 4. Not done

- Command Center and the Custom Layout Builder. Command Center needs the dashboard engine (Phase 6). The Builder needs the admin scopes (Phase 6).
- Sidebar manager (section 4): hover-expand, drag-and-drop ordering, favourites and recents, badges and counters, custom groups and dividers, icon-only mode beyond the basic collapse, separate desktop, tablet and mobile settings, keyboard shortcuts for the sidebar.
- Layout scopes beyond the user: company, department, group, and the precedence model (Phase 6).
- Dashboard and theme designer models were removed (see section 7). The layout designer is now an admin-only preset model.
- The DOM-based sorting in `theme_options_service.js` still matches classes by selector. Planned to move to registry-driven ordering.

## 5. Known limitations

- Layout checks use element geometry and computed styles. Screenshots were not reviewed visually.
- Tablet and phone widths were not tested. Phones keep the burger menu; all navigation layouts are hidden below 768 px.
- Dark mode was not checked with the new layouts. The top-menu dropdown and the Floating overlay use the Bootstrap body colours, so they should follow dark mode, but this is unverified.
- Font size changes body text only.
- No performance measurements yet (spec section 16).
- The settings are per user. Admins cannot yet set a layout for a company or group.
- The Floating overlay's Escape handling is a window-level listener. It was verified in the browser, but it has not been checked alongside open dialogs.

## 6. Reproduction

1. Install `kornte_engine` on a fresh runtime database with `web, base_setup, mail` (and `contacts` for the A-Z check).
2. Sign in as admin, click the gear in the top bar, choose Modern Sidebar, click Save. The page reloads with the sidebar on the left. Apps are listed A-Z.
3. Choose Top Navigation, Dual Sidebar or Floating Navigation the same way. Each one replaces the previous layout after the reload.

## 7. Follow-up changes (approved after Phase 2)

Decisions made by the user after this report was first written:
- **Naming unified on `kornte_engine`.** The internal `web_enterprise` namespace is gone. Model names are `kornte_engine.*`, tables are `kornte_engine_*`, routes are `/kornte_engine/*`, config keys are `kornte_engine.*`, JS paths are `@kornte_engine/*`, and XML IDs use the `kornte_engine_*` prefix. The old names are not kept as aliases.
- **Layout designer kept as admin presets.** `kornte_engine.layout.profile` stays restricted to the system group. An applied profile generates an inherited form view, so it changes business forms for everyone. This corrects the Phase 1 note that called it inert: it is live when applied.
- **Dashboard designer removed.** Its models, views, menus, settings toggle, access rules, seeded extension record and stylesheet are gone. Its replacement is a per-user or company dashboard setting. That setting depends on the dashboard widget engine, which belongs to Phase 6, so nothing replaces it yet.
- **Theme designer removed.** The `/theme.css` route injected generated CSS without validation. The route, the link tag, the model, views and settings toggle are gone. Its replacement is company theme settings, which belong to Phase 3.
- **`ai_workspace` kept.** No change.

### Migration (`migrations/1.6/pre-migration.py`)
Module version `1.5` becomes `1.6`. The pre-migration script:
- renames the 8 `web_enterprise_*` tables and the 2 relation tables, and renames their relation columns;
- rewrites `web_enterprise` and `web.enterprise` in the `ir_*` metadata tables (model names, XML IDs, config keys, attachment fields, view XML and action models);
- drops nothing, and is idempotent.

Verification on a copy of the test database (`orb_ui`, which has real data):
| Check | Before | After |
|---|---|---|
| AI profile rows | 1 | 1 |
| AI prompt rows | 3 | 3 |
| Extension rows | 5 | 5 |
| Config keys under the old prefix | 8 | 0 (8 under `kornte_engine.`) |
| Old-name tables left (8 model tables, 2 relation tables) | 10 | 0 |
| Upgrade `-u kornte_engine` | n/a | Exit 0. Removed dashboard and theme models are dropped from the registry. Their tables stay in the database. |

The copy of the pre-upgrade database is kept as `orb_ui_pre16` for rollback checks.

### Test results after the follow-up
`/home/user/.cache/venv/bin/python kornte-bin ... -u kornte_engine --test-enable --test-tags /kornte_engine --log-level=test`:
`0 failed, 0 error(s) of 6 tests`. All six tours succeed: layout switch, wide, sidebar, top navigation, dual sidebar and floating navigation.

### Known leftovers
- The old legacy versioned migration path folder is still there. It is never run by version 1.6, and it now refers to `kornte_engine`.
- Orphaned tables `kornte_engine_dashboard_profile`, `kornte_engine_dashboard_widget` and `kornte_engine_theme_profile` stay in place with no model. A later reviewed migration can drop them.
- `ir_model` rows for the removed models were cleaned up by kornte during the upgrade.

