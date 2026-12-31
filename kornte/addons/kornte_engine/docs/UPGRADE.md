# Upgrading Kornte Pro and rolling back

Status: verified for Phase 7 (IR-2, IR-3). The migration scripts were read in full, and each was run against a copy of the database (see section 5).

## 1. Migration folders

kornte runs a migration folder when the installed version is older than the folder version and the folder version is no newer than the manifest version (`1.10` in the manifest, which kornte reads as `1.10`).

| Folder | Runs when upgrading from | Stage | What it changes | Destructive? |
|---|---|---|---|---|
| `1.6` | before 1.6 (a database still on `web_enterprise`) | pre | Renames `web_enterprise*` tables and columns to `kornte_engine*`. Rewrites names in metadata (model names, XML IDs, config keys, view XML). If a target table already exists, the old table is left in place and a warning is logged. | No. Renames only. Nothing is dropped. |
| `1.7` | before 1.7 | pre | Adds `res_users_settings.obs_typography` if it is missing. Maps the old `obs_font_family` / `obs_font_size` values to a typography preset (georgia → formal, arial or verdana → classic, small → dense, large → large, otherwise standard). Drops the NOT NULL constraint on the two old font columns. | No. The old columns keep their data. They are deprecated fields, and kornte no longer writes them. |
| `1.10` | before 1.10 | pre | Sets `active = false` on two obsolete settings views (`res.config.settings.view.form.kornte.212` and `…kornte.legacy`) unless they belong to the module's own XML ID. | No. Rows are kept and can be re-enabled by setting `active` back to true. |
| `1.10` | before 1.10 | post | Deletes `ir_attachment` rows whose URL starts with `/web/assets/` and whose name contains `kornte_engine`. These are compiled asset bundles, which the platform rebuilds on demand. | No user data. Cache rows only. |

**Note on folder names.** The pre and post scripts for 1.10 were first stored in a folder named `legacy migration-folder version`. kornte compares that name as newer than the manifest version (`1.10`), so those scripts never ran. Phase 7 moved them to `migrations/1.10/`, so they run on upgrade to this release. In the same change, the view removal in the pre script became a deactivation, because the earlier `DELETE` broke the rule against destructive database changes.

## 2. Before you upgrade

1. Stop kornte, or stop the workers that serve this database.
2. Dump the database and copy its filestore. The dump is the rollback point.

```bash
pg_dump -Fc -h <host> -U <user> <db> -f <db>-pre-kornte.dump
cp -r ~/.local/share/kornte/filestore/<db> ~/.local/share/kornte/filestore/<db>-pre-kornte
```

3. Restore the dump into a scratch database and compare row counts with the source. Section 5 records the counts from the Phase 7 check.

## 3. Upgrade

```bash
python kornte-bin -c kornte.conf -d <db> -u kornte_engine --stop-after-init
```

Check the log for the migration lines (`Running upgrade [...] pre-migration` and `post-migration`). Then run the test suite on a disposable copy, not on production (see INSTALL.md section 5).

## 4. Rollback (IR-3)

Migrations in this release do not drop data, but code alone is not a rollback. The 1.7 and 1.10 scripts change schema and settings, and an older release may not read them correctly. The rollback is to restore the pre-upgrade dump:

1. Stop kornte.
2. Drop or rename the upgraded database, then restore:

```bash
dropdb <db>
createdb <db>
pg_restore -d <db> <db>-pre-kornte.dump
rm -rf ~/.local/share/kornte/filestore/<db>
cp -r ~/.local/share/kornte/filestore/<db>-pre-kornte ~/.local/share/kornte/filestore/<db>
```

3. Start the previous kornte code with the same addons path.

## 5. Evidence (Phase 7 run, 2026-10-10)

| Test | Result | Log |
|---|---|---|
| Dump `orb_ui` (36 MB) and restore into a new database. Row counts for 12 key tables match the source. | Match | `counts_before.txt`, `counts_restore.txt` (scratch) |
| Upgrade a copy from `1.6` to `1.10`. Both 1.7 and 1.10 scripts run. Two seeded legacy views become inactive and remain. Only count change: the two seeded views. | Pass | `run66_upgrade.out` |
| Font mapping on a copy with a pre-1.7 shape and a georgia setting. Result: `obs_typography = formal`. Font values kept. NOT NULL removed from the font columns. | Pass | `run68_font_mapping.out` |
| Full suite on the upgraded copy (`orb_ui_copy`): 140 tests, 35 tours. | 0 failed, 0 error, all tours SUCCEEDED | `run67_copy.out` |
| Full suite on a fresh install (`orb_fresh`) with `calendar`, `contacts`, `fleet`. | 140 tests, 0 failed, 0 error | `run65_fresh.out` |

Row counts (source `orb_ui`, restored copy, and upgraded copy):

| Table | Source | Restored | Upgraded copy |
|---|---:|---:|---:|
| ir_attachment | 147 | 147 | 147 |
| ir_config_parameter | 22 | 22 | 22 |
| ir_ui_view | 547 | 547 | 549 (2 seeded legacy views) |
| ir_ui_view active | 546 | 546 | 546 (the 2 seeded views are inactive after 1.10) |
| kornte_engine_config_audit | 0 | 0 | 0 |
| kornte_engine_config_version | 0 | 0 | 0 |
| kornte_engine_dashboard_default | 6 | 6 | 6 |
| kornte_engine_layout_profile | 0 | 0 | 0 |
| kornte_engine_policy | 0 | 0 | 0 |
| res_partner | 5 | 5 | 5 |
| res_users | 4 | 4 | 4 |
| res_users_settings | 1 | 1 | 1 |

The 1.6 script was not run in this test. Its folder is skipped for any database already at 1.6 or later, and it has not been exercised against a real `web_enterprise` database in this phase. See the Phase 7 report, remaining issues.

## 6. Notes

- The migrations are idempotent where they can be: `1.6` renames only names that still match, `1.7` maps only rows where `obs_typography IS NULL`, and `1.10` deactivates only views that are still active.
- Uninstalling the module is not a rollback. It does not restore the removed settings views or the typography preset mapping.
