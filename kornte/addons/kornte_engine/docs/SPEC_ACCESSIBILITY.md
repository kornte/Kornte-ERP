# Kornte Pro: Accessibility spec

Version 1.0. Author-written. The master spec's accessibility section is not available, so the target is WCAG 2.2 Level AA, which is an **Author-defined** choice. The user should confirm it. Origin tags as before. Status as of 1.8.

## 1. Requirements

| ID | Requirement | Origin | Evidence | Status |
|---|---|---|---|---|
| AX-1 | Target standard: WCAG 2.2 Level AA for every Kornte surface. | Author-defined (confirm) | This spec. | Proposed |
| AX-2 | Text contrast is at least 4.5:1 in light and dark mode. | Author-defined (matches Phase 3 check) | Phase 3 dark-mode checker uses a 4.5:1 threshold. | Done for the surfaces in the Phase 3 table |
| AX-3 | Every control can be reached and operated by keyboard. The palette supports arrow keys, Enter and Esc. | Author-defined | `experience_service.js` keydown handler. | Done for the palette. Hover-expand sidebar keyboard path is not built (Phase 2, SB-3). |
| AX-4 | Focus is visible on every control. | Author-defined | `focus-visible` or `:focus` rules appear in 6 style files. Not checked on every control. | Partly |
| AX-5 | Icon-only buttons have an accessible name. | Author-defined | About 63 `aria-*` attributes exist in `static/src`. Roughly 8 XML `<button>` elements have no `aria-label` and no dynamic label. These need a manual check. | Partly |
| AX-6 | Dialogs and palettes are announced as dialogs, with a focus trap and focus return on close. | Author-defined | Dialogs use `role="dialog"` and `aria-modal="true"`. Focus return is not checked. | Partly |
| AX-7 | Animation respects the user's reduced-motion setting. | Author-defined | 6 style files have transitions or animations. There are 0 `prefers-reduced-motion` queries. | **Gap** |
| AX-8 | Touch targets are at least 24×24 CSS px (WCAG 2.2, 2.5.8). | Author-defined | Not measured. | Planned |
| AX-9 | No information is conveyed by colour alone (status, charts, dark-mode toggles). | Author-defined | Charts are not reviewed. | Planned |
| AX-10 | Each new feature ships with a browser tour that checks focus order and visible focus for its controls. | Author-defined | Current tours check layout and colour, not focus. | Planned (Phase 7) |

## 2. Gaps to close first

1. AX-7: add `@media (prefers-reduced-motion: reduce)` rules that turn off non-essential motion in the six style files.
2. AX-5: list the 8 unlabelled buttons and add labels.
3. AX-6: test focus return on the palette, the AI workspace and the appearance dialog.
