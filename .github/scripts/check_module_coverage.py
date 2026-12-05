"""Fail when one module is below the coverage threshold.

Usage: python check_module_coverage.py COVERAGE_JSON [THRESHOLD]
COVERAGE_JSON comes from ``pytest --cov-report=json:FILE``.
"""

from __future__ import annotations

import json
import sys


def main(argv: list[str]) -> int:
    path = argv[1]
    threshold = float(argv[2]) if len(argv) > 2 else 96.0
    with open(path, encoding="utf-8") as handle:
        files = json.load(handle)["files"]
    if not files:
        print("No module in the coverage report.")
        return 1
    low = {
        name: data["summary"]["percent_covered"]
        for name, data in files.items()
        if data["summary"]["percent_covered"] < threshold
    }
    for name, percent in sorted(low.items()):
        print(f"{name}: {percent:.2f} % is below {threshold:g} %")
    if low:
        return 1
    print(f"All {len(files)} modules are at {threshold:g} % or more.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
