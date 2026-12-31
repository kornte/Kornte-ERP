# Phase 6 report: dashboards and administration

Spec: `docs/SPEC_PHASE6_DASHBOARDS_ADMIN.md` (version 1.1). Phase 1 plan §5 is the source of the requirement IDs.

## 1. Status

**Complete for the 16 spec items** (DB-1 to DB-5, AD-1 to AD-4, PV-1 to PV-2, PB-1 to PB-5). Each item has a named test or tour that passes. The full suite passes: **124 tests, 0 failed, 0 errors** (run57, `/kornte_engine`).

Two items are complete with a stated limit:
- AD-4: the device layer exists in the precedence order, but no key may use it yet. Nothing trusts a device value for access.
- DB-3: verified in the browser for the audit widget. The other widgets' no-access states are covered by server tests.

The spec counted 20 items in the earlier draft. Version 1.0 lists 16. The count in this report follows the spec file.

## 2. What was built

### Dashboard (DB-1 to DB-5)
- `models/dashboard.py`: widget registry `WIDGETS` with one builder per key (`recent_records`, `pinned_records`, `favourite_menus`, `my_activities`, `new_partners`, `config_changes`). Each builder reads through the ORM as the current user. Access failures return `no_access` and no rows.
- A user's choice is stored in `obs_dashboard_widgets` on `res.users.settings`. The company default is the published default, or the built-in default if none is published.
- `static/src/webclient/dashboard/`: client action `kornte_engine.dashboard` (`dashboard.js`, `dashboard.xml`), and the client registry `dashboard_widgets.js`. Menu "Dashboard" in the top bar.
- `data/dashboard_defaults.xml`: install-time draft of the company default (`noupdate`).

### Administrator policies (AD-1 to AD-4)
- `models/policy_resolver.py`: pure precedence rules, no ORM access, so they are unit-tested without a database.
- `models/admin_policy.py`: `kornte_admin.policy` (scope, target, look key, value, mandatory), with constraints. `obs_department` on the settings. Overrides of `_format_settings` (browser path) and `write` (write guard). Administrators are exempt.
- Administration > Kornte Admin > Departments: an administrator-only screen that creates missing settings records and sets the department.

### Preview (PV-1, PV-2)
- `kornte_admin.admin.preview` (wizard): evaluates the look and the dashboard as the target user. Widget builders run in the target's environment, so access checks are the target's. Nothing is written, the admin is not impersonated, and nothing is sudo'd.

### Publishing, audit, export, import (PB-1 to PB-5)
- `models/admin_config.py`: `kornte_admin.config.version` (version rows), `kornte_admin.config.audit` (audit trail), publish, revert, reset, export, import.
- `models/admin_wizards.py`: the import wizard (`kornte_admin.config.import`).
- `models/dashboard.py`: `kornte_admin.dashboard.default` (the draft company default).
- Published snapshot: JSON in `kornte_admin.published_config`, read by the browser path. The uninstall hook already removes all `kornte_engine.%` parameters.

### Views, security, tests
- `views/admin_console_views.xml`, `views/dashboard_views.xml`.
- `security/ir.model.access.csv`: 6 new access lines, all `base.group_system`. The audit table is read and create only in the ACL. The version table allows writes in the ACL because the publish path updates its current flag. The Python guards (context flag, no edit, no delete) are the real control for both.
- `tests/test_dashboard_admin.py`: 50 new tests. Tours: `static/tests/tours/dashboard_tours.js`, `static/tests/tours/admin_console_tours.js`.
- `__manifest__.py`: version 1.10; description updated (it still listed the old access-line count).
- `models/workspace_settings.py`: `obs_dashboard_widgets` added to `WORKSPACE_FIELDS`, so the Phase 4 write guard covers it.

### Migration and data safety
- Adds one column (`obs_dashboard_widgets`) and new tables. No drops, no changes to existing data. Upgrade ran cleanly on the existing database (`-u kornte_engine`).

## 3. Test results

| Class | Tests | Result |
|---|---|---|
| `TestPolicyResolver` (new, pure) | 7 | pass |
| `TestDashboardAdmin` (new, server) | 41 | pass |
| `TestDashboardUi` (new, browser) | 2 | pass |
| Phase 5 baseline (`TestInteraction`, `TestChatterUi`, Phase 4 and earlier) | 74 | pass |
| **Full suite** | **124** | **0 failed, 0 errors** |

Commands: `kornte-bin -c kornte.conf -d orb_ui -u kornte_engine --test-tags /kornte_engine --stop-after-init`. Log: `run57.out` in the sandbox (`/home/user/.cache/orb-run/`, not saved in the workspace).

Browser coverage: dashboard customise and no-access tour (`kornte_dashboard_access_tour`, 9 steps). Administrator publish button in the Publishing list (`kornte_admin_publish_tour`).

## 4. Decisions the user did not make (author-defined)

These are in spec §7. Review them before release.

1. The order inside each precedence level (broadest scope for mandatory, most specific for non-mandatory).
2. A matching policy replaces the browser's look value. Presets keep the company default for "company".
3. Administrators are exempt from policies, as they are from the Phase 4 lock.
4. A write that changes a governed value is refused. The appearance dialog is not changed, so it shows the refusal only on save.
5. `obs_department` is set by administrators only. Users cannot change their own department.
6. The published snapshot is read with sudo, because users cannot read the policy tables. It holds configuration only.
7. Revert and reset create new versions and never delete history.
8. Export writes the draft, not the published version.
9. Import validates everything, then writes to the draft only. It never publishes.
10. The widget set and the default widgets listed above.
11. The activity and contact counts' definitions (overdue, due today, planned later; created in the last 7 days).

## 5. Bugs found and fixed during this phase

- `res.users` has `group_ids` in the platform runtime, not `groups_id`. The first version of the user context failed for every user policy check.
- The platform runtime's list header buttons are hidden unless records are selected. The publish, revert, reset, export, import, and preview buttons need `display="always"`.
- Header buttons on a list call the method with the selected ids as an argument. The publish, revert, reset, and export methods are therefore record methods, not `@api.model`.
- A translation call ran at import time in `admin_wizards.py`. It now runs at request time.
- Three test mistakes, fixed in the tests (not the code): a direct write to a workspace field (the Phase 4 guard correctly refused it), a wrong expected value (the first density choice is "comfortable"), and a premise that user creation creates no settings record (it does).
- The first Phase 6 test file put one test in the browser class, where it had no administrator. Moved.

Cleanup: no legacy files were removed in this phase. `dashboard_designer` and `theme_designer` are not in the code. `web_enterprise` is mentioned only in historical docs and the 1.6 migration script, which must keep it. `__pycache__` directories were cleared.

## 6. Remaining issues (for the user)

1. **Phase 5 carry-over:** attachments and tracking are still not covered by the chatter tour (CH-2). Also the user's review of Phase 5 report section 9.
2. **Appearance dialog:** governed look fields are not disabled. A change is refused with a message on save. A better UX would disable them with a reason.
3. **Preview scope:** the preview shows values and widget states. It does not render the client, so layout appearance is not proven for the target user.
4. **Export download:** the export returns a `/web/content` URL with `download=true`. The test checks the URL shape only. The HTTP download is not tested end to end.
5. **Palette:** the dashboard has no command in the core Ctrl+K palette. The spec does not require one; it is listed as out of scope.
6. **Device layer:** unused by design. Nothing sets device values, and the list of keys allowed to use it is empty.
7. **Translation:** the widget and policy-key labels in the Python selections are English only (not wrapped for translation at import). Dashboard widget labels in the client come from the server, so they are translated at call time.
8. **Department screen:** it creates settings records for internal users when an administrator opens it. Users who are created later get no record until the screen is opened again. Department policies do not match them until then.
9. **Policy scope:** policies do not apply to administrators, by design. A check of administrator-only effects needs a second account.
10. **Layout presets (admin presets, `layout_designer`):** not changed in this phase, as the spec states. Their interaction with policies (for example a mandatory `obs_layout` and a preset that sets a layout) is not tested.

## 7. Environment notes

The sandbox was rebuilt at the start of this phase (apt packages, the platform runtime source, Python 3.13 venv, PostgreSQL 17, database `orb_ui` with `kornte_engine`, `contacts`, `calendar`, `fleet`). Logs for runs 53 to 57 are in `/home/user/.cache/orb-run/`.
