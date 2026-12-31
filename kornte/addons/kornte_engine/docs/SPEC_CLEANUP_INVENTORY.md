# Kornte Pro: Cleanup inventory and removal rules

Version 1.0. Author-written. The user approved cleanup with "proceed", but removals must stay reviewable. Every item below has a decision: **Removed** (already gone), **Keep** (justified), or **Review** (waiting for the user to decide). No item in the Review column is removed without a decision.

## 1. Rules

| ID | Rule | Origin |
|---|---|---|
| CL-1 | Cleanup is done in reviewable steps. Each removal is listed here before it happens. | Decision |
| CL-2 | No destructive database changes. Models that hold data are deprecated, not dropped, unless the user approves. | Decision |
| CL-3 | Files that hold upstream licence notices are not removed or edited. | Decision |
| CL-4 | An override of a core file is kept only when it is listed in EN-4 of the engineering spec. | Author-defined |

## 2. Items already removed (confirmed absent)

| Item | Plan reference | Status |
|---|---|---|
| `MIXED_CONTENT_FIX.md`, `README_MERGE_NOTES.md` | Historical notes | Removed |
| `static/src/branding/js/pos_debranding.js`, `settings_page_order.js` | Dead assets | Removed |
| `static/src/core/notebook/notebook.scss`, `scss/kornte_enterprise_fields.scss`, `views/kanban/kanban_view.scss`, `views/list/list_controller.scss` | Dead assets | Removed |
| `static/src/website_debranding/js/powered_by_debranding.js`, `@types/main.d.ts` | Dead assets | Removed |
| Six of the eight Hoot test files (broken import of `@web_enterprise/...`) | Broken tests | Removed. Two tour files remain in `static/tests/tours/`. |
| `models/dashboard_designer.py`, `models/theme_designer.py`, dashboard SCSS | Inert designers | Removed |
| `models/res_users.py`, `views/res_users_views.xml` | Preferences block | Removed |
| `/web_enterprise/theme.css` route | Unsafe CSS endpoint | Removed |

## 3. Items kept, with reasons

| Item | Reason | Documented in |
|---|---|---|
| `models/publisher_warranty_contract.py` | Turns off the upstream publisher notice in Community. Enterprise behaviour is kept. This is a core-model override. | EN-4 |
| `models/res_config_settings_upgrade_cleanup.py` | Hides upgrade-only settings in the Settings form. Apps and installs are not touched. | EN-4 |
| `models/mail_mail.py`, `models/mail_render_mixin.py` | Remove kornte links from outgoing mail. Chatter uses kornte mail only. | EN-4 (review, see section 4) |
| `models/presets.py` | Preset keys shared with `tokens.js`. Checked by `tests/test_presets.py`. | EN-1 |
| `controllers/web_debranding.py` (`/admin` alias) | Lets a copied branded URL work. Controlled by two config parameters. | Branding spec |
| `models/layout_designer.py` | Admin presets (NM-3). | Naming spec |

## 4. Items for review (user decision needed)

| Item | Question | Recommendation |
|---|---|---|
| `models/ir_model.py`: `has_searchable_parent_relation` | The method is a shim for a core RPC. The platform runtime source in the local cache does not define it, and the docstring does not name a source. | Remove after a test shows no caller. |
| `models/mail_render_mixin.py` | It strips kornte links from rendered mail. Confirm whether this should keep the platform's own footer or licence line in outgoing mail. | Keep the licence notice. Confirm the rest with the user. |
| `models/extension_manager.py` (`kornte_engine.extension`) | Records and diagnostics, with registries that only the palette reads. | Keep as a diagnostics register, or remove. The user decides. |
| `controllers/theme.py` route `/kornte_engine/chatter/config` | GET only, `auth="user"`. It exists to serve chatter settings. | Keep. |
