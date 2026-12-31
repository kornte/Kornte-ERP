# Kornte Pro: Naming, migration and designer replacement spec

Version 1.0. Author-written, because the master spec's naming section is not available. Origin tags: **Decision** (user instruction), **Plan** (Phase 1 plan), **Author-defined** (written here). Status as of module 1.8.

## 1. Requirements

| ID | Requirement | Origin | Evidence | Status |
|---|---|---|---|---|
| NM-1 | One technical name, `kornte_engine`, for models, routes, config keys, templates and JS tags. | Decision | `grep web_enterprise` finds it only in `migrations/1.6/pre-migration.py`, which must keep the old name to run the rename. | Done |
| NM-2 | The rename keeps data. The 1.6 migration renames old names in place and does not drop tables or columns. | Decision (no destructive DB changes) | Migration script exists. It has not been run against a database that still has the old names in this session. | Partly: script present, not tested on old-named data |
| NM-3 | `layout_designer` becomes admin presets: model `kornte_engine.layout.profile`, restricted to the system group, and it never sets a user's own layout. | Decision | `models/layout_designer.py` and `views/layout_designer_views.xml` exist. Restricted by the Phase 2 report. | Done |
| NM-4 | `dashboard_designer` and `theme_designer` are removed and replaced by per-user settings (`res.users.settings`) and company settings (`ir.config_parameter`). | Decision | Model, view and SCSS files are absent. No reference remains outside `docs/` and the migration. | Done |
| NM-5 | `ai_workspace` is kept under the name `kornte_engine.ai.profile`. | Decision | Model in `models/ai_workspace.py`. | Done |
| NM-6 | The Preferences block ("Kornte ERP" fields on the user form) is removed. Settings live behind the top-nav gear. | Decision | `models/res_users.py` and `views/res_users_views.xml` are absent. The manifest does not list them. | Done |
| NM-7 | The manifest description matches what the module ships. | Author-defined | The description still mentions "dashboards", "dashboard widgets" and "Themes ... applied across the suite" as features. It also states counts ("3 guided wizards", "8 access-control lines", "3 web routes") that have not been re-checked. | **Gap**: rewrite and recount |
| NM-8 | Routes and config keys carry no old names. Screen lock keys are `kornte_engine.screen_lock_*`. | Decision | Route `/kornte_engine/chatter/config`. Keys in `branding_settings.py`. No `/web_enterprise/` route remains. | Done |
| NM-9 | The version is 1.8. The manifest has `"version": "1.8"`, which kornte expands to 1.8. | Plan | Manifest and `ir_module_module` row. | Done |

## 2. Migration rules

- Every rename is in place. A record keeps its id. No column or table is dropped.
- A migration step is idempotent. Running it twice gives the same result.
- Each migration step is tested on a copy of a database that was created with the old names. This test is not in the suite yet (**Planned**).

## 3. Open items

1. NM-2: run the 1.6 migration on an old-named copy and record the result.
2. NM-7: rewrite the manifest description and recount the wizards, access lines and routes.
