# Kornte Pro: AI workspace spec

Version 1.0. Author-written. The AI workspace is kept (Decision). The master spec's AI section is not available, so the rules below come from the Phase 1 plan and the user's constraints. Origin tags as before. Status as of 1.8.

## 1. Scope

The AI workspace is a provider-neutral panel. It opens with Ctrl+Shift+Space. It offers seeded prompts and a profile picker. It sends work to a provider only when a connector module has registered one. Kornte Pro ships no AI vendor and no model.

## 2. Requirements

| ID | Requirement | Origin | Evidence | Status |
|---|---|---|---|---|
| AI-1 | The workspace is provider-neutral. Kornte Pro contains no vendor SDK and no model name. | Plan | `models/ai_workspace.py` docstring. Provider registration goes through the frontend registry. | Done |
| AI-2 | The workspace opens with Ctrl+Shift+Space. | Plan | `ai_workspace_service.js`, shortcut on `event.code === "Space"`. | Done |
| AI-3 | With no registered provider, the panel says so. It shows no fake answers and no sample responses. | Author-defined (no mockups, no fake output) | Not verified in a browser this session. | **Unverified**: needs a tour |
| AI-4 | API keys are not stored by Kornte Pro. Keys belong to the connector's system parameters, which are admin-only. | Plan (AI keys: system parameters only) | Grep of `models/ai_workspace.py` and `controllers/ai_workspace.py` finds no key field or `ir.config_parameter` read for keys. | Done (by grep) |
| AI-5 | A provider adapter key may contain only letters, numbers, dots, underscores and hyphens. | Author-defined | `_check_provider_key` constraint in `models/ai_workspace.py`. | Done |
| AI-6 | A connector that writes data asks the user to confirm first. The profile field `allow_write_actions` is off by default. | Plan | Field `allow_write_actions` in `models/ai_workspace.py`, default False, with help text on the rule. Enforcement is in connectors, so it is not tested here. | Partly (flag exists; enforcement is the connector's job) |
| AI-7 | Every value rendered in the panel is escaped. | Author-defined | `escapeHtml` is used in `ai_workspace_service.js`. | Done |
| AI-8 | Natural-language command search is not built. | Plan (deferred) | Not present. | Deferred |
| AI-9 | Profile and prompt data is changed only by admins, because profiles set policy such as write actions. | Author-defined | `security/ir.model.access.csv`: `kornte_engine.ai.profile` and `kornte_engine.ai.prompt` are limited to `base.group_system`. | Done (by reading the access file) |

## 3. Open items

1. AI-3: add a tour that opens the panel with no provider and checks that no answer text appears.
2. AI-6: define the confirmation contract for connectors, so it can be tested.
