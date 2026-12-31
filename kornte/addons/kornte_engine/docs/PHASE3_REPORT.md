# Kornte Pro: Phase 3 report (themes, typography, dark mode)

Status: **complete against the Phase 3 spec in `docs/SPEC_PHASE3_THEMES_TYPOGRAPHY.md`**, with two exceptions listed in section 5. The master spec is not available, so the spec was written here and is marked where it is author-defined.

## 1. What changed

- **One token source.** `static/src/webclient/tokens/tokens.js` holds the colour and typography presets and the defaults. `models/presets.py` mirrors the keys. The test `test_tokens_match_python_choices` keeps them in step.
- **No brand colours in SCSS.** The stylesheets read `--kornte-pro-*` and `--obs-*` variables that the runtime sets from `tokens.js`. The 21 brand hex fallbacks and the topnav hover fallback were removed. The remaining fallbacks are neutral values.
- **Colour presets:** `deep_navy` (default), `royal_purple`, `emerald`, `ocean`, `sunset`, `slate`, and `custom`.
- **Typography presets:** `standard` (default, no CSS), `dense`, `comfortable`, `large`, `classic`, `formal`. The first four change size, spacing, or numerals. `classic` and `formal` also change the family to a self-hosted font.
- **Self-hosted fonts.** `static/fonts/kornte/` holds Open Sans (Apache 2.0) for `classic`, and Merriweather (SIL OFL 1.1) for `formal`. The Merriweather name tables are renamed to "Kornte Merriweather", as the OFL requires for modified fonts. Each font comes with its licence text and a README. The files total about 225 KB.
- **Company defaults.** `ir.config_parameter` keys `kornte_engine.default_theme_preset` and `kornte_engine.default_typography`, set on Settings → Look and Feel. A user whose setting is `company` follows them. An explicit choice always wins.
- **Settings dialog.** A "Company default" colour option. One `obs_typography` select replaces the old font selects.
- **Manifest.** The duplicate `web.assets_tests` key was removed. The dark bundle `web.dark_mode_variables` is defined in this module, so it does not depend on `onboarding`.

## 2. Migration 1.7 (`migrations/1.7/pre-migration.py`)

- Adds `res_users_settings.obs_typography` and maps existing rows from the old font and size pair. `georgia` → `formal`. `arial` and `verdana` → `classic`. Otherwise `small` → `dense`, `large` → `large`, and everything else → `standard`.
- Keeps `obs_font_family` and `obs_font_size` as **deprecated, non-required fields**, hidden from the UI. Without them kornte drops the columns on upgrade. The first test upgrade did drop them. I found this and fixed it.
- Removes the `NOT NULL` constraint from the two old columns.

## 3. Tests

Fresh `orb_ui` database with `kornte_engine`, `contacts`, `calendar`, and `fleet`. Command: `-u kornte_engine --test-enable --test-tags /kornte_engine --log-level=test`. Log: `run10.out`.

- **16 tests, 0 failed, 0 errors, 0 skipped.** Eleven browser tours report SUCCEEDED.
- Browser tours: `orb_layout_switch`, `wide`, `sidebar`, `topnav`, `dual`, `floating`, `orb_typography_tour` (checks `classic` and `formal` load their self-hosted faces), `orb_dark_form_tour`, `orb_dark_views_tour`, `orb_dark_calendar_tour`, and `orb_dark_chart_tour`.
- Python tests (6): token keys match Python; company default resolves; user choice wins; `custom` is not replaced; unknown company default falls back; new users follow the company default.
- Dark-mode tests (3 methods): form surfaces, views, and calendar and chart.

**Skip warning.** kornte counts skipped tours as passing. Two earlier runs in this phase reported "0 failed" while every browser tour was skipped (missing `websocket-client`, then no Chrome). Only a run whose log has no `skipped` lines counts as evidence. Run10 has none.

**Migration path.** The 1.5 → 1.7 upgrade was checked on a copy of the pre-1.6 backup, in the earlier environment before it was lost. That run passed. The migration code has not changed since.

## 4. Dark-mode coverage

Each surface is checked for a dark background (luminance ≤ 0.2) and text contrast of at least 4.5:1.

| Surface | Result |
|---|---|
| Navbar | Verified |
| Form sheet, text input, select | Verified |
| Many2one dropdown, user menu dropdown | Verified |
| Chatter container, message bubble, message text | Verified |
| Appearance dialog | Verified |
| Notification (toast) | Verified |
| List view and row | Verified |
| Kanban view and card | Verified |
| Calendar view | Verified |
| Calendar event popover | Verified |
| Chart (graph container) | Verified for the container only |

## 5. Open items

- **Master spec.** Not in the workspace or the Drive folder. The spec in `docs/SPEC_PHASE3_THEMES_TYPOGRAPHY.md` fills the gap. Its author-defined items (the six typography presets, the colour preset names, the values in section 3.1) should be checked against the master spec when it is available.
- **Chart drawing.** The check covers the chart container only. Chart.js draws the content on a canvas, and that is not checked pixel by pixel.
- **Font licence.** The Merriweather renaming follows the OFL reading that modified versions must not keep the Reserved Font Name. A licence review is recommended before release.
- `orb_ui_pre16` (the pre-1.6 backup) can be dropped once Phase 3 is accepted.

## 6. Close-out

Phase 3 is closed as substantively complete. The Phase 4 work (`docs/PHASE4_REPORT.md`) ran a full test pass after Phase 3 changes, with 50 tests, 0 failed, 0 errors. The Phase 4 work also edited the appearance dialog, which Phase 3 uses. The Phase 3 dark-mode and typography checks were not re-run separately.

- The open items in section 5 remain open. Each one needs the user's review or a decision.
- **`orb_ui_pre16` has not been dropped.** Dropping the backup needs the user's approval.
- The Phase 3 author-defined items are still unverified against the master spec. This is recorded in section 5 and in `docs/SPEC_PHASE3_THEMES_TYPOGRAPHY.md`.
