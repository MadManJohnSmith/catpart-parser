"""``python -m catpart.diff A B [--json]``: compare two CATIA V5 documents.

Follows the ``catpart-inspect`` conventions: schema-versioned JSON on
stdout with ``--json``, a one-paragraph deterministic summary otherwise;
file-level failures print ``catpart-diff: error: ...`` on stderr and exit
1; usage errors exit 2 (argparse).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from catpart.diff.version_diff import diff_versions, summarize


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m catpart.diff",
        description=(
            "Compare two CATIA V5 .CATPart/.CATProduct documents and emit a "
            "schema-versioned structured diff (version-diff-v1): features, "
            "parameters, constraints, product instances and mesh-derived "
            "geometric deltas, each with a confidence label, plus the "
            "bounded unexplained-bytes regions."
        ),
    )
    parser.add_argument("a", type=Path, help="path to the first document")
    parser.add_argument("b", type=Path, help="path to the second document")
    parser.add_argument(
        "--json",
        action="store_true",
        help="emit the full version-diff-v1 JSON document instead of the summary",
    )
    args = parser.parse_args(argv)
    try:
        a_bytes = args.a.read_bytes()
        b_bytes = args.b.read_bytes()
    except OSError as exc:
        print(f"catpart-diff: error: {exc}", file=sys.stderr)
        return 1
    diff = diff_versions(a_bytes, b_bytes)
    if args.json:
        json.dump(diff.to_dict(), sys.stdout, indent=2)
        sys.stdout.write("\n")
    else:
        print(summarize(diff))
    return 0


if __name__ == "__main__":
    sys.exit(main())
