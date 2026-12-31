# Kornte Pro: Text, naming and translation spec

Version 1.0. Author-written. Origin tags as before. Status as of 1.8.

## 1. Requirements

| ID | Requirement | Origin | Evidence | Status |
|---|---|---|---|---|
| TX-1 | Every string a user can see is translatable: `_()` in Python, `_t()` in JavaScript, and `t-esc` or `t-out` with a translated source in templates. | Author-defined | About 115 `_t(` calls in JavaScript and about 22 `t-esc`/`t-out` uses in templates. Some JavaScript strings are still hard-coded (not counted). | Partly |
| TX-2 | The product name comes from one constant, and no file repeats it. | Plan ("Kornte ERP" strings in four JS files) | Not checked this session. | **Unverified** |
| TX-3 | Brand text that an admin sets (title, powered-by text) comes from branding settings, not from code. | Plan | `models/branding_settings.py`. | Done |
| TX-4 | Shipped translations live in the standard `i18n/` folder, one `.po` file per language. | Author-defined (standard kornte practice) | No `i18n/` folder exists. | **Gap** (none shipped) |
| TX-5 | No text is built by joining translated fragments. Each sentence is one translatable string with named placeholders. | Author-defined | Not checked. | Planned |
| TX-6 | Dates, numbers and sort order use the user's language. Sorting uses `localeCompare` with the user's locale. | Decision (A–Z ordering) | `localeCompare` with `numeric: true` is used in the apps sidebar and the theme options service. | Done in code. Uses `undefined` as locale, which means the browser locale, not the user's kornte language. |
| TX-7 | Right-to-left languages do not break the layout. | Author-defined | Not tested. | Planned |
| TX-8 | Technical names (`kornte_engine`, route names, config keys) are not shown to users. | Author-defined | The naming spec covers the technical names. The palette and the settings labels were not checked for this. | Partly |

## 2. Gaps to close first

1. TX-2: check the four JS files for "Kornte ERP" and move the string to one constant.
2. TX-4: create `i18n/` and generate the template `.pot` file from the translatable strings.
3. TX-6: pass the kornte language to `localeCompare` (from the session context) instead of `undefined`.
