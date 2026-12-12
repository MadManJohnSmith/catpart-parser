"""dyn-131 phase 2a: diagnose the one negative-volume residue part (P2-3).

The diagnosis is deliberately read-only and lightweight: it opens one
already-emitted STEP plus the mesh it came from, and records which solid
is negative, its shell orientation, whether a void/nested-shell repair
applies, and whether reversing the sign alone could pass Rule 3.

The committed output is
``docs/evidence/data/dyn-131-phase2a-negative-volume.csv`` (long form:
one scalar per row).  ``--check`` validates the committed arithmetic in
CI without OCP; with ``--step``/``--mesh-json`` it also recomputes and
compares every row.

Reproduction (the emitter is the production black box, never modified)::

    PYTHONPATH=src:scripts/triage .venv/bin/python - <<'PY'
    from pathlib import Path
    from exact_step_emitter import emit_exact_step
    part = Path("/home/alan/dev/catpart-corpus/corpus/.../part.CATPart")
    export, vertices, triangles = emit_exact_step(part)
    Path("/tmp/part.stp").write_text(export.step_text, encoding="utf-8")
    Path("/tmp/part-mesh.json").write_text(
        __import__("json").dumps({"vertices": vertices, "triangles": triangles}),
        encoding="utf-8",
    )
    PY

    ~/.local/share/catpart-occ/bin/python \
      scripts/triage/diag_dyn131_negative_volume.py \
      --step /tmp/part.stp --mesh-json /tmp/part-mesh.json \
      --check docs/evidence/data/dyn-131-phase2a-negative-volume.csv
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
import sys
from pathlib import Path
from typing import Any

PART_ID = "75756ce67e471aae0e02a8a640feaa8a73b709bb431a8fffd10fe468a10826b1"
REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CSV = REPO_ROOT / "docs/evidence/data/dyn-131-phase2a-negative-volume.csv"
COLUMNS = ("part_id", "scope", "metric", "value", "unit", "definition")
ROGUE_EXTENT_MM = 10.0


def _signed_mesh_volume_mm3(vertices: list[list[float]], triangles: list[list[int]]) -> float:
    """Signed divergence-theorem mesh volume (same convention as cp-00)."""
    signed = 0.0
    for triangle in triangles:
        a, b, c = (vertices[int(index)] for index in triangle)
        signed += (
            a[0] * (b[1] * c[2] - b[2] * c[1])
            - a[1] * (b[0] * c[2] - b[2] * c[0])
            + a[2] * (b[0] * c[1] - b[1] * c[0])
        )
    return signed / 6.0


def _bbox_of_points(vertices: list[list[float]]) -> tuple[float, float, float, float, float, float]:
    xs = [float(point[0]) for point in vertices]
    ys = [float(point[1]) for point in vertices]
    zs = [float(point[2]) for point in vertices]
    return min(xs), min(ys), min(zs), max(xs), max(ys), max(zs)


def _orientation_name(shape: Any) -> str:
    return str(shape.Orientation()).rsplit(".", 1)[-1]


def _bbox(shape: Any) -> tuple[float, float, float, float, float, float]:
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib

    box = Bnd_Box()
    BRepBndLib.Add_s(shape, box)
    low, high = box.CornerMin(), box.CornerMax()
    return low.X(), low.Y(), low.Z(), high.X(), high.Y(), high.Z()


def _faces(shape: Any) -> list[Any]:
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer

    faces = []
    explorer = TopExp_Explorer(shape, TopAbs_FACE)
    while explorer.More():
        faces.append(explorer.Current())
        explorer.Next()
    return faces


def _count(shape: Any, kind: Any) -> int:
    from OCP.TopExp import TopExp_Explorer

    total = 0
    explorer = TopExp_Explorer(shape, kind)
    while explorer.More():
        total += 1
        explorer.Next()
    return total


def _solid_facts(analyzer: Any, solid: Any, index: int) -> dict[str, Any]:
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    from OCP.TopAbs import TopAbs_SHELL
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(solid, props)
    reversed_props = GProp_GProps()
    BRepGProp.VolumeProperties_s(solid.Reversed(), reversed_props)
    shell_orientations = []
    shell_count = 0
    explorer = TopExp_Explorer(solid, TopAbs_SHELL)
    while explorer.More():
        shell = TopoDS.Shell(explorer.Current())
        shell_count += 1
        shell_orientations.append(_orientation_name(shell))
        explorer.Next()
    faces = _faces(solid)
    face_boxes = [_bbox(face) for face in faces]
    return {
        "index": index,
        "volume_mm3": props.Mass(),
        "reversed_volume_mm3": reversed_props.Mass(),
        "solid_orientation": _orientation_name(solid),
        "shell_orientation": "/".join(shell_orientations) or "none",
        "n_shells": shell_count,
        "n_faces": len(faces),
        "bbox": _bbox(solid),
        "faces_extent_gt_10mm": sum(
            1 for box in face_boxes if max(abs(value) for value in box) > ROGUE_EXTENT_MM
        ),
        "is_valid": bool(analyzer.IsValid(solid)),
    }


def _occt_facts(step: Path, vertices: list[list[float]], triangles: list[list[int]]) -> dict[str, Any]:
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPControl import STEPControl_Reader
    from OCP.TopAbs import TopAbs_FACE, TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    raw = step.read_bytes()
    text = raw.decode("utf-8", errors="replace")
    reader = STEPControl_Reader()
    if reader.ReadFile(str(step)) != IFSelect_RetDone:
        raise RuntimeError(f"STEPControl_Reader.ReadFile failed on {step}")
    if reader.TransferRoots() <= 0:
        raise RuntimeError("TransferRoots transferred no roots")
    shape = reader.OneShape()
    analyzer = BRepCheck_Analyzer(shape)

    solids = []
    explorer = TopExp_Explorer(shape, TopAbs_SOLID)
    while explorer.More():
        solids.append(TopoDS.Solid(explorer.Current()))
        explorer.Next()

    total_props = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, total_props)
    solid_rows = [
        _solid_facts(analyzer, solid, index)
        for index, solid in enumerate(solids)
    ]
    face_sets = [set(face.TShape() for face in _faces(solid)) for solid in solids]
    shared_faces = 0
    for left in range(len(face_sets)):
        for right in range(left + 1, len(face_sets)):
            shared_faces += len(face_sets[left] & face_sets[right])
    total_volume = total_props.Mass()
    solid_volume_sum = sum(row["volume_mm3"] for row in solid_rows)
    reversed_volume_sum = sum(row["reversed_volume_mm3"] for row in solid_rows)
    return {
        "step_sha256": hashlib.sha256(raw).hexdigest(),
        "step_bytes": len(raw),
        "n_solids": len(solids),
        "n_shells": sum(row["n_shells"] for row in solid_rows),
        "n_faces_step": len(re.findall(r"#\d+\s*=\s*ADVANCED_FACE\s*\(", text)),
        "n_faces_occt": _count(shape, TopAbs_FACE),
        "is_valid": bool(analyzer.IsValid()),
        "total_volume_mm3": total_volume,
        "per_solid_negative_count": sum(1 for row in solid_rows if row["volume_mm3"] < 0.0),
        "has_voids": bool(re.search(r"#\d+\s*=\s*BREP_WITH_VOIDS\s*\(", text)),
        "shared_faces": shared_faces,
        "faces_extent_gt_10mm": sum(
            1
            for solid in solids
            for face in _faces(solid)
            if max(abs(value) for value in _bbox(face)) > ROGUE_EXTENT_MM
        ),
        "mesh_volume_mm3": _signed_mesh_volume_mm3(vertices, triangles),
        "mesh_bbox": _bbox_of_points(vertices),
        "step_bbox": _bbox(shape),
        "solid_volume_sum_mm3": solid_volume_sum,
        "reversed_solid_volume_sum_mm3": reversed_volume_sum,
        "total_minus_solid_sum_mm3": total_volume - solid_volume_sum,
        "solid_rows": solid_rows,
    }


def _format(value: Any) -> str:
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, float):
        return repr(value)
    return str(value)


def _rows(facts: dict[str, Any]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []

    def add(scope: str, metric: str, value: Any, unit: str, definition: str) -> None:
        rows.append(
            {
                "part_id": PART_ID,
                "scope": scope,
                "metric": metric,
                "value": _format(value),
                "unit": unit,
                "definition": definition,
            }
        )

    add("summary", "step_sha256", facts["step_sha256"], "sha256", "SHA-256 of the emitted STEP bytes")
    add("summary", "step_bytes", facts["step_bytes"], "bytes", "emitted STEP size")
    add("summary", "n_solids", facts["n_solids"], "count", "TopAbs_SOLID count read by OCCT")
    add("summary", "n_shells", facts["n_shells"], "count", "TopAbs_SHELL count read by OCCT")
    add("summary", "n_faces_step", facts["n_faces_step"], "count", "ADVANCED_FACE records in the STEP text")
    add("summary", "n_faces_occt", facts["n_faces_occt"], "count", "TopAbs_FACE occurrences read by OCCT")
    add("summary", "is_valid", facts["is_valid"], "bool", "BRepCheck_Analyzer.IsValid() on the whole shape")
    add("summary", "total_volume_mm3", facts["total_volume_mm3"], "mm3", "BRepGProp signed volume of the whole shape")
    add("summary", "solid_volume_sum_mm3", facts["solid_volume_sum_mm3"], "mm3", "sum of the per-solid BRepGProp volumes")
    add("summary", "reversed_solid_volume_sum_mm3", facts["reversed_solid_volume_sum_mm3"], "mm3", "sum of each solid's volume after Reversed()")
    add("summary", "total_minus_solid_sum_mm3", facts["total_minus_solid_sum_mm3"], "mm3", "whole-shape BRepGProp total minus the per-solid sum")
    add("summary", "per_solid_negative_count", facts["per_solid_negative_count"], "count", "solids whose BRepGProp volume is negative")
    add("summary", "has_voids", facts["has_voids"], "bool", "STEP contains BREP_WITH_VOIDS")
    add("summary", "shared_faces", facts["shared_faces"], "count", "TopAbs_FACE TShape shared between distinct solids")
    add("summary", "faces_extent_gt_10mm", facts["faces_extent_gt_10mm"], "count", "faces with any |bbox coordinate| > 10 mm")
    add("summary", "mesh_volume_mm3", facts["mesh_volume_mm3"], "mm3", "signed divergence-theorem volume of the input mesh")
    names = ("xmin", "ymin", "zmin", "xmax", "ymax", "zmax")
    for name, value in zip(names, facts["mesh_bbox"]):
        add("summary", f"mesh_bbox_{name}", value, "mm", "input mesh bounding box")
    for name, value in zip(names, facts["step_bbox"]):
        add("summary", f"step_bbox_{name}", value, "mm", "OCCT bounding box of the emitted STEP shape")
    for solid in facts["solid_rows"]:
        scope = f"solid-{solid['index']}"
        add(scope, "volume_mm3", solid["volume_mm3"], "mm3", "BRepGProp signed volume of this solid")
        add(scope, "reversed_volume_mm3", solid["reversed_volume_mm3"], "mm3", "same solid after Reversed()")
        add(scope, "solid_orientation", solid["solid_orientation"], "TopAbs", "TopoDS_Solid orientation")
        add(scope, "shell_orientation", solid["shell_orientation"], "TopAbs", "shell orientation(s) inside the solid")
        add(scope, "n_shells", solid["n_shells"], "count", "shells inside this solid")
        add(scope, "n_faces", solid["n_faces"], "count", "TopAbs_FACE occurrences inside this solid")
        for name, value in zip(names, solid["bbox"]):
            add(scope, f"bbox_{name}", value, "mm", "solid bounding box")
        add(scope, "faces_extent_gt_10mm", solid["faces_extent_gt_10mm"], "count", "faces with any |bbox coordinate| > 10 mm")
        add(scope, "is_valid", solid["is_valid"], "bool", "BRepCheck_Analyzer.IsValid(solid)")
    return rows


def _write_csv(path: Path, rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if tuple(reader.fieldnames or ()) != COLUMNS:
            raise ValueError(f"{path}: unexpected columns {reader.fieldnames!r}")
        return list(reader)


def _values(rows: list[dict[str, str]]) -> dict[tuple[str, str], str]:
    return {(row["scope"], row["metric"]): row["value"] for row in rows}


def _number(values: dict[tuple[str, str], str], scope: str, metric: str) -> float:
    return float(values[(scope, metric)])


def _check_rows(rows: list[dict[str, str]]) -> None:
    values = _values(rows)
    mesh_volume = _number(values, "summary", "mesh_volume_mm3")
    total_volume = _number(values, "summary", "total_volume_mm3")
    solid_sum = _number(values, "summary", "solid_volume_sum_mm3")
    reversed_sum = _number(values, "summary", "reversed_solid_volume_sum_mm3")
    total_minus_sum = _number(values, "summary", "total_minus_solid_sum_mm3")
    if mesh_volume <= 0.0:
        raise ValueError("input mesh volume is not positive")
    if total_volume >= 0.0:
        raise ValueError("OCCT total volume is not negative")
    if solid_sum >= 0.0:
        raise ValueError("per-solid volume sum is not negative")
    if int(values[("summary", "n_solids")]) != 2:
        raise ValueError("diagnosis expects exactly two solids")
    if values[("summary", "has_voids")] != "0":
        raise ValueError("unexpected BREP_WITH_VOIDS structure")
    if values[("summary", "shared_faces")] != "0":
        raise ValueError("solids unexpectedly share faces")
    if values[("summary", "is_valid")] != "0":
        raise ValueError("shape unexpectedly validates")
    solid_volumes = []
    for index in (0, 1):
        scope = f"solid-{index}"
        volume = _number(values, scope, "volume_mm3")
        reversed_volume = _number(values, scope, "reversed_volume_mm3")
        if volume >= 0.0:
            raise ValueError(f"{scope} is not negative")
        if abs(reversed_volume + volume) > 1e-9:
            raise ValueError(f"{scope} reversed volume is not the negated volume")
        solid_volumes.append(volume)
    if abs(sum(solid_volumes) - solid_sum) > 1e-9:
        raise ValueError("per-solid volumes do not sum to the recorded sum")
    if abs(-solid_sum - reversed_sum) > 1e-9:
        raise ValueError("reversed sum is not the negated per-solid sum")
    if abs((total_volume - solid_sum) - total_minus_sum) > 1e-9:
        raise ValueError("total-minus-sum metric is inconsistent")
    if abs(total_minus_sum) < 1e-6:
        raise ValueError("whole-shape total unexpectedly equals the per-solid sum")
    if abs(reversed_sum - mesh_volume) / mesh_volume < 0.5:
        raise ValueError("sign-only reversal unexpectedly matches the mesh volume")
    if int(values[("summary", "faces_extent_gt_10mm")]) < 1:
        raise ValueError("no rogue face extent recorded")


def _compare_rows(committed: list[dict[str, str]], current: list[dict[str, str]]) -> None:
    expected = _values(committed)
    actual = _values(current)
    if set(expected) != set(actual):
        raise ValueError("committed CSV and recomputed metrics differ in key set")
    for key in sorted(expected):
        left, right = expected[key], actual[key]
        try:
            same = math.isclose(float(left), float(right), rel_tol=1e-12, abs_tol=1e-12)
        except ValueError:
            same = left == right
        if not same:
            raise ValueError(f"committed {key} = {left!r}, recomputed {right!r}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--step", type=Path, help="emitted STEP to analyze")
    parser.add_argument("--mesh-json", type=Path, help="JSON with vertices/triangles")
    parser.add_argument("--out-csv", type=Path, help="write the long-form CSV here")
    parser.add_argument(
        "--check",
        type=Path,
        nargs="?",
        const=DEFAULT_CSV,
        help="validate the committed CSV (and recompute when --step/--mesh-json are given)",
    )
    args = parser.parse_args(argv)

    if args.check is not None:
        committed = _read_csv(args.check)
        _check_rows(committed)
        if args.step is not None and args.mesh_json is not None:
            mesh = json.loads(args.mesh_json.read_text(encoding="utf-8"))
            current = _rows(
                _occt_facts(args.step, mesh["vertices"], mesh["triangles"])
            )
            _check_rows(current)
            _compare_rows(committed, current)
        print("dyn-131 phase2a negative volume: OK (1 part / 2 solids)")
        return 0

    if args.step is None or args.mesh_json is None:
        parser.error("--step and --mesh-json are required unless --check is used")
    mesh = json.loads(args.mesh_json.read_text(encoding="utf-8"))
    rows = _rows(_occt_facts(args.step, mesh["vertices"], mesh["triangles"]))
    _check_rows(rows)
    if args.out_csv is not None:
        _write_csv(args.out_csv, rows)
        print(f"wrote {len(rows)} rows to {args.out_csv}")
    else:
        writer = csv.DictWriter(sys.stdout, fieldnames=COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
