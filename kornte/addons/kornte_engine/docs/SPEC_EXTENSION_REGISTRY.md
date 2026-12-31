# Kornte Pro: Extension registry spec

Version 1.0. Author-written. The model `kornte_engine.extension` is in `models/extension_manager.py`. The master spec's registry section is not available, so the rules below are **Author-defined** unless tagged otherwise. Status as of 1.8.

## 1. What the registry is

The registry is a descriptive list of the Kornte features that are installed or available: name, category, version, and whether it is enabled. It is a diagnostics and admin view. It does not load code. It does not grant access, and it does not change what a user can do.

## 2. Fields (as built)

`name` (translatable, required), `technical_key` (required, unique), `sequence`, `active`, `enabled`, `category` (selection), `source_module` (default `kornte_engine`), `version`, `description` (translatable). The model's ordering is category, sequence, name, id.

## 3. Requirements

| ID | Requirement | Origin | Evidence | Status |
|---|---|---|---|---|
| EX-1 | The registry describes features. It never executes code, and it never stores code. | Author-defined | No `exec`, `eval` or import of stored values in `extension_manager.py`. | Done (by reading the model) |
| EX-2 | `technical_key` is unique. | Author-defined | `_technical_key_unique` constraint at line 45 of `extension_manager.py`. | Done |
| EX-3 | Only system administrators can read or change the registry. | Author-defined | `security/ir.model.access.csv`: `kornte_engine.extension` is limited to `base.group_system`. | Done |
| EX-4 | `enabled` changes only what the registry reports. It does not switch a feature on or off, unless the feature reads it. | Author-defined | The plan found that the registries are consumed only by the palette. | **Gap**: either wire `enabled` to a feature or label it "informational" in the form |
| EX-5 | Each category is in use. A category with no feature is removed. | Author-defined | Category list includes `dashboard` and `theme`. Both designers were removed in Phase 2 (`PHASE2_REPORT.md`, section 7). | **Gap**: review `dashboard` and `theme` (see section 4) |
| EX-6 | The bundled records match the features that ship. | Author-defined | `data/experience_defaults.xml` has 3 records: `extension_core_experience`, `extension_layout_designer`, `extension_ai_workspace`. | Done (matches the shipped features) |
| EX-7 | Translatable fields are translated with the standard `i18n/` files. | Plan (translation) | `name` and `description` are `translate=True`. No `i18n/` folder exists yet. | Partly (no translations shipped) |

## 4. Review items

| Item | Question | Recommendation |
|---|---|---|
| Category `dashboard` ("Dashboards") | The dashboard designer was removed. Phase 6 will add dashboard widgets. | Keep only if Phase 6 is started. Otherwise remove the value. |
| Category `theme` ("Themes") | The theme designer was removed. Themes are now presets in Phase 3. | Rename to "Presets" or remove. |
| `extension_layout_designer` | The record describes admin presets (NM-3). | Rename its name and description to "Admin layout presets". |
