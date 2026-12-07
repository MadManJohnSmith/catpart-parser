#!/usr/bin/env python3
"""Per-layer coverage table of the format dictionary.

Reads ``docs/format/dictionary.json`` and writes
``docs/evidence/data/dictionary-coverage.csv``: one row per semantic layer
with the entry count, the confidence counts and the decoded share
(``confirmed / entries``), plus a total row. The rendered
``docs/format/DICTIONARY.md`` table is generated from the same rows, so its
numbers always match the CSV.

The decoded share is an entry-count measure of how much of a layer's known
meaning is confirmed, not a byte-coverage measure.

Stdlib-only, read-only on the dictionary, deterministic; run with
``python3 -I``.

    python3 -I scripts/triage/dictionary_coverage.py           # write the CSV
    python3 -I scripts/triage/dictionary_coverage.py --check   # fail if stale
"""

from __future__ import annotations

import argparse
import csv
import io
import json
from pathlib import Path

DICTIONARY = Path("docs/format/dictionary.json")
OUTPUT = Path("docs/evidence/data/dictionary-coverage.csv")

LAYER_ORDER = [
    "container",
    "metadata",
    "assembly-structure",
    "feature-history/spec-tree",
    "parameters",
    "exact-geometry",
    "tessellation",
    "display/attributes",
    "unknown",
]

CONFIDENCE_ORDER = ["confirmed", "candidate", "inference", "negative", "unknown"]

FIELDS = ["layer", "entries", *CONFIDENCE_ORDER, "decoded_share"]


def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def coverage_rows(data: dict) -> list[dict[str, str]]:
    """One row per non-empty layer plus the total, in fixed order."""
    rows: list[dict[str, str]] = []
    for layer in LAYER_ORDER:
        layer_entries = [
            entry for entry in data["entries"] if entry["semantic_layer"] == layer
        ]
        if not layer_entries:
            continue
        counts = {name: 0 for name in CONFIDENCE_ORDER}
        for entry in layer_entries:
            counts[entry["confidence"]] += 1
        rows.append(
            {
                "layer": layer,
                "entries": str(len(layer_entries)),
                **{name: str(counts[name]) for name in CONFIDENCE_ORDER},
                "decoded_share": f"{counts['confirmed']}/{len(layer_entries)}",
            }
        )
    total = len(data["entries"])
    total_counts = {name: 0 for name in CONFIDENCE_ORDER}
    for entry in data["entries"]:
        total_counts[entry["confidence"]] += 1
    rows.append(
        {
            "layer": "total",
            "entries": str(total),
            **{name: str(total_counts[name]) for name in CONFIDENCE_ORDER},
            "decoded_share": f"{total_counts['confirmed']}/{total}",
        }
    )
    return rows


def render_csv(rows: list[dict[str, str]]) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue()


def markdown_table(rows: list[dict[str, str]]) -> str:
    """The DICTIONARY.md table for the same rows (total row bolded)."""
    header = ["Layer", "Entries", *CONFIDENCE_ORDER, "Decoded share"]
    lines = [
        "| " + " | ".join(header) + " |",
        "|" + "|".join("---" for _ in header) + "|",
    ]
    for row in rows:
        cells = [
            row["layer"],
            row["entries"],
            *(row[name] for name in CONFIDENCE_ORDER),
            row["decoded_share"],
        ]
        if row["layer"] == "total":
            cells = [f"**{cell}**" for cell in cells]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--root",
        type=Path,
        default=repo_root(),
        help="repository root (default: the checkout this script lives in)",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="do not write; exit 1 if the committed CSV is stale",
    )
    args = parser.parse_args(argv)

    data = json.loads((args.root / DICTIONARY).read_text(encoding="utf-8"))
    text = render_csv(coverage_rows(data))
    output = args.root / OUTPUT
    if args.check:
        committed = (
            output.read_text(encoding="utf-8") if output.is_file() else ""
        )
        if committed != text:
            print(f"stale: {OUTPUT} does not reproduce from {DICTIONARY}")
            return 1
        print(f"ok: {OUTPUT} reproduces")
        return 0
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(text, encoding="utf-8")
    print(f"wrote {OUTPUT} ({len(text.splitlines()) - 1} rows)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
