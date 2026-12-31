# Kornte Pro: Phase 3 spec (themes, typography, dark mode)

Version 1.0. Written because the master development spec is not in the workspace or in the Drive folder (checked: the five zips, the text search, and the file names). Where no source document exists, the requirement is marked **Author-defined** and can be changed by the user. Each requirement has a verification entry (test or manual check). Status is as of module version 1.7.

## 0. Origin tags

- **Plan**: from `docs/PHASE1_AUDIT_AND_PLAN.md` section 5, Phase 3. That plan summarises the master spec.
- **Decision**: a decision the user made in the conversation.
- **Author-defined**: written here because no source defines it. The user can override it.

## 1. Tokens

| ID | Requirement | Origin | Verification | Status |
|---|---|---|---|---|
| TK-1 | Colour and typography presets have one source in JavaScript, `static/src/webclient/tokens/tokens.js`. | Plan (one token source) | `test_tokens_match_python_choices` | Done |
| TK-2 | The Python selection lists in `models/presets.py` match the JavaScript keys exactly. | Author-defined | `test_tokens_match_python_choices` | Done |
| TK-3 | Stylesheets hold no brand colour values. They read CSS variables that the runtime sets from TK-1. Neutral values (transparency, Bootstrap defaults) may stay. | Decision ("keep one design-token source") | Grep for brand hex values in `static/src/webclient` (excluding tokens.js) | Done |
| TK-4 | A generated SCSS map is not required, because no stylesheet would read it. | Author-defined | Review | Accepted |

## 2. Colour presets

| ID | Requirement | Origin | Verification | Status |
|---|---|---|---|---|
| CP-1 | Presets: `deep_navy` (default), `royal_purple`, `emerald`, `ocean`, `sunset`, `slate`, and `custom`. | Author-defined / user-updated | `test_tokens_match_python_choices`, `test_deep_navy_is_default_and_royal_purple_remains_selectable` | Done |
| CP-2 | `custom` uses the user's own colours and is never replaced by a company default. | Author-defined | `test_custom_colours_are_not_replaced` | Done |
| CP-3 | Colour changes apply through the variables in TK-3 without a stylesheet rebuild. | Plan | Dark-mode and layout tours | Done |

## 3. Typography presets

| ID | Requirement | Origin | Verification | Status |
|---|---|---|---|---|
| TY-1 | Six presets: `standard` (default, no overrides), `dense`, `comfortable`, `large`, `classic`, `formal`. | Plan says "six from the spec", but the spec is missing. The six names are Author-defined. | `test_tokens_match_python_choices` (count 6) | Done |
| TY-2 | Body font size, line height, and numerals per preset (see table 3.1). | Author-defined | `orb_typography_tour` (checks 15px and 13px) | Done |
| TY-3 | `standard` adds no CSS rules. The page looks as it did before the preset feature. | Author-defined | `orb_typography_tour` (reset step) | Done |
| TY-4 | `classic` and `formal` use self-hosted fonts (section 4). | Plan (local or self-hosted fonts) | `orb_typography_tour` (checks the family and loads the face) | Done |
| TY-5 | Existing users keep their look after migration (section 6). | Plan (non-destructive migration) | Migration run on a copy of the pre-1.6 backup | Done (previous environment; see section 7) |

### 3.1 Preset values

| Preset | Family | Size | Line height | Tracking | Numerals |
|---|---|---|---|---|---|
| standard | (inherit) | (inherit) | (inherit) | (inherit) | (inherit) |
| dense | (inherit) | 0.8125rem | 1.35 | — | tabular-nums |
| comfortable | (inherit) | 0.9375rem | 1.6 | — | — |
| large | (inherit) | 1rem | 1.65 | 0.01em | — |
| classic | Kornte Open Sans, Arial, Helvetica, sans-serif | (inherit) | (inherit) | — | tabular-nums |
| formal | Kornte Merriweather, Georgia, Cambria, Times New Roman, serif | (inherit) | 1.55 | — | lining-nums |

## 4. Fonts

| ID | Requirement | Origin | Verification | Status |
|---|---|---|---|---|
| FN-1 | Fonts are self-hosted in `static/fonts/kornte/`. They are not loaded from a CDN. | Plan (local or self-hosted fonts) | `orb_typography_tour` (font loads from the module) | Done |
| FN-2 | Every family has a system fallback in its stack. | Plan ("with system fallbacks") | Review of tokens.js | Done |
| FN-3 | Each bundled font comes with its licence text. The Reserved Font Name rule of the OFL is respected for modified fonts. | Author-defined (licence compliance) | `static/fonts/kornte/README.md` | Done |
| FN-4 | Font files total under 300 KB. | Author-defined | `ls -la static/fonts/kornte` (about 225 KB) | Done |
| FN-5 | Fonts load only when a preset uses them. | Author-defined | `@font-face` with `font-display: swap`; the browser fetches faces on use | Done (by browser behaviour) |

Families: Open Sans (Apache 2.0) for `classic`, and Merriweather (SIL OFL 1.1, renamed internally to Kornte Merriweather) for `formal`.

## 5. Dark mode

Surfaces that must be dark with readable text (WCAG AA, 4.5:1 for text): Plan §5 Phase 3 list, with the coverage added in this version.

| ID | Surface | Verification | Status |
|---|---|---|---|
| DM-1 | Dropdowns (navbar, user menu, many2one) | `orb_dark_form_tour` | Done |
| DM-2 | Popovers (calendar event popover) | `orb_dark_calendar_tour` | Done |
| DM-3 | Form controls (inputs, select) | `orb_dark_form_tour` | Done |
| DM-4 | Calendar | `orb_dark_calendar_tour` | Done |
| DM-5 | Kanban | `orb_dark_views_tour` | Done |
| DM-6 | List | `orb_dark_views_tour` | Done |
| DM-7 | Dialogs (appearance dialog) | `orb_dark_form_tour` | Done |
| DM-8 | Notifications (toast) | `orb_dark_form_tour` | Done |
| DM-9 | Charts (graph container) | `orb_dark_chart_tour` (container only) | Partly: the chart drawing is not checked pixel by pixel |
| DM-10 | Chatter (container, message bubble, message text) | `orb_dark_form_tour` | Done |

Check method: computed style of the element, with the background found by walking up the tree. The check fails if the background luminance is above 0.2 (light surface) or the text contrast is below 4.5:1.

## 6. Migration and settings

| ID | Requirement | Origin | Verification | Status |
|---|---|---|---|---|
| MG-1 | Existing per-user font and size values map to a typography preset (rules in migration 1.7). | Plan (migration for old values) | Chain run on the pre-1.6 copy (previous environment) | Done |
| MG-2 | The old columns are kept (deprecated fields in the model). No destructive change. | Decision ("no destructive DB changes") | Column check after upgrade | Done |
| MG-3 | Company defaults live in `ir.config_parameter`. Unknown values fall back to the built-in defaults. | Author-defined | `test_unknown_company_default_falls_back`, `test_company_default_is_used_when_user_keeps_it` | Done |
| MG-4 | A user's explicit choice always overrides the company default. | Author-defined | `test_user_choice_wins_over_company_default` | Done |

## 7. Test environment

The test database installs `kornte_engine`, `contacts`, `calendar`, and `fleet`. The browser tours need Chromium and the `websocket-client` package. kornte counts skipped tours as passing, so a run counts only if its log has no `skipped` lines and every tour reports SUCCEEDED.

## 8. Open items

- The master spec. When it is provided, check TY-1, TY-2, CP-1, and the dark-mode list against it, and amend this document.
- DM-9 is a container check only.
