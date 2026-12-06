#!/usr/bin/env python3
"""Check docs/evidence/data/catia-step-oracle-*.csv CSV-composability.

The cp-01 oracle family (dispatch-recipes hard rule: a new evidence-data
CSV family lands WITH its mechanical hygiene check, not at phase close).
Product names and unit clauses may carry commas, so quoting is
load-bearing: one unquoted comma shifts the following geometry columns
silently. Enforces, on every committed
``docs/evidence/data/catia-step-oracle-*.csv``:

1. the file parses under ``csv.reader``;
2. every row (header included) has exactly the header's field count;
3. every field is free of stray leading/trailing whitespace.

``--selftest`` pins the discriminating edge on a synthetic fixture: a
row whose product field carries an unquoted comma fails the width check,
while the same field properly quoted passes.
"""

from __future__ import annotations

import argparse
import csv
import io
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"

_SELFTEST_CSV = (
    "step_file,product_name,n_faces\n"
    'VM-vela-Mast,"VM-base,floor",12\n'
    "VM-vela-Mast,VM-base,floor,12\n"
)


def check_file(path: Path) -> list[str]:
    failures = []
    text = path.read_text(encoding="utf-8")
    rows = list(csv.reader(io.StringIO(text)))
    if not rows:
        return [f"{path.name}: empty"]
    width = len(rows[0])
    for i, row in enumerate(rows):
        if len(row) != width:
            failures.append(
                f"{path.name}: row {i} has {len(row)} fields, header has {width}"
            )
        for field in row:
            if field != field.strip():
                failures.append(f"{path.name}: row {i} field has stray whitespace")
                break
    return failures


def run_selftest() -> list[str]:
    """The pinned edge: the quoted row parses at header width; the SAME
    content unquoted shifts one field wider and the checker flags it."""
    rows = list(csv.reader(io.StringIO(_SELFTEST_CSV)))
    failures = []
    if len(rows[1]) != 3:
        failures.append(f"selftest: quoted row must parse at width 3, got {len(rows[1])}")
    if len(rows[2]) == 3:
        failures.append(
            "selftest: unquoted comma row unexpectedly parsed at width 3 — "
            "the fixture does not discriminate"
        )
    synth = Path("catia-step-oracle-selftest-fixture.csv")
    synth.write_text(_SELFTEST_CSV, encoding="utf-8")
    try:
        found = check_file(synth)
    finally:
        synth.unlink(missing_ok=True)
    if not found:
        failures.append("selftest: checker accepted a width-shifted row")
    return failures


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog="check_catia_step_oracle_csvs",
        description="CSV-composability check for docs/evidence/data/catia-step-oracle-*.csv.",
    )
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args(argv)
    if args.selftest:
        failures = run_selftest()
        if failures:
            for f in failures:
                print(f"selftest FAIL: {f}")
            return 1
        print("selftest ok")
        return 0
    failures = []
    files = sorted(DATA.glob("catia-step-oracle-*.csv"))
    if not files:
        failures.append("no docs/evidence/data/catia-step-oracle-*.csv files found")
    for path in files:
        failures.extend(check_file(path))
    if failures:
        for f in failures:
            print(f"FAIL: {f}")
        return 1
    print(f"ok: {len(files)} catia-step-oracle CSVs parse at constant width, clean fields")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
