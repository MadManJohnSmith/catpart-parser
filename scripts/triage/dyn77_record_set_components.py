#!/usr/bin/env python3
"""dyn-77: opt-in record-set component pilot evidence.

Reads the three dyn-76 CATParts (read-only), exports every record set
through :func:`catpart.geometry.export.export_record_set_components`,
matches each component centroid to a CATIA STEP oracle cylinder axis,
and writes four committed CSVs:

* ``dyn77-record-set-components.csv`` -- one row per component, with its
  LOCAL point/face id counts and its placement.
* ``dyn77-record-set-summary.csv`` -- one row per CATPart: record-set
  count, lattice, oracle match quantiles, OCCT status from the committed
  oracle summary, and the shipped default mesh counts.
* ``dyn77-cohort-preregistered.csv`` -- the pre-registered dev cohort:
  the three dyn-76 products plus a previously-exact and a refused
  control selected by a fixed rule from committed CSVs.
* ``dyn77-tr1700-fidelity-before-after.csv`` -- the 9-step TR-1700
  fidelity matcher's read-only ``--report`` table captured on the base
  commit and on this branch; every metric must be identical.

Nothing here writes a CATIA binary or a STEP file, and held-out v1/v2
are never opened.  Run the checker after::

    .venv/bin/python scripts/triage/check_dyn77_csvs.py
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts" / "triage"))

from catpart.geometry import export  # noqa: E402

CATPART_DIR = (
    Path.home()
    / ".local/state/catpart-parser/w9-sub"
    / "submarine-ssk-tr-1700-s42-ara-san-juan-1.snapshot.20"
    / "Submarine-Tr-1700-S42-Catia"
)
ORACLE_JSONL = (
    Path.home()
    / ".local/state/catpart-parser/coding-plan/runs/dyn-26/oracle_solids.jsonl"
)
ORACLE_STEP = "MD-Control-power-room"
DATA = ROOT / "docs/evidence/data"

PARTS = ("Nut-Z04", "Nut-Z04B", "MD-Div-nut-Midd")

COMPONENT_FIELDS = (
    "catpart_stem",
    "component_id",
    "node_offset",
    "decode_law",
    "element_count",
    "vertex_count",
    "triangle_count",
    "face_id_count",
    "face_ids",
    "centroid_x_mm",
    "centroid_y_mm",
    "centroid_z_mm",
    "bbox_min_x_mm",
    "bbox_min_y_mm",
    "bbox_min_z_mm",
    "bbox_max_x_mm",
    "bbox_max_y_mm",
    "bbox_max_z_mm",
    "manifold",
    "closed",
    "oriented",
    "boundary_edge_count",
    "degenerate_triangles",
    "assigned_oracle_solid_eid",
    "match_distance_mm",
)

SUMMARY_FIELDS = (
    "catpart_stem",
    "catpart_sha256",
    "catpart_bytes",
    "pool_group_count",
    "record_set_count",
    "components_exported",
    "default_export_vertex_count",
    "default_export_triangle_count",
    "lattice_dims",
    "lattice_full",
    "oracle_solids",
    "oracle_matched",
    "oracle_match_min_mm",
    "oracle_match_median_mm",
    "oracle_match_p90_mm",
    "occt_status",
    "occt_volume",
    "conclusion",
)

COHORT_FIELDS = (
    "cohort_role",
    "label",
    "catpart_stem",
    "source_csv",
    "source_id",
    "occt_status",
    "occt_volume",
    "occt_volume_status",
    "file_available",
    "opt_in_run",
    "opt_in_components",
    "notes",
)

FIDELITY_FIELDS = ("step_file", "metric", "before", "after", "delta", "changed")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _quantile(values, q: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return math.nan
    pos = (len(ordered) - 1) * q
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(ordered) - 1)
    frac = pos - lo
    return ordered[lo] * (1.0 - frac) + ordered[hi] * frac


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _line_distance(point, origin, axis) -> float:
    norm = math.sqrt(_dot(axis, axis)) or 1.0
    axis = (axis[0] / norm, axis[1] / norm, axis[2] / norm)
    delta = (point[0] - origin[0], point[1] - origin[1], point[2] - origin[2])
    proj = _dot(delta, axis)
    perp = (
        delta[0] - proj * axis[0],
        delta[1] - proj * axis[1],
        delta[2] - proj * axis[2],
    )
    return math.sqrt(_dot(perp, perp))


def _oracle_axes(stem: str) -> list[dict]:
    """One cylinder axis per oracle solid of ``stem`` in ORACLE_STEP."""
    rows = []
    with ORACLE_JSONL.open() as handle:
        for line in handle:
            row = json.loads(line)
            if row.get("step_file") != ORACLE_STEP:
                continue
            if row.get("product_name") != stem:
                continue
            axis = None
            for face in row.get("faces", ()):
                if face.get("entity") == "CYLINDRICAL_SURFACE" and face.get("axis"):
                    axis = (face["origin"], face["axis"])
                    break
            if axis is not None:
                rows.append(
                    {
                        "solid_eid": row["solid_eid"],
                        "origin": tuple(axis[0]),
                        "axis": tuple(axis[1]),
                    }
                )
    rows.sort(key=lambda item: item["solid_eid"])
    return rows


def _lattice(centroids):
    dims = []
    for axis in range(3):
        dims.append(len({round(c[axis], 4) for c in centroids}))
    full = math.prod(dims) == len(centroids) and len(set(centroids)) == len(centroids)
    if full:
        grid = {
            (round(x, 4), round(y, 4), round(z, 4))
            for x in {round(c[0], 4) for c in centroids}
            for y in {round(c[1], 4) for c in centroids}
            for z in {round(c[2], 4) for c in centroids}
        }
        full = grid == {(round(x, 4), round(y, 4), round(z, 4)) for x, y, z in centroids}
    return dims, full


def _match(components, axes):
    from step_oracle_fidelity import _hungarian

    if not axes:
        return [], [math.nan] * len(components)
    cost = [
        [_line_distance(c.centroid, a["origin"], a["axis"]) for a in axes]
        for c in components
    ]
    # rows = components, cols = axes; pad to square when needed
    if len(components) <= len(axes):
        assign = _hungarian(cost)
    else:
        transposed = [list(col) for col in zip(*cost)]
        assign_t = _hungarian(transposed)
        assign = [None] * len(components)
        for axis_i, comp_i in enumerate(assign_t):
            assign[comp_i] = axis_i
    matched = [axes[a]["solid_eid"] if a is not None else "" for a in assign]
    distances = [
        cost[i][a] if a is not None else math.nan for i, a in enumerate(assign)
    ]
    return matched, distances


def _occt_summary() -> dict:
    out = {}
    with (DATA / "catia-step-oracle-summary.csv").open() as handle:
        for row in csv.DictReader(handle):
            out[row["step_file"]] = row
    return out


def _control_rows():
    with (DATA / "exact-step-wave5-dev-parts.csv").open() as handle:
        rows = list(csv.DictReader(handle))
    exact = sorted(
        (
            r
            for r in rows
            if r["status"] == "exact_ok"
            and not r["occt_statuses"]
            and int(r["n_solids"] or 0) > 0
        ),
        key=lambda r: (r["sha256"], r["local_path"]),
    )[0]
    refused = sorted(
        (r for r in rows if r["status"] == "emitter_refused"),
        key=lambda r: (r["sha256"], r["local_path"]),
    )[0]
    return exact, refused


def build() -> None:
    component_rows = []
    summary_rows = []
    occt = _occt_summary()
    for stem in PARTS:
        path = CATPART_DIR / f"{stem}.CATPart"
        data = path.read_bytes()
        default = export._export_data(data)
        default_summary = default[0]
        result = export.export_record_set_components(data)
        axes = _oracle_axes(stem)
        matched, distances = _match(result.components, axes)
        for comp, eid, distance in zip(result.components, matched, distances):
            component_rows.append(
                {
                    "catpart_stem": stem,
                    "component_id": comp.component_id,
                    "node_offset": comp.node_offset,
                    "decode_law": comp.decode_law,
                    "element_count": comp.element_count,
                    "vertex_count": len(comp.points),
                    "triangle_count": len(comp.triangles),
                    "face_id_count": len({g.face_id for g in comp.face_groups}),
                    "face_ids": ";".join(
                        str(f) for f in sorted({g.face_id for g in comp.face_groups})
                    ),
                    "centroid_x_mm": f"{comp.centroid[0]:.4f}",
                    "centroid_y_mm": f"{comp.centroid[1]:.4f}",
                    "centroid_z_mm": f"{comp.centroid[2]:.4f}",
                    "bbox_min_x_mm": f"{comp.bbox_min[0]:.4f}",
                    "bbox_min_y_mm": f"{comp.bbox_min[1]:.4f}",
                    "bbox_min_z_mm": f"{comp.bbox_min[2]:.4f}",
                    "bbox_max_x_mm": f"{comp.bbox_max[0]:.4f}",
                    "bbox_max_y_mm": f"{comp.bbox_max[1]:.4f}",
                    "bbox_max_z_mm": f"{comp.bbox_max[2]:.4f}",
                    "manifold": int(comp.mesh["manifold"]),
                    "closed": int(comp.mesh["closed"]),
                    "oriented": int(comp.mesh["oriented"]),
                    "boundary_edge_count": comp.mesh["boundary_edge_count"],
                    "degenerate_triangles": comp.degenerate,
                    "assigned_oracle_solid_eid": eid,
                    "match_distance_mm": (
                        f"{distance:.4f}" if not math.isnan(distance) else ""
                    ),
                }
            )
        dims, full = _lattice([c.centroid for c in result.components])
        good = [d for d in distances if not math.isnan(d)]
        summary_rows.append(
            {
                "catpart_stem": stem,
                "catpart_sha256": _sha(data),
                "catpart_bytes": len(data),
                "pool_group_count": result.summary["pool_group_count"],
                "record_set_count": result.summary["composite"]["record_set_count"],
                "components_exported": len(result.components),
                "default_export_vertex_count": default_summary["vertex_count"],
                "default_export_triangle_count": default_summary["triangle_count"],
                "lattice_dims": ";".join(str(d) for d in dims),
                "lattice_full": int(full),
                "oracle_solids": len(axes),
                "oracle_matched": sum(1 for e in matched if e != ""),
                "oracle_match_min_mm": f"{min(good):.4f}" if good else "",
                "oracle_match_median_mm": f"{_quantile(good, 0.5):.4f}" if good else "",
                "oracle_match_p90_mm": f"{_quantile(good, 0.9):.4f}" if good else "",
                "occt_status": occt.get(ORACLE_STEP, {}).get(
                    "occt_volume_status", ""
                ),
                "occt_volume": "",
                "conclusion": (
                    "record-sets-match-oracle-placements"
                    if good and max(good) <= 5.0 and len(good) == len(axes)
                    else "record-sets-partial"
                ),
            }
        )

    # Pre-registered cohort: fixed selection rule, written before the run.
    exact, refused = _control_rows()
    cohort = []
    for stem in PARTS:
        cohort.append(
            {
                "cohort_role": "dyn76-record-sets",
                "label": stem,
                "catpart_stem": stem,
                "source_csv": "tr1700-multibody-source-parts.csv",
                "source_id": f"sha256:{_sha((CATPART_DIR / f'{stem}.CATPart').read_bytes())}",
                "occt_status": occt.get(ORACLE_STEP, {}).get(
                    "occt_volume_status", ""
                ),
                "occt_volume": "",
                "occt_volume_status": "not_committed",
                "file_available": 1,
                "opt_in_run": 1,
                "opt_in_components": next(
                    r["components_exported"]
                    for r in summary_rows
                    if r["catpart_stem"] == stem
                ),
                "notes": (
                    "dyn-76 product; opt-in record-set export run read-only. "
                    "OCCT status is the committed oracle summary row for "
                    f"{ORACLE_STEP}; no OCCT volume is committed there."
                ),
            }
        )
    cohort.append(
        {
            "cohort_role": "previously-exact-control",
            "label": Path(exact["local_path"]).name,
            "catpart_stem": Path(exact["local_path"]).stem,
            "source_csv": "exact-step-wave5-dev-parts.csv",
            "source_id": f"sha256:{exact['sha256']}",
            "occt_status": exact["occt_statuses"] or "ok",
            "occt_volume": "",
            "occt_volume_status": "not_committed",
            "file_available": 0,
            "opt_in_run": 0,
            "opt_in_components": "",
            "notes": (
                "control picked by the fixed rule: status=exact_ok, empty "
                "occt_statuses, n_solids>0, first by (sha256, local_path). "
                "The file is not in this environment, so no opt-in run; its "
                "OCCT status is reported from the committed CSV."
            ),
        }
    )
    cohort.append(
        {
            "cohort_role": "refused-control",
            "label": Path(refused["local_path"]).name,
            "catpart_stem": Path(refused["local_path"]).stem,
            "source_csv": "exact-step-wave5-dev-parts.csv",
            "source_id": f"sha256:{refused['sha256']}",
            "occt_status": refused["occt_statuses"] or "not_emitted",
            "occt_volume": "",
            "occt_volume_status": "not_committed",
            "file_available": 0,
            "opt_in_run": 0,
            "opt_in_components": "",
            "notes": (
                "control picked by the fixed rule: status=emitter_refused, "
                "first by (sha256, local_path). The file is not in this "
                "environment, so no opt-in run; its OCCT status is reported "
                "from the committed CSV."
            ),
        }
    )

    # The 9-step TR-1700 fidelity matcher, read-only report mode, captured
    # on the branch's base commit and on this branch: every metric must be
    # equal (the pilot is opt-in, so the shipped path is untouched).
    base = _base_worktree()
    try:
        before_text = _fidelity_report(base)
    finally:
        _drop_base_worktree(base)
    after_text = _fidelity_report(ROOT)
    before = list(csv.DictReader(before_text.splitlines()))
    after = list(csv.DictReader(after_text.splitlines()))
    fidelity_rows = []
    for b, a in zip(before, after):
        assert b["step_file"] == a["step_file"]
        for key in b:
            if key == "step_file":
                continue
            delta = ""
            changed = int(b[key] != a[key])
            if b[key] and a[key]:
                try:
                    delta = f"{float(a[key]) - float(b[key]):.6g}"
                except ValueError:
                    delta = ""
            fidelity_rows.append(
                {
                    "step_file": b["step_file"],
                    "metric": key,
                    "before": b[key],
                    "after": a[key],
                    "delta": delta,
                    "changed": changed,
                }
            )

    _write(DATA / "dyn77-record-set-components.csv", COMPONENT_FIELDS, component_rows)
    _write(DATA / "dyn77-record-set-summary.csv", SUMMARY_FIELDS, summary_rows)
    _write(DATA / "dyn77-cohort-preregistered.csv", COHORT_FIELDS, cohort)
    _write(
        DATA / "dyn77-tr1700-fidelity-before-after.csv",
        FIDELITY_FIELDS,
        fidelity_rows,
    )
    print(
        f"dyn77: {len(component_rows)} components, "
        f"{len(summary_rows)} parts, {len(cohort)} cohort rows, "
        f"{len(fidelity_rows)} fidelity metrics "
        f"({sum(r['changed'] for r in fidelity_rows)} changed)"
    )


def _base_worktree() -> Path:
    """A detached worktree at the branch's merge-base with origin/main."""
    base = subprocess.run(
        ["git", "-C", str(ROOT), "merge-base", "HEAD", "origin/main"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    path = Path(
        subprocess.run(
            ["mktemp", "-d", "-p", "/tmp/opencode", "dyn77-base.XXXXXX"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    )
    subprocess.run(
        ["git", "-C", str(ROOT), "worktree", "add", "--detach", str(path), base],
        check=True,
        capture_output=True,
        text=True,
    )
    return path


def _drop_base_worktree(path: Path) -> None:
    subprocess.run(
        ["git", "-C", str(ROOT), "worktree", "remove", "--force", str(path)],
        check=False,
        capture_output=True,
        text=True,
    )


def _fidelity_report(worktree: Path) -> str:
    script = worktree / "scripts/triage/step_oracle_fidelity.py"
    join = ROOT / "docs/evidence/data/catia-step-oracle-join.csv"
    proc = subprocess.run(
        [
            sys.executable,
            str(script),
            "--report",
            "--oracle-jsonl",
            str(ORACLE_JSONL),
            "--join-csv",
            str(join),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout


def _write(path: Path, fields, rows) -> None:
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main(argv=None) -> int:
    global CATPART_DIR, ORACLE_JSONL
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catpart-dir", type=Path, default=CATPART_DIR)
    parser.add_argument("--oracle-jsonl", type=Path, default=ORACLE_JSONL)
    args = parser.parse_args(argv)
    CATPART_DIR = args.catpart_dir
    ORACLE_JSONL = args.oracle_jsonl
    build()
    return 0


if __name__ == "__main__":
    sys.exit(main())
