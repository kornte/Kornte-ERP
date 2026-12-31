# Kornte Pro: Phase 2 spec (layouts, navigation, sidebar, ordering)

Version 1.0. Written because the master spec's sections 3 (layouts) and 4 (sidebar) are not available. Origin tags: **Plan** (Phase 1 plan §5), **Decision** (user decision), **Author-defined** (written here; the user can change it). Status is as of module 1.8.

Rules that apply to every requirement below:
- Only implemented layouts may appear in the UI.
- Hiding a menu is not access control. The server decides what a user can open.
- No fake data, no placeholder controls.
- Settings sit behind the top-nav gear button, not in Preferences.

## 1. Layouts

The user chose "all ten" (Decision). The master spec's list is missing, so entries 9 and 10 are Author-defined.

| # | Id | Name | Definition | Origin | Status |
|---|---|---|---|---|---|
| 1 | `classic` | Classic Enterprise | kornte's default shell. Default for new users. | Plan | Built |
| 2 | `compact` | Compact Workspace | Navbar 36 px high, tighter control panel and content padding. | Plan | Built |
| 3 | `wide` | Wide Workspace | Removes the maximum content widths. | Plan | Built |
| 4 | `minimal` | Minimal Workspace | Keeps the apps button, page title, gear, and user menu. | Plan | Built |
| 5 | `sidebar` | Modern Sidebar | Left navigation sidebar. | Plan | Built (left mode only; see section 2) |
| 6 | `topnav` | Top Navigation | Menu in the top bar. | Plan | Built |
| 7 | `dual` | Dual Sidebar | Sidebar plus a second list of links. | Plan | Built |
| 8 | `floating` | Floating Navigation | Overlay navigation. | Plan | Built |
| 9 | `command_center` | Command Center | A full-width launcher with three fixed tile groups: pinned records, favourites, and recent records. Each group comes from the user's own workspace data (Phase 4), so no tile shows a figure. A search field opens the core Ctrl+K palette (no second palette). It needs no dashboard widgets, so it does not depend on Phase 6. | Author-defined | Not built. Hidden from the UI. |
| 10 | `custom_builder` | Custom Layout Builder | The user picks from closed lists: navigation position (top, left, right, none), sidebar mode (section 2), content width (standard, wide), and chatter position (side, bottom). The output is a stored choice, never free-form CSS or HTML. Company or group scope needs the admin scopes of Phase 6. | Author-defined | Not built. Hidden from the UI. |

| ID | Requirement | Origin | Verification | Status |
|---|---|---|---|---|
| LY-1 | The layout list in the UI shows only built layouts. | Decision | Tour: the dialog lists exactly the built ids | Done for 1–8 |
| LY-2 | Layouts 9 and 10 are added only when built and tested. Until then they are absent from the UI. | Decision | Same tour, updated when they land | Planned |
| LY-3 | Switching layout changes only the shell. The action stack and the current record are kept. | Plan | `orb_layout_switch_tour` (partly: the page reloads, see LY-4) | Partly |
| LY-4 | Before a layout switch, unsaved forms and dirty records are checked. If there are unsaved changes, the user is asked before the page reloads. | Plan (dirty-state check) | Tour with a dirty form: the switch waits for confirmation | **Gap**. The dialog saves and reloads with no check (`appearance_dialog.js`). |
| LY-5 | Each layout is an explicit configuration with one value per id, not a preview. | Plan | Review; `test_layout_values_are_explicit` (planned) | Partly |
| LY-6 | A layout selection is stored on the user's settings. Company and group defaults need Phase 6. | Plan | Phase 2 report (server defaults checked by hand). No automated test yet. | Partly |

## 2. Sidebar manager

The sidebar manager is the part of the master spec the Phase 2 report lists as "not started". Current code has only the left sidebar, and its collapsed state is stored in browser localStorage (`kornte_sidebar_collapsed`).

| ID | Requirement | Origin | Verification | Status |
|---|---|---|---|---|
| SB-1 | Modes: left, right, hidden, collapsed, icon-only, hover-expand. Left and collapsed exist. | Plan | Tour per mode | Partly (left, collapsed) |
| SB-2 | The mode is stored on the user's settings and read on load. Browser storage is not used. | Author-defined (matches WS-1) | `test_sidebar_mode_stored` (planned) | **Gap**: the collapsed state is in localStorage |
| SB-3 | Hover-expand has a keyboard equivalent: a shortcut opens the sidebar, arrow keys move between items, and Escape closes it. | Plan | Tour with keyboard only | Planned |
| SB-4 | The keyboard shortcut for SB-3 must not be a browser or OS reserved key (list in Phase 5, SC-2). Default: Alt+Shift+B. | Author-defined | `test_sidebar_shortcut_not_reserved` (planned) | Planned |
| SB-5 | Right and hidden modes keep the Phase 2 access rule: menus come from the server, so hiding changes presentation only. | Plan | Review | Planned |

## 3. Ordering

| ID | Requirement | Origin | Verification | Status |
|---|---|---|---|---|
| OR-1 | A–Z ordering applies system-wide: app launcher, sidebar categories, settings tabs, and dropdown lists. | Decision | Tour: one sample of each list is in alphabetical order | Partly: `home_menu_service.js` and `apps_sidebar.js` sort; the settings tabs use DOM sorting |
| OR-2 | Ordering is not gated by theme. It applies with any preset, including when the user has no custom settings. | Decision (reverses the theme-gated sorting) | `orb_ordering_tour` with the default preset | **Unverified**. Sorting runs in the theme options cleanup pass; no test checks it. |
| OR-3 | An "All" entry, where it exists, stays first. | Author-defined | Tour | Done (in `apps_sidebar.js` and `theme_options_service.js`) |
| OR-4 | Ordering is registry-driven. The DOM-based sorter (matching selectors such as `.settings_tab`) is replaced. | Plan (replace brittle sorting) | Review; `grep` for `sortChildrenByText` gone | Planned |
| OR-5 | Sorting uses the displayed label, case-insensitive, with numbers in natural order. | Author-defined | Unit check of the comparator | Done in code (`localeCompare` with `numeric: true`) |

## 4. Settings and the gear

| ID | Requirement | Origin | Verification | Status |
|---|---|---|---|---|
| ST-1 | Kornte settings open from a gear button in the top navigation. | Decision | `orb_layout_switch_tour` (opens the gear) | Done |
| ST-2 | Kornte settings are not added to Preferences. | Decision | Grep: no view in the module extends `res.users`. The only settings view extends `res.config.settings`. | Done (checked by grep, not a browser test) |
| ST-3 | The gear is visible in every layout, including Minimal. | Plan | `orb_layout_switch_tour` minimal step | Done |

## 5. Responsive behaviour

| ID | Requirement | Origin | Verification | Status |
|---|---|---|---|---|
| RS-1 | Below 768 px, the navigation layouts hide and the burger menu is used. | Author-defined (matches the Phase 2 report) | Tour at 390×844 | Planned (not tested) |
| RS-2 | At 768–1023 px, the chosen layout is kept, and the sidebar starts collapsed. | Author-defined | Tour at 1024×768 | Planned |
| RS-3 | No horizontal page scroll at any of the three sizes. | Author-defined (Phase 7, RS-2) | Responsive tour | Planned |

## 6. Known gaps (summary)

1. **LY-4**: a layout switch can lose unsaved edits. Highest priority, since it can lose data.
2. **SB-2**: sidebar state is in browser storage, not on the user's settings.
3. **OR-2**: A–Z ordering is not verified as independent of the theme.
4. **SB-1, SB-3, SB-4**: most sidebar modes and the keyboard path are not built.
5. **LY-2, 9, 10**: Command Center and Custom Layout Builder are not built.
6. **RS-1 to RS-3**: responsive behaviour is not tested.
