#!/usr/bin/env python3
"""Release-gate check for an kornte test run log (Phase 7, TS-4).

Fails (exit 1) when the log shows any of:
  - a skipped test (a "skipped" word or a "SKIP:" result line);
  - a failed or errored test (FAILED / ERROR result lines, or a non-zero summary);
  - a browser tour that started but has no "TOUR <name> SUCCEEDED" banner;
  - no test summary line at all, or zero tests run.

Usage:
    python3 scripts/check_test_log.py /path/to/run.out
"""
import re
import sys

SUMMARY = re.compile(r"(\d+) failed, (\d+) error\(s\) of (\d+) tests")
TOUR_STEP = re.compile(r"Tour (\S+) → Step")
TOUR_OK = re.compile(r"TOUR (\S+) SUCCEEDED")
SKIP = re.compile(r"\bskipped\b|\bSKIP:")
FAIL = re.compile(r"\bFAILED:|\bFAIL: |\bERROR: ")


def check(text):
    problems = []
    summaries = SUMMARY.findall(text)
    if not summaries:
        problems.append("no test summary line found")
    for failed, errors, total in summaries:
        if int(failed) or int(errors):
            problems.append(f"summary reports {failed} failed, {errors} error(s)")
        if int(total) == 0:
            problems.append("summary reports zero tests")

    for lineno, line in enumerate(text.splitlines(), 1):
        if SKIP.search(line):
            problems.append(f"line {lineno}: skipped test: {line.strip()[:160]}")
        elif FAIL.search(line) and "tests when loading" not in line:
            problems.append(f"line {lineno}: failure: {line.strip()[:160]}")

    started = set(TOUR_STEP.findall(text))
    succeeded = set(TOUR_OK.findall(text))
    for tour in sorted(started - succeeded):
        problems.append(f"tour {tour} has no SUCCEEDED banner")

    return problems, len(started), len(succeeded), summaries


def main(argv):
    if len(argv) != 2:
        print(__doc__)
        return 2
    with open(argv[1], encoding="utf-8", errors="replace") as handle:
        text = handle.read()
    problems, tours_started, tours_ok, summaries = check(text)
    total = sum(int(t) for _, _, t in summaries)
    print(f"tests in summaries: {total}; tours started: {tours_started}; tours succeeded: {tours_ok}")
    if problems:
        print("GATE FAILED:")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    print("GATE PASSED: no failed, errored, skipped, or unfinished tours")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
