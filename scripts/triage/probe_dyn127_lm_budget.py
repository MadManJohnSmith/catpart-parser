#!/usr/bin/env python3
"""dyn-127 negative: deeper LM budgets do not close the near misses.

The dyn-127 census classifies an unfitted group as ``near-miss`` when the
best production family lands within 3x the ``1e-3 mm`` acceptance gate.
The obvious next lever is a longer Levenberg-Marquardt schedule.  This
probe measures it on every in-solid ``near-miss`` group of the committed
census: the same family is fitted at an instrumented gate (so its own
residual is visible) under three budgets, and the residuals are compared.

A group whose residual is *identical* under the three budgets is a
geometric miss, not a convergence one; the ticket's stop rule then keeps
the family as a documented negative instead of spending a second
implementation attempt on it.

Modes::

    probe_dyn127_lm_budget.py --build --census-csv CENSUS.csv --out-csv OUT.csv
    probe_dyn127_lm_budget.py --check --out-csv OUT.csv
    probe_dyn127_lm_budget.py --selftest

Import discipline: module level is stdlib-only.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from pathlib import Path
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
DEFAULT_CENSUS_CSV = DATA / "dyn-127-unfitted-face-census.csv"
DEFAULT_PARTS_CSV = DATA / "dyn-125-dev-parts.csv"
DEFAULT_CORPUS_ROOT = Path("/home/alan/dev/catpart-corpus")
DEFAULT_OUT_CSV = DATA / "dyn-127-near-miss-lm-budget.csv"

#: Group classes probed here: the residual is just above the gate.
NEAR_MISS_CLASS = "near-miss"
#: Instrumented gate for the family fit (20x acceptance; no acceptance use).
PROBE_GATE_MM = 0.02
#: ``(iterations, retries)`` budgets, production first.
LM_BUDGETS = ((80, 12), (400, 40), (2000, 80))

COLUMNS = (
    "part_id",
    "face_id",
    "component_id",
    "family",
    "gate_mm",
    "max_80_12_mm",
    "max_400_40_mm",
    "max_2000_80_mm",
    "identical_80_400",
    "identical_400_2000",
)


def _fmt(value: float | None) -> str:
    if value is None or not math.isfinite(value):
        return ""
    return f"{value:.12g}"


def _read_jsonl_part(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8").strip())


def _family_surface(surface_fit, family: str, points, group, axes):
    if family == "plane":
        return surface_fit.fit_plane_group(points, group, tol_mm=PROBE_GATE_MM)
    if family == "cylinder":
        return surface_fit.fit_cylinder_group(
            points,
            group,
            neighbor_axes=axes,
            tol_mm=PROBE_GATE_MM,
            expand_neighbor_crosses=False,
        )
    if family == "cone":
        return surface_fit.fit_cone_group(
            points,
            group,
            neighbor_axes=axes,
            tol_mm=PROBE_GATE_MM,
            expand_neighbor_crosses=False,
            _cylinder=None,
        )
    if family == "sphere":
        return surface_fit.fit_sphere_group(
            points,
            group,
            tol_mm=PROBE_GATE_MM,
            _cylinder=None,
            _cone=None,
        )
    if family == "torus":
        return surface_fit.fit_torus_group(
            points,
            group,
            neighbor_axes=axes,
            tol_mm=PROBE_GATE_MM,
            expand_neighbor_crosses=False,
            _cylinder=None,
            _cone=None,
            _sphere=None,
        )
    if family == "revolution":
        return surface_fit.fit_revolution_group(
            points,
            group,
            neighbor_axes=axes,
            tol_mm=PROBE_GATE_MM,
            _plane=None,
            _cylinder=None,
            _cone=None,
            _sphere=None,
            _torus=None,
        )
    if family == "bspline":
        return surface_fit.fit_bspline_surface_group(
            points, group, tol_mm=PROBE_GATE_MM, _plane=None, _revolution=None
        )
    return None


class _PlaneGuardOpen:
    """Same instrument as the census: hide the cheaper-family guard."""

    def __init__(self, surface_fit) -> None:
        self._module = surface_fit
        self._original = None

    def __enter__(self):
        self._original = self._module._plane_geometry
        self._module._plane_geometry = lambda *_args, **_kwargs: None
        return self

    def __exit__(self, *_exc) -> None:
        self._module._plane_geometry = self._original


def _probe_part(part_id: str, local_path: str, targets: list[tuple[int, int, str]], corpus_root: Path) -> list[dict[str, str]]:
    import mmap

    from catpart.brep import surface_fit as sf
    from catpart.geometry.export import export_mesh_with_faces

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import exact_step_emitter as emitter

    with (corpus_root / local_path).open("rb") as handle:
        data = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
        try:
            _summary, vertices, triangles, groups = export_mesh_with_faces(data)
        finally:
            data.close()
    points, _flat, closed_groups, _closure = emitter._apply_shell_closure(
        vertices, triangles, groups, enabled=True, planar_caps=False
    )
    refined, fitted = sf.refine_face_groups(points, closed_groups, tol_mm=1e-3)
    adjacency = sf._group_adjacency(list(refined))
    side = [fitted.get((group.face_id, group.component_id)) for group in refined]
    by_key = {
        (int(group.face_id), int(group.component_id)): index
        for index, group in enumerate(refined)
        if isinstance(group.face_id, int) and isinstance(group.component_id, int)
    }
    rows: list[dict[str, str]] = []
    for face_id, component_id, family in targets:
        index = by_key.get((face_id, component_id))
        if index is None:
            rows.append(
                {
                    "part_id": part_id,
                    "face_id": str(face_id),
                    "component_id": str(component_id),
                    "family": family,
                    "gate_mm": _fmt(PROBE_GATE_MM),
                    "max_80_12_mm": "",
                    "max_400_40_mm": "",
                    "max_2000_80_mm": "",
                    "identical_80_400": "",
                    "identical_400_2000": "",
                }
            )
            continue
        group = refined[index]
        axes = sf._neighbor_axes(adjacency.get(index, set()), side)
        residuals: list[float | None] = []
        for iterations, retries in LM_BUDGETS:
            original_iterations = sf.LM_MAX_ITERATIONS
            original_retries = sf.LM_MAX_RETRIES
            sf.LM_MAX_ITERATIONS = iterations
            sf.LM_MAX_RETRIES = retries
            try:
                if family == "bspline":
                    surface = _family_surface(sf, family, points, group, axes)
                else:
                    with _PlaneGuardOpen(sf):
                        surface = _family_surface(sf, family, points, group, axes)
            finally:
                sf.LM_MAX_ITERATIONS = original_iterations
                sf.LM_MAX_RETRIES = original_retries
            residuals.append(None if surface is None else float(surface.max_mm))
        rows.append(
            {
                "part_id": part_id,
                "face_id": str(face_id),
                "component_id": str(component_id),
                "family": family,
                "gate_mm": _fmt(PROBE_GATE_MM),
                **{
                    f"max_{iterations}_{retries}_mm": _fmt(value)
                    for (iterations, retries), value in zip(LM_BUDGETS, residuals)
                },
                "identical_80_400": _identical(residuals[0], residuals[1]),
                "identical_400_2000": _identical(residuals[1], residuals[2]),
            }
        )
    return rows


def _identical(left: float | None, right: float | None) -> str:
    if left is None or right is None:
        return ""
    return "1" if left == right else "0"


def _identical_text(left: str, right: str) -> str:
    """The CSV form of :func:`_identical` for two ``%.12g`` cells."""

    if not left or not right:
        return ""
    return "1" if float(left) == float(right) else "0"


def _build(args: argparse.Namespace) -> int:
    census = list(csv.DictReader(args.census_csv.open(newline="", encoding="utf-8")))
    targets: dict[str, list[tuple[int, int, str]]] = {}
    bands: dict[str, str] = {}
    for row in census:
        if row["cls"] != NEAR_MISS_CLASS or row["in_solid"] != "1":
            continue
        family = row["best_family"]
        if not family:
            continue
        targets.setdefault(row["part_id"], []).append(
            (int(row["face_id"]), int(row["component_id"]), family)
        )
        bands[row["part_id"]] = row["local_path"]
    args.out_csv.parent.mkdir(parents=True, exist_ok=True)
    ordered = sorted(targets)
    if args.offset:
        ordered = ordered[args.offset :]
    if args.limit is not None:
        ordered = ordered[: args.limit]
    total = 0
    with args.out_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(COLUMNS), lineterminator="\n")
        writer.writeheader()
        for index, part_id in enumerate(ordered, start=1):
            rows = _probe_part(
                part_id, bands[part_id], targets[part_id], args.corpus_root
            )
            writer.writerows(rows)
            handle.flush()
            total += len(rows)
            print(
                f"[{index}/{len(ordered)}] {part_id[:12]} {len(rows)} groups",
                file=sys.stderr,
                flush=True,
            )
    print(f"wrote {total} rows to {args.out_csv}", file=sys.stderr)
    return 0


def _check(args: argparse.Namespace) -> int:
    errors: list[str] = []
    with args.out_csv.open(encoding="utf-8") as handle:
        if handle.readline().strip() != ",".join(COLUMNS):
            errors.append(f"{args.out_csv}: unexpected header width")
    rows = list(csv.DictReader(args.out_csv.open(newline="", encoding="utf-8")))
    for row in rows:
        for name in ("identical_80_400", "identical_400_2000"):
            if row[name] not in ("0", "1", ""):
                errors.append(f"{name} must be 0/1/empty")
        expected_80_400 = _identical_text(
            row["max_80_12_mm"], row["max_400_40_mm"]
        )
        expected_400_2000 = _identical_text(
            row["max_400_40_mm"], row["max_2000_80_mm"]
        )
        if row["identical_80_400"] != expected_80_400:
            errors.append(
                f"{row['part_id'][:12]} face {row['face_id']}: "
                "identical_80_400 does not recompute"
            )
        if row["identical_400_2000"] != expected_400_2000:
            errors.append(
                f"{row['part_id'][:12]} face {row['face_id']}: "
                "identical_400_2000 does not recompute"
            )
    if errors:
        for error in errors:
            print(f"check: FAIL - {error}", file=sys.stderr)
        return 1
    identical = sum(1 for row in rows if row["identical_80_400"] == "1" and row["identical_400_2000"] == "1")
    print(
        f"check: OK - {len(rows)} rows, {identical} with an identical residual "
        "under all three LM budgets",
        file=sys.stderr,
    )
    return 0


def _selftest() -> int:
    failures: list[str] = []
    if _identical(0.1, 0.1) != "1":
        failures.append("equal floats must compare identical")
    if _identical(0.1, 0.2) != "0":
        failures.append("different floats must compare different")
    if _identical(None, 0.1) != "":
        failures.append("missing residual must be blank")
    if failures:
        for failure in failures:
            print(f"selftest: FAIL - {failure}", file=sys.stderr)
        return 1
    print("selftest: OK", file=sys.stderr)
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="probe_dyn127_lm_budget",
        description="dyn-127 LM-budget negative probe",
    )
    parser.add_argument("--census-csv", type=Path, default=DEFAULT_CENSUS_CSV)
    parser.add_argument("--parts-csv", type=Path, default=DEFAULT_PARTS_CSV)
    parser.add_argument("--corpus-root", type=Path, default=DEFAULT_CORPUS_ROOT)
    parser.add_argument("--out-csv", type=Path, default=DEFAULT_OUT_CSV)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--build", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--selftest", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.selftest:
        return _selftest()
    if args.check:
        return _check(args)
    if args.build:
        return _build(args)
    _parser().print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
