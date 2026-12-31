# Kornte Pro shared UI design system

Kornte Pro owns the shared backend presentation layer. Business addons keep their models, view definitions, workflows, and application-specific behavior; they inherit these tokens and components through the normal Kornte web asset bundles. This is an enhancement to Kornte Pro's existing appearance, density, radius, color-scheme, responsive, input, notebook, and chatter architecture—not a replacement framework.

## Ownership and constraints

- Keep shared tokens, shared components, and shared visual rules in `kornte_engine`.
- Preserve Kornte renderers, modifiers, field widgets, list editors, menus, buttons, chatter actions, and business workflows. The design layer changes presentation only.
- Scope selectors to the backend web client and the relevant Kornte component. Do not style every field as a card, change Kornte core, or spread global overrides across business addons.
- Extend an existing shared component or token before adding an application-specific rule. Application-specific needs should use the section extension registry described below or the application's own narrowly scoped style.

## Shared assets

| File | Responsibility |
| --- | --- |
| `static/src/design_system/tokens.scss` | Light/default tokens for typography, spacing, brand, surfaces, borders, focus/disabled/error/success/warning states, sizing, density, radius, table, controls, and motion. |
| `static/src/design_system/tokens.dark.scss` | Dark-scheme token values, plus aliases for existing Kornte dark selectors. |
| `static/src/design_system/forms.scss` | Form layout, section presentation, native controls, labels, and validation/focus states. |
| `static/src/design_system/relational.scss` | Native list renderer and inline x2many table presentation, including editable/readonly states. |
| `static/src/design_system/navigation.scss` | Notebook tabs, breadcrumbs, action/status/smart buttons, and dropdown presentation. |
| `static/src/design_system/communication.scss` | Mail chatter, messages, activities, followers, and attachments. |
| `static/src/design_system/form_sections.js` and `form_sections.xml` | Kornte form-compiler adapter and reusable semantic section component. |

All global styles are registered in Kornte Pro's backend asset bundle; the dark tokens are registered in its existing dark asset bundle. These assets are loaded for standard and custom applications without changes to their business modules.

## Token contract

Use the `--kornte-ui-*` CSS custom properties instead of introducing one-off colors or dimensions in a shared component. The contract includes:

- **Typography:** font family, sizes, weights, and line height; the current `obs_type_*` appearance choices remain the source of the font family, size, line height, tracking, and numerals.
- **Spacing and sizing:** a four-pixel-based space scale, section gap, control height/padding, table row and cell sizing, and icon sizes.
- **Colors:** accent, text/muted/disabled, surface/subtle/raised surface, border/subtle border, placeholder, and danger/success/warning.
- **Interaction and shape:** focus outline/ring, disabled and invalid states, radii, shadows, and transition durations.
- **Tables:** header, normal/alternating/hover/selected row colors and row/cell dimensions.

The existing `data-obs-density`, `data-obs-radius`, Kornte brand variables, Bootstrap/Kornte semantic variables, and dark bundle remain the authoritative theme inputs. CSS media-query cutoffs are kept as literal media-query values because CSS custom properties cannot be used in media conditions.

## Form section behavior

The compiler adapter wraps **explicitly titled form groups** in the shared section component, including meaningful titled groups nested in Kornte's two-column group layout. It delegates the contents to Kornte's native `FormCompiler.compileGroup`, so field compilation, labels, modifiers, nested lists, and native group/slot behavior remain in Kornte. The wrapper does not turn every field into a card. Untitled nested layout groups stay native unless an application explicitly opts in.

Supported form-arch attributes on a `<group>` are:

- `kornte_section="0"` to leave an otherwise eligible group native.
- `kornte_section="1"` to opt an untitled/nested group into the shared section (a title is still required).
- `kornte_title`, `kornte_icon` (Font Awesome icon suffix, such as `database`), and `kornte_description` for section metadata.
- `kornte_collapsible="1"` and `kornte_collapsed="1"` for an optional accessible collapse control.

Prefer the dedicated Kornte frontend registry category for application-specific configuration. It avoids repeating presentation metadata in business view XML and keeps styling in Kornte Pro; it is separate from Kornte Pro's admin-facing extension diagnostics catalogue:

```js
import { registry } from "@web/core/registry";

registry.category("kornte_engine.form_sections").add("my_stable_group_name", {
    title: "Optional title override",
    icon: "fa-database", // suffix or fa-prefixed name
    description: "Optional supporting text",
    collapsible: true,
    collapsed: false,
});
```

The registry key is matched against the group's `name`, `id`, or `string`. If an extension is not needed, standard Kornte groups require no change. Extension entries only describe presentation; they must not contain business logic or replace the native renderer.

## Verification status

This initial implementation has not been exercised in a running Kornte 19 browser or asset build. The registry/compiler integration and representative form, editable/readonly list, chatter, theme, and responsive behaviors must be run through the UI test suite before this system is considered verified. The HttpCase coverage is in `tests/test_design_system.py` with browser checks in `static/tests/tours/design_system_tours.js`. The current workspace did not provide an Kornte source checkout, configuration, or database runtime, so those tours remain unrun.
