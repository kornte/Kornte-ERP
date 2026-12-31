# Kornte Pro: Phase 1 Audit, Architecture Map and Plan

Scope: the copy of `kornte_engine` taken from Drive (`backendweb.zip`, 2026-10-10). Starting point: as-is (no earlier cleanup reapplied, by user decision).
Target framework: the platform runtime (OWL, registry-based services and components, `web.assets_*` bundles).
Status: audit complete. No functional code changed in this phase.

## 1. Feature inventory and status

Status key: **Live** = reached by the running UI. **Inert** = stored and editable, but nothing in the runtime reads it. **Broken** = known defect.

| Area | Files | Status | Notes |
|---|---|---|---|
| Per-user colour scheme | `models/res_users_settings.py`, `models/ir_http.py`, `static/src/webclient/color_scheme/` | Live | Cookie plus user setting. |
| Per-user colour presets (`obs_*`) | `res_users_settings.py`, `webclient/theme_options/theme_options_service.js` | Live | Five presets plus custom. Applied as CSS variables on `<html>`. |
| Top-bar fullscreen button, kornte help and account links hidden | `theme_options_service.js` | Live | Injected by a MutationObserver. See defects. |
| A–Z sorting of settings tabs, apps sidebar categories ("All" pinned) | `theme_options_service.js` | Live | Same observer. |
| Navbar and home-menu patches | `webclient/navbar/*`, `webclient/home_menu/*` | Live | Overrides core templates. Fragile against core upgrades. |
| Apps sidebar | `webclient/apps_sidebar/*` | Live | Custom component. |
| Burger menu (mobile) | `webclient/burger_menu/*` | Live | Custom component. |
| Chatter position and cleaner | `chatter_position/*`, `controllers/theme.py` (`/web_enterprise/chatter/config`) | Live | Stored per browser (localStorage). |
| Screen lock | `screen_lock/*` | Live | Own config keys under `web_enterprise.screen_lock*`. |
| Branding and debranding | `branding/js/*`, `website_debranding/*`, `models/branding_settings.py`, `data/branding_defaults.xml` | Live | Title, logo, user-menu items, powered-by text. |
| Experience config endpoint and command palette (Ctrl+K) | `controllers/experience.py`, `experience/experience_service.js` | Live | Ctrl+K palette and recent commands. Conflicts with core Ctrl+K. |
| AI workspace (Ctrl+Shift+Space) | `experience/ai_workspace_service.js`, `controllers/ai_workspace.py`, `models/ai_workspace.py` | Live | Provider registry is empty. Prompts are seeded. |
| **Layout designer** | `models/layout_designer.py`, `views/layout_designer_views.xml` | **Inert** | `web.enterprise.layout.profile` is referenced only by models, views, ACLs and hooks. No JS or controller reads it. |
| **Dashboard designer** | `models/dashboard_designer.py`, `views/dashboard_designer_views.xml`, `experience/dashboard_designer.scss` | **Inert** | `web.enterprise.dashboard.widget`: no runtime reader. The SCSS exists, but no JS renders widgets. |
| **Theme designer** | `models/theme_designer.py`, `controllers/theme.py` (`/web_enterprise/theme.css`) | **Inert** | The CSS endpoint is not linked from any view or JS, so generated CSS never reaches the page. |
| Extension manager | `models/extension_manager.py`, `data/experience_defaults.xml` | Partly inert | Records and diagnostics exist. Registries are not consumed by any feature beyond the palette. |
| Company settings | `views/res_config_settings_views.xml` | Live | Edits branding and experience parameters. |
| Hoot unit tests | `static/tests/**` (8 files) | **Broken** | Import `@web_enterprise/webclient/webclient`, which does not exist. Not listed in the manifest, so they never run. |
| Historical notes | `MIXED_CONTENT_FIX.md`, `README_MERGE_NOTES.md` | Clutter | Build history, not documentation. |
| Dead assets | `branding/js/pos_debranding.js`, `branding/js/settings_page_order.js`, `core/notebook/notebook.scss`, `scss/kornte_enterprise_fields.scss`, `views/kanban/kanban_view.scss`, `views/list/list_controller.scss`, `website_debranding/js/powered_by_debranding.js`, `@types/main.d.ts` | Clutter | Not bundled or not referenced. Confirmed earlier by bundle dump. |
| Preferences block | `models/res_users.py`, `views/res_users_views.xml` | Live, unwanted | Adds "Kornte ERP" fields to the Preferences form. Your earlier decision: move settings out of Preferences. |

## 2. Overlaps and duplicates

1. **Three places decide the look.** `color_scheme` (cookie and user setting), `theme_options_service.js` (CSS variables from `obs_*`), and the inert theme designer. Phase 3 must make one token system the only source.
2. **Two Ctrl+K palettes.** Kornte's `experience_service.js` binds Ctrl+K. The platform runtime core also binds Ctrl+K. Decision (user): extend the core palette rather than add a second one.
3. **Two places run post-render passes.** `theme_options_service.js` and `chatter_position.js` both watch the DOM. Consolidate into one observer service.
4. **Settings in two places.** `res.users.settings` (per-user) and `ir.config_parameter` (company-wide via `res_config_settings`). The layout, dashboard, and theme models are a third place for the same kinds of values.
5. **Naming.** The manifest name is `kornte_engine`. Code uses `web_enterprise` in model names, routes, template names and config keys. The README calls the technical name `web_enterprise`. Renaming is out of scope unless you approve it.

## 3. Hardcoded or unsafe areas

- **Core template overrides** (`navbar.xml`, `home_menu.xml`): these replace core templates, so each kornte upgrade can break them. Replace with inherited templates where possible.
- **MutationObserver passes** in `theme_options_service.js`: they re-run on every DOM mutation. Batched to one animation frame in Phase 2 (see PHASE2_REPORT.md).
- **Sidebar sorting** matches DOM classes by selector (`.settings_tab`, `.o_search_panel_section`). Brittle, and it can reorder unrelated content. Replace with registry-driven ordering in Phase 2.
- **Core "Kornte ERP" strings** in the screen lock and branding are duplicated in four JS files. Move to one constant.
- **CSS injection** via `/web_enterprise/theme.css` would be an unsafe path unless the generated CSS is validated. Do not link it until the Phase 3 sanitiser exists.

## 4. Conflicts with earlier decisions

| Spec item | Earlier decision | Resolution |
|---|---|---|
| Custom command palette (section 10) | Keep core Ctrl+K search | **User chose: extend the core palette.** Register Kornte commands into the core palette. |
| Floating navigation (layout 9) | Dropped, not verifiable without a visual check | **User chose: all ten layouts.** Floating is included and must be verified in a browser test before it ships. |
| Natural-language command search (section 10) | Constraint on AI keys: system parameters only | Deferred. Needs a reliable provider integration and a key policy. |
| Admin audit and publishing (section 8) | Not decided | Phase 6. Needs an audit model and a publish workflow. |

## 5. Plan

Each phase ends with working code, a test report, and a list of remaining issues.

**Phase 2: Layout and navigation (next)**
- Starting point is the copy as-is (user decision). The earlier cleanup is not reapplied in bulk. Removing the Preferences block, the historical notes, the dead assets and the broken hoot tests is a separate, reviewable step, to be confirmed with the user before it happens.
- Layout engine: one `layout` record per configuration, read by a single shell component. Switching changes only the shell, not the action stack. Records and unsaved forms are handled by the framework's own dirty-state check before a switch.
- Ten layouts from section 3 of the spec. Each is an explicit configuration, not a preview.
- Sidebar: left, right, hidden, collapsed, icon-only and hover-expand modes. Hover-expand needs a keyboard equivalent.
- Access control: the menu tree still comes from the server's permission-filtered menus. Hiding is only presentation.
- Settings gear in the top nav. The earlier version was lost with the workspace and must be rebuilt.

**Phase 3: Themes and typography**
- Design tokens as one SCSS map and one runtime map, generated from one source.
- Presets for typography (six from the spec) and colour themes.
- Dark-mode coverage checklist: dropdowns, popovers, form controls, calendars, kanban, list, dialogs, notifications, charts, chatter.
- Local or self-hosted fonts, with system fallbacks.
- Wire the theme designer output through the existing endpoint only after the sanitiser is in place.

**Phase 4: Personal workspaces**
- Per-user profiles (saved, duplicated, renamed, reset, switched) stored in `res.users.settings`, with a version field and migration for old values.
- Favourites, recents, pinned records, default landing page.
- Profiles are templates. They grant nothing.

**Phase 5: Interaction management**
- Extend the core Ctrl+K palette with Kornte commands (layouts, profiles, permitted actions, recents).
- Configurable shortcuts that avoid browser and OS keys.
- Chatter presentation settings (width, density, position), keeping messaging, followers, activities, attachments and tracking unchanged.

**Phase 6: Dashboards and administration**
- Dashboard widgets as a registry. Widgets read only through established ORM and controller methods with access checks.
- Admin console: company, department, group and application scopes, with precedence (security and mandatory policies, then company or department, then user preference, then device).
- Preview as a role without impersonation: render the configuration against the target user's permissions on the server, not by changing the admin's own rights.
- Publish, revert, reset, audit (who changed what, when), and export/import with validation.

**Phase 7: Validation and release**
- Hoot tests for each layout, sidebar mode, profile switch, palette command and dark-mode surface.
- Python tests for permissions: a hidden menu never grants an action; profile templates cannot grant applications; import rejects non-data payloads.
- Responsive checks at desktop, tablet and mobile sizes, with a browser run.
- Performance: measure bundle size and style-recalculation time before and after.
- Install, upgrade and rollback notes.

## 6. Risks

- **Scope.** The spec spans about twenty areas. Phases 2 and 3 alone are large. Each phase needs a verified test report before the next starts.
- **Browser verification.** Layout and dark-mode work needs headless browser runs. The earlier admin_board tour setup can be reused.
- **Core upgrades.** Overridden core templates may break. Prefer inherited views and registries.
- **Inert designer models.** Phase 2 must either wire them up or remove them, rather than leave them as storage with no effect.
- **Overrides of user decisions.** The ten-layout choice reverses the earlier Floating decision. The user made that choice explicitly.

## 7. Open questions for later phases

- Should the layout, dashboard and theme designer records be kept as admin-facing presets, or replaced by the per-user and company settings above?
- Is the Kornte name ("Kornte Pro") the public name, with `web_enterprise` as an internal technical namespace?
