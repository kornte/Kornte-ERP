# Kornte Pro: Phase 4 report (personal workspaces)

Status: **complete against `docs/SPEC_PHASE4_PERSONAL_WORKSPACES.md` (version 1.1).** Every row in sections 2 to 10 of the spec is Done. The last full run was 50 tests, 0 failed, 0 errors. That run covered the server tests and the browser tours, including the phone-size tour.

## 1. What was built

- **Server (`models/workspace_settings.py`).** Fields on `res.users.settings` for profiles, the active profile, favourites, pins, recents, the landing menu, the schema version, and the sidebar collapse state.
- **Write guard.** Direct writes to the workspace fields are refused. Only the `kornte_workspace_*` methods write them, under a context flag.
- **Profiles.** Save, rename, duplicate, switch, reset, and delete. A profile holds only the keys in `PROFILE_KEYS`: the seven appearance keys plus `obs_sidebar_collapsed`. Names are 1 to 40 characters. Limit: 10 profiles.
- **Favourites, pins, recents, landing page.** Each one checks access on the server. Menus use `ir.ui.menu._visible_menu_ids()`, the same rule the menu loader uses. Records use `check_access('read')`.
- **Look lock (author-defined, see spec section 9).** When `kornte_engine.personalisation_locked` is on, colour and typography follow the company defaults. A non-administrator cannot save layout, navigation, density, radius, or icon style changes. Administrators are exempt. The colour mode, favourites, pins, and the sidebar state remain the user's choice.
- **Browser UI.**
  - The gear button opens the appearance dialog, which has a Workspace section.
  - The apps sidebar shows Favourites, Pinned, and Recent sections.
  - Each leaf menu has a star.
  - The landing page is chosen in the same dialog.
  - Switching a profile applies the look after reload.
  - The sidebar collapse state is stored on the user's settings.
- **Manifest** version 1.8 with no migration script. The new columns are added by the ORM, and NULL values are read as empty.

## 2. Behaviour change

- **Sidebar collapse moved from localStorage to `res.users.settings.obs_sidebar_collapsed`.** The state now follows the user across devices. Existing collapse state in a browser is not migrated. Users start expanded.

## 3. Bugs found and fixed during Phase 4

1. **Non-stored computed value cached across users.** `obs_effective_*` depended on the current user but did not declare it. It now has `@api.depends_context("uid")`.
2. **Menu access check used the wrong API.** `ir.ui.menu.search()` does not apply group visibility, so a restricted menu was accepted. The check now uses `_visible_menu_ids()`. Regression tests: `test_favourite_access_check`, `test_landing_access_check`.
3. **Sidebar did not update after a favourite was toggled.** The state was saved and fetched correctly, but the Owl components did not re-render. Owl does not re-render a component for a change to a reactive object that is read in its template, unless the component subscribes to it. `useState` on an already-reactive object did not subscribe in this codebase. The fix: the workspace service triggers the bus event `KORNTE_WORKSPACE:UPDATE` after every refresh, and the components that show workspace data call `useBus(...)` and re-render. The components are `ShellSidebar`, `ShellMenuNode`, `WorkspaceSection`, `PinRecord`, and the appearance dialog.
4. **Landing page not opened on home.** The branding script shows the backend under `/admin` rather than `/kornte`. The home check accepts both prefixes.
5. **Favourites tour opened no app.** The tour now opens the Settings app from the home page before it stars a leaf menu.
6. **Colour lock test read a cached value within one transaction.** The test now clears the ORM cache after the parameter is changed. Production is not affected, because each request starts with a clean cache.

## 4. Tests

Run on `orb_ui` after the 1.7 to 1.8 upgrade. Command: `-u kornte_engine --test-enable --test-tags /kornte_engine --log-level=test`.

- Server: `tests/test_workspace.py` (17 tests), `tests/test_workspace_policy.py` (the policy and lock tests).
- Browser: `tests/test_workspace_ui.py`. Tours cover profiles, switching, favourites, pins and recents, landing, and the lock. A phone-size tour runs at 390x844.
- Result: **50 tests, 0 failed, 0 errors.**

## 5. Known limitations and remaining issues

- **Dashboard arrangements are not in Phase 4.** They are Phase 6.
- **Command recents in browser localStorage are not migrated.** They were never stored on the server, so there is nothing to migrate. Users start with an empty list.
- **The lock covers colour and typography only.** Layout, navigation, density, radius, and icon style are locked against change, but their saved values are not overridden.
- **Test environment.** The browser tours ran in headless Chrome against a local `orb_ui` database. They have not been run on a production-like deployment.
- **Author-defined items to review** (flagged for the user): the look lock design (spec section 9), the sidebar collapse move (section 10), the profile key addition to PF-2, and the phone-size tour threshold of 390x844.

## 6. Notes

- Non-stored computed fields that depend on the user must declare `depends_context("uid")`.
- The branding script rewrites the visible backend prefix from `/kornte` to `/admin`. Any home-route check must accept both.
- Leaf menus in the sidebar render only when their app is open. Tours must open the app first.
- Owl components must re-render from a bus event or an explicit `useState` subscription when a service's state changes.
