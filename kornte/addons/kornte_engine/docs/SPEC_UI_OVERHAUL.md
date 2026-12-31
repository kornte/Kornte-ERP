# Specification: UI overhaul (settings dialog, navigation, layouts, home screen)

Status: implemented. Full `kornte_engine` suite passed on 2026-10-10 after the navigation and layout rework: 142 tests, 0 failed, 36 of 36 tours SUCCEEDED (see `docs/PHASE7_REPORT.md`).
Owner: Kornte Pro maintainers. This spec was written by the maintainers for a request
that had no spec. The choices below are the maintainers' decisions and are listed for review.

## 1. Scope

| Area | Requirement |
|---|---|
| Settings dialog | Arranged in sections. No horizontal scroll at any width of the dialog. |
| Workspace layouts | Each layout is visibly different from the others. Only implemented layouts are offered. |
| Floating navigation | A slim rail on the right edge, centred vertically. It must not cover the top-left actions (New, breadcrumbs). |
| Top navigation | Works with many apps. Extra apps move under a "More" menu. Menus open in panels with columns. |
| Home screen | Four switchable styles. Each is functional. No mock-ups and no KPI tiles. |

Out of scope: the navbar of the classic layout, the command palette (Ctrl+K), and access
control. Hiding a menu in the UI is presentation only. The server still checks access when a
page opens.

## 2. Settings dialog

- Layout and home screen are **card grids** (`kornte_appearance__cards`). Each card has a
  drawn thumbnail, a title and one line of text. Cards wrap by width, so the dialog never
  scrolls sideways (`.kornte_appearance_dialog .modal-body { overflow-x: hidden }`).
- Other choices with two or three options use wrapping segments (`.kornte_appearance__segments`).
- Each label sits above its control. The two-column label/control rows are removed.
- Card radios keep their ids (`obs_layout_<value>`, `obs_home_style_<value>`), so keyboard use
  and the tours can target them.

## 3. Workspace layouts

Values of `res.users.settings.obs_layout` (8, all implemented):

| Value | Look |
|---|---|
| `classic` | "Classic Enterprise". Grey work surface, bordered square panels, a ruled uppercase header row and striped list rows with ruled columns. |
| `compact` | Top bar 32px (2rem). Text 12px in views. List rows about 1.6rem high, with tighter cards and padding. |
| `wide` | No maximum width. Full-width page padding. Roomy list rows and cell padding. Form sheets lose their card look. |
| `minimal` | Top bar 48px with no app menus in it. Only the title, the apps button, the gear and the user menu. Wide page margins. |
| `sidebar` | "Modern Sidebar". App list on the left. Collapses to icons. |
| `topnav` | "Top Navigation". A second bar of apps. Overflow goes under "More". |
| `dual` | "Dual Sidebar". A slim app rail and the current app's menus beside it. |
| `floating` | "Floating Navigation". A rail on the right edge (section 4). |

The look is checked by `static/tests/tours/layout_tours.js` (`orb_layout_switch_tour`,
`orb_wide_tour`, `orb_sidebar_tour`, `orb_topnav_tour`, `orb_dual_tour`, `orb_floating_tour`).

## 4. Floating navigation (rail)

- A slim rail of app icons is fixed to the right edge, centred vertically. It shows the first 7 apps
  in A-Z order. If the current app is further along, it takes the last slot, so the current app is
  always on the rail.
- The rail is 3.25rem wide. While the pointer or keyboard focus is on it, it widens to show app names.
- The last button (grid icon) opens a drawer on the right, beside the rail. The drawer lists every
  app with its menus. It has a close button.
- Choosing a page closes the drawer. A click outside it or Escape also closes it.
- Pages keep a 4rem right gutter in this layout, so the rail does not sit on top of page content.
- The rail never covers the top bar or the page's top-left actions (New, breadcrumbs).
- The rail is hidden on phones. Phones keep the burger menu.

## 5. Top navigation

- Each app is a tab: its icon and name, with a 3px line under the current app. A caret opens
  its menus in a panel. The panel has the app's name and icon as a header.
- Icon mode: when the apps do not fit with names, the bar hides the names and shows icons only.
  The bar switches back to names when they fit again. (Measured at 800px with 7 apps.)
- Apps that do not fit even as icons are measured (`ShellTopMenu.fit()`, with `ResizeObserver` and
  after each render). The rest move under a **More** button, in A-Z order. Hidden apps keep their
  last measured width.
- The More panel lists the hidden apps as sections in a grid. The current app is highlighted there.
- Panels use CSS columns when an app has many pages: more than 10 pages gives two columns,
  more than 24 gives three. Panels in the right half of the bar open to the left.

## 6. Home screen styles

`res.users.settings.obs_home_style` (default `grid`). Every style lists the same apps and menus.

| Value | What it shows | Data |
|---|---|---|
| `grid` | The kornte icon grid. | Apps from the menu service. |
| `tiles` | The same app buttons as wide coloured tiles. | Apps from the menu service. |
| `launcher` | A search box over apps and pages. Then Favourites, Recent records and the Apps grid. Enter opens the first result. | Search runs on the menu tree. Favourites and recents come from the workspace service. |
| `directory` | Every app in A-Z order (grouped by first letter), with its pages and groups listed under it. | Menu tree. |

Rules:

- No KPI tiles, counts or charts. A style that needs data must use real data (the workspace
  favourites, recents and the menu tree).
- Empty lists show a sentence that says how to fill them. They do not show sample items.
- Colours come from the theme variables `--obs-icon-bg` and `--obs-home-bg`. No colours are
  hard-coded in the templates.

## 7. Admin policy and profiles

`obs_home_style` is a look key (`PERSONAL_LOOK_KEYS`). An administrator can lock it, and it is
one of the keys a workspace profile may hold. It is also in the policy labels
(`POLICY_KEY_LABELS`) and in the client option lists (`appearance_service.js`).

## 8. Tests

- `tests/test_layouts.py`: `test_home_styles_tour` (every style is applied and the launcher
  search works); `test_layout_and_home_choices_are_implemented` (the server choices match the
  list above).
- `tests/test_look_keys.py`: the default home style is `grid`.
- `static/tests/tours/layout_tours.js`: floating tour (rail placement, no overlap with the
  top-left actions, panel open/close), top-navigation tour (no item past the bar),
  `orb_home_styles_tour`.

## 9. Decisions to review

1. The name of the dock layout stays "Floating Navigation" (the existing selection label).
2. The rail shows 7 apps. The limit is `RAIL_LIMIT` in `shell_menu.js`.
3. Top-bar overflow order is alphabetical, not by usage.
4. The launcher's search runs on the menu tree in the browser. The result list is capped at 40.
5. Directory uses CSS columns (two columns at 18rem and up).

## 10. Round 2 (Experience settings, navigation placement, dashboard, admin, typography)

Decisions taken for this round. Each is reviewable.

| # | Area | Decision |
|---|---|---|
| 10.1 | Experience settings | One field grid per section (`kornte_fields`). Compact field groups remain in the normal two-column settings grid; only upload previews and explicitly wide controls span both columns. The empty "Command and AI workspace access" setting (no field) is removed. Field names and functions are unchanged. |
| 10.2 | Sidebars | Sidebar and dual panels start directly below the top bar (`--obs-bar-h`), so they never cover the bar or page titles. The current app's title sits at the top of the sidebar, on the same line as its collapse control. Collapse applies only to the area below the bar. |
| 10.3 | Dual navigation | The panel is 11rem wide (was 15rem) and the rail 3.25rem. A search box at the top of the panel filters the current app's pages (flat list). |
| 10.4 | Top navigation panel | In a top-bar panel, the app title and its menus share one row: title on the left, menu columns to its right. This is my reading of "navigation on the same line as the app title". |
| 10.5 | Dashboard | The separate **Dashboard** app (client action and menu) is removed. Its widgets (recent records, pinned records, favourite menus, activities, new contacts, configuration changes) were first shown as the **Your overview** section of the home screen. That section was removed on the user's request, so no home style shows the widgets now. The widget server logic and access checks are unchanged and not yet removed. The `kornte_admin.dashboard.default` model is kept (no destructive change), and its admin page is renamed **Home Widgets**. |
| 10.6 | Admin pages | Look Policies, Home Widgets, Publishing, Departments and Audit Trail get search views with filters and group-by, default sort orders, state decorations, and badges and toggles. Search views are attached automatically (one per model). |
| 10.7 | Typography | Five per-user options on top of the presets: font family (follow preset, system, Open Sans, Inter, Roboto, Source Sans 3, Merriweather), text size, line height, letter spacing, and figures. Each defaults to "Follow the preset", so existing users see no change. Each option is a policy key, so administrators can set it. A live preview is in the dialog. |
| 10.8 | Fonts | Inter, Roboto and Source Sans 3 (Latin subset, weights 400 and 700) are self-hosted in `static/fonts/kornte`, under OFL 1.1, with licence texts and a README row. Source: `@fontsource` packages from npm. |

Verification: the module installs and upgrades on a clean runtime database. The full test suite run is recorded in `docs/PHASE7_REPORT.md`.
