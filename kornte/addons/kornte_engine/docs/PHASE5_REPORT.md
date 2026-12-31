# Kornte Pro: Phase 5 report (interaction management)

Status: **substantively complete.** The command palette (CP-1 to CP-5), shortcuts (SC-1 to SC-5), and the chatter settings (CH-1 to CH-4) are built and tested. CH-2 is partly verified: the log note, the activity dialog, and the followers dropdown are covered. Attachments and tracking are not yet covered. The chatter activities default was decided by the user and is implemented (section 5). The spec is `docs/SPEC_PHASE5_INTERACTION.md` (version 1.2).

Last full run: **74 tests, 0 failed, 0 errors** (run52, 50 from Phase 4 plus 24 new). Browser tours ran in headless Chrome against a rebuilt `orb_ui` database (section 8).

## 1. The command palette

- **One palette.** The Drive copy had a second palette in `static/src/experience/experience_service.js` (`makePalette`, its own Ctrl+K listener, and its own recents in localStorage). It is removed. The core Ctrl+K palette is the only one. The experience service still exposes `openCommandPalette`, and it now calls the core palette.
- **Kornte commands** are added through the core `command_provider` registry (`static/src/webclient/interaction/kornte_interaction.js`):
  - Layouts: one item for each implemented layout other than the current one. Only the eight implemented layouts appear.
  - Switch look: one item for each saved profile.
  - Open favourite: one item for each favourite menu.
  - Open recent: one item for each recent record (up to 10).
  - The three shortcut commands, each with its saved shortcut shown in the label.
  - Commands registered by extensions in `kornte_engine.commands` are also shown.
- **Access checks on the server.** Opening a favourite or a recent record first calls `kornte_palette_check_menu` or `kornte_palette_check_record`. A refusal shows a notification. Layout and profile changes go through the settings API, which enforces the look lock.
- **Menus.** The core palette already lists menus, so the removed palette lost nothing there.

## 2. Shortcuts

- **Storage.** `res.users.settings.obs_shortcuts` holds a list of `{command, keys}`. It is written only by `kornte_shortcut_save` and `kornte_shortcut_remove`, which are behind the workspace write guard.
- **Validation** (server side, `models/interaction_settings.py`):
  - The command must be on the whitelist.
  - A key combination needs one key plus Ctrl or Alt.
  - Browser and system combinations are refused (a list in `RESERVED_KEYS`). Ctrl+Shift+F is on that list.
  - Two commands cannot share a combination.
- **Stored order.** Keys are stored in the core hotkey order (alt, control, shift). This was a bug found in testing: with the other order, the bound key never matched.
- **Commands with shortcuts:** `kornte.toggle_sidebar`, `kornte.open_settings`, `kornte.go_home`, `kornte.toggle_chatter`. The chatter command returns in this version, because the chatter now reads its setting (CH-1). Its shortcut is saved and read back by `test_shortcut_toggle_chatter`. No browser test presses it yet.

## 3. Chatter presentation (CH-1 to CH-4)

- **Settings.** `res.users.settings` holds `obs_chatter_width` (default 420, 320–720 px), `obs_chatter_density` (comfortable or compact), and `obs_chatter_position` (side or bottom). All three are validated on the server.
- **Browser.** The legacy script `static/src/chatter_position/chatter_position.js` no longer uses localStorage. It reads position, width, and density from the user's settings and saves changes through `set_res_users_settings`. The ratio splitter is replaced by a pixel width. The splitter saves on mouse-up. Double-click resets the width to 420 px. `applySplitRatio` and the `chatter_split_ratio` key are gone (CH-3, checked by search).
- **Settings UI.** The gear dialog (`appearance_dialog.js`/`.xml`) has a Chatter section: a position radio, a width number, and a density select. The fields use a new `number` type. The chatter fields are exempt from the administrator's look lock, the same as colour mode.
- **Shortcut.** `kornte.toggle_chatter` switches the position between side and bottom and saves it.
- **Author-defined details.** The spec (section 3.1) lists the decisions the user did not make: the px splitter, the 420 px reset, the minimum widths on narrow screens, the compact density class, no migration of the old localStorage keys, and the look-lock exemption. They are flagged for review (section 9).

## 4. Removed and changed

| Item | Change | Why |
|---|---|---|
| Second palette in `experience_service.js` | Removed. The file was rewritten to keep the registries, focus mode, and density. | CP-1 |
| `.o_enterprise_command_*` styles in `experience.scss` | Removed (palette rules only). | The palette is gone |
| `.o_enterprise_workspace*` styles in `experience.scss` | Removed (29 lines of the Phase 2 workspace panel). No file used those classes (checked by search). | Dead CSS. Approved as cleanup ("proceed"). |
| Setting `enterprise_command_palette` | Removed from the model, the view, and the config controller. | It turned off the removed palette. The parameter stays in the database. |
| Setting `enterprise_recent_commands` | Removed from the model, the view, and the config controller. | It controlled the removed palette's recents. The parameter stays in the database. |
| Browser key `kornte_engine.command_recents` | Removed once at startup by `kornte_interaction.js`. | Nothing reads it. Browser-only data, no database change. |
| localStorage keys `chatter_position`, `chatter_split_ratio` | Not migrated. Ignored. | Position and width now come from the user's settings (CH-1). |

Nothing in the database was deleted. The two removed settings leave their parameters in place.

## 5. Left as found, for review

- **Ctrl+K in the experience service** was removed; no other Ctrl+K binding exists in the addon. A test checks this.
- **Chatter look-lock exemption** (CH-1). The exemption is author-defined. The user should confirm it.
- **Chatter activities: hidden by default, choice saved per user (decided).** The user chose option (a). `static/src/chatter_position/chatter_cleaner.js` hides the activity controls and the planned activities until the user shows them with the eye control in the chatter top bar. The choice is now saved to the new field `res.users.settings.obs_chatter_activities` (Boolean, default False), not to localStorage. The old localStorage key is removed once at startup and is not migrated. Activities were hidden before this phase too, so the default did not change. The move from localStorage follows CH-1.

## 6. Tests

- `tests/test_interaction.py`, server class `TestInteraction` (15 tests): shortcut storage, the `toggle_chatter` shortcut, replacement, the command whitelist, reserved and invalid keys, uniqueness, canonical form, own-settings only, workspace data includes shortcuts, the palette access checks, chatter validation, no second palette, and no Ctrl+Shift+F.
- `TestInteractionUi` (4 browser tests):
  - `test_palette_commands_tour`: the shortcut appears in the palette label, a favourite opens, and "Open settings" opens the dialog.
  - `test_palette_switch_look_and_layout`: a saved look and the layout command both apply.
  - `test_palette_recent_record`: a recent record opens from the palette.
  - `test_saved_shortcut_runs_its_command`: a saved key combination opens the settings dialog. The tour now waits for the workspace readiness marker first. Before that, the key could be pressed before the shortcuts were registered.
- `TestChatterUi` (4 browser tests):
  - `test_chatter_settings_tour` (`orb_chatter_settings_tour`). It posts a log note, shows the chatter activities, opens and closes the activity dialog, opens the followers dropdown, opens the gear dialog, sets Chatter to bottom, width 500, density compact, saves, reloads, and checks the body classes (`chatter-bottom`, `o-chatter-density-compact`). It then checks that the log note is still shown. The saved settings are checked after the tour.
  - `test_chatter_splitter_drag_saves_width` (`orb_chatter_splitter_tour`). A drag to 500 px saves a width between 490 and 505 px.
  - `test_chatter_splitter_double_click_resets` (`orb_chatter_reset_tour`). A double-click saves 420 px.
  - `test_chatter_shortcut_toggles_position` (`orb_chatter_shortcut_tour`). The saved Alt+C shortcut switches the chatter from side to bottom, and the saved setting is `bottom`.
  - The splitter tours drive the splitter with synthetic mouse events on the document. They do not test a real pointer drag.
- Static checks (in `TestInteraction`) read the addon's JavaScript and XML. They cover the no-second-palette rule and the Ctrl+Shift+F rule.
- **Palette flake (fixed, not stress-tested).** `test_palette_switch_look_and_layout` failed once in five runs (run41). The log showed that the palette click did not run the command. The core palette filters its list after a debounced search, so a click on an item found before the filter could hit a stale element. The look tour now presses Enter in the palette instead, which runs the highlighted command after the pending search. It passed in runs 46, 48, and 49.

## 7. Not tested

- A real pointer drag. The splitter tours use synthetic mouse events.
- Attachments and tracking with the new settings. The followers and activity controls are opened but not used (no follow, no activity created).
- Chatter activities when they are shown by the eye control and used to schedule an activity. Only the dialog opens and closes.
- Activity visibility across a second user or a second browser. Only one user in one browser is tested.

## 8. Test environment (rebuilt)

The test environment was lost between sessions, and it was lost again at the start of the latest session. Each time, the `.cache` folder (kornte source, virtualenv, configuration, and the `orb_ui` database) and the system PostgreSQL and Chromium were missing. The steps below were repeated:

- PostgreSQL 17, Chromium, and the platform runtime (shallow clone) under `/home/user/.cache/`.
- Python dependencies from the kornte `requirements.txt`, plus `websocket-client`. Without `websocket-client`, the browser tests are skipped silently.
- A fresh `orb_ui` database with `kornte_engine` installed. Contacts, Calendar, and Fleet were installed too, because the tests open those apps. Without them, several tests failed for reasons unrelated to this phase.
- Test logs were renumbered from run36. Earlier outputs run15 to run35 are no longer on disk.
- The old `orb_ui_pre16` backup database was not in the rebuilt environment, so it is no longer available here. The pending decision about dropping it (section 10) is therefore not a question in this environment.

## 9. Decisions for review

1. The look-lock exemption for chatter position, width, and density.
2. The px splitter, the 420 px reset, and the minimum widths. These are author-defined.
3. The removal of CP-5 (command recents are not kept). The user should confirm.
4. The removal of the two settings and their parameters, which remain in the database.
5. The chatter activities default (section 5). Decided: hidden by default, saved per user. Confirm the storage move.

## 10. Remaining work for Phase 5

1. Cover attachments and tracking in the chatter tour (CH-2).
2. User review of section 9.
3. Pending user approval: dropping the `orb_ui_pre16` backup (not available in this environment).
