#!/usr/bin/env python3
"""Compare the JUnit results of upstream's suites on the stock tree and on the patched one.

    compare.py STOCK_DIR PATCHED_DIR

Prints the tests that fail (or error) on the patched tree but pass on stock: those are
either regressions of our patch parts or behaviour we change on purpose, and every one
has to be fixed or listed with its part and reason (requirements 2.7). Also the reverse
(fixed by the parts) and what fails on both (upstream's own or the environment's).
Exit code 1 if anything fails only on patched."""

import sys
import xml.etree.ElementTree as ET
from pathlib import Path


def outcomes(directory):
    result = {}
    for xml in sorted(Path(directory).glob("*.xml")):
        suite = xml.stem
        try:
            root = ET.parse(xml).getroot()
        except ET.ParseError:
            continue
        for case in root.iter("testcase"):
            name = f"{suite}: {case.get('class') or case.get('classname')}::{case.get('name')}"
            if case.find("failure") is not None:
                result[name] = "fail"
            elif case.find("error") is not None:
                result[name] = "error"
            elif case.find("skipped") is not None:
                result[name] = "skip"
            else:
                result[name] = "pass"
    return result


def main():
    stock, patched = outcomes(sys.argv[1]), outcomes(sys.argv[2])
    bad = {"fail", "error"}
    only_patched = sorted(
        t for t, o in patched.items() if o in bad and stock.get(t) == "pass"
    )
    only_stock = sorted(
        t for t, o in stock.items() if o in bad and patched.get(t) == "pass"
    )
    both = sorted(t for t, o in patched.items() if o in bad and stock.get(t) in bad)
    missing = sorted(set(stock) ^ set(patched))
    print(
        f"stock: {len(stock)} tests, {sum(o in bad for o in stock.values())} failing; "
        f"patched: {len(patched)} tests, {sum(o in bad for o in patched.values())} failing"
    )
    for title, tests in (
        (
            "FAIL ONLY WITH THE PATCH PARTS (fix, or list with the part and the reason)",
            only_patched,
        ),
        ("fixed by the patch parts", only_stock),
        ("fail on both (upstream's own, or the environment)", both),
        ("only in one of the runs", missing),
    ):
        print(f"\n{title}: {len(tests)}")
        for t in tests[:60]:
            print("  " + t)
    sys.exit(1 if only_patched else 0)


if __name__ == "__main__":
    main()
