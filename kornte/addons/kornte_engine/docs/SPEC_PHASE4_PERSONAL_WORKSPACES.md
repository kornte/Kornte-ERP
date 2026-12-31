# Kornte Pro: Phase 4 spec (personal workspaces)

Version 1.1. Written because the master spec is not available. Origin tags: **Plan** (Phase 1 plan §5), **Decision** (user decision), **Author-defined** (written here, changeable by the user). Status is as of this version; the Status column is updated as work lands.

## 1. Scope

Each user keeps their own workspace: saved look profiles, favourites, pinned records, recent records, and a default landing page. Profiles are templates. They change appearance and navigation preferences only and grant no access.

## 2. Storage

| ID | Requirement | Origin | Verification | Status |
|---|---|---|---|---|
| WS-1 | All workspace data is stored on `res.users.settings`, not in the browser (the current command recents in localStorage are replaced). | Plan (profiles in `res.users.settings`) | `test_workspace_storage_on_settings` | Done |
| WS-2 | A `obs_workspace_version` integer records the schema version. The current version is 1. | Plan (version field) | `test_workspace_storage_on_settings` (version 1) | Done |
| WS-3 | Each user writes only their own settings. Other users' records are not writable, and reading them is not allowed. | Plan (access control) | `test_user_cannot_change_other_users_workspace` | Done |
| WS-4 | Existing users start with empty workspace data and the default look. No existing values are lost. | Plan (non-destructive migration) | Upgrade 1.7 → 1.8 on `orb_ui`: existing row has version 1 and empty lists (NULL is read as empty) | Done |

## 3. Profiles

| ID | Requirement | Origin | Verification | Status |
|---|---|---|---|---|
| PF-1 | A profile has an id, a name of 1–40 characters, and a `data` object. | Author-defined | `test_profile_name_validation` | Done |
| PF-2 | `data` may contain only appearance keys: `obs_layout`, `obs_nav_style`, `obs_typography`, `obs_theme_preset`, `obs_density`, `obs_radius`, `obs_app_icon_style`, and `obs_sidebar_collapsed` (added in v1.1, see SC-1). Any other key is rejected. | Plan ("profiles grant nothing") | `test_profile_rejects_unknown_keys`, `test_sidebar_collapsed_is_saved_in_profiles` | Done |
| PF-3 | Each value must be a valid choice of its field. Invalid values are rejected. | Author-defined | `test_profile_rejects_invalid_choice` | Done |
| PF-4 | Operations: save current look as a new profile, rename, duplicate, reset, switch, and delete. | Plan | `test_profile_lifecycle` | Done |
| PF-5 | Switching applies the profile's `data` to the user's settings and records `obs_active_profile`. | Plan | `test_switch_applies_profile` | Done |
| PF-6 | Reset clears the active profile and returns the look to the company default. | Author-defined | `test_reset_returns_to_defaults` | Done |
| PF-7 | At most 10 profiles per user. | Author-defined | `test_profile_limit` | Done |
| PF-8 | Applying or switching a profile never changes groups, companies, access rights, or menus. | Plan | `test_profile_grants_nothing` | Done |

## 4. Favourites, pins, recents

| ID | Requirement | Origin | Verification | Status |
|---|---|---|---|---|
| FV-1 | Favourites are menu ids the user can access. Adding a menu the user cannot access is rejected. Maximum 20. | Plan (favourites) | `test_favourite_access_check`, `test_favourite_limit` | Done |
| FV-2 | Pinned records are `(model, res_id)` pairs. Only records the user can read can be pinned. Maximum 20. | Plan (pinned records) | `test_pin_requires_read_access` | Done |
| FV-3 | Recents keep the 10 most recent `(model, res_id, name)` entries, newest first, with no duplicates. | Plan (recents) | `test_recents_order_and_limit` | Done |
| FV-4 | Recents are recorded only when the user opens a record they can read. The server checks access when recording. | Author-defined | `test_recent_requires_read_access` | Done |
| FV-5 | Stored record names are a display cache. They are refreshed from the server when shown. | Author-defined | `test_workspace_data_refreshes_names_and_drops_unreadable_records` | Done |

## 5. Default landing page

| ID | Requirement | Origin | Verification | Status |
|---|---|---|---|---|
| LP-1 | A user may set one landing menu. It must be accessible to that user. | Plan (default landing page) | `test_landing_access_check` | Done |
| LP-2 | If the landing menu is later hidden or removed, the app opens the normal home page. No error is shown. | Author-defined | `test_landing_fallback` | Done |

## 6. Validation rules

- Every write method validates input on the server. The browser is not trusted.
- Methods work on the current user's record only (`ensure_one`, `user_id` check).
- Limits are enforced on the server.

## 7. Out of scope for this version

All rows in sections 2 to 9 are Done. The server tests are in `tests/test_workspace.py` and `tests/test_workspace_policy.py`. The browser tests are in `tests/test_workspace_ui.py`.

- Migrating command recents from browser localStorage. They are not stored server-side, so there is nothing to migrate. Users start with an empty list.
- Dashboard arrangements. These belong to Phase 6 and are not part of the workspace.
- Migration of workspace data from older versions. There was none.

## 8. UI (second step of Phase 4)

| ID | Requirement | Origin | Verification | Status |
|---|---|---|---|---|
| UI-1 | The settings dialog (opened from the top-bar gear button) has a "Workspace" section for profiles: save, switch, rename, duplicate, reset, delete. Switching applies the look after reload. | Author-defined | Browser tours `test_profiles_tour`, `test_switch_profile_tour` | Done |
| UI-2 | Favourites and pins appear in the apps sidebar. A star button toggles favourite; a pin button pins a record. | Author-defined | Browser tours `test_favourite_tour`, `test_pin_and_recent_tours` | Done |
| UI-3 | The landing page setting is shown in the same section. A landing page that is not on the home path is not redirected to. | Author-defined | Browser tour `test_landing_page_tour` | Done |
| UI-4 | Recents are recorded when a readable record opens, and appear in the sidebar. | Plan (recents) | Browser tour `test_pin_and_recent_tours` | Done |
| UI-5 | The sidebar collapse state is stored on `res.users.settings` (see SC-1). | Author-defined | `test_sidebar_collapsed_is_stored_on_settings` | Done |
| UI-6 | On a phone-sized screen the settings dialog is usable. | Author-defined | Browser tour `test_phone_settings_dialog` (390x844) | Done |

## 9. Look lock (author-defined)

The user's instruction was to write any missing spec. The lock below is author-defined and can be changed by the user.

| ID | Requirement | Origin | Verification | Status |
|---|---|---|---|---|
| LK-1 | The setting `kornte_engine.personalisation_locked` lets administrators lock personal looks. When it is on, colour and typography follow the company defaults, even if the user has saved a choice. | Author-defined | `test_lock_forces_company_colour_and_typography` | Done |
| LK-2 | While locked, a non-administrator cannot save layout, navigation, density, radius, or icon style changes. Saved values are kept, not reset. Favourites, pins, the colour mode (light or dark), and the sidebar collapse state remain the user's choice. | Author-defined | `test_lock_refuses_non_admin_look_changes`, `test_lock_keeps_favourites_pins_colour_mode_and_sidebar` | Done |
| LK-3 | Administrators are exempt from the lock. | Author-defined | `test_lock_does_not_apply_to_administrators` | Done |
| LK-4 | The settings dialog shows a locked notice and disables the controls that are locked. The colour mode control stays enabled. The landing menu control is disabled while locked. | Author-defined | Browser tour `test_lock_tour_for_regular_user`; `test_workspace_data_reports_lock_state` | Done |

## 10. Sidebar collapse (author-defined)

| ID | Requirement | Origin | Verification | Status |
|---|---|---|---|---|
| SC-1 | The collapsed or expanded state of the apps sidebar is stored on `res.users.settings.obs_sidebar_collapsed`, not in localStorage. This is a deliberate change: the state now follows the user across devices. | Author-defined | `test_sidebar_collapsed_is_stored_on_settings`, `test_sidebar_collapsed_is_saved_in_profiles` | Done |
