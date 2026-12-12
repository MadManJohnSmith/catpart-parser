#!/usr/bin/env python3
"""Hygiene check for the dyn-140 0xf1 shadow census CSV family."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import dyn140_f1_shadow_census as census  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)
    # mutate sys.argv for census.main() which parses its own args
    saved = sys.argv[:]
    sys.argv = [sys.argv[0], "--check"]
    try:
        return census.main()
    finally:
        sys.argv = saved


if __name__ == "__main__":
    raise SystemExit(main())