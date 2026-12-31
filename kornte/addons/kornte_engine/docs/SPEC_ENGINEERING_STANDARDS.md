# Kornte Pro: Engineering standards spec

Version 1.0. Author-written. The master spec's engineering section is not available. These rules come from the Phase 1 plan and the user's constraints. Origin tags as before. Status as of 1.8.

## 1. Requirements

| ID | Requirement | Origin | Evidence | Status |
|---|---|---|---|---|
| EN-1 | One design-token source. Colour and typography presets are defined once and generated for SCSS and for the runtime. | Plan (Phase 3) | `models/presets.py` and `static/src/webclient/tokens/tokens.js` must match. `tests/test_presets.py` checks it. | Done (test exists; confirm it is in the latest run) |
| EN-2 | One observer service. Page-wide DOM observers are replaced by one shared observer that batches work to one frame. | Plan (consolidate observers) | 10 files still create a `MutationObserver`: the AI workspace, four branding files, frontend debranding, field placeholders, theme options, apps sidebar, apps menu sort, and the website debranding script. | **Gap** |
| EN-3 | Core templates are extended, not replaced. Where a core template must change, the override is listed in EN-4. | Plan (overridden core templates break on upgrade) | `navbar.xml` uses `t-inherit-mode="primary"` on `web.NavBar`, which replaces the whole template. `home_menu.xml` defines its own template. `save_discard_buttons.xml`, `pivot_renderer.xml` and `res_config_edition.xml` use `extension` mode. | **Gap** for the navbar and home menu |
| EN-4 | Every change to a core file or core model is listed with its reason, the upgrade risk and the test that covers it. | Author-defined (matches the "avoid editing core unless unavoidable and document it" rule) | List below in section 2. | Partly |
| EN-5 | Only one command palette. Kornte's Ctrl+K extends the core palette. It does not open a second one. | **Decision** (user chose to extend the core palette and build no second palette) | `experience_service.js` binds `window` keydown Ctrl+K and opens its own `.o_enterprise_command_palette` through `makePalette`. | **Gap (contradicts the decision)**. Phase 5 must register the Kornte commands with the core palette and remove `makePalette`. |
| EN-6 | Every feature has a browser tour, and every server rule has a Python test. | Plan (Phase 7) | Last full run (run14): 33 tests, including 11 browser tours. Two tour files in `static/tests/tours/`. There are no Hoot tests. | Partly |
| EN-7 | Sorting and ordering use the registry, not DOM selectors. | Plan (Phase 2, OR-4) | `theme_options_service.js` still sorts by DOM selector. | **Gap** (see Phase 2 spec, OR-4) |
| EN-8 | Remove dead code in the same step that creates the replacement, and list it in the cleanup spec. | Decision (removals reviewable) | Cleanup spec, section 2. | Done for the listed items |
| EN-9 | No inline style or inline script in templates, except where a core framework requires it. | Author-defined | Not checked this session. | **Unverified** |

## 2. Core overrides and core-model changes (EN-4 list)

| Item | Type | Reason | Upgrade risk | Covered by |
|---|---|---|---|---|
| `web.NavBar` (`navbar.xml`) | Template, primary mode | Kornte navbar | High: whole template replaced | Needs inherited rewrite (EN-3) |
| `home_menu.xml` | Template, own name | Launcher | High | Needs review (EN-3) |
| `web.FormStatusIndicator`, `web.FormView.Buttons` | Template, extension | Save and discard style | Low | Tours |
| `web.PivotRenderer` | Template, extension | Pivot style | Low | Tours |
| `res_config_edition` | Template, extension | Settings form | Low | Tours |
| `publisher_warranty.contract` | Model, Python override | Turns off the upstream publisher notice in Community | Medium: core update may change the method signature | Python test needed |
| `res.config.settings.get_views` | Model, Python override | Hides upgrade-only settings | Medium | Python test needed |
| `ir.model.has_searchable_parent_relation` | Model, Python shim | Compatibility shim with no core method (see cleanup spec) | Low | Remove after review |
| `mail.mail`, `mail.render.mixin` | Model, Python override | Mail link handling | Medium | Python test needed |

## 3. Open items

1. EN-2: consolidate observers.
2. EN-3: rewrite the navbar as an inherited template.
3. EN-5: remove the second palette (Phase 5).
4. EN-6: add Hoot tests for the layouts, the sidebar, the profiles and the palette (Phase 7).
5. EN-9: check templates for inline style and script.
