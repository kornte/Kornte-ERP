# Kornte Pro: Screen lock and branding spec

Version 1.0. Author-written. Origin tags as before. Status as of 1.8.

## 1. Screen lock

The screen lock hides the screen after a period of idle time and asks for a 4-digit PIN. It is a convenience lock for a shared screen. It is not access control. The server session stays open, and a user with browser developer tools can clear the lock state.

Current design, from `static/src/screen_lock/js/screen_lock.js`:
- The PIN is hashed with SHA-256 without a salt. The hash and the locked flag are stored in `localStorage`.
- The lock is per browser, not per user.
- The admin settings are `kornte_engine.screen_lock_enabled` and `kornte_engine.screen_lock_timeout` (seconds).

| ID | Requirement | Origin | Evidence | Status |
|---|---|---|---|---|
| SL-1 | The lock is described as a presentation lock, not access control, in the UI and the docs. | Master rule (hiding is not access control) | This spec. The settings label says "Enable screen lock" and carries no security claim. | Partly (UI wording not checked) |
| SL-2 | A 4-digit PIN with an unsalted hash can be recovered by trying all 10,000 values. The hash must not be the only protection. | Author-defined | Stored hash format in `localStorage`. | **Gap (security)**. Fix: salted, per-user key, or move the lock state to the server session. |
| SL-3 | The lock state is per user. It does not carry over between users in one browser. | Author-defined | Current key `kornte_screen_lock_pin` is shared by the browser. | **Gap** |
| SL-4 | The lock's timeout and enable flag come from the admin settings. | Plan | `models/branding_settings.py`, `views/res_config_settings_views.xml` (Security and Session block). | Done |

## 2. Branding

Branding covers the title, logo, favicon, user-menu items, "powered by" text, and the `/admin` alias. Branding changes what the user sees. It never changes a standard application's behaviour.

| ID | Requirement | Origin | Evidence | Status |
|---|---|---|---|---|
| BR-1 | Branding values are set only by admins, through company settings. | Plan | Settings view for branding and experience parameters. | Done (access not re-checked) |
| BR-2 | There is no admin field for raw CSS or JavaScript. Brand colour changes go through the token source. | Master rule (no unsafe injected CSS or JS) | Grep: no CSS, script or HTML field in `models/branding_settings.py`. | Done (by grep) |
| BR-3 | The `/admin` alias returns 404 when either branding parameter is off, and redirects to `/kornte` when on. | Author-defined | `controllers/web_debranding.py`, `auth="user"`. | Done (by reading the code) |
| BR-4 | Branding strings are defined once. The "Kornte ERP" strings that the plan found in four JS files are replaced by one constant. | Plan | Not checked this session. | **Unverified** |
| BR-5 | The branding does not remove upstream licence notices. | Decision | Phase 1 plan and CL-3. | Partly (removal of footer links is under review; see the cleanup spec) |
| BR-6 | Branding logos and icons are the bundled files only. Admins upload no executable content. | Author-defined | `static/src/branding/img/` holds only PNG and ICO files. Upload fields in branding settings were not reviewed. | **Unverified** |

## 3. Open items

1. SL-2: decide between a salted per-user PIN and a server-side lock. Until one is chosen, document the weakness in the release notes.
2. BR-4: check the four JS files and move the strings to one constant.
3. BR-6: review the upload path for admin-supplied files.
