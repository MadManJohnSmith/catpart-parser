#!/usr/bin/env python3
"""CSV hygiene for the spec-tree evidence-data family (dyn-14).

The dispatch rule (docs/agents/dispatch-recipes.md, hard rules) requires a
new evidence-data CSV family to land with its mechanical width/format
check at introduction: ``docs/evidence/data/spec-tree-*.csv`` is outside
the ``*claims*.csv`` glob that ``check_claims_csv_quoting.py`` covers, so
this checker parses every file of the family at header width.

It catches the failure the claim checker was written for: an unquoted
comma inside a field shifts a row into the wrong columns, so
``csv.DictReader`` silently mislabels rate/scope fields.  Every row must
have exactly the header's field count and no field may be ``None``.

Run::

    .venv/bin/python scripts/triage/check_spec_tree_csvs.py
    .venv/bin/python scripts/triage/check_spec_tree_csvs.py --dir <path>
"""

from __future__ import annotations

import argparse
import csv
import glob
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA_DIR = os.path.join(ROOT, "docs", "evidence", "data")


def check_file(path):
    """Return the row number of the first width violation, or None."""
    with open(path, newline="") as fh:
        reader = csv.reader(fh)
        try:
            header = next(reader)
        except StopIteration:
            return 1
        width = len(header)
        for number, row in enumerate(reader, start=2):
            if len(row) != width:
                return number
    return None


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=DATA_DIR)
    args = ap.parse_args(argv)
    paths = sorted(glob.glob(os.path.join(args.dir, "spec-tree-*.csv")))
    failures = 0
    for path in paths:
        bad = check_file(path)
        if bad is not None:
            print(f"spec-tree CSV: FAIL {os.path.basename(path)} row {bad}", file=sys.stderr)
            failures += 1
    if failures:
        return 1
    print(f"spec-tree CSV: {len(paths)} files parse at header width")
    return 0


if __name__ == "__main__":
    sys.exit(main())
