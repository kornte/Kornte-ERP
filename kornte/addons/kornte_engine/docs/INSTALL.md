# Installing Kornte Pro

Status: verified for Phase 7 (IR-1). A fresh install into a new database, with the test
dependencies, ran the full suite: 140 tests, 0 failed, 0 errors, 35 browser tours succeeded
(log: `run65_fresh.out`, checked by `scripts/check_test_log.py`).

## 1. Requirements

| Item | Requirement |
|---|---|
| kornte | the supported runtime source tree (`kornte-bin`) |
| Python | 3.13 (the environment used for verification) |
| Database | PostgreSQL, reachable from the kornte host with a role that can create databases (tests and the fresh-install check create a database) |
| Browser tests | Chrome or Chromium that kornte can start in headless mode |

## 2. Module dependencies

Runtime dependencies (from `__manifest__.py`): `web`, `base_setup`, `mail`.

Test-only dependencies. The suite exercises these apps, so install them in any database that runs the tests. Product code does not need them:

| App | Used by |
|---|---|
| `calendar` | dark-mode calendar test and tour, calendar view checks |
| `contacts` | Customers menu and partner list in the responsive, performance, and dark-mode tours |
| `fleet` | fleet cost chart in the dark-mode chart tour |

Without these apps the suite fails with missing-model or missing-element errors. They are not skipped, because skipped tests are not allowed to count as passing (TS-4).

## 3. Assets

Fonts are self-hosted in `static/fonts/kornte/` (OpenSans and Merriweather, WOFF2). The
interface makes no external font, CDN, or script requests.

## 4. Install into a new database

Add this repository to `addons_path` (the directory that contains `kornte_engine/`), then:

```bash
python kornte-bin -c kornte.conf -d <new_db> -i kornte_engine --stop-after-init
```

This installs the module and its runtime dependencies only. Production installs do not need the test apps.

## 5. Install and run the test suite (release check)

Use a disposable database. The suite creates test records and sets a password on the
`admin` user for the browser tours.

```bash
python kornte-bin -c kornte.conf -d <test_db> \
  -i kornte_engine,calendar,contacts,fleet \
  --test-enable --test-tags /kornte_engine --stop-after-init > run.out 2>&1

python3 scripts/check_test_log.py run.out
```

`scripts/check_test_log.py` exits 1 when the log contains a failed or errored test, a skipped
test, a tour without a `SUCCEEDED` banner, or no summary line. A run counts only when it passes
this check.

For an existing database that already has the module, run the same command with `-u kornte_engine`
in place of `-i kornte_engine` after the apps are installed.

## 6. Verify the install

1. Log in as an internal user. The top bar has the appearance button (`.kornte_appearance_toggle`), which opens the appearance dialog with the layout, density, radius, navigation, typography, and app-icon choices.
2. Press Ctrl+K. The command palette opens.
3. Log in as an administrator and check that the configuration console and audit screens are present. A non-administrator must not see them or be able to open them (see `tests/test_permissions.py`).

## 7. Known install limits

- The test apps (`calendar`, `contacts`, `fleet`) are needed only for the suite. See section 2.
- Performance numbers in `docs/PERF_PHASE7.md` come from a development-mode test database and are not a production benchmark.
- Upgrade and rollback steps are in `docs/UPGRADE.md`.
