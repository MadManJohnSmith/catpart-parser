#!/usr/bin/env python3
"""TR-1700 Pareto blockers + paired-solid mismatch forensics (dyn-67).

Answers two questions about the Issue #83 path to ">= 5/9 STEPs > 50 %
matched CATIA faces" on the dyn-51 wave-6 run:

* **Pareto blockers** -- for the five smallest-part-count reference STEPs
  (``BW-Flooding-compartment-sup``, ``MD-Compart-02A-mtu``,
  ``submarine-Tr-1700-S42-vela-Mast``, ``VM-vela-Mast``,
  ``MD-swbd-panel-0A1w``) every distinct *failing* CATPart, plus the 25
  highest-impact failing CATParts of the other four STEPs, with its
  failure cause and -- when measurable -- its boundary / face-group
  diagnosis.  The minimum set of distinct CATParts that would push each
  target STEP over 50 % is then a greedy prefix over the per-STEP oracle
  face weight (an explicit upper bound: it assumes a fixed part matches all
  of its CATIA faces).

* **Mismatch forensics** -- the ``offset_or_radius_mismatch`` and
  ``angle_mismatch`` faces of the dyn-51 run, broken down by STEP, CATPart,
  surface type, magnitude quantiles and a root mechanism derived only from
  the matcher's own measured ``SurfaceDiff`` fields.

Everything heavy is runtime, written under
``~/.local/state/catpart-parser/coding-plan/runs/dyn-67/``; the three
committed CSVs are rebuilt deterministically from that runtime plus the
already-committed wave-6 verdict table and the dyn-28 no-closed-shell
diagnosis.  Nothing under ``src/`` is touched.

Modes::

    # mismatch forensics + solid pairing (all nine STEPs; resumable per STEP)
    python scripts/triage/diag_tr1700_pareto_blockers.py --match

    # fresh lightweight part inspection (mesh / groups / boundary / fits)
    python scripts/triage/diag_tr1700_pareto_blockers.py --inspect

    # rebuild the committed CSVs from the runtime JSONL
    python scripts/triage/diag_tr1700_pareto_blockers.py --build-csvs

    # print the exact aggregates of the committed CSVs
    python scripts/triage/diag_tr1700_pareto_blockers.py --summary

    python scripts/triage/diag_tr1700_pareto_blockers.py --selftest

The heavy modes are meant to run under ``ulimit -Sv 8000000`` and, when
more than ~40 parts are probed, ``flock /tmp/catpart-corpus-run.lock``.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import mmap
import signal
import sys
import tempfile
import time
from collections import Counter, defaultdict
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(HERE))

JOIN_CSV = DATA / "catia-step-oracle-join.csv"
WAVE6_PER_STEP = DATA / "issue83-wave6-per-step.csv"
WAVE6_SUMMARY = DATA / "issue83-wave6-summary.csv"
DYN26_SUMMARY = DATA / "issue83-verdict-summary.csv"

OUT_PARTS = DATA / "tr1700-pareto-blockers-parts.csv"
OUT_MISMATCHES = DATA / "tr1700-pareto-blockers-mismatches.csv"
OUT_SUMMARY = DATA / "tr1700-pareto-blockers-summary.csv"

RUNS = Path.home() / ".local" / "state" / "catpart-parser" / "coding-plan" / "runs"
RUN_DIR = RUNS / "dyn-67"
DYN51 = RUNS / "dyn-51"
PARTS_JSONL = DYN51 / "parts.jsonl"
EXPORTED_DIR = DYN51 / "exported"
ORACLE_JSONL = RUNS / "dyn-26" / "oracle_solids.jsonl"
DYN28_DIAG = RUNS / "dyn-28" / "diag.jsonl"
W9_DIR = (
    Path.home()
    / ".local/state/catpart-parser/w9-sub/"
    "submarine-ssk-tr-1700-s42-ara-san-juan-1.snapshot.20"
)
CATPART_DIR = W9_DIR / "Submarine-Tr-1700-S42-Catia"

MATCH_FACES = RUN_DIR / "mismatch-faces.jsonl"
PAIRING = RUN_DIR / "pairing.jsonl"
INSPECT_PARTS = RUN_DIR / "inspect-parts.jsonl"
MATCH_STEPS = RUN_DIR / "match-steps.jsonl"

#: The five smallest-part-count TR-1700 reference STEPs, smallest first.
TARGET_STEPS = (
    "BW-Flooding-compartment-sup",
    "MD-Compart-02A-mtu",
    "submarine-Tr-1700-S42-vela-Mast",
    "VM-vela-Mast",
    "MD-swbd-panel-0A1w",
)
OTHER_STEPS = (
    "BW-section-bow",
    "MD-Control-power-room",
    "MD-MTU-16V-652-MB81",
    "MD-Medio-Stern",
)
TOP_OTHER = 25

#: Surface families the independent fitter knows (diag_unfitted_faces).
FIT_FAMILIES = ("plane", "cylinder", "cone", "sphere", "torus",
                "revolution", "bspline")
#: Analytic families a production matcher could plausibly reach.
NEAREST_FAMILIES = ("plane", "cylinder", "cone", "sphere", "torus")

MISMATCH_REASONS = ("offset_or_radius_mismatch", "angle_mismatch")

#: Magnitude bands of the matcher (step_oracle_fidelity.STANDARD).
ANGLE_BAND = 1e-4  # rad
DIST_BAND = 1e-3   # mm

PARTS_HEADER = (
    "step_file", "population", "rank", "catpart_stem", "status", "refusal",
    "oracle_solids", "oracle_faces", "export_faces", "export_surfaces",
    "elapsed_ms", "diag_source", "root_cause_class", "shape_class",
    "boundary_edges", "boundary_length_mm", "boundary_edge_len_median_mm",
    "boundary_edge_len_max_mm", "boundary_loops", "planar_loops",
    "nonplanar_loops", "non_manifold_edges", "n_components", "open_components",
    "duplicate_boundary_vertices", "t_junctions", "closable",
    "rejected_groups", "rejected_closed_groups", "fit_plane", "fit_cylinder",
    "fit_cone", "fit_sphere", "fit_torus", "fit_revolution", "fit_bspline",
    "fit_none", "best_family", "best_max_mm", "nearest_family",
    "nearest_max_mm", "exact_error",
)

MISMATCH_HEADER = (
    "step_file", "catpart_stem", "surface_type", "unmatched_reason",
    "mechanism", "magnitude_band", "frame_class", "n_faces", "angle_p10_deg",
    "angle_p50_deg", "angle_p90_deg", "angle_max_deg", "dist_p10_mm",
    "dist_p50_mm", "dist_p90_mm", "dist_max_mm",
)

#: Near-miss band: sub-mm and sub-degree residuals are fit-parameter drift,
#: not a wrong counterpart (f32 exports lose ~5e-4 mm at X = -4682 mm).
NEAR_MISS_MM = 1.0
NEAR_MISS_DEG = 1.0
#: Intermediate band: above it the counterpart is implausible, not drifted.
FAR_MM = 10.0
FAR_DEG = 5.0

SUMMARY_HEADER = ("section", "key", "metric", "value")


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def read_csv_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def write_csv(path: Path, header: Iterable[str],
              rows: Iterable[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(list(header))
        for row in rows:
            writer.writerow([row.get(column, "") for column in header])


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def append_jsonl(path: Path, row: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, sort_keys=True) + "\n")
        handle.flush()


def quantile(values: list[float], fraction: float) -> float:
    """Linear-interpolation quantile (numpy-compatible), empty -> nan."""
    if not values:
        return math.nan
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = fraction * (len(ordered) - 1)
    low = math.floor(position)
    high = math.ceil(position)
    if low == high:
        return ordered[int(position)]
    weight = position - low
    return ordered[low] * (1.0 - weight) + ordered[high] * weight


def fmt(value: float | int | None) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        if math.isnan(value):
            return ""
        return f"{value:.9g}"
    return str(value)


def pct(matched: int, total: int) -> float:
    return 100.0 * matched / total if total else 0.0


# ---------------------------------------------------------------------------
# Shared context: join ownership, oracle weights, dyn-51 part rows
# ---------------------------------------------------------------------------


def join_ownership(join_rows: list[dict[str, str]]
                   ) -> dict[tuple[str, str], set[str]]:
    """``(step, product_name) -> {CATPart stems}`` from the committed join."""
    ownership: dict[tuple[str, str], set[str]] = defaultdict(set)
    for row in join_rows:
        step = row.get("step_file") or ""
        product = row.get("product_name") or ""
        for stem in (row.get("catpart_stem") or "").split(";"):
            stem = stem.strip()
            if step and product and stem:
                ownership[(step, product)].add(stem)
    return ownership


def oracle_weights(oracle: list[dict], ownership: dict[tuple[str, str], set[str]]
                   ) -> dict[tuple[str, str], dict[str, int]]:
    """Per ``(step, stem)``: oracle solids and faces served by that CATPart.

    A CATPart shared by several products of one STEP accumulates every
    instance, so the face count is the assignment multiplicity times the
    per-instance face weight.
    """
    weights: dict[tuple[str, str], dict[str, int]] = defaultdict(
        lambda: {"solids": 0, "faces": 0})
    for solid in oracle:
        step = solid["step_file"]
        for stem in ownership.get((step, solid.get("product_name", "")), ()):
            entry = weights[(step, stem)]
            entry["solids"] += 1
            entry["faces"] += len(solid.get("faces", ()))
    return weights


def load_part_rows() -> dict[str, dict]:
    return {str(row["stem"]): row for row in read_jsonl(PARTS_JSONL)}


def failure_class(part: dict | None) -> str:
    if not part:
        return "no-parts-row"
    refusal = str(part.get("refusal") or "")
    if refusal:
        return refusal.split(":", 1)[0]
    return str(part.get("status") or "error")


def per_step_wave6() -> dict[str, dict[str, str]]:
    return {row["step_file"]: row for row in read_csv_rows(WAVE6_PER_STEP)}


# ---------------------------------------------------------------------------
# Pareto population
# ---------------------------------------------------------------------------


def pareto_population() -> list[dict[str, Any]]:
    """Every target-STEP failing part + the top-25 of the other four STEPs."""
    join_rows = read_csv_rows(JOIN_CSV)
    parts = load_part_rows()
    oracle = read_jsonl(ORACLE_JSONL)
    ownership = join_ownership(join_rows)
    weights = oracle_weights(oracle, ownership)

    def failing(step: str, stem: str) -> bool:
        return (parts.get(stem) or {}).get("status") != "exported"

    rows: list[dict[str, Any]] = []
    for step in TARGET_STEPS:
        stems = sorted({stem for (own_step, stem) in weights
                        if own_step == step and failing(step, stem)})
        ranked = sorted(
            stems,
            key=lambda stem: (-weights[(step, stem)]["faces"],
                              -weights[(step, stem)]["solids"], stem))
        for rank, stem in enumerate(ranked, start=1):
            rows.append({
                "step_file": step,
                "population": "target_step",
                "rank": rank,
                "catpart_stem": stem,
                **weights[(step, stem)],
            })
    impact: dict[str, int] = defaultdict(int)
    solids_impact: dict[str, int] = defaultdict(int)
    appears: dict[str, set[str]] = defaultdict(set)
    for (step, stem), entry in weights.items():
        if step in OTHER_STEPS and failing(step, stem):
            impact[stem] += entry["faces"]
            solids_impact[stem] += entry["solids"]
            appears[stem].add(step)
    top = sorted(impact, key=lambda stem: (-impact[stem],
                                          -solids_impact[stem], stem))
    for rank, stem in enumerate(top[:TOP_OTHER], start=1):
        for step in sorted(appears[stem] & set(OTHER_STEPS)):
            rows.append({
                "step_file": step,
                "population": "top25_other",
                "rank": rank,
                "catpart_stem": stem,
                **weights[(step, stem)],
            })
    return rows


# ---------------------------------------------------------------------------
# Match mode: per-face unmatched reasons with the matcher's own detail
# ---------------------------------------------------------------------------


def match_step(step: str, oracle_solids: list, mine: list, join_rows: list,
               poses: dict[str, dict[str, tuple]]) -> dict[str, Any]:
    """Evaluate one STEP instance by instance, recording every mismatch."""
    import step_oracle_fidelity as sof

    transform = sof._step_transforms(step, oracle_solids, poses)
    allowed = sof._allowed_pairs(step, oracle_solids, mine, join_rows)
    per_solid = [sof.transform_for(transform, solid.product_name)
                 for solid in oracle_solids]
    stats = {"step_file": step, "oracle_solids": len(oracle_solids),
             "oracle_faces": sum(len(s.faces) for s in oracle_solids),
             "solids_paired": 0, "matched_strict": 0, "matched_halfcyl": 0,
             "unmatched": Counter(), "mechanisms": Counter()}
    for oi, solid in enumerate(oracle_solids):
        pose = per_solid[oi]
        placed = sof.Solid(
            solid.step_file, solid.solid_eid, solid.solid_name,
            solid.product_name,
            [sof.transform_surface(face, pose) for face in solid.faces],
            solid.volume, solid.unit_clause,
        )
        candidate_idx = (sorted(allowed.get(oi, ())) if allowed is not None
                         else list(range(len(mine))))
        candidates = [mine[mi] for mi in candidate_idx]
        if not candidates:
            stats["unmatched"]["missing_solid_export"] += len(placed.faces)
            continue
        paired = sof.pair_solids(candidates, [placed], band=sof.STANDARD)
        pair = paired.get(0)
        if pair is None:
            stats["unmatched"]["missing_solid_export"] += len(placed.faces)
            continue
        mi, match = pair
        ours = candidates[mi]
        stats["solids_paired"] += 1
        stats["matched_strict"] += match.strict
        stats["matched_halfcyl"] += match.equiv
        append_jsonl(PAIRING, {
            "step_file": step,
            "product_name": solid.product_name,
            "solid_eid": solid.solid_eid,
            "catpart_stem": ours.step_file,
            "frame": pose.label,
            "n_oracle_faces": len(placed.faces),
            "n_export_faces": len(ours.faces),
            "matched_strict": match.strict,
            "matched_halfcyl": match.equiv,
        })
        credited = ({j for _, j in match.pairs}
                    | {j for _, j in match.halfcyl_extra})
        export_full_cyl = sum(1 for face in ours.faces
                              if face.entity == "CYLINDRICAL_SURFACE"
                              and face.full_360)
        for fi, face in enumerate(placed.faces):
            if fi in credited:
                continue
            reason, detail = sof.classify_unmatched(
                face, ours.faces, sof.STANDARD, pose.label)
            stats["unmatched"][reason] += 1
            if reason not in MISMATCH_REASONS:
                continue
            best = _best_diff(face, ours.faces)
            mechanism, band = classify_mechanism(
                face, ours, best, reason, pose.label, export_full_cyl)
            stats["mechanisms"][mechanism] += 1
            append_jsonl(MATCH_FACES, {
                "step_file": step,
                "product_name": solid.product_name,
                "solid_eid": solid.solid_eid,
                "catpart_stem": ours.step_file,
                "face_index": fi,
                "surface_type": face.entity,
                "unmatched_reason": reason,
                "detail": detail,
                "angle_rad": best["angle"],
                "distance_mm": best["distance"],
                "note": best["note"],
                "mechanism": mechanism,
                "magnitude_band": band,
                "export_full_cyl": export_full_cyl,
                "frame_class": ("identity"
                                if sof.is_identity_pose_label(pose.label)
                                else "posed"),
                "oracle_full_360": int(bool(face.full_360)),
                "oracle_angular": bool(face.angular is not None),
            })
    append_jsonl(MATCH_STEPS, stats)
    return stats


def _best_diff(face, our_faces: list) -> dict[str, Any]:
    """Best same-type ``SurfaceDiff`` for one unmatched oracle face."""
    import step_oracle_fidelity as sof

    best = None
    for mine in our_faces:
        diff = sof.compare_surfaces(face, mine)
        if not diff.same_type:
            continue
        if best is None or (diff.angle, diff.distance) < (
                best.angle, best.distance):
            best = diff
    if best is None:
        return {"angle": math.inf, "distance": math.inf, "note": "no-same-type"}
    return {"angle": best.angle, "distance": best.distance, "note": best.note}


def _note_number(note: str, key: str) -> float | None:
    """Parse ``key=<number>`` out of a ``SurfaceDiff`` note."""
    for chunk in note.split():
        if chunk.startswith(key + "="):
            try:
                return float(chunk.split("=", 1)[1])
            except ValueError:
                return None
    return None


def classify_mechanism(face, ours, best: dict[str, Any], reason: str,
                       frame: str, export_full_cyl: int) -> tuple[str, str]:
    """Root mechanism from the measured diff only (explicit precedence).

    * a CYLINDER face whose oracle angular extent is a half (not 360), whose
      paired export has full-360 cylinders, and whose axes are co-axial
      within 1 mm with a radius within 1 mm -> ``half-cylinder/seam``;
    * a sub-mm/sub-degree residual -> ``surface_fit parameter drift``;
    * an ``axial_disjoint`` extent -> ``rigid-frame pairing drift`` (the
      ranges are compared in the instance frame);
    * everything else -> ``rigid-frame pairing drift`` (the paired solid is
      the right CATPart but the face counterpart is not where the instance
      pose says it should be).

    The returned band (``seam`` / ``axial_disjoint`` / ``near_miss`` /
    ``intermediate`` / ``far``) keeps the magnitude visible so a large
    residual is never presented as a tolerance near-miss.
    """
    entity = face.entity
    distance = float(best.get("distance", math.inf))
    angle = math.degrees(float(best.get("angle", math.inf)))
    if (entity == "CYLINDRICAL_SURFACE" and export_full_cyl
            and not face.full_360):
        perp = _note_number(best.get("note") or "", "axis_perp")
        dr = _note_number(best.get("note") or "", "dr")
        # Only a co-axial, equal-radius half/full pair is a seam question;
        # a large axis offset is a pose/pairing failure, not tiling.
        if perp is not None and dr is not None and perp <= 1.0 and dr <= 1.0:
            return "half-cylinder/seam", "seam"
    if "axial_disjoint" in (best.get("note") or ""):
        # Axial extents are compared in the instance frame: a disjoint range
        # at these magnitudes is a placement problem, not a fit near-miss.
        return "rigid-frame pairing drift", "axial_disjoint"
    if distance <= NEAR_MISS_MM and angle <= NEAR_MISS_DEG:
        return "surface_fit parameter drift", "near_miss"
    if distance <= FAR_MM and angle <= FAR_DEG:
        return "rigid-frame pairing drift", "intermediate"
    return "rigid-frame pairing drift", "far"


def run_match(steps: list[str] | None) -> int:
    import step_oracle_fidelity as sof

    join_rows = read_csv_rows(JOIN_CSV)
    oracle = sof.load_oracle_jsonl(ORACLE_JSONL)
    oracle_by_step: dict[str, list] = defaultdict(list)
    for solid in oracle:
        oracle_by_step[solid.step_file].append(solid)
    mine = sof.load_exported_dir(EXPORTED_DIR)
    assigned = sof._assign_step_files(mine, dict(oracle_by_step), join_rows)
    poses = sof.walk_poses(W9_DIR, sorted(oracle_by_step))
    done = {row["step_file"] for row in read_jsonl(MATCH_STEPS)} \
        if MATCH_STEPS.is_file() else set()
    wanted = list(steps) if steps else sorted(oracle_by_step)
    if steps:
        # restarting a subset: drop its old rows so the append stays clean
        _drop_rows(MATCH_FACES, "step_file", set(steps))
        _drop_rows(PAIRING, "step_file", set(steps))
        _drop_rows(MATCH_STEPS, "step_file", set(steps))
        done -= set(steps)
    started = time.monotonic()
    for step in wanted:
        if step in done:
            continue
        stats = match_step(step, oracle_by_step[step], assigned.get(step, []),
                           join_rows, poses)
        print(f"match: {step}: paired {stats['solids_paired']}/"
              f"{stats['oracle_solids']} solids, matched {stats['matched_halfcyl']}"
              f"/{stats['oracle_faces']} faces, {dict(stats['unmatched'])} "
              f"({time.monotonic() - started:.0f}s)", file=sys.stderr, flush=True)
    print(f"match: done in {time.monotonic() - started:.0f}s", file=sys.stderr)
    return 0


def _drop_rows(path: Path, key: str, values: set[str]) -> None:
    if not path.is_file():
        return
    rows = [row for row in read_jsonl(path) if row.get(key) not in values]
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, sort_keys=True) + "\n")


# ---------------------------------------------------------------------------
# Inspect mode: lightweight mesh / group / boundary / fit diagnosis
# ---------------------------------------------------------------------------


@contextmanager
def wall_clock_cap(seconds: float | None):
    if not seconds:
        yield
        return

    def handler(signum, frame):  # noqa: ARG001
        raise TimeoutError()

    previous = signal.signal(signal.SIGALRM, handler)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0.0)
        signal.signal(signal.SIGALRM, previous)


def boundary_metrics(vertices, triangles) -> dict[str, Any]:
    """Boundary edges, loops, planar loops, gap proxies, non-manifold edges."""
    uses: dict[tuple[int, int], int] = defaultdict(int)
    for a, b, c in triangles:
        for start, end in ((a, b), (b, c), (c, a)):
            uses[(start, end) if start <= end else (end, start)] += 1
    boundary = [edge for edge, count in uses.items() if count == 1]
    lengths = sorted(math.dist(vertices[a], vertices[b]) for a, b in boundary)
    adjacency: dict[int, list[int]] = defaultdict(list)
    for a, b in boundary:
        adjacency[a].append(b)
        adjacency[b].append(a)
    seen: set[int] = set()
    loops = 0
    planar = 0
    for start in adjacency:
        if start in seen:
            continue
        stack = [start]
        seen.add(start)
        members = []
        while stack:
            current = stack.pop()
            members.append(current)
            for other in adjacency[current]:
                if other not in seen:
                    seen.add(other)
                    stack.append(other)
        loops += 1
        points = [vertices[index] for index in members]
        if len(points) >= 3:
            normal = [0.0, 0.0, 0.0]
            for index, current in enumerate(points):
                following = points[(index + 1) % len(points)]
                normal[0] += (current[1] - following[1]) * (current[2] + following[2])
                normal[1] += (current[2] - following[2]) * (current[0] + following[0])
                normal[2] += (current[0] - following[0]) * (current[1] + following[1])
            norm = math.sqrt(sum(component * component for component in normal))
            if norm > 1e-12:
                unit = [component / norm for component in normal]
                offset = sum(unit[i] * points[0][i] for i in range(3))
                deviation = max(
                    abs(sum(unit[i] * point[i] for i in range(3)) - offset)
                    for point in points)
                if deviation <= 1e-4:
                    planar += 1
    boundary_vertices = sorted({corner for edge in boundary for corner in edge})
    by_coordinate: dict[tuple, int] = defaultdict(int)
    for index in boundary_vertices:
        by_coordinate[vertices[index]] += 1
    duplicate_exact = sum(count - 1 for count in by_coordinate.values()
                          if count > 1)
    return {
        "boundary_edges": len(boundary),
        "boundary_length_mm": sum(lengths),
        "boundary_edge_len_median_mm": (quantile(lengths, 0.5)
                                        if lengths else 0.0),
        "boundary_edge_len_max_mm": max(lengths) if lengths else 0.0,
        "boundary_loops": loops,
        "planar_loops": planar,
        "nonplanar_loops": loops - planar,
        "non_manifold_edges": sum(1 for count in uses.values() if count > 2),
        "duplicate_boundary_vertices": duplicate_exact,
    }


def component_metrics(triangles) -> dict[str, int]:
    """Edge-connected triangle components and how many are open."""
    parent = list(range(len(triangles)))

    def find(item: int) -> int:
        while parent[item] != item:
            parent[item] = parent[parent[item]]
            item = parent[item]
        return item

    def union(left: int, right: int) -> None:
        root_l, root_r = find(left), find(right)
        if root_l != root_r:
            parent[root_r] = root_l

    owner: dict[tuple[int, int], int] = {}
    edge_uses: dict[tuple[int, int], int] = defaultdict(int)
    for position, (a, b, c) in enumerate(triangles):
        for start, end in ((a, b), (b, c), (c, a)):
            edge = (start, end) if start <= end else (end, start)
            edge_uses[edge] += 1
            first = owner.get(edge)
            if first is None:
                owner[edge] = position
            else:
                union(first, position)
    components: dict[int, set[int]] = defaultdict(set)
    for position in range(len(triangles)):
        components[find(position)].add(position)
    open_components = 0
    for positions in components.values():
        local: Counter = Counter()
        for position in positions:
            a, b, c = triangles[position]
            for start, end in ((a, b), (b, c), (c, a)):
                local[(start, end) if start <= end else (end, start)] += 1
        if any(count == 1 for count in local.values()):
            open_components += 1
    return {"n_components": len(components),
            "open_components": open_components}


def shape_class(payload: dict[str, Any]) -> str:
    """Coarse shape of a no-closed-shell part from its measured boundary.

    Explicit precedence, documented in the evidence note:

    * ``non-manifold`` -- an edge is shared by more than two triangles;
    * ``disconnected-shell`` -- every component is open and there is more
      than one;
    * ``planar-cap`` -- a planar boundary loop exists and the cap trial
      actually closed a solid;
    * ``open-sheet`` -- no planar boundary loop at all;
    * ``wide-rim`` -- planar loops exist but no cap/ weld/ orientation
      repair closed the shell (the rim is planar yet too wide or the loop
      is not a simple cap);
    * ``other``.
    """
    if int(payload.get("non_manifold_edges") or 0) > 0:
        return "non-manifold"
    if (int(payload.get("n_components") or 0) > 1
            and int(payload.get("open_components") or 0)
            == int(payload.get("n_components") or 0)):
        return "disconnected-shell"
    if int(payload.get("planar_loops") or 0) > 0 and int(payload.get("closable") or 0):
        return "planar-cap"
    if int(payload.get("planar_loops") or 0) == 0:
        return "open-sheet"
    return "wide-rim"


def inspect_one(stem: str, part_row: dict | None,
                dyn28: dict[str, dict]) -> dict[str, Any]:
    """Decode one CATPart and measure its boundary / rejected face groups."""
    from catpart.geometry.export import export_mesh_with_faces

    path = CATPART_DIR / f"{stem}.CATPart"
    row: dict[str, Any] = {
        "stem": stem,
        "status": (part_row or {}).get("status", "missing"),
        "refusal": (part_row or {}).get("refusal") or "",
        "export_faces": int((part_row or {}).get("n_faces") or 0),
        "export_surfaces": json.dumps((part_row or {}).get("by_surface") or {},
                                      sort_keys=True),
        "elapsed_ms": (part_row or {}).get("elapsed_ms"),
        "diag_source": "none",
        "root_cause_class": "",
        "shape_class": "",
        "rejected_groups": 0,
        "rejected_closed_groups": 0,
        "exact_error": "",
    }
    diag = dyn28.get(stem)
    if diag is not None:
        row.update({key: diag.get(key) for key in (
            "boundary_edges", "boundary_length_mm", "boundary_loops",
            "planar_loops", "nonplanar_loops", "non_manifold_edges",
            "n_components", "open_components",
            "duplicate_boundary_vertices_exact", "t_junctions", "closable",
            "root_cause_class")})
        row["duplicate_boundary_vertices"] = diag.get(
            "duplicate_boundary_vertices_exact")
        row["diag_source"] = "dyn28"
        row["shape_class"] = shape_class({
            **diag,
            "duplicate_boundary_vertices": diag.get(
                "duplicate_boundary_vertices_exact"),
        })
    if not path.is_file():
        row["exact_error"] = "catpart-not-found"
        return row
    started = time.monotonic()
    try:
        with open(path, "rb") as handle:
            data = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
            try:
                _summary, vertices, triangles, groups = export_mesh_with_faces(data)
            finally:
                data.close()
        metrics = boundary_metrics(vertices, triangles)
        metrics.update(component_metrics(triangles))
        if row["diag_source"] == "none":
            row.update(metrics)
            row["root_cause_class"] = "mesh-open"
            row["shape_class"] = (
                shape_class(metrics)
                if failure_class(part_row) == "no-closed-shell" else "")
        else:
            # dyn-28 has the closure trials; the fresh pass adds the gap
            # proxies only (median / max boundary edge length).
            row["boundary_edge_len_median_mm"] = metrics[
                "boundary_edge_len_median_mm"]
            row["boundary_edge_len_max_mm"] = metrics["boundary_edge_len_max_mm"]
        if failure_class(part_row) == "unfitted-faces":
            _inspect_fits(row, vertices, groups)
    except TimeoutError:
        row["exact_error"] = "timeout"
    except Exception as exc:  # noqa: BLE001 - a part defect is a row
        row["exact_error"] = f"{type(exc).__name__}: {exc}"
    row["inspect_ms"] = round((time.monotonic() - started) * 1000.0, 3)
    return row


def _inspect_fits(row: dict[str, Any], vertices, groups) -> None:
    """Fit rejected face groups of the closed components (dyn-27 taxonomy)."""
    import diag_unfitted_faces as duf
    from catpart.brep.surface_fit import refine_face_groups

    refined, fitted = refine_face_groups(vertices, groups)
    rejected = [group for group in refined
                if fitted[(group.face_id, group.component_id)] is None]
    row["rejected_groups"] = len(rejected)
    try:
        from catpart.brep.exact_solid import extract_closed_components

        extraction = extract_closed_components(vertices, refined)
        closed_indices: set[int] = set()
        for solid in extraction.solids:
            for shell in (solid.outer, *solid.voids):
                for face in shell.faces:
                    closed_indices.add(int(face.group))
    except Exception:  # noqa: BLE001 - fall back to every group
        closed_indices = set(range(len(refined)))
    family_counts: Counter = Counter()
    nearest: dict[str, float] = {}
    best_values: list[float] = []
    for index, group in enumerate(refined):
        if index not in closed_indices:
            continue
        if fitted[(group.face_id, group.component_id)] is not None:
            continue
        triangles = duf._triangles_3d(vertices, group)
        if not triangles:
            continue
        classification = duf.classify_face(triangles)
        row["rejected_closed_groups"] += 1
        family_counts[classification["best_family"]] += 1
        if classification["best_family"] != "none":
            best_values.append(classification["best_max_mm"])
            row["best_family"] = classification["best_family"]
            row["best_max_mm"] = min(
                float(row.get("best_max_mm") or math.inf),
                classification["best_max_mm"])
        for family in NEAREST_FAMILIES:
            value = classification["fits"].get(family, {}).get("max", math.inf)
            if family not in nearest or value < nearest[family]:
                nearest[family] = value
    for family in FIT_FAMILIES:
        row[f"fit_{family}"] = family_counts.get(family, 0)
    if nearest:
        family, value = min(nearest.items(), key=lambda item: item[1])
        row["nearest_family"] = family
        row["nearest_max_mm"] = value
    if row.get("best_family") and best_values:
        row["best_max_mm"] = min(best_values)


def run_inspect(limit: int | None, resume: bool, timeout_s: float) -> int:
    population = pareto_population()
    part_rows = load_part_rows()
    stems: dict[str, dict | None] = {}
    for row in population:
        stems.setdefault(row["catpart_stem"], part_rows.get(row["catpart_stem"]))
    dyn28 = dyn28_by_stem()
    done = {row["stem"] for row in read_jsonl(INSPECT_PARTS)} if resume else set()
    pending = [stem for stem in stems if stem not in done]
    if limit is not None:
        pending = pending[:limit]
    started = time.monotonic()
    for index, stem in enumerate(pending, start=1):
        try:
            with wall_clock_cap(timeout_s):
                row = inspect_one(stem, stems[stem], dyn28)
        except TimeoutError:
            row = {"stem": stem, "exact_error": "timeout", "diag_source": "none"}
        append_jsonl(INSPECT_PARTS, row)
        print(f"inspect [{index}/{len(pending)}] {stem} "
              f"{row.get('root_cause_class', '')} "
              f"{row.get('shape_class', '')} "
              f"({time.monotonic() - started:.0f}s)", file=sys.stderr, flush=True)
    return 0


def dyn28_by_stem() -> dict[str, dict]:
    """The TR-1700 no-closed-shell diagnoses of the dyn-28 runtime JSONL."""
    out: dict[str, dict] = {}
    for row in read_jsonl(DYN28_DIAG):
        path = str(row.get("rel_path") or "")
        if "w9-sub" not in path or "tr-1700" not in path:
            continue
        stem = path.rsplit("/", 1)[-1]
        if stem.endswith(".CATPart"):
            stem = stem[: -len(".CATPart")]
        refusal = str(row.get("refusal") or "")
        payload = json.loads(refusal[len("diag:"):]) if refusal.startswith("diag:") \
            else {"refused": refusal}
        payload["stem"] = stem
        out[stem] = payload
    return out


# ---------------------------------------------------------------------------
# Build the committed CSVs
# ---------------------------------------------------------------------------


def build_parts_rows() -> list[dict[str, Any]]:
    population = pareto_population()
    inspected = {row["stem"]: row for row in read_jsonl(INSPECT_PARTS)}
    parts = load_part_rows()
    dyn28 = dyn28_by_stem()
    rows: list[dict[str, Any]] = []
    for entry in population:
        stem = entry["catpart_stem"]
        part = parts.get(stem)
        fresh = inspected.get(stem, {})
        diag = dyn28.get(stem)
        row: dict[str, Any] = {
            "step_file": entry["step_file"],
            "population": entry["population"],
            "rank": entry["rank"],
            "catpart_stem": stem,
            "status": (part or {}).get("status", "missing"),
            "refusal": failure_class(part),
            "oracle_solids": entry["solids"],
            "oracle_faces": entry["faces"],
            "export_faces": (part or {}).get("n_faces", 0),
            "export_surfaces": json.dumps(
                (part or {}).get("by_surface") or {}, sort_keys=True),
            "elapsed_ms": (part or {}).get("elapsed_ms"),
        }
        if fresh:
            for column in PARTS_HEADER:
                if column in fresh and fresh[column] not in (None, ""):
                    row[column] = fresh[column]
            if row["refusal"] != "no-closed-shell":
                row["shape_class"] = ""
        elif diag is not None:
            row.update({
                "diag_source": "dyn28",
                "root_cause_class": diag.get("root_cause_class"),
                "shape_class": shape_class({
                    **diag,
                    "duplicate_boundary_vertices": diag.get(
                        "duplicate_boundary_vertices_exact"),
                }),
                "boundary_edges": diag.get("boundary_edges"),
                "boundary_length_mm": diag.get("boundary_length_mm"),
                "boundary_loops": diag.get("boundary_loops"),
                "planar_loops": diag.get("planar_loops"),
                "nonplanar_loops": diag.get("nonplanar_loops"),
                "non_manifold_edges": diag.get("non_manifold_edges"),
                "n_components": diag.get("n_components"),
                "open_components": diag.get("open_components"),
                "duplicate_boundary_vertices": diag.get(
                    "duplicate_boundary_vertices_exact"),
                "t_junctions": diag.get("t_junctions"),
                "closable": diag.get("closable"),
            })
        rows.append(row)
    rows.sort(key=lambda row: (row["step_file"], row["population"],
                               int(row["rank"]), row["catpart_stem"]))
    return rows


def build_mismatch_rows() -> list[dict[str, Any]]:
    faces = read_jsonl(MATCH_FACES)
    grouped: dict[tuple, list[dict]] = defaultdict(list)
    for face in faces:
        grouped[(
            face["step_file"], face["catpart_stem"], face["surface_type"],
            face["unmatched_reason"], face["mechanism"],
            face["magnitude_band"], face["frame_class"],
        )].append(face)
    rows: list[dict[str, Any]] = []
    for key in sorted(grouped):
        members = grouped[key]
        angles = [float(m["angle_rad"]) for m in members]
        distances = [float(m["distance_mm"]) for m in members]
        row = dict(zip((
            "step_file", "catpart_stem", "surface_type", "unmatched_reason",
            "mechanism", "magnitude_band", "frame_class"), key))
        row.update({
            "n_faces": len(members),
            "angle_p10_deg": fmt(math.degrees(quantile(angles, 0.10))),
            "angle_p50_deg": fmt(math.degrees(quantile(angles, 0.50))),
            "angle_p90_deg": fmt(math.degrees(quantile(angles, 0.90))),
            "angle_max_deg": fmt(math.degrees(quantile(angles, 1.0))),
            "dist_p10_mm": fmt(quantile(distances, 0.10)),
            "dist_p50_mm": fmt(quantile(distances, 0.50)),
            "dist_p90_mm": fmt(quantile(distances, 0.90)),
            "dist_max_mm": fmt(quantile(distances, 1.0)),
        })
        rows.append(row)
    return rows


def build_summary_rows(parts_rows: list[dict[str, Any]],
                       mismatch_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    wave6 = per_step_wave6()
    rows: list[dict[str, Any]] = []

    def add(section: str, key: str, metric: str, value: Any) -> None:
        rows.append({"section": section, "key": key, "metric": metric,
                     "value": fmt(value) if not isinstance(value, str) else value})

    # -- Pareto: per target STEP, the greedy minimum part set ---------------
    by_step: dict[str, list[dict]] = defaultdict(list)
    for row in parts_rows:
        if row["population"] == "target_step":
            by_step[row["step_file"]].append(row)
    for step in sorted(by_step):
        total = int(wave6[step]["oracle_faces_total"])
        matched = int(wave6[step]["faces_matched_halfcyl"])
        need = total // 2 + 1
        candidates = sorted(by_step.get(step, ()),
                            key=lambda row: (-int(row["oracle_faces"]),
                                             -int(row["oracle_solids"]),
                                             row["catpart_stem"]))
        accumulated = matched
        chosen = 0
        for row in candidates:
            if accumulated >= need:
                break
            accumulated += int(row["oracle_faces"])
            chosen += 1
        add("pareto", step, "oracle_faces", total)
        add("pareto", step, "matched_faces", matched)
        add("pareto", step, "pct_matched", fmt(pct(matched, total)))
        add("pareto", step, "faces_needed_for_50pct", need)
        add("pareto", step, "failing_parts", len(candidates))
        add("pareto", step, "all_failing_oracle_faces",
            sum(int(row["oracle_faces"]) for row in candidates))
        add("pareto", step, "max_pct_if_all_failing_fixed",
            fmt(pct(matched + sum(int(row["oracle_faces"])
                                 for row in candidates), total)))
        add("pareto", step, "min_parts_to_flip", chosen)
        add("pareto", step, "projected_faces", accumulated)
        add("pareto", step, "projected_pct", fmt(pct(accumulated, total)))
        add("pareto", step, "reachable",
            int(matched + sum(int(row["oracle_faces"])
                              for row in candidates) > total // 2))
        for rank, row in enumerate(candidates[:max(chosen, 1)], start=1):
            add("pareto_part", f"{step}|{rank}", row["catpart_stem"],
                row["oracle_faces"])

    # -- Part failure taxonomy --------------------------------------------
    for row in parts_rows:
        if row["population"] == "target_step":
            add("part_cause", f"{row['step_file']}|{row['refusal']}",
                row["catpart_stem"], row["oracle_faces"])
    for step in sorted(by_step):
        counts = Counter(row["refusal"] for row in by_step.get(step, ()))
        for cause, count in sorted(counts.items()):
            add("part_cause_count", f"{step}|{cause}", "parts", count)
    for cause, count in sorted(Counter(row["refusal"] for row in parts_rows).items()):
        add("part_cause_count", f"all|{cause}", "parts", count)

    # -- Shape classes ------------------------------------------------------
    classes = Counter(row.get("shape_class") or "" for row in parts_rows)
    for name, count in sorted(classes.items()):
        if name:
            add("shape_class", name, "parts", count)
    sources = Counter(row.get("diag_source") or "none" for row in parts_rows)
    for name, count in sorted(sources.items()):
        add("diag_source", name, "parts", count)

    # -- Mismatch taxonomy -------------------------------------------------
    reasons: Counter = Counter()
    mechanisms: Counter = Counter()
    surfaces: Counter = Counter()
    for row in mismatch_rows:
        n = int(row["n_faces"])
        reasons[row["unmatched_reason"]] += n
        mechanisms[row["mechanism"]] += n
        surfaces[row["surface_type"]] += n
    for reason, count in sorted(reasons.items()):
        add("mismatch_reason", reason, "faces", count)
    for mechanism, count in sorted(mechanisms.items()):
        add("mismatch_mechanism", mechanism, "faces", count)
    for surface, count in sorted(surfaces.items()):
        add("mismatch_surface", surface, "faces", count)
    cells: Counter = Counter()
    for row in mismatch_rows:
        cells[f"{row['step_file']}|{row['surface_type']}|"
              f"{row['unmatched_reason']}|{row['mechanism']}|"
              f"{row['magnitude_band']}"] += int(row["n_faces"])
    for cell, count in sorted(cells.items()):
        add("mismatch_cell", cell, "faces", count)
    for step in sorted({row["step_file"] for row in mismatch_rows}):
        for reason in MISMATCH_REASONS:
            count = sum(int(row["n_faces"]) for row in mismatch_rows
                        if row["step_file"] == step
                        and row["unmatched_reason"] == reason)
            add("mismatch_step", f"{step}|{reason}", "faces", count)

    # -- dyn-26 -> dyn-51 delta (both committed summaries) -----------------
    wave6_summary = {(row["section"], row["key"]): row
                     for row in read_csv_rows(WAVE6_SUMMARY)}
    dyn26_summary = {(row["section"], row["key"]): row
                     for row in read_csv_rows(DYN26_SUMMARY)}
    for reason in MISMATCH_REASONS:
        key = ("unmatched_reason", reason)
        now = int(wave6_summary[key]["wave6_count"])
        before = int(dyn26_summary[key]["count"])
        add("delta", reason, "dyn26", before)
        add("delta", reason, "dyn51", now)
        add("delta", reason, "delta", now - before)
    add("delta", "parts_exported", "dyn26",
        int(dyn26_summary[("part", "parts_exported")]["count"]))
    add("delta", "parts_exported", "dyn51",
        int(wave6_summary[("part", "parts_exported")]["wave6_count"]))
    add("delta", "parts_exported", "delta",
        int(wave6_summary[("part", "parts_exported")]["delta_count"]))
    per_step = read_csv_rows(WAVE6_PER_STEP)
    for row in per_step:
        unmatched_surface = sum(int(row.get(column) or 0) for column in (
            "unmatched_plane", "unmatched_cylindrical", "unmatched_conical",
            "unmatched_spherical", "unmatched_toroidal", "unmatched_bspline",
            "unmatched_other"))
        add("delta_step", f"{row['step_file']}|unmatched_faces", "faces",
            unmatched_surface)
        add("delta_step", f"{row['step_file']}|matched_halfcyl", "delta",
            row.get("delta_faces_matched_halfcyl") or 0)
        add("delta_step", f"{row['step_file']}|parts_exported", "delta",
            row.get("delta_parts_exported") or 0)
    return rows


def run_build() -> int:
    parts_rows = build_parts_rows()
    mismatch_rows = build_mismatch_rows()
    summary_rows = build_summary_rows(parts_rows, mismatch_rows)
    write_csv(OUT_PARTS, PARTS_HEADER, parts_rows)
    write_csv(OUT_MISMATCHES, MISMATCH_HEADER, mismatch_rows)
    write_csv(OUT_SUMMARY, SUMMARY_HEADER, summary_rows)
    print(f"wrote {len(parts_rows)} part rows, {len(mismatch_rows)} mismatch "
          f"rows, {len(summary_rows)} summary rows")
    return 0


# ---------------------------------------------------------------------------
# Summary printer
# ---------------------------------------------------------------------------


def run_summary() -> int:
    parts_rows = read_csv_rows(OUT_PARTS)
    mismatch_rows = read_csv_rows(OUT_MISMATCHES)
    summary = read_csv_rows(OUT_SUMMARY)
    print(f"parts rows: {len(parts_rows)}  mismatch rows: {len(mismatch_rows)}"
          f"  summary rows: {len(summary)}")
    for row in summary:
        if row["section"] in ("pareto", "mismatch_reason",
                              "mismatch_mechanism", "delta"):
            print(f"  {row['section']:<18} {row['key']:<70} "
                  f"{row['metric']:<12} {row['value']}")
    return 0


# ---------------------------------------------------------------------------
# Selftest
# ---------------------------------------------------------------------------


def _selftest_parts() -> list[dict[str, Any]]:
    return [
        {"step_file": "S1", "population": "target_step", "rank": 1,
         "catpart_stem": "a", "status": "refused", "refusal": "no-closed-shell",
         "oracle_solids": 2, "oracle_faces": 30, "diag_source": "dyn28",
         "shape_class": "planar-cap"},
        {"step_file": "S1", "population": "target_step", "rank": 2,
         "catpart_stem": "b", "status": "refused", "refusal": "unfitted-faces",
         "oracle_solids": 1, "oracle_faces": 25, "diag_source": "fresh",
         "shape_class": "open-sheet"},
    ]


def _selftest_mismatches() -> list[dict[str, Any]]:
    return [
        {"step_file": "S1", "catpart_stem": "a", "surface_type": "PLANE",
         "unmatched_reason": "angle_mismatch", "mechanism":
         "rigid-frame pairing drift", "magnitude_band": "far",
         "frame_class": "posed", "n_faces": 3,
         "angle_p50_deg": "0.5", "dist_p50_mm": "0.001"},
        {"step_file": "S1", "catpart_stem": "a",
         "surface_type": "CYLINDRICAL_SURFACE",
         "unmatched_reason": "offset_or_radius_mismatch",
         "mechanism": "surface_fit parameter drift", "magnitude_band":
         "near_miss", "frame_class": "posed", "n_faces": 2, "angle_p50_deg": "0.0", "dist_p50_mm": "0.02"},
    ]


def _summary_value(summary_rows: list[dict], section: str, key: str,
                   metric: str) -> str:
    for row in summary_rows:
        if (row["section"], row["key"], row["metric"]) == (section, key, metric):
            return str(row["value"])
    raise KeyError((section, key, metric))


def run_selftest() -> int:
    """Round-trip the summary aggregates against synthetic detail rows."""
    global WAVE6_PER_STEP, WAVE6_SUMMARY, DYN26_SUMMARY
    with tempfile.TemporaryDirectory(prefix="dyn67-selftest-") as tmp:
        directory = Path(tmp)
        wave6 = directory / "wave6.csv"
        write_csv(wave6, ("step_file", "oracle_faces_total",
                          "faces_matched_halfcyl"),
                  [{"step_file": "S1", "oracle_faces_total": 100,
                    "faces_matched_halfcyl": 20}])
        wave6_summary = directory / "wave6-summary.csv"
        write_csv(wave6_summary,
                  ("section", "key", "wave6_count", "dyn26_count",
                   "delta_count"),
                  [{"section": "unmatched_reason", "key": reason,
                    "wave6_count": 10, "dyn26_count": 5}
                   for reason in MISMATCH_REASONS]
                  + [{"section": "part", "key": "parts_exported",
                      "wave6_count": 9, "dyn26_count": 7, "delta_count": 2}])
        dyn26_summary = directory / "dyn26-summary.csv"
        write_csv(dyn26_summary,
                  ("section", "key", "count", "fraction"),
                  [{"section": "unmatched_reason", "key": reason,
                    "count": 5, "fraction": "0.5"}
                   for reason in MISMATCH_REASONS]
                  + [{"section": "part", "key": "parts_exported",
                      "count": 7, "fraction": ""}])
        saved = (WAVE6_PER_STEP, WAVE6_SUMMARY, DYN26_SUMMARY)
        WAVE6_PER_STEP, WAVE6_SUMMARY, DYN26_SUMMARY = (
            wave6, wave6_summary, dyn26_summary)
        try:
            parts = _selftest_parts()
            mismatches = _selftest_mismatches()
            summary = build_summary_rows(parts, mismatches)
            # Corrupt one detail row: the aggregate must no longer agree.
            broken = [dict(row) for row in mismatches]
            broken[0]["n_faces"] = 99
            broken_summary = build_summary_rows(parts, broken)
        finally:
            WAVE6_PER_STEP, WAVE6_SUMMARY, DYN26_SUMMARY = saved
        if _summary_value(summary, "pareto", "S1", "min_parts_to_flip") != "2":
            raise AssertionError("selftest: greedy minimum part set drift")
        if _summary_value(summary, "pareto", "S1", "projected_faces") != "75":
            raise AssertionError("selftest: projected faces drift")
        if _summary_value(summary, "mismatch_reason", "angle_mismatch",
                          "faces") != "3":
            raise AssertionError("selftest: reason aggregate drift")
        if _summary_value(summary, "mismatch_mechanism",
                          "surface_fit parameter drift", "faces") != "2":
            raise AssertionError("selftest: mechanism aggregate drift")
        # The summary must reproduce from the detail rows, and only from them.
        reason_total = sum(int(row["n_faces"]) for row in mismatches)
        if sum(int(r["value"]) for r in summary
               if r["section"] == "mismatch_reason") != reason_total:
            raise AssertionError("selftest: mismatch rows do not sum to faces")
        if _summary_value(broken_summary, "mismatch_reason", "angle_mismatch",
                          "faces") == "3":
            raise AssertionError("selftest: corruption was not detected")
        # Classification precedence.
        if shape_class({"non_manifold_edges": 1, "n_components": 2,
                        "open_components": 2}) != "non-manifold":
            raise AssertionError("selftest: non-manifold precedence")
        if shape_class({"non_manifold_edges": 0, "n_components": 2,
                        "open_components": 2}) != "disconnected-shell":
            raise AssertionError("selftest: disconnected precedence")
        if shape_class({"non_manifold_edges": 0, "n_components": 1,
                        "open_components": 1, "planar_loops": 1,
                        "closable": 1}) != "planar-cap":
            raise AssertionError("selftest: planar-cap precedence")
        if shape_class({"non_manifold_edges": 0, "n_components": 1,
                        "open_components": 1, "planar_loops": 0}) != "open-sheet":
            raise AssertionError("selftest: open-sheet precedence")
        if shape_class({"non_manifold_edges": 0, "n_components": 1,
                        "open_components": 1, "planar_loops": 1,
                        "closable": 0}) != "wide-rim":
            raise AssertionError("selftest: wide-rim precedence")
    print("selftest ok: pareto greedy set, mismatch aggregates, corruption "
          "detection, shape precedence")
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="diag_tr1700_pareto_blockers", description=__doc__.splitlines()[0])
    parser.add_argument("--match", action="store_true",
                        help="run the paired-solid mismatch forensics")
    parser.add_argument("--inspect", action="store_true",
                        help="run the lightweight part inspection")
    parser.add_argument("--build-csvs", action="store_true",
                        help="rebuild the committed CSVs from runtime JSONL")
    parser.add_argument("--summary", action="store_true",
                        help="print the exact aggregates of the CSVs")
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--step", action="append",
                        help="--match: only these STEPs (repeatable)")
    parser.add_argument("--limit", type=int, help="--inspect: cap parts")
    parser.add_argument("--resume", action="store_true", help="--inspect: skip done")
    parser.add_argument("--part-timeout-s", type=float, default=300.0)
    return parser


def main(argv: Iterable[str] | None = None) -> int:
    args = _parser().parse_args(list(argv) if argv is not None else None)
    if args.selftest:
        return run_selftest()
    if args.match:
        return run_match(args.step)
    if args.inspect:
        return run_inspect(args.limit, args.resume, args.part_timeout_s)
    if args.build_csvs:
        return run_build()
    if args.summary:
        return run_summary()
    _parser().print_help(sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
