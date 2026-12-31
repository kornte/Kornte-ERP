#!/usr/bin/env python3
"""Phase 7 performance record (PF-1, PF-2). Writes docs/PERF_PHASE7.md.

PF-1 bundle sizes:
  - source: bytes of every file listed in the manifest "assets" section of this module,
    grouped by bundle and file type (exact, reproducible from the repository);
  - rendered: latest size of each web.assets_* attachment in the database, when --db is given
    (these bundles include kornte core, so they are context, not a module-only number).
PF-2 style recalculation: every KORNTE_PERF line in the run log, from the perf tours.

Usage:
    python3 scripts/perf_report.py --log /path/run.out [--db orb_ui] [--out docs/PERF_PHASE7.md]
"""
import argparse
import ast
import glob
import os
import re
import sys
from collections import defaultdict
from datetime import date

MODULE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PERF = re.compile(
    r"KORNTE_PERF page=(\S+) width=(\d+) nodes=(\d+) median_ms=([\d.]+) samples=(\S+)"
)


def manifest_assets():
    with open(os.path.join(MODULE_ROOT, "__manifest__.py"), encoding="utf-8") as handle:
        manifest = ast.literal_eval(handle.read())
    return manifest.get("assets", {})


def bundle_sources():
    """Return {bundle: [file paths]} for files that exist in this repository."""
    result = {}
    for bundle, entries in manifest_assets().items():
        files = []
        for entry in entries:
            pattern = entry[1] if isinstance(entry, (tuple, list)) else entry
            if isinstance(entry, (tuple, list)) and entry[0] == "remove":
                continue
            if not pattern.startswith("kornte_engine/"):
                continue  # other addons are not part of this module
            relative = pattern[len("kornte_engine/"):]
            for path in glob.glob(os.path.join(MODULE_ROOT, relative), recursive=True):
                if os.path.isfile(path):
                    files.append(path)
        if files:
            result[bundle] = sorted(set(files))
    return result


def source_table(bundles):
    lines = [
        "| Bundle | Files | CSS bytes | JS bytes | XML bytes | Other bytes | Total bytes |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    grand = defaultdict(int)
    for bundle in sorted(bundles):
        sizes = defaultdict(int)
        for path in bundles[bundle]:
            ext = os.path.splitext(path)[1].lower()
            key = {".css": "css", ".scss": "css", ".js": "js", ".xml": "xml"}.get(ext, "other")
            sizes[key] += os.path.getsize(path)
        total = sum(sizes.values())
        for key, value in sizes.items():
            grand[key] += value
        lines.append(
            f"| `{bundle}` | {len(bundles[bundle])} | {sizes['css']:,} | {sizes['js']:,} | "
            f"{sizes['xml']:,} | {sizes['other']:,} | {total:,} |"
        )
    total = sum(grand.values())
    lines.append(
        f"| **All bundles (files may repeat across bundles)** | | {grand['css']:,} | {grand['js']:,} | "
        f"{grand['xml']:,} | {grand['other']:,} | {total:,} |"
    )
    return "\n".join(lines)


def rendered_table(dbname):
    import psycopg2  # provided by the kornte environment

    conn = psycopg2.connect(
        dbname=dbname,
        host=os.environ.get("PGHOST", "localhost"),
        user=os.environ.get("PGUSER", "kornte"),
        password=os.environ.get("PGPASSWORD", ""),
    )
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT DISTINCT ON (name) name, file_size, create_date
                  FROM ir_attachment
                 WHERE url LIKE '/web/assets/%%' AND name LIKE 'web.assets_%%'
                 ORDER BY name, create_date DESC
                """
            )
            rows = cur.fetchall()
    finally:
        conn.close()
    lines = ["| Rendered attachment | Bytes | Generated |", "|---|---:|---|"]
    for name, size, created in rows:
        lines.append(f"| `{name}` | {size or 0:,} | {created:%Y-%m-%d %H:%M} |")
    return "\n".join(lines)


def perf_table(log_path):
    if not log_path:
        return "No run log given."
    with open(log_path, encoding="utf-8", errors="replace") as handle:
        matches = PERF.findall(handle.read())
    if not matches:
        return "No KORNTE_PERF lines found in the run log."
    lines = [
        "| Page | Viewport width | DOM nodes | Median style recalc (ms) | Samples (ms) |",
        "|---|---:|---:|---:|---|",
    ]
    for page, width, nodes, median, samples in matches:
        lines.append(f"| {page} | {width} | {nodes} | {median} | {samples} |")
    return "\n".join(lines)


def main(argv):
    parser = argparse.ArgumentParser()
    parser.add_argument("--log", help="kornte run log that contains the KORNTE_PERF lines")
    parser.add_argument("--db", help="database to read rendered asset sizes from")
    parser.add_argument("--out", default=os.path.join(MODULE_ROOT, "docs", "PERF_PHASE7.md"))
    args = parser.parse_args(argv[1:])

    sections = [
        "# Performance record (Phase 7, PF-1 and PF-2)",
        "",
        f"Generated {date.today().isoformat()} by `scripts/perf_report.py`.",
        "",
        "## Scope and limits",
        "",
        "- There is no git history in this workspace, so no earlier phase can be rebuilt. "
        "**These numbers are the Phase 7 baseline only.** There is no 'before' value to compare with.",
        "- Source sizes are exact. Rendered sizes come from the test database, which runs in "
        "development mode (unminified, debug assets), so they are larger than a production build.",
        "- A rendered bundle appears only if it was generated in that database during the run.",
        "- Style recalculation timings come from headless Chrome on this sandbox. They show "
        "relative cost between pages and across phases on the same host. They are not a time budget.",
        "",
        "## PF-1 Bundle sizes",
        "",
        "### Source (this module, from the manifest)",
        "",
        source_table(bundle_sources()),
        "",
    ]
    if args.db:
        sections += [
            "### Rendered (`/web/assets/` attachments, whole database)",
            "",
            rendered_table(args.db),
            "",
        ]
    sections += [
        "## PF-2 Style recalculation",
        "",
        "Measured by `static/tests/tours/perf_tours.js`: the body class is toggled five times and "
        "`getComputedStyle` is read on every element, which forces a full style recalculation. "
        "The median of the five samples is recorded.",
        "",
        perf_table(args.log),
        "",
    ]
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as handle:
        handle.write("\n".join(sections))
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
