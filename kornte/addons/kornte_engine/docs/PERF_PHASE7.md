# Performance record (Phase 7, PF-1 and PF-2)

Generated 2026-11-11 by `scripts/perf_report.py`.

## Scope and limits

- There is no git history in this workspace, so no earlier phase can be rebuilt. **These numbers are the Phase 7 baseline only.** There is no 'before' value to compare with.
- Source sizes are exact. Rendered sizes come from the test database, which runs in development mode (unminified, debug assets), so they are larger than a production build.
- A rendered bundle appears only if it was generated in that database during the run.
- Style recalculation timings come from headless Chrome on this sandbox. They show relative cost between pages and across phases on the same host. They are not a time budget.

## PF-1 Bundle sizes

### Source (this module, from the manifest)

| Bundle | Files | CSS bytes | JS bytes | XML bytes | Other bytes | Total bytes |
|---|---:|---:|---:|---:|---:|---:|
| `web.assets_backend` | 68 | 102,684 | 204,238 | 54,692 | 0 | 361,614 |
| `web.assets_backend_lazy` | 3 | 701 | 877 | 303 | 0 | 1,881 |
| `web.assets_backend_lazy_dark` | 1 | 3,776 | 0 | 0 | 0 | 3,776 |
| `web.assets_frontend` | 4 | 4,379 | 6,425 | 0 | 0 | 10,804 |
| `web.assets_tests` | 8 | 0 | 45,522 | 0 | 0 | 45,522 |
| `web.assets_web` | 5 | 4,584 | 15,268 | 0 | 0 | 19,852 |
| `web.assets_web_dark` | 28 | 41,539 | 0 | 0 | 0 | 41,539 |
| `web.dark_mode_variables` | 4 | 4,794 | 0 | 0 | 0 | 4,794 |
| **All bundles (files may repeat across bundles)** | | 162,457 | 272,330 | 54,995 | 0 | 489,782 |

## PF-2 Style recalculation

Measured by `static/tests/tours/perf_tours.js`: the body class is toggled five times and `getComputedStyle` is read on every element, which forces a full style recalculation. The median of the five samples is recorded.

No run log given.
