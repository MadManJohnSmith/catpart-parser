"""``catpart-describe`` / ``python -m catpart.describe`` CLI (dyn-35).

Follows the repository's CLI conventions (:mod:`catpart.cli`): argparse
with a ``prog`` name and a ``file`` positional; exit 0 on success, 1 on
classified file-level failures (one machine-readable JSON
``{"error_class": ..., "detail": ...}`` line on stderr), 2 on usage
errors.  The default output is the compact prompt text; ``--json`` emits
the full schema-validated description.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from catpart.describe.describe import DescribeError, describe, to_prompt


def main(argv: list[str] | None = None) -> int:
    """Entry point of the describer.  Returns the process exit code."""
    parser = argparse.ArgumentParser(
        prog="catpart-describe",
        description=(
            "Describe a CATIA V5 .CATPart/.CATProduct as one structured, "
            "honest document: file facts, units, bbox/area/volume, feature "
            "and parameter inventory, constraints, assembly instances with "
            "poses, face-group surface families with fit residuals, exact "
            "STEP status (with --exact) and the known unknowns of the format "
            "with byte fractions. Default output is compact prompt text; "
            "--json emits the full schema-validated description."
        ),
    )
    parser.add_argument("file", type=Path, help="path to a .CATPart/.CATProduct file")
    parser.add_argument(
        "--json",
        action="store_true",
        help="emit the full describe-v1 JSON document instead of the prompt text",
    )
    parser.add_argument(
        "--no-mesh",
        action="store_true",
        help="skip the tessellation/geometry sections (fast; bbox, area, volume "
        "and face groups stay null with a reason)",
    )
    parser.add_argument(
        "--exact",
        action="store_true",
        help="also attempt the exact STEP export and record valid/refusal (slow)",
    )
    parser.add_argument(
        "--max-tokens",
        type=int,
        default=1024,
        help="token budget of the default prompt text (default: 1024)",
    )
    args = parser.parse_args(argv)
    if args.max_tokens < 1:
        parser.error("--max-tokens must be a positive integer")
    try:
        description = describe(
            args.file, mesh=not args.no_mesh, exact=args.exact
        )
        if args.json:
            json.dump(description.to_dict(), sys.stdout, indent=2)
            sys.stdout.write("\n")
        else:
            sys.stdout.write(to_prompt(description, max_tokens=args.max_tokens))
    except DescribeError as exc:
        json.dump({"error_class": exc.error_class, "detail": exc.detail}, sys.stderr)
        sys.stderr.write("\n")
        return 1
    return 0
