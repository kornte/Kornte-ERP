# Self-hosted fonts (Kornte Pro)

Used by the typography presets `classic` (Open Sans) and `formal` (Merriweather), and by the font choices
`inter`, `roboto` and `source_sans` in the typography settings. Declared in
`static/src/webclient/appearance/appearance.scss` as "Kornte Open Sans", "Kornte Merriweather", "Kornte Inter",
"Kornte Roboto" and "Kornte Source Sans 3".
Each family falls back to a system stack in `static/src/webclient/tokens/tokens.js`.

| File | Source | Licence | Changes |
|---|---|---|---|
| `OpenSans-Regular.woff2`, `OpenSans-Bold.woff2` | Open Sans, kornte's bundled copy (`addons/web/static/fonts/google/Open_Sans`) | Apache 2.0 (`LICENSE-OpenSans-Apache-2.0.txt`) | Latin subset, WOFF2 |
| `Merriweather-400.woff2`, `Merriweather-700.woff2` | Merriweather variable font, `google/fonts` repo (`ofl/merriweather`) | SIL OFL 1.1 (`LICENSE-Merriweather-OFL-1.1.txt`) | Instanced at wght 400 and 700 (wdth 100, opsz 18), Latin subset, WOFF2. The internal name tables are renamed to "Kornte Merriweather" (OFL Reserved Font Name rule for modified versions). Copyright and licence notices are kept. |

Rebuild: fontTools `instancer` for the Merriweather instances, rename the name tables (IDs 1, 2, 3, 4, 6; remove 16, 17, 25), then `pyftsubset --flavor=woff2` with the
Latin unicode ranges used here. The file sizes are about 15 KB (Open Sans) and about 97 KB (Merriweather) each.
| `Inter-400.woff2`, `Inter-700.woff2` | Inter, `@fontsource/inter` 5 (npm, from the Inter project) | SIL OFL 1.1 (`LICENSE-Inter-OFL-1.1.txt`) | Latin subset, WOFF2, weights 400 and 700. Unchanged. |
| `Roboto-400.woff2`, `Roboto-700.woff2` | Roboto, `@fontsource/roboto` (npm) | SIL OFL 1.1 (`LICENSE-Roboto-OFL-1.1.txt`) | Latin subset, WOFF2, weights 400 and 700. Unchanged. |
| `SourceSans3-400.woff2`, `SourceSans3-700.woff2` | Source Sans 3, `@fontsource/source-sans-3` (npm) | SIL OFL 1.1 (`LICENSE-SourceSans3-OFL-1.1.txt`) | Latin subset, WOFF2, weights 400 and 700. Unchanged. |

The Latin subset covers English and Western European text. Other scripts fall back to the system stack.
