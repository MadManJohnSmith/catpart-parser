#!/usr/bin/env python3
"""Hygiene/arithmetic check for the dyn-134 far-group CSV family.

The committed family is built by
:mod:`scripts.triage.dyn134_far_group_classifier`:

* ``dyn-134-far-groups.csv`` -- one row per dyn-127
  ``far-above-tolerance`` group of the sampled parts, with the decoded
  surface probe, the dense-seed retry, the union cover, the H4 flag, the
  graph-net ratio, the pole estimate and the primary sub-family;
* ``dyn-134-far-parts.csv`` -- one row per sampled part (analysis status,
  group/sub-family counts, decoded-surface inventory);
* ``dyn-134-far-summary.csv`` -- every headline cell recomputed from the
  two files above plus the committed dyn-127 census;
* ``dyn-134-far-ladder.csv`` -- the bounded empirical 4..20-control
  graph-net ladder for a deterministic subset.

This checker is the gate for the family: it verifies the exact header
widths, that the committed part set is the deterministic census sample,
that every group row is a committed dyn-127 far row with unchanged
identity cells, that every sub-family and scope cell recomputes, and that
the ladder rows parse and their observed exponent recomputes.  It needs
no corpus and no OCCT lock, so ``scripts/check.sh`` and the CI suite can
run it.

Usage::

    check_dyn134_csvs.py            # validate the committed CSVs
    check_dyn134_csvs.py --selftest # forward to the classifier's selftest
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Sequence

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import dyn134_far_group_classifier as classifier  # noqa: E402


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="check_dyn134_csvs",
        description="validate the dyn-134 far-group evidence CSV family",
    )
    parser.add_argument("--selftest", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.selftest:
        return classifier.main(["--selftest"])
    return classifier.main(["--check"])


if __name__ == "__main__":
    raise SystemExit(main())
