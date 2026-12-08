#!/usr/bin/env python3
"""Controlled dev-only evaluation of the dyn-53 free-form fitter.

The dyn-31 diagnosis
(``docs/evidence/2026-12-07-none-faces-diagnosis.md``) left 194 ``dev``
parts carrying ``c_fillet_blend``, ``d_freeform`` or ``unexplained``
``none`` face groups.  This script re-decodes a deterministic stratified
sample of those parts, takes exactly the ``none`` groups recorded in the
dyn-31 runtime JSONL, and asks the prototype
:func:`catpart.brep.freeform_fit.analyze_freeform_group` whether it can
fit each one within the pre-registered tolerance.

Runtime contract (the caller owns the machine-level serialisation):

* ``dev`` split only; paths with held-out-v2 markers are refused;
* one JSONL row per face plus one per part, flushed per part;
* ``--part-timeout-s`` (SIGALRM) caps one part, ``--group-timeout-s`` is
  the per-group fail-closed budget handed to the fitter;
* ``--sample`` selects a deterministic stratified subset (default 30);
  ``--sample 0`` means the whole 194-part population;
* ``--resume`` skips parts already recorded as ``analyzed``.

The runtime JSONL and the raw corpus stay outside git under
``~/.local/state/catpart-parser/coding-plan/runs/dyn-53/``.  The two
committed CSVs are built deterministically from it::

    eval_freeform_fit.py --build --parts-jsonl RUN/freeform-fit.jsonl

The run itself is serialised with the shared corpus lock and the same
address-space cap as dyn-31::

    flock /tmp/catpart-corpus-run.lock bash -lc '
      ulimit -Sv 8000000
      export CARGO_BUILD_JOBS=2
      .venv/bin/python scripts/triage/eval_freeform_fit.py \
        --sample 30 --part-timeout-s 180 --group-timeout-s 8 --resume
    '

Modes::

    eval_freeform_fit.py [--sample N] [--resume]      # corpus run
    eval_freeform_fit.py --build --parts-jsonl RUN    # CSVs
    eval_freeform_fit.py --selftest                   # no corpus

Import discipline: the module level is stdlib-only; ``catpart`` and the
mesh exporter are imported lazily inside the analysis path so
``--selftest`` can run without a decoded corpus.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import signal
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, Iterator, Sequence

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
PER_PART_CSV = DATA / "none-faces-per-part.csv"
PARTS_CSV = DATA / "exact-step-wave4-dev-parts.csv"
DYN31_JSONL = (
    Path.home()
    / ".local"
    / "state"
    / "catpart-parser"
    / "coding-plan"
    / "runs"
    / "dyn-31"
    / "none-faces.jsonl"
)
DEFAULT_OUT_JSONL = (
    Path.home()
    / ".local"
    / "state"
    / "catpart-parser"
    / "coding-plan"
    / "runs"
    / "dyn-53"
    / "freeform-fit.jsonl"
)
DEFAULT_CORPUS_ROOT = Path("/home/alan/dev/catpart-corpus")
OUT_PARTS_CSV = DATA / "freeform-fit-parts.csv"
OUT_SUMMARY_CSV = DATA / "freeform-fit-summary.csv"

TOL_MM = 1e-3
TARGET_CLASSES = ("c_fillet_blend", "d_freeform", "unexplained")
ALL_CLASSES = (
    "a_over_merged",
    "b_sliver",
    "c_fillet_blend",
    "d_freeform",
    "e_tessellation",
    "f_fit_failure",
    "unexplained",
)
CLASS_DESCRIPTIONS = {
    "c_fillet_blend": (
        "developable with one curvature ~0 and the other non-zero and "
        "non-constant: variable-radius blend/fillet signature"
    ),
    "d_freeform": (
        "smooth single-region free-form patch with no analytic fit"
    ),
    "unexplained": "none of the dyn-31 explanations",
    "all": "all c_fillet_blend + d_freeform + unexplained face groups",
}
HELDOUT_V2_MARKERS = ("heldout-v2", "heldout_v2")
SAMPLE_SEED = 530053

PER_PART_HEADER = (
    "sha256",
    "ceiling_class",
    "classes",
    "n_none_faces",
    "n_target_faces",
    "n_fitted_all",
    "n_fitted_target",
    "class_counts",
    "class_fitted_counts",
    "class_fit_max_mm",
    "class_fit_rms_max_mm",
    "class_elapsed_s",
    "all_fitted",
    "target_fitted",
    "max_mm",
    "rms_mm",
    "elapsed_s",
    "status",
    "detail",
)
SUMMARY_HEADER = (
    "class",
    "description",
    "n_faces",
    "n_fitted",
    "fit_rate_pct",
    "n_parts",
    "parts_all_fitted",
    "max_mm_max",
    "rms_max",
    "elapsed_s",
)


# ---------------------------------------------------------------------------
# Small IO helpers (stdlib only)
# ---------------------------------------------------------------------------


def _guard_heldout(paths: Iterable[Path | str]) -> None:
    for path in paths:
        lowered = str(path).lower()
        if any(marker in lowered for marker in HELDOUT_V2_MARKERS):
            raise SystemExit(f"refusing held-out-v2 path: {path}")


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _write_csv(
    path: Path, header: Sequence[str], rows: Sequence[dict[str, str]]
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(header))
        writer.writeheader()
        writer.writerows(rows)


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def _int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _fmt(value: Any) -> str:
    if value is None:
        return ""
    number = float(value)
    if not math.isfinite(number):
        return ""
    return f"{number:.9g}"


def _encode_map(values: dict[str, Any]) -> str:
    return ";".join(
        f"{key}={_fmt(value) if isinstance(value, float) else value}"
        for key, value in sorted(values.items())
        if (not isinstance(value, float)) or math.isfinite(value)
    )


def _decode_float_map(text: str) -> dict[str, float]:
    decoded: dict[str, float] = {}
    for part in text.split(";"):
        if not part:
            continue
        key, _, value = part.partition("=")
        try:
            decoded[key] = float(value)
        except ValueError:
            continue
    return decoded


def _decode_int_map(text: str) -> dict[str, int]:
    return {key: int(value) for key, value in _decode_float_map(text).items()}


def _median(values: Sequence[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return 0.5 * (ordered[middle - 1] + ordered[middle])


def _percentile(values: Sequence[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    rank = min(len(ordered) - 1, max(0, int(math.ceil(fraction * len(ordered))) - 1))
    return ordered[rank]


# ---------------------------------------------------------------------------
# Population / dyn-31 join
# ---------------------------------------------------------------------------


def _classes(row: dict[str, str]) -> set[str]:
    return {value for value in row.get("classes", "").split(";") if value}


def load_population(
    per_part_csv: Path, parts_csv: Path
) -> list[dict[str, str]]:
    """The 194 dev parts carrying at least one target class."""

    paths = {
        row["sha256"]: row.get("local_path", "")
        for row in _read_csv(parts_csv)
    }
    population: list[dict[str, str]] = []
    for row in _read_csv(per_part_csv):
        if not (_classes(row) & set(TARGET_CLASSES)):
            continue
        path = paths.get(row["sha256"], "")
        if not path:
            raise SystemExit(f"no corpus path for part {row['sha256']}")
        row = dict(row)
        row["local_path"] = path
        population.append(row)
    return population


def select_sample(
    population: Sequence[dict[str, str]],
    *,
    limit: int = 30,
    seed: int = SAMPLE_SEED,
) -> list[dict[str, str]]:
    """Deterministic stratified sample covering every target class."""

    if limit <= 0 or limit >= len(population):
        return sorted(population, key=lambda row: row["sha256"])

    def rank(row: dict[str, str]) -> str:
        return hashlib.sha256(
            f"{seed}:{row['sha256']}".encode()
        ).hexdigest()

    ordered = sorted(population, key=rank)
    chosen: list[dict[str, str]] = []
    seen: set[str] = set()

    def take(row: dict[str, str]) -> None:
        if row["sha256"] in seen:
            return
        seen.add(row["sha256"])
        chosen.append(row)

    floor = max(1, limit // (2 * len(TARGET_CLASSES)))
    for target_class in TARGET_CLASSES:
        taken = 0
        for row in ordered:
            if target_class not in _classes(row):
                continue
            if row["sha256"] in seen:
                continue
            take(row)
            taken += 1
            if taken >= floor:
                break
    for row in ordered:
        if len(chosen) >= limit:
            break
        take(row)
    return sorted(chosen, key=lambda row: row["sha256"])


def load_none_faces(path: Path) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, dict[tuple[Any, Any], dict[str, Any]]] = {}
    for row in _read_jsonl(path):
        if row.get("kind") != "face" or not row.get("face_class"):
            continue
        key = (row["face_id"], row["component_id"])
        grouped.setdefault(row["sha256"], {})[key] = row
    return {
        sha: [faces[key] for key in sorted(faces)]
        for sha, faces in grouped.items()
    }


# ---------------------------------------------------------------------------
# Per-part analysis
# ---------------------------------------------------------------------------


class _Timeout(Exception):
    pass


def _alarm_handler(signum: int, frame: Any) -> None:  # noqa: ARG001
    raise _Timeout()


@contextmanager
def _wall_clock_cap(seconds: float | None) -> Iterator[None]:
    if not seconds:
        yield
        return
    previous = signal.signal(signal.SIGALRM, _alarm_handler)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0.0)
        signal.signal(signal.SIGALRM, previous)


def _triangle_area(triangle: Sequence[Sequence[float]]) -> float:
    a, b, c = triangle
    ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
    cx = uy * vz - uz * vy
    cy = uz * vx - ux * vz
    cz = ux * vy - uy * vx
    return 0.5 * math.sqrt(cx * cx + cy * cy + cz * cz)


def _point(vertices: Sequence[Sequence[float]], ref: Any) -> tuple[float, float, float]:
    if isinstance(ref, int) and not isinstance(ref, bool):
        value = vertices[ref]
    else:
        value = ref
    return (float(value[0]), float(value[1]), float(value[2]))


def _group_geometry(
    vertices: Sequence[Sequence[float]], group: Any
) -> tuple[int, int, float, float, float]:
    positions: list[tuple[float, float, float]] = []
    unique: set[tuple[float, float, float]] = set()
    area = 0.0
    valid = 0
    for triangle in group.triangles:
        if len(triangle) != 3:
            continue
        corners = tuple(_point(vertices, ref) for ref in triangle)
        positions.append(corners)
        unique.update(corners)
        area += _triangle_area(corners)
        valid += 1
    if unique:
        lows = [min(point[axis] for point in unique) for axis in range(3)]
        highs = [max(point[axis] for point in unique) for axis in range(3)]
        extents = sorted(highs[axis] - lows[axis] for axis in range(3))
        diagonal = math.sqrt(sum(value * value for value in extents))
        thinness = extents[0] / extents[2] if extents[2] > 0.0 else 0.0
    else:
        diagonal = 0.0
        thinness = 0.0
    del positions
    return len(unique), valid, area, diagonal, thinness


def analyse_part(
    path: Path,
    part_row: dict[str, str],
    none_faces: Sequence[dict[str, Any]],
    *,
    group_timeout_s: float,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    from catpart.brep.freeform_fit import analyze_freeform_group
    from catpart.brep.surface_fit import refine_face_groups
    from catpart.geometry.export import export_mesh_with_faces

    started = time.monotonic()
    part: dict[str, Any] = {
        "kind": "part",
        "sha256": part_row["sha256"],
        "ceiling_class": part_row.get("ceiling_class", ""),
        "classes": part_row.get("classes", ""),
        "status": "analyzed",
        "detail": "",
        "n_none_faces": len(none_faces),
        "n_target_faces": 0,
        "n_fitted_all": 0,
        "n_fitted_target": 0,
        "n_missing": 0,
        "class_counts": {},
        "class_fitted_counts": {},
        "class_fit_max_mm": {},
        "class_fit_rms_max_mm": {},
        "class_elapsed_s": {},
        "max_mm": None,
        "rms_mm": None,
    }
    rows: list[dict[str, Any]] = []
    handle = open(path, "rb")
    try:
        import mmap

        data = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
        try:
            _summary, vertices, _triangles, groups = export_mesh_with_faces(data)
        finally:
            data.close()
    finally:
        handle.close()
    refined, _fitted = refine_face_groups(vertices, groups)
    refined_map = {
        (group.face_id, group.component_id): group for group in refined
    }
    raw_map = {
        (group.face_id, group.component_id): group for group in groups
    }
    fitted_max: list[float] = []
    for face in none_faces:
        key = (face["face_id"], face["component_id"])
        group = refined_map.get(key) or raw_map.get(key)
        face_class = face.get("face_class", "unexplained")
        is_target = face_class in TARGET_CLASSES
        if is_target:
            part["n_target_faces"] += 1
        counts = part["class_counts"]
        counts[face_class] = counts.get(face_class, 0) + 1
        if group is None:
            part["n_missing"] += 1
            rows.append(
                {
                    "kind": "face",
                    "sha256": part_row["sha256"],
                    "face_id": face["face_id"],
                    "component_id": face["component_id"],
                    "face_class": face_class,
                    "target": is_target,
                    "n_points": 0,
                    "n_triangles": 0,
                    "area_mm2": 0.0,
                    "bbox_diag_mm": 0.0,
                    "thinness": 0.0,
                    "chart": "",
                    "controls": 0,
                    "max_mm": None,
                    "rms_mm": None,
                    "status": "missing",
                    "refusal": "missing-group",
                    "elapsed_ms": 0.0,
                }
            )
            continue
        points, triangles, area, diagonal, thinness = _group_geometry(
            vertices, group
        )
        began = time.monotonic()
        attempt = analyze_freeform_group(
            vertices, group, time_budget_s=group_timeout_s
        )
        elapsed = (time.monotonic() - began) * 1000.0
        fitted = attempt.surface is not None
        maximum = attempt.max_mm if math.isfinite(attempt.max_mm) else None
        rms = attempt.rms_mm if math.isfinite(attempt.rms_mm) else None
        rows.append(
            {
                "kind": "face",
                "sha256": part_row["sha256"],
                "face_id": face["face_id"],
                "component_id": face["component_id"],
                "face_class": face_class,
                "target": is_target,
                "n_points": points,
                "n_triangles": triangles,
                "area_mm2": area,
                "chart": attempt.chart,
                "controls": attempt.controls,
                "max_mm": maximum,
                "rms_mm": rms,
                "status": "fitted" if fitted else "refused",
                "refusal": attempt.refusal or "",
                "elapsed_ms": elapsed,
            }
        )
        if fitted:
            part["n_fitted_all"] += 1
            fitted_counts = part["class_fitted_counts"]
            fitted_counts[face_class] = fitted_counts.get(face_class, 0) + 1
            if maximum is not None:
                fitted_max.append(maximum)
                by_class = part["class_fit_max_mm"]
                by_class[face_class] = max(
                    by_class.get(face_class, 0.0), maximum
                )
            if rms is not None:
                by_rms = part["class_fit_rms_max_mm"]
                by_rms[face_class] = max(by_rms.get(face_class, 0.0), rms)
            if is_target:
                part["n_fitted_target"] += 1
        by_elapsed = part["class_elapsed_s"]
        by_elapsed[face_class] = by_elapsed.get(face_class, 0.0) + elapsed / 1000.0
    part["all_fitted"] = (
        part["n_none_faces"] > 0
        and part["n_missing"] == 0
        and part["n_fitted_all"] == part["n_none_faces"]
    )
    part["target_fitted"] = (
        part["n_target_faces"] > 0
        and part["n_fitted_target"] == part["n_target_faces"]
    )
    finite_max = [
        row["max_mm"] for row in rows if row["max_mm"] is not None
    ]
    finite_rms = [
        row["rms_mm"] for row in rows if row["rms_mm"] is not None
    ]
    part["max_mm"] = max(finite_max) if finite_max else None
    part["rms_mm"] = max(finite_rms) if finite_rms else None
    part["elapsed_s"] = time.monotonic() - started
    del fitted_max
    return part, rows


# ---------------------------------------------------------------------------
# Corpus run
# ---------------------------------------------------------------------------


def _recorded_parts(path: Path) -> dict[str, str]:
    recorded: dict[str, str] = {}
    for row in _read_jsonl(path):
        if row.get("kind") == "part" and row.get("sha256"):
            recorded[row["sha256"]] = row.get("status", "")
    return recorded


def run(
    *,
    per_part_csv: Path,
    parts_csv: Path,
    dyn31_jsonl: Path,
    corpus_root: Path,
    out_jsonl: Path,
    sample: int = 30,
    seed: int = SAMPLE_SEED,
    part_timeout_s: float | None = 180.0,
    group_timeout_s: float = 8.0,
    resume: bool = False,
    limit: int = 0,
    max_parts: int = 0,
    max_none_faces: int = 0,
) -> int:
    _guard_heldout(
        [per_part_csv, parts_csv, dyn31_jsonl, corpus_root, out_jsonl]
    )
    population = load_population(per_part_csv, parts_csv)
    if max_none_faces > 0:
        population = [
            row
            for row in population
            if _int(row.get("n_none_faces")) <= max_none_faces
        ]
    population = select_sample(population, limit=sample, seed=seed)
    if limit:
        population = population[:limit]
    none_faces = load_none_faces(dyn31_jsonl)
    out_jsonl.parent.mkdir(parents=True, exist_ok=True)
    done = _recorded_parts(out_jsonl) if resume else {}
    pending = [
        row
        for row in population
        if row["sha256"] not in done or done[row["sha256"]] != "analyzed"
    ]
    if max_parts:
        pending = pending[:max_parts]
    print(
        f"dyn-53: {len(population)} sampled parts, {len(pending)} pending",
        file=sys.stderr,
    )
    statuses: dict[str, int] = {}
    started_run = time.monotonic()
    with out_jsonl.open("a", encoding="utf-8") as sink:
        for index, part_row in enumerate(pending, start=1):
            path = corpus_root / part_row["local_path"]
            began = time.monotonic()
            try:
                with _wall_clock_cap(part_timeout_s):
                    part, faces = analyse_part(
                        path,
                        part_row,
                        none_faces.get(part_row["sha256"], []),
                        group_timeout_s=group_timeout_s,
                    )
            except _Timeout:
                part = {
                    "kind": "part",
                    "sha256": part_row["sha256"],
                    "ceiling_class": part_row.get("ceiling_class", ""),
                    "classes": part_row.get("classes", ""),
                    "status": "timeout",
                    "detail": f"exceeded {part_timeout_s:g}s",
                    "n_none_faces": len(
                        none_faces.get(part_row["sha256"], [])
                    ),
                }
                faces = []
            except Exception as exc:  # noqa: BLE001 - a part defect is a row
                part = {
                    "kind": "part",
                    "sha256": part_row["sha256"],
                    "ceiling_class": part_row.get("ceiling_class", ""),
                    "classes": part_row.get("classes", ""),
                    "status": f"error: {type(exc).__name__}",
                    "detail": str(exc),
                    "n_none_faces": len(
                        none_faces.get(part_row["sha256"], [])
                    ),
                }
                faces = []
            part.setdefault(
                "elapsed_s", round(time.monotonic() - began, 3)
            )
            for face in faces:
                sink.write(json.dumps(face, sort_keys=True) + "\n")
            sink.write(json.dumps(part, sort_keys=True) + "\n")
            sink.flush()
            statuses[part["status"]] = statuses.get(part["status"], 0) + 1
            if index % 5 == 0 or index == len(pending):
                elapsed = time.monotonic() - started_run
                print(
                    f"dyn-53: [{index}/{len(pending)}] "
                    f"statuses={statuses} elapsed={elapsed:.0f}s",
                    file=sys.stderr,
                )
    print(
        f"dyn-53: finished {len(pending)} parts in "
        f"{time.monotonic() - started_run:.0f}s: {statuses}",
        file=sys.stderr,
    )
    return 0


# ---------------------------------------------------------------------------
# Deterministic CSV build from the runtime JSONL
# ---------------------------------------------------------------------------


def _merge_parts(files: Sequence[Path]) -> list[dict[str, Any]]:
    parts: dict[str, dict[str, Any]] = {}
    for path in files:
        for row in _read_jsonl(path):
            if row.get("kind") == "part" and row.get("status") == "analyzed":
                parts[row["sha256"]] = row
    return sorted(parts.values(), key=lambda row: row["sha256"])


def _merge_faces(
    files: Sequence[Path], winners: set[str]
) -> list[dict[str, Any]]:
    faces: dict[tuple[str, Any, Any], dict[str, Any]] = {}
    for path in files:
        for row in _read_jsonl(path):
            if row.get("kind") == "face" and row["sha256"] in winners:
                faces[
                    (row["sha256"], row["face_id"], row["component_id"])
                ] = row
    return sorted(
        faces.values(),
        key=lambda row: (
            row["sha256"],
            int(row["face_id"]),
            int(row["component_id"]),
        ),
    )


def build_parts_rows(parts: Sequence[dict[str, Any]]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for part in parts:
        rows.append(
            {
                "sha256": part["sha256"],
                "ceiling_class": part.get("ceiling_class", ""),
                "classes": part.get("classes", ""),
                "n_none_faces": str(_int(part.get("n_none_faces"))),
                "n_target_faces": str(_int(part.get("n_target_faces"))),
                "n_fitted_all": str(_int(part.get("n_fitted_all"))),
                "n_fitted_target": str(_int(part.get("n_fitted_target"))),
                "class_counts": _encode_map(part.get("class_counts", {})),
                "class_fitted_counts": _encode_map(
                    part.get("class_fitted_counts", {})
                ),
                "class_fit_max_mm": _encode_map(
                    part.get("class_fit_max_mm", {})
                ),
                "class_fit_rms_max_mm": _encode_map(
                    part.get("class_fit_rms_max_mm", {})
                ),
                "class_elapsed_s": _encode_map(
                    part.get("class_elapsed_s", {})
                ),
                "all_fitted": "yes" if part.get("all_fitted") else "no",
                "target_fitted": (
                    "yes" if part.get("target_fitted") else "no"
                ),
                "max_mm": _fmt(part.get("max_mm")),
                "rms_mm": _fmt(part.get("rms_mm")),
                "elapsed_s": _fmt(part.get("elapsed_s")),
                "status": part.get("status", ""),
                "detail": part.get("detail", ""),
            }
        )
    return rows


def summary_rows(parts: Sequence[dict[str, str]]) -> list[dict[str, str]]:
    """Aggregate the per-part maps; every cell is recomputable by the checker."""

    rows: list[dict[str, str]] = []
    for target_class in (*TARGET_CLASSES, "all"):
        if target_class == "all":
            selected = list(parts)
        else:
            selected = [
                row
                for row in parts
                if _decode_int_map(row.get("class_counts", "")).get(
                    target_class, 0
                )
                > 0
            ]
        class_counts = [
            _decode_int_map(row.get("class_counts", ""))
            for row in selected
        ]
        fitted_counts = [
            _decode_int_map(row.get("class_fitted_counts", ""))
            for row in selected
        ]
        max_maps = [
            _decode_float_map(row.get("class_fit_max_mm", ""))
            for row in selected
        ]
        rms_maps = [
            _decode_float_map(row.get("class_fit_rms_max_mm", ""))
            for row in selected
        ]
        elapsed_maps = [
            _decode_float_map(row.get("class_elapsed_s", ""))
            for row in selected
        ]
        if target_class == "all":
            n_faces = sum(
                sum(
                    counts.get(key, 0) for key in TARGET_CLASSES
                )
                for counts in class_counts
            )
            n_fitted = sum(
                sum(
                    counts.get(key, 0) for key in TARGET_CLASSES
                )
                for counts in fitted_counts
            )
            max_values = [
                value
                for mapping in max_maps
                for key, value in mapping.items()
                if key in TARGET_CLASSES
            ]
            rms_values = [
                value
                for mapping in rms_maps
                for key, value in mapping.items()
                if key in TARGET_CLASSES
            ]
            elapsed = sum(
                value
                for mapping in elapsed_maps
                for key, value in mapping.items()
                if key in TARGET_CLASSES
            )
        else:
            n_faces = sum(counts.get(target_class, 0) for counts in class_counts)
            n_fitted = sum(
                counts.get(target_class, 0) for counts in fitted_counts
            )
            max_values = [
                mapping[target_class]
                for mapping in max_maps
                if target_class in mapping
            ]
            rms_values = [
                mapping[target_class]
                for mapping in rms_maps
                if target_class in mapping
            ]
            elapsed = sum(
                mapping.get(target_class, 0.0) for mapping in elapsed_maps
            )
        parts_all_fitted = sum(
            1
            for row in selected
            if row.get("all_fitted") == "yes"
        )
        rows.append(
            {
                "class": target_class,
                "description": CLASS_DESCRIPTIONS[target_class],
                "n_faces": str(n_faces),
                "n_fitted": str(n_fitted),
                "fit_rate_pct": _fmt(
                    100.0 * n_fitted / n_faces if n_faces else 0.0
                ),
                "n_parts": str(len(selected)),
                "parts_all_fitted": str(parts_all_fitted),
                "max_mm_max": _fmt(max(max_values) if max_values else None),
                "rms_max": _fmt(max(rms_values) if rms_values else None),
                "elapsed_s": _fmt(elapsed),
            }
        )
    return rows


def build(
    *,
    parts_jsonl: Sequence[Path],
    out_parts_csv: Path,
    out_summary_csv: Path,
) -> int:
    _guard_heldout([*parts_jsonl, out_parts_csv, out_summary_csv])
    parts = _merge_parts(parts_jsonl)
    faces = _merge_faces(parts_jsonl, {row["sha256"] for row in parts})
    part_rows = build_parts_rows(parts)
    _write_csv(out_parts_csv, PER_PART_HEADER, part_rows)
    _write_csv(out_summary_csv, SUMMARY_HEADER, summary_rows(part_rows))
    print(
        f"dyn-53 build: {len(parts)} parts, {len(faces)} faces -> "
        f"{out_parts_csv.name}, {out_summary_csv.name}",
        file=sys.stderr,
    )
    return 0


# ---------------------------------------------------------------------------
# Self-test
# ---------------------------------------------------------------------------


def _selftest() -> int:
    from catpart.brep.exact_types import FaceGroup
    from catpart.brep.freeform_fit import TOL_MM as FIT_TOL
    from catpart.brep.freeform_fit import analyze_freeform_group

    def grid(parameterisation, nu: int, nv: int):
        vertices = []
        for j in range(nv + 1):
            for i in range(nu + 1):
                vertices.append(parameterisation(i / nu, j / nv))
        triangles = []
        for j in range(nv):
            for i in range(nu):
                a = j * (nu + 1) + i
                b = a + 1
                c = a + nu + 2
                d = a + nu + 1
                triangles.append((a, b, c))
                triangles.append((a, c, d))
        return vertices, triangles

    def cylinder(u: float, v: float):
        angle = math.radians(-70.0 + 140.0 * v)
        return (-5.0 + 10.0 * u, 5.0 * math.cos(angle), 5.0 * math.sin(angle))

    vertices, triangles = grid(cylinder, 5, 120)
    group = FaceGroup(
        face_id=0,
        component_id=0,
        triangles=tuple(triangles),
        provenance="record",
    )
    attempt = analyze_freeform_group(vertices, group)
    if attempt.surface is None or attempt.max_mm > FIT_TOL * 0.5:
        raise SystemExit(
            f"selftest: free-form fit failed ({attempt.refusal!r}, "
            f"max={attempt.max_mm!r})"
        )

    creased, creased_triangles = grid(
        lambda u, v: (u, v, 0.0 if u < 0.5 else 2.0 * (u - 0.5)),
        10,
        6,
    )
    creased_group = FaceGroup(
        face_id=1,
        component_id=0,
        triangles=tuple(creased_triangles),
        provenance="record",
    )
    refused = analyze_freeform_group(creased, creased_group)
    if refused.surface is not None:
        raise SystemExit("selftest: a creased sheet was claimed")

    # Build the two committed-shaped CSVs from a synthetic face/part pair.
    import tempfile

    with tempfile.TemporaryDirectory() as directory:
        runtime = Path(directory) / "runtime.jsonl"
        face_row = {
            "kind": "face",
            "sha256": "f" * 64,
            "face_id": 0,
            "component_id": 0,
            "face_class": "c_fillet_blend",
            "target": True,
            "n_points": 6,
            "n_triangles": 8,
            "area_mm2": 1.0,
            "chart": "spine-cylindrical",
            "controls": 6,
            "max_mm": 2e-4,
            "rms_mm": 1e-4,
            "status": "fitted",
            "refusal": "",
            "elapsed_ms": 1.0,
        }
        part_row = {
            "kind": "part",
            "sha256": "f" * 64,
            "ceiling_class": "unfitted-faces",
            "classes": "c_fillet_blend",
            "status": "analyzed",
            "n_none_faces": 1,
            "n_target_faces": 1,
            "n_fitted_all": 1,
            "n_fitted_target": 1,
            "n_missing": 0,
            "class_counts": {"c_fillet_blend": 1},
            "class_fitted_counts": {"c_fillet_blend": 1},
            "class_fit_max_mm": {"c_fillet_blend": 2e-4},
            "class_fit_rms_max_mm": {"c_fillet_blend": 1e-4},
            "class_elapsed_s": {"c_fillet_blend": 0.001},
            "all_fitted": True,
            "target_fitted": True,
            "max_mm": 2e-4,
            "rms_mm": 1e-4,
            "elapsed_s": 0.001,
            "detail": "",
        }
        runtime.write_text(
            json.dumps(face_row) + "\n" + json.dumps(part_row) + "\n",
            encoding="utf-8",
        )
        build(
            parts_jsonl=[runtime],
            out_parts_csv=Path(directory) / "parts.csv",
            out_summary_csv=Path(directory) / "summary.csv",
        )
        from_here = _read_csv(Path(directory) / "parts.csv")
        if len(from_here) != 1 or from_here[0]["n_fitted_all"] != "1":
            raise SystemExit("selftest: CSV build lost the fitted count")
        summary = _read_csv(Path(directory) / "summary.csv")
        if len(summary) != 4 or summary[0]["class"] != "c_fillet_blend":
            raise SystemExit("selftest: CSV summary shape is wrong")

    print("eval_freeform_fit selftest ok")
    return 0


def _positive_float(text: str) -> float:
    value = float(text)
    if value <= 0.0:
        raise argparse.ArgumentTypeError("expected > 0")
    return value


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--build", action="store_true")
    parser.add_argument(
        "--parts-jsonl", nargs="+", type=Path, default=[DEFAULT_OUT_JSONL]
    )
    parser.add_argument("--per-part-csv", type=Path, default=PER_PART_CSV)
    parser.add_argument("--parts-csv", type=Path, default=PARTS_CSV)
    parser.add_argument("--dyn31-jsonl", type=Path, default=DYN31_JSONL)
    parser.add_argument("--corpus-root", type=Path, default=DEFAULT_CORPUS_ROOT)
    parser.add_argument("--out-jsonl", type=Path, default=DEFAULT_OUT_JSONL)
    parser.add_argument("--sample", type=int, default=30)
    parser.add_argument("--seed", type=int, default=SAMPLE_SEED)
    parser.add_argument("--part-timeout-s", type=float, default=180.0)
    parser.add_argument("--group-timeout-s", type=float, default=8.0)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--max-parts", type=int, default=0)
    parser.add_argument(
        "--max-none-faces",
        type=int,
        default=0,
        help="skip parts with more than this many none groups (0 = no cap)",
    )
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--out-parts-csv", type=Path, default=OUT_PARTS_CSV)
    parser.add_argument(
        "--out-summary-csv", type=Path, default=OUT_SUMMARY_CSV
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.selftest:
        return _selftest()
    if args.build:
        return build(
            parts_jsonl=args.parts_jsonl,
            out_parts_csv=args.out_parts_csv,
            out_summary_csv=args.out_summary_csv,
        )
    return run(
        per_part_csv=args.per_part_csv,
        parts_csv=args.parts_csv,
        dyn31_jsonl=args.dyn31_jsonl,
        corpus_root=args.corpus_root,
        out_jsonl=args.out_jsonl,
        sample=args.sample,
        seed=args.seed,
        part_timeout_s=(
            args.part_timeout_s if args.part_timeout_s > 0.0 else None
        ),
        group_timeout_s=args.group_timeout_s,
        resume=args.resume,
        limit=args.limit,
        max_parts=args.max_parts,
        max_none_faces=args.max_none_faces,
    )


if __name__ == "__main__":
    raise SystemExit(main())
