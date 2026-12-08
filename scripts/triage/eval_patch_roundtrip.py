#!/usr/bin/env python3
"""Corpus round-trip benchmark for the in-place byte patch primitive (dyn-70).

Read-only over the corpus.  It selects deterministically from the **dev**
split only (sorted by sha256), patches each document strictly in memory with
:func:`catpart.patch.apply_patches`, and re-parses the result -- never
touching a corpus binary.

- 20 dev parts carrying ``fe`` inline ``e6`` parameters;
- 10 dev products carrying ``8d81`` and/or 129-byte transform records.

The dev split is enforced structurally: every manifest row is read, the
held-out local paths/sha256 (corpus manifest, held-out-v2 manifest and the
revision manifest) are collected first, and any selected path or sha that
appears among them aborts the run.

Runtime output (JSON, CSV and log) goes ONLY to
``~/.local/state/catpart-parser/coding-plan/runs/dyn-70/``.

Run under the memory bound::

    ulimit -Sv 8000000
    .venv/bin/python -I scripts/triage/eval_patch_roundtrip.py
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from catpart import patch  # noqa: E402

MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
HELDOUT_MANIFEST = ROOT / "manifests" / "heldout-v2-manifest.csv"
REVISION_MANIFEST = ROOT / "manifests" / "revision-manifest.csv"
DEFAULT_CORPUS = Path("/home/alan/dev/catpart-corpus")
DEFAULT_OUT = (
    Path.home() / ".local/state/catpart-parser/coding-plan/runs/dyn-70"
)

JSON_NAME = "dyn-70-patch-roundtrip.json"
CSV_NAME = "dyn-70-patch-roundtrip.csv"
LOG_NAME = "dyn-70-patch-roundtrip.log"

CSV_HEADER = [
    "local_path",
    "sha256",
    "split",
    "kind",
    "slot_kind",
    "slot_id",
    "batch",
    "edits",
    "status",
    "changed_bytes",
    "layers",
    "reason",
]

Z = math.sqrt(0.5)
ROTATION_Z_1DEG = (
    1.0, 0.0, 0.0,
    0.0, Z, -Z,
    0.0, Z, Z,
)


def _rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _heldout(manifests: list[Path]) -> tuple[set[str], set[str]]:
    """Every non-dev local path and sha256 across the manifests."""
    paths: set[str] = set()
    shas: set[str] = set()
    for manifest in manifests:
        for row in _rows(manifest):
            split = row.get("split", "")
            if split in ("", "dev"):
                continue
            if row.get("local_path"):
                paths.add(row["local_path"])
            if row.get("sha256"):
                shas.add(row["sha256"])
    return paths, shas


def _dev_rows(manifest: Path, corpus_root: Path) -> list[tuple[dict[str, str], Path]]:
    heldout_paths, heldout_shas = _heldout(
        [manifest, HELDOUT_MANIFEST, REVISION_MANIFEST]
    )
    selected: list[tuple[dict[str, str], Path]] = []
    for row in _rows(manifest):
        if row.get("split") != "dev":
            continue
        local_path = row["local_path"]
        sha = row["sha256"]
        if local_path in heldout_paths or sha in heldout_shas:
            raise SystemExit(
                f"refusing held-out path {local_path!r} ({sha[:16]}): the dev split "
                "must never be widened"
            )
        path = corpus_root / local_path
        if not path.exists():
            continue
        selected.append((row, path))
    selected.sort(key=lambda item: (item[0]["sha256"], item[0]["local_path"]))
    return selected


def _parameter_edit(slot: patch.EditableSlot):
    value = slot.current_value
    new = value * 1.5 if abs(value) < 1e6 else value / 1.5
    if not (1e-9 < abs(new) < 1e7):
        return None
    return patch.PatchEdit(slot.slot_id, new)


def _rotation_edit(rotation) -> tuple[float, ...]:
    """``Rz(1 deg) @ R``: a proper rotation composed with a small rotation."""
    angle = math.radians(1.0)
    cos, sin = math.cos(angle), math.sin(angle)
    z = ((cos, -sin, 0.0), (sin, cos, 0.0), (0.0, 0.0, 1.0))
    r = (rotation[0:3], rotation[3:6], rotation[6:9])
    return tuple(
        sum(z[i][k] * r[k][j] for k in range(3))
        for i in range(3)
        for j in range(3)
    )


def _transform_8d81_edit(slot: patch.EditableSlot):
    current = slot.current_value
    encoding = current["encoding"]
    translation = list(current["translation"])
    changed = False
    for index, tag in enumerate(encoding[9:]):
        if tag == 0xE6:
            translation[index] += 1.0
            changed = True
    rotation = current["rotation"]
    if not changed and all(tag == 0xE6 for tag in encoding[:9]):
        rotation = _rotation_edit(rotation)
        changed = True
    if not changed:
        return None
    return patch.PatchEdit(
        slot.slot_id, {"rotation": rotation, "translation": tuple(translation)}
    )


def _transform_129b_edit(slot: patch.EditableSlot):
    current = slot.current_value
    translation = tuple(value + 1.0 for value in current["translation"])
    return patch.PatchEdit(
        slot.slot_id,
        {
            "translation": translation,
            "row_a": current["row_a"],
            "row_b": current["row_b"],
        },
    )


def _edit_for(slot: patch.EditableSlot):
    if slot.kind == patch.KIND_PARAMETER_F64:
        return _parameter_edit(slot)
    if slot.kind == patch.KIND_TRANSFORM_8D81:
        return _transform_8d81_edit(slot)
    if slot.kind == patch.KIND_TRANSFORM_129B:
        return _transform_129b_edit(slot)
    return None


def _run_batch(data: bytes, edits: list[patch.PatchEdit]) -> dict:
    """Apply one batch and independently re-check the round trip."""
    try:
        result = patch.apply_patches(data, edits)
    except patch.PatchError as error:
        return {"status": "failed", "reason": str(error), "changed_bytes": 0, "layers": {}}
    if len(result.data) != len(data):
        return {
            "status": "failed",
            "reason": f"length {len(data)} -> {len(result.data)}",
            "changed_bytes": 0,
            "layers": {},
        }
    after = {slot.slot_id: slot for slot in patch.list_editable_slots(result.data)}
    requested = {edit.slot_id: edit.value for edit in edits}
    for slot_id, value in requested.items():
        if slot_id not in after:
            return {
                "status": "failed",
                "reason": f"slot {slot_id} disappeared",
                "changed_bytes": result.changed_bytes,
                "layers": result.attribution.get("by_layer", {}),
            }
        decoded = after[slot_id].current_value
        expected = value
        if isinstance(value, dict) and "rotation" in value:
            expected = dict(value)
            expected.setdefault(
                "encoding", after[slot_id].current_value.get("encoding")
            )
        if decoded != expected:
            return {
                "status": "failed",
                "reason": f"slot {slot_id} decodes {decoded!r}, requested {expected!r}",
                "changed_bytes": result.changed_bytes,
                "layers": result.attribution.get("by_layer", {}),
            }
    changed = sum(1 for a, b in zip(data, result.data) if a != b)
    if changed != result.changed_bytes:
        return {
            "status": "failed",
            "reason": f"changed byte count {result.changed_bytes} != {changed}",
            "changed_bytes": result.changed_bytes,
            "layers": result.attribution.get("by_layer", {}),
        }
    return {
        "status": "passed",
        "reason": "",
        "changed_bytes": result.changed_bytes,
        "layers": result.attribution.get("by_layer", {}),
    }


def _benchmark_document(row: dict[str, str], path: Path, rows: list[dict]) -> dict:
    data = path.read_bytes()  # read-only: the corpus file is never written
    slots = patch.list_editable_slots(data)
    by_kind: dict[str, list[patch.EditableSlot]] = {}
    for slot in slots:
        by_kind.setdefault(slot.kind, []).append(slot)

    batches: list[tuple[str, list[patch.PatchEdit]]] = []
    for kind, kind_slots in by_kind.items():
        for slot in kind_slots[:1]:
            edit = _edit_for(slot)
            if edit is not None:
                batches.append((kind, [edit]))
    candidates: list[patch.PatchEdit] = []
    for slot in slots:
        edit = _edit_for(slot)
        if edit is not None:
            candidates.append(edit)
        if len(candidates) == 3:
            break
    if len(candidates) >= 2:
        batches.append(("multi", candidates))

    attempts = passed = 0
    for batch_name, edits in batches:
        attempts += 1
        outcome = _run_batch(data, edits)
        if outcome["status"] == "passed":
            passed += 1
        rows.append(
            {
                "local_path": row["local_path"],
                "sha256": row["sha256"],
                "split": row["split"],
                "kind": row["kind"],
                "slot_kind": batch_name,
                "slot_id": ";".join(edit.slot_id for edit in edits),
                "batch": len(edits),
                "edits": len(edits),
                "status": outcome["status"],
                "changed_bytes": outcome["changed_bytes"],
                "layers": ";".join(sorted(outcome["layers"])),
                "reason": outcome["reason"],
            }
        )
    return {
        "local_path": row["local_path"],
        "sha256": row["sha256"],
        "kind": row["kind"],
        "size_bytes": len(data),
        "slots": {
            kind: len(kind_slots) for kind, kind_slots in sorted(by_kind.items())
        },
        "attempts": attempts,
        "passed": passed,
    }


def _select(
    dev: list[tuple[dict[str, str], Path]],
    kinds: tuple[str, ...],
    count: int,
    *,
    require: str | None = None,
) -> list[tuple[dict[str, str], Path]]:
    chosen: list[tuple[dict[str, str], Path]] = []
    for row, path in dev:
        if row["kind"] not in kinds:
            continue
        data = path.read_bytes()
        slots = patch.list_editable_slots(data)
        if require is not None and not any(slot.kind == require for slot in slots):
            continue
        if not slots:
            continue
        chosen.append((row, path))
        if len(chosen) == count:
            break
    return chosen


def _select_products(
    dev: list[tuple[dict[str, str], Path]], count: int
) -> list[tuple[dict[str, str], Path]]:
    """Deterministic mix: half with 8d81, half with 129b, then fill."""
    eligible: list[tuple[dict[str, str], Path, set[str]]] = []
    for row, path in dev:
        if row["kind"] != "product":
            continue
        kinds = {slot.kind for slot in patch.list_editable_slots(path.read_bytes())}
        transform = kinds & {patch.KIND_TRANSFORM_8D81, patch.KIND_TRANSFORM_129B}
        if transform:
            eligible.append((row, path, transform))
    chosen: list[tuple[dict[str, str], Path]] = []
    used: set[str] = set()
    for kind in (patch.KIND_TRANSFORM_8D81, patch.KIND_TRANSFORM_129B):
        taken = 0
        for row, path, kinds in eligible:
            if row["sha256"] in used or kind not in kinds:
                continue
            chosen.append((row, path))
            used.add(row["sha256"])
            taken += 1
            if taken == count // 2:
                break
    for row, path, _kinds in eligible:
        if len(chosen) == count:
            break
        if row["sha256"] in used:
            continue
        chosen.append((row, path))
        used.add(row["sha256"])
    return chosen


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=MANIFEST)
    parser.add_argument("--corpus-root", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--parts", type=int, default=20)
    parser.add_argument("--products", type=int, default=10)
    args = parser.parse_args(argv)

    dev = _dev_rows(args.manifest, args.corpus_root)
    parts = _select(dev, ("part",), args.parts, require=patch.KIND_PARAMETER_F64)
    products = _select_products(dev, args.products)
    documents = parts + products

    rows: list[dict] = []
    per_document = [_benchmark_document(row, path, rows) for row, path in documents]

    attempts = sum(document["attempts"] for document in per_document)
    passed = sum(document["passed"] for document in per_document)
    slot_totals: dict[str, int] = {}
    for document in per_document:
        for kind, count in document["slots"].items():
            slot_totals[kind] = slot_totals.get(kind, 0) + count
    per_kind: dict[str, dict[str, int]] = {}
    for row in rows:
        entry = per_kind.setdefault(row["slot_kind"], {"attempts": 0, "passed": 0})
        entry["attempts"] += 1
        entry["passed"] += 1 if row["status"] == "passed" else 0

    summary = {
        "manifest": str(args.manifest),
        "corpus_root": str(args.corpus_root),
        "dev_rows": len(dev),
        "parts_selected": len(parts),
        "products_selected": len(products),
        "documents": len(documents),
        "slot_totals": dict(sorted(slot_totals.items())),
        "attempts": attempts,
        "passed": passed,
        "failed": attempts - passed,
        "pass_rate": (passed / attempts) if attempts else 0.0,
        "per_batch_kind": per_kind,
        "all_invariants_hold": attempts > 0 and passed == attempts,
    }
    complete = len(parts) == args.parts and len(products) == args.products

    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / JSON_NAME).write_text(
        json.dumps(
            {"schema_version": 1, "summary": summary, "documents": per_document},
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    with (args.out_dir / CSV_NAME).open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_HEADER)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
    lines = [
        "dyn-70 in-place byte patch round-trip benchmark (dev split, read-only)",
        f"documents: {len(documents)} ({len(parts)} parts + {len(products)} products)",
        f"slots: {json.dumps(summary['slot_totals'], sort_keys=True)}",
        f"batches: {attempts} attempted, {passed} passed, {attempts - passed} failed",
        f"pass rate: {summary['pass_rate']:.4f}",
        f"per batch kind: {json.dumps(per_kind, sort_keys=True)}",
        f"all invariants hold: {summary['all_invariants_hold']}",
        f"selection complete: {complete}",
        f"outputs: {args.out_dir / JSON_NAME}, {args.out_dir / CSV_NAME}",
    ]
    (args.out_dir / LOG_NAME).write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0 if summary["all_invariants_hold"] and complete else 1


if __name__ == "__main__":
    raise SystemExit(main())
