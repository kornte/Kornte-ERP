# Kornte Pro: Phase 6 spec (dashboards and administration)

Version 1.1. Written because the master spec is not available. Origin tags: **Plan** (Phase 1 plan §5), **Decision** (user decision), **Author-defined** (written by the implementer because the user did not decide). Status is updated as work lands. Verification names are the real test or tour names in the repository.

## 1. Decisions that shape this phase

- `dashboard_designer` and `theme_designer` are replaced by **per-user and company settings** (Decision). They are not designer models. Both are gone from the code. The only remaining mentions are in historical docs and the 1.6 migration script.
- `layout_designer` is kept as **admin presets** (Decision). It is not changed in Phase 6.
- Only implemented layouts and features appear in the UI (master spec rule). Nothing is shown as a placeholder.

## 2. Dashboard widgets

| ID | Requirement | Origin | Verification | Status |
|---|---|---|---|---|
| DB-1 | Widgets are registered in one registry. Each widget has a key, a label, a required access check, and a component. | Plan | `test_db1_registry_matches_client_registry` (server and client registries name the same keys; each key has a builder) | Done |
| DB-2 | A widget reads data only through ORM calls that apply access checks. No raw SQL and no sudo for user-facing data. | Plan | `test_db2_no_access_widget_returns_no_rows`, `test_db2_my_activities_counts_are_real`, `test_db2_new_partners_counts_recent_records`, `test_db2_pinned_records_drop_unreadable_records` | Done |
| DB-3 | A widget the user cannot read shows a no-access state. It shows no data and no fake figures. | Plan (no fake KPIs) | `kornte_dashboard_access_tour` via `TestDashboardUi.test_db3_dashboard_customise_and_no_access_tour` | Done |
| DB-4 | The user chooses which widgets to show and their order. The choice is stored on the user's settings. | Decision | `test_db4_user_choice_saved_on_settings`, `test_db4_save_validates_keys`, `test_db4_other_user_cannot_change_settings`; tour above | Done |
| DB-5 | Company defaults for widgets are set in company settings. A user's choice overrides them. | Decision | `test_db5_company_default_applies_without_choice`, `test_db5_user_choice_overrides_company_default_and_reset_returns`, `test_db5_built_in_default_when_nothing_published` | Done |

## 3. Admin scopes and precedence

| ID | Requirement | Origin | Verification | Status |
|---|---|---|---|---|
| AD-1 | Scopes are company, department, group, and application. | Plan | `test_ad1_policy_scope_constraints`, `test_ad1_application_must_be_top_level`, `test_ad1_department_policy_matches_settings`, `test_ad1_group_policy_matches_members_only`, `test_ad1_application_policy_matches_visible_app`, `test_ad1_department_list_creates_settings_and_is_admin_only` | Done |
| AD-2 | Precedence, highest first: security and mandatory policy, then company or department, then user preference, then device. | Plan (order); level detail Author-defined (§7) | `TestPolicyResolver.test_most_specific_non_mandatory_wins`, `test_user_choice_when_no_policy`, `test_ad2_user_keeps_own_choice_without_policy`, `test_ad2_non_mandatory_policy_is_applied` | Done |
| AD-3 | A lower level cannot override a mandatory policy from a higher level. | Plan | `TestPolicyResolver.test_mandatory_company_beats_mandatory_department`, `test_mandatory_beats_user_choice`, `test_ad3_mandatory_policy_reaches_browser_and_blocks_user_change` | Done |
| AD-4 | "Device" preferences are browser-side and are never trusted for access. | Author-defined | `TestPolicyResolver.test_device_value_never_used`, `test_ad4_administrator_is_exempt`, `test_ad4_only_administrators_set_department` | Done (no device-side preference exists yet; see §7) |

## 4. Preview as a role

| ID | Requirement | Origin | Verification | Status |
|---|---|---|---|---|
| PV-1 | An admin can preview a configuration as a target user. The server evaluates it against the target's permissions. | Plan | `test_pv1_preview_shows_effective_values_and_access`, `test_pv1_preview_draft_and_published_differ` | Done |
| PV-2 | Preview does not change the admin's own rights and does not log the admin in as the target. | Plan (no impersonation) | `test_pv2_preview_does_not_impersonate_or_write`, `test_pv2_only_administrators_preview` | Done |

## 5. Publish, revert, audit, export

| ID | Requirement | Origin | Verification | Status |
|---|---|---|---|---|
| PB-1 | Configurations can be published, reverted to the previous published version, and reset to the built-in default. | Plan | `test_pb1_draft_is_not_live_until_published`, `test_pb1_revert_restores_previous_and_keeps_history`, `test_pb1_revert_without_history_fails`, `test_pb1_reset_clears_everything`, `test_pb1_admin_publishes_from_console` (tour) | Done |
| PB-2 | Every publish, revert, and reset is recorded: who, what, when. The audit trail is read-only. | Plan | `test_pb2_every_action_is_audited`, `test_pb2_versions_and_audit_cannot_be_edited_or_deleted`, `test_pb2_only_administrators_publish` | Done |
| PB-3 | Export produces a JSON file with a version and no secrets. | Plan | `test_pb3_export_is_portable_and_complete`, `test_pb3_export_creates_download`, `test_pb3_import_round_trip` | Done |
| PB-4 | Import validates the file against a schema (version, keys, value types, limits). Non-data payloads are rejected. | Plan | `test_pb4_import_rejects_bad_files_and_changes_nothing`, `test_pb4_import_rejects_oversize_file` | Done |
| PB-5 | Import never sets groups, access rights, companies, or code. | Plan | `test_pb5_import_grants_nothing`, `test_pb5_import_is_admin_only` | Done |

## 6. Out of scope

- Any designer UI for dashboards or themes.
- A device-side preference store (the device layer exists in the precedence order but no key uses it).
- Palette commands for the dashboard (the core Ctrl+K palette is not extended in Phase 6).

## 7. Author-defined decisions

The user did not decide these. They are recorded here so they can be reviewed and changed.

1. **Precedence inside levels.** Mandatory policies: the broadest scope wins (company > department > group > application). Non-mandatory policies: the most specific scope wins (department > group > application > company). Source: `models/policy_resolver.py`.
2. **Policy effect on browser values.** A matching policy replaces the user's value in the settings the browser receives. Preset keys (`obs_theme_preset`, `obs_typography`) update the concrete effective preset. A policy value of "company" keeps the company default. The Phase 4 lock still applies where no policy matches.
3. **Administrators are exempt** from policies and from the department guard, as they are from the Phase 4 lock. Preview evaluates the target user, not the administrator.
4. **Write guard.** A user may save a look value that a policy governs only if it equals the effective value. Other changes raise a clear message. The appearance dialog is not changed; it shows the refusal.
5. **Department.** `obs_department` is an administrator-only field on the user's settings, edited in Administration > Kornte Admin > Departments. That screen creates missing settings records for internal users.
6. **Publish model.** Drafts live in `kornte_admin.policy` and `kornte_admin.dashboard.default`. Publishing stores a JSON snapshot in the configuration parameter `kornte_admin.published_config`, plus a version row (`kornte_admin.config.version`) and an audit row. Users read only the snapshot. The snapshot is read with sudo because users cannot read the policy tables. It holds configuration only, never user data.
7. **Revert and reset** create new versions. They never delete history. Revert restores the version directly before the current one.
8. **Export** writes the draft (what the administrator is editing) as JSON with `schema: kornte_engine.config`, `schema_version: 1`, and portable references: company name, group external id, top-level application name, department text. Export writes an audit row.
9. **Import** validates the whole file first (unknown keys are rejected, types are checked, limits are 200 policies and 256 KB). It resolves references to this database and fails if any is missing. Only then does it replace the draft. Import never creates companies, groups, users, or access rights, and never publishes.
10. **Widget set.** `recent_records`, `pinned_records`, `favourite_menus`, `my_activities`, `new_partners`, `config_changes`. `config_changes` is admin-only: it is the real no-access case for DB-3. The built-in default is `recent_records`, `my_activities`, `new_partners`. An empty user choice means "use the company default".
11. **Activity counts.** My activities shows overdue, due today, and planned-later counts from `mail.activity`, read as the user. New contacts counts `res.partner` created in the last 7 days.
12. **Preview scope.** Preview shows look values and widget states. It does not run the whole client, so it cannot prove layout appearance.
13. **Version number.** The module version moves to 1.10 for the new data files.
