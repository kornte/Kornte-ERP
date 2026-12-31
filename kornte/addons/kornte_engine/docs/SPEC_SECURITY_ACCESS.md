# Kornte Pro: Security and access spec

Version 1.0. Author-written. It maps the master spec's rules to where each one is enforced. Origin tags as before. Status as of 1.8.

## 1. Rules from the master spec

| ID | Rule | Enforced where | Status |
|---|---|---|---|
| SA-1 | Hiding is not access control. The server decides what a user may read, write or run. | Menus: `_visible_menu_ids()` in `models/workspace_settings.py`. Records: `check_access("read")`. | Done for workspace features. Not audited across the module. |
| SA-2 | Profiles grant nothing. A profile stores presentation keys only. | `PROFILE_KEYS` in `models/workspace_settings.py`. Tests in `tests/test_workspace.py`. | Done |
| SA-3 | Importing a profile or preset rejects anything that is not plain data. | Import is part of Phase 6 and is not built. | Planned |
| SA-4 | Workspace fields cannot be written except through the workspace methods. | Write guard with context `kornte_workspace_api`. | Done |
| SA-5 | No unsafe injected CSS or JS in shared configuration. | No CSS or script field in branding. The `/web_enterprise/theme.css` route is removed. | Done (by grep). The palette issue in SA-6 is open. |
| SA-6 | Every value that is put into HTML is escaped. | `escapeHtml` is used in the AI workspace. **Not used in the command palette** (see below). | **Gap (High)** |
| SA-7 | Each `sudo()` call has a reason and cannot widen what a user sees. | 21 calls in 12 files (see section 3). | **Gap**: not reviewed |
| SA-8 | Each route states its auth level and CSRF setting, and the reason for any exception. | `controllers/theme.py` uses `csrf=False` on a GET route. `controllers/` has six route decorators. Grep showed `auth="user"` on the decorators it matched, but the full list was not checked. | Partly |

## 2. Finding SA-6: command palette injects unescaped text (High)

`static/src/experience/experience_service.js`, `makePalette`, builds each result row with `innerHTML`. The values `item.icon`, `item.name` and `item.category` are inserted with no escaping. Palette items come from menus, from commands, and from the user's recent records. Recent record names are not controlled by the user who sees them. A record with a name such as an HTML tag can be opened by another user, stored in that user's recents, and rendered in their palette.

Required fix (planned, not made in this session): escape each value with `escapeHtml`, and escape the icon class name, or build the nodes with `textContent` and `classList`. Then add a test with a record name that contains markup, and check that no element is created.

## 3. Finding SA-7: sudo use

| File | Note |
|---|---|
| `controllers/home.py`, `controllers/experience.py`, `controllers/ai_workspace.py`, `controllers/theme.py`, `controllers/web_debranding.py` | Reads configuration parameters. Check that no user-supplied value reaches a `sudo()` query. |
| `models/res_users_settings.py`, `models/extension_manager.py`, `models/branding_settings.py` | Check that `sudo()` is used only for config reads. |
| `models/mail_render_mixin.py` | Reads config to rewrite links. Check the same. |
| `hooks.py` | Install and upgrade code. Check it runs only at install or upgrade. |
| `tests/test_presets.py`, `tests/test_workspace.py` | Test code. Expected. |

## 4. Additional requirements (author-defined)

| ID | Requirement | Status |
|---|---|---|
| SA-9 | The palette, the AI workspace and the screen lock never run `eval`, `new Function` or `innerHTML` on data that a user did not write, unless it is escaped. | Planned (grep found no `eval`. `innerHTML` is covered by SA-6). |
| SA-10 | Mail links are checked for safe schemes before rewriting (`_safe_https_url` in `mail_render_mixin.py`). | Done (by reading the code) |
| SA-11 | Screen lock is documented as not access control (see the screen lock spec). | Partly |

## 5. Open items

1. SA-6: fix and test the palette escaping. Priority: High.
2. SA-7: review each `sudo()` call listed above.
3. SA-8: list every route with its auth and CSRF setting.
