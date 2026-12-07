#!/usr/bin/env python3
"""Render docs/format/DICTIONARY.md from docs/format/dictionary.json.

The generated page is the human-readable view of the format dictionary:
one table per semantic layer plus a coverage-by-layer summary that shows
how much of the AI-relevant meaning is decoded and lists the gaps.

The summary is derived only from the dictionary entries themselves (their
``semantic_layer`` and ``confidence``), so it can never claim more than
the entries do: it is an entry-count measure, not a byte-coverage
measure.

Stdlib-only, deterministic; run with ``python3 -I``.

    python3 -I scripts/triage/render_format_dictionary.py
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

DICTIONARY = Path("docs/format/dictionary.json")
OUTPUT = Path("docs/format/DICTIONARY.md")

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


def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def render(data: dict) -> str:
    entries = data["entries"]
    by_layer: dict[str, list[dict]] = {layer: [] for layer in LAYER_ORDER}
    for entry in entries:
        by_layer.setdefault(entry["semantic_layer"], []).append(entry)
    for layer_entries in by_layer.values():
        layer_entries.sort(key=lambda entry: entry["id"])

    lines: list[str] = []
    lines.append("# CATIA V5 format dictionary")
    lines.append("")
    lines.append(
        "Generated from [`dictionary.json`](dictionary.json) by "
        "`scripts/triage/render_format_dictionary.py` — do not edit by hand."
    )
    lines.append("")
    lines.append(
        "One entry per known structure or field of the `.CATPart`/`.CATProduct` "
        "byte format, grouped by semantic layer. Every entry traces to a committed "
        "evidence note, format document or decoder; `confirmed` means the evidence "
        "notes call it established, `candidate` is measured below the bar, "
        "`negative`/`unknown` are the known gaps."
    )
    lines.append("")

    # ---- coverage by layer
    lines.append("## Coverage by layer")
    lines.append("")
    lines.append(
        "Entry counts per layer and confidence. The decoded share is "
        "`confirmed / entries` for that layer: an entry-count measure of how much "
        "of the layer's known meaning is confirmed, not a byte-coverage measure."
    )
    lines.append("")
    header = ["Layer", "Entries", *CONFIDENCE_ORDER, "Decoded share"]
    lines.append("| " + " | ".join(header) + " |")
    lines.append("|" + "|".join("---" for _ in header) + "|")
    totals = {name: 0 for name in CONFIDENCE_ORDER}
    total_entries = 0
    for layer in LAYER_ORDER:
        layer_entries = by_layer.get(layer, [])
        if not layer_entries:
            continue
        counts = {name: 0 for name in CONFIDENCE_ORDER}
        for entry in layer_entries:
            counts[entry["confidence"]] += 1
        for name in CONFIDENCE_ORDER:
            totals[name] += counts[name]
        total_entries += len(layer_entries)
        share = f"{counts['confirmed']}/{len(layer_entries)}"
        row = [layer, str(len(layer_entries)), *(str(counts[n]) for n in CONFIDENCE_ORDER), share]
        lines.append("| " + " | ".join(row) + " |")
    total_share = f"{totals['confirmed']}/{total_entries}"
    total_row = ["**total**", f"**{total_entries}**", *(f"**{totals[n]}**" for n in CONFIDENCE_ORDER), f"**{total_share}**"]
    lines.append("| " + " | ".join(total_row) + " |")
    lines.append("")

    # ---- gaps
    gaps = [entry for entry in entries if entry["confidence"] in ("negative", "unknown")]
    lines.append("## Gaps")
    lines.append("")
    if gaps:
        for entry in sorted(gaps, key=lambda item: item["id"]):
            lines.append(
                f"- **{entry['id']}** ({entry['confidence']}, {entry['semantic_layer']}) "
                f"— {entry['meaning']}"
            )
    else:
        lines.append("_none recorded_")
    lines.append("")

    # ---- per layer tables
    for layer in LAYER_ORDER:
        layer_entries = by_layer.get(layer, [])
        if not layer_entries:
            continue
        lines.append(f"## {layer}")
        lines.append("")
        lines.append("| Entry | File kind | Confidence | Locator | Meaning |")
        lines.append("|---|---|---|---|---|")
        for entry in layer_entries:
            locator = entry["locator"]
            lines.append(
                "| "
                + " | ".join(
                    [
                        f"`{entry['id']}`",
                        entry["file_kind"],
                        entry["confidence"],
                        f"{locator['kind']}: {_cell(locator['detail'])}",
                        _cell(entry["meaning"]),
                    ]
                )
                + " |"
            )
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--root",
        type=Path,
        default=repo_root(),
        help="repository root (default: the checkout this script lives in)",
    )
    args = parser.parse_args(argv)
    data = json.loads((args.root / DICTIONARY).read_text(encoding="utf-8"))
    text = render(data)
    (args.root / OUTPUT).write_text(text, encoding="utf-8")
    print(f"wrote {OUTPUT} ({len(data['entries'])} entries, {len(text.splitlines())} lines)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
