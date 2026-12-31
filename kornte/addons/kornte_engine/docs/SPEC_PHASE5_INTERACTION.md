# Kornte Pro: Phase 5 spec (interaction management)

Version 1.2. Written because the master spec is not available. Origin tags: **Plan** (Phase 1 plan §5), **Decision** (user decision), **Author-defined**. Status is updated as work lands. Version 1.1 recorded the first Phase 5 pass. Version 1.2 records the chatter work (CH-1 to CH-3) and the decisions it needed.

## 1. Command palette (Ctrl+K)

| ID | Requirement | Origin | Verification | Status |
|---|---|---|---|---|
| CP-1 | Kornte commands are added to the core Ctrl+K palette. No second palette is built. The Drive copy's second palette (`makePalette` in the experience service) was removed. | Decision | `test_palette_is_core`; tour `test_palette_commands_tour` | Done |
| CP-2 | Commands cover: switch layout, switch profile, open favourites, open recent records, and the shortcut commands. | Plan | Tours `test_palette_commands_tour`, `test_palette_switch_look_and_layout`, `test_palette_recent_record` | Done |
| CP-3 | Each command checks access on the server when it runs. A hidden command is not a permission. Layout and profile changes go through the settings API, which enforces the look lock. | Plan (hiding is not access control) | `test_palette_command_access`, `test_palette_check_is_own_settings_only` | Done |
| CP-4 | Recent records in the palette come from the server-side recents list (Phase 4, FV-3). | Plan | `test_palette_recent_record` | Done |
| CP-5 | Command recents are not kept. The second palette kept them in browser localStorage, and that palette is gone. The core palette keeps no recents list. | Author-defined (changed in v1.1: was "browser only, as now") | Review. The orphaned browser key `kornte_engine.command_recents` is left in place, not deleted. | Changed, needs user review |

## 2. Shortcuts

| ID | Requirement | Origin | Verification | Status |
|---|---|---|---|---|
| SC-1 | Shortcuts can be configured per user. A shortcut is an Kornte command id plus a key combination, stored on `res.users.settings.obs_shortcuts`. | Plan | `test_shortcut_storage`, `test_saved_shortcut_runs_its_command` | Done |
| SC-2 | Shortcuts must not use keys that browsers or operating systems reserve (for example Ctrl+T, Ctrl+W, Ctrl+N, Ctrl+Q, Alt+F4, Ctrl+Shift+Del, F5, F11, F12). A shortcut needs Ctrl or Alt. | Plan | `test_shortcut_reserved_keys_rejected`, `test_shortcut_requires_ctrl_or_alt` | Done |
| SC-3 | Ctrl+Shift+F stays removed. | Decision | `test_ctrl_shift_f_is_not_bound` | Done |
| SC-4 | Two shortcuts cannot share a key combination. | Author-defined | `test_shortcut_unique` | Done |
| SC-5 | Keys are stored in the core hotkey order (alt, control, shift). The core hotkey service builds keys in this order, so a stored key matches the key that is pressed. | Author-defined (found while testing) | `test_shortcut_canonical_form`, `test_saved_shortcut_runs_its_command` | Done |

Shortcut commands in this version: `kornte.toggle_sidebar`, `kornte.open_settings`, `kornte.go_home`, `kornte.toggle_chatter`. The chatter command was removed in v1.1 and returns in v1.2, now that the chatter reads its setting (CH-1).

## 3. Chatter presentation

| ID | Requirement | Origin | Verification | Status |
|---|---|---|---|---|
| CH-1 | Users can set chatter width, density, and position (side or bottom). The values are stored on `res.users.settings` and applied in the browser. Width is set in the gear dialog and by the splitter. | Plan; Author-defined details (3.1) | Server: `test_chatter_settings_validation`. Browser: `test_chatter_settings_tour`, `test_chatter_splitter_drag_saves_width`, `test_chatter_splitter_double_click_resets`, `test_chatter_shortcut_toggles_position`. Splitter tests use synthetic events. | Done (run49) |
| CH-2 | Messaging, followers, activities, attachments, and tracking keep working unchanged. Only presentation changes. | Plan; Decision (chatter must keep working, kornte mail only) | `test_chatter_settings_tour` covers the log note across a reload, the activity dialog (after the eye control shows activities), and the followers dropdown. Attachments and tracking are not yet covered. Activities are hidden by default (decided, 3.1). | Partly verified (run52) |
| CH-3 | The chatter uses kornte mail components only. No parallel messaging code. | Decision | Search: no `chatter_split_ratio` or `applySplitRatio` left in the addon. The legacy script changes presentation only. No custom message model. | Done (by search) |
| CH-4 | Width is limited to a range (320–720 px). Density takes one of two values (comfortable, compact). Position takes one of two values (side, bottom). | Author-defined | `test_chatter_settings_validation` | Done |

### 3.1 CH-1 decisions (author-defined)

The Phase 1 plan did not set these details, and the user did not decide them. They are flagged in the report.

- **Storage.** Position, width, and density are read from `user.settings` in the browser and written with the `set_res_users_settings` RPC. The browser no longer uses localStorage for them.
- **Position mapping.** The stored value `side` maps to the internal layout class `sided`. The stored value `bottom` maps to `bottom`.
- **Width and splitter.** The splitter drag sets a width in pixels. It is saved on mouse-up, clamped to 320–720 px. The ratio-based splitter is removed.
- **Reset.** Double-clicking the splitter resets the width to 420 px.
- **Narrow screens.** The form sheet keeps at least 320 px. The chatter keeps at least 240 px.
- **Density.** `compact` sets the body class `o-chatter-density-compact` and tightens message padding.
- **Old values.** The legacy localStorage keys `chatter_position` and `chatter_split_ratio` are not migrated and are ignored. The browser key `kornte_engine.command_recents` is removed once at startup.
- **Look lock.** Chatter position, width, and density are exempt from the administrator's look lock, the same as colour mode (`UNLOCKED_FIELDS`).
- **Shortcut.** `kornte.toggle_chatter` switches between side and bottom and saves the change.
- **Activities (decided).** `chatter_cleaner.js` hides chatter activities until the user shows them with the eye control. The choice is saved to `res.users.settings.obs_chatter_activities` (default False). This was the user's choice (option a). The old localStorage key is not migrated.

## 4. Out of scope

- Sending messages from Kornte code paths other than kornte mail.
- Dashboard shortcuts and dashboard arrangements (Phase 6).
