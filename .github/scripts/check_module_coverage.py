"""Fail when one module is below the coverage threshold.

Usage: python check_module_coverage.py COVERAGE_JSON [THRESHOLD]
COVERAGE_JSON comes from ``pytest --cov-report=json:FILE``.
"""

from __future__ import annotations

import json
import math
import sys

USAGE = "Usage: python check_module_coverage.py COVERAGE_JSON [THRESHOLD]"


def _floor2(value: float) -> float:
    """Round down to two places, so a value below the threshold never prints as the threshold."""
    return math.floor(value * 100) / 100


def main(argv: list[str]) -> int:
    if len(argv) not in (2, 3):
        print(USAGE)
        return 2
    path = argv[1]
    try:
        threshold = float(argv[2]) if len(argv) > 2 else 96.0
    except ValueError:
        print(f"The threshold is not a number: {argv[2]!r}")
        print(USAGE)
        return 2
    try:
        with open(path, encoding="utf-8") as handle:
            report = json.load(handle)
    except FileNotFoundError:
        print(f"Coverage file not found: {path}")
        return 1
    except (OSError, json.JSONDecodeError) as err:
        print(f"Coverage file cannot be read as JSON: {path} ({err})")
        return 1
    files = report.get("files") if isinstance(report, dict) else None
    if not isinstance(files, dict) or not files:
        print(f"No module in the coverage report: {path}")
        return 1
    try:
        percents = {
            name: float(data["summary"]["percent_covered"]) for name, data in files.items()
        }
    except (KeyError, TypeError, ValueError):
        print(f"The coverage report has an unexpected format: {path}")
        return 1
    low = {name: percent for name, percent in percents.items() if percent < threshold}
    for name, percent in sorted(low.items()):
        print(f"{name}: {_floor2(percent):.2f} % is below {threshold:g} %")
    if low:
        return 1
    print(f"All {len(files)} modules are at {threshold:g} % or more.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
