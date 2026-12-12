#!/usr/bin/env python3
"""Shadow census for the 0xf1 fillet family (dyn-140).

Diagnostic only: reads E5 records, never decodes a mesh, never touches the
decoder.  For every Dev part whose winning E5 body contains at least one
0xf1 surface, evaluate, in shadow, whether a kind-1 0xf1 p-curve evaluated
on its underlying ref0 cylinder reproduces the paired p-curve endpoints.

Outputs (deterministic, byte-identical):

* ``dyn-140-f1-shadow-files.csv`` -- one row per file with a 0xf1 winner
* ``dyn-140-f1-shadow-seams.csv`` -- one row per seam edge on a 0xf1 face

Usage::

    python scripts/triage/dyn140_f1_shadow_census.py \
        --corpus-root /home/alan/dev/catpart-corpus --out-dir docs/evidence/data
    python scripts/triage/dyn140_f1_shadow_census.py --check
"""

from __future__ import annotations

import argparse
import collections
import csv
import math
import statistics
import struct
from pathlib import Path

from catpart.geometry import e5_planar

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
OUT_DIR = ROOT / "docs/evidence/data"

FACE = e5_planar.FACE
LOOP = e5_planar.LOOP
EDGE_USE = e5_planar.EDGE_USE
PCURVE = e5_planar.PCURVE
PARAMETER = e5_planar.PARAMETER
PLANE = e5_planar.PLANE
CYLINDER = e5_planar.CYLINDER
CURVE = e5_planar.CURVE
CIRCLE_CURVE = e5_planar.CIRCLE_CURVE
COMPOSITE_CURVE = e5_planar.COMPOSITE_CURVE

TOL = 1e-6

FILE_COLUMNS = (
    "sha256",
    "split",
    "path",
    "winner_faces",
    "f1_faces",
    "f1_kinds",
    "seams_total",
    "seams_evaluable",
    "seams_exact",
    "seams_evaluable_kind1",
    "seams_exact_kind1",
    "worst_residual",
    "median_residual",
    "blocker_counts",
)

SEAM_COLUMNS = (
    "sha256",
    "split",
    "path",
    "face_id",
    "surface_id",
    "f1_kind",
    "edge_id",
    "evaluable",
    "exact",
    "residual",
    "n_candidates",
    "blocker",
)


def _f1_kinds(records, winner_faces):
    kinds = collections.Counter()
    for face_id in winner_faces:
        face = records.get(face_id)
        refs = e5_planar._references(face[1]) if face else None
        if not refs:
            continue
        surface = records.get(refs[0][0])
        if surface is None or surface[0] != 0xF1:
            continue
        srefs = e5_planar._references(surface[1])
        if srefs is None or len(surface[1]) - srefs[1] < 2:
            continue
        kinds[struct.unpack_from("<H", surface[1], srefs[1])[0]] += 1
    return ";".join(f"{k}:{v}" for k, v in sorted(kinds.items()))


def _kind_of_surface(records, surface_id):
    surface = records.get(surface_id)
    if surface is None or surface[0] != 0xF1:
        return None
    refs = e5_planar._references(surface[1])
    if refs is None or len(surface[1]) - refs[1] < 2:
        return None
    return struct.unpack_from("<H", surface[1], refs[1])[0]


def evaluate_file(records, winner_faces, sha, split, path):
    kinds_by_id = {}
    for rid, (rc, payload) in records.items():
        if rc != 0xF1:
            continue
        refs = e5_planar._references(payload)
        if refs is not None and len(payload) - refs[1] >= 2:
            kinds_by_id[rid] = struct.unpack_from("<H", payload, refs[1])[0]

    seam_rows = []
    blocker_counts = collections.Counter()
    residuals_kind1 = []
    seams_total = 0
    seams_evaluable = 0
    seams_exact = 0
    seams_evaluable_kind1 = 0
    seams_exact_kind1 = 0

    for face_id in winner_faces:
        face = records.get(face_id)
        face_refs = e5_planar._references(face[1]) if face else None
        if not face_refs:
            continue
        surface_id = face_refs[0][0]
        surface = records.get(surface_id)
        if surface is None or surface[0] != 0xF1:
            continue
        kind = kinds_by_id.get(surface_id)
        for loop_id in face_refs[0][1:]:
            loop = records.get(loop_id)
            if loop is None or loop[0] != LOOP:
                continue
            loop_refs = e5_planar._references(loop[1])
            if loop_refs is None:
                continue
            edge_refs = list(loop_refs[0])
            if len(edge_refs) % 2 == 1 and edge_refs and edge_refs[-1] == surface_id:
                edge_refs = edge_refs[:-1]
            for pcurve_id, edge_id in zip(edge_refs[::2], edge_refs[1::2]):
                seams_total += 1
                edge = records.get(edge_id)
                edge_refs2 = e5_planar._references(edge[1]) if edge else None

                # tail 0x29 detection
                tail_bytes = b""
                if edge is not None:
                    er = e5_planar._references(edge[1])
                    if er is not None:
                        tail_bytes = edge[1][er[1]:]

                evaluable = False
                exact = False
                residual = ""
                n_candidates = 0
                blocker = ""

                if kind == 2:
                    blocker = "torus-path-kind2"
                elif kind == 3:
                    blocker = "corner-patch-kind3"
                else:
                    if edge_refs2 is None or len(edge_refs2[0]) != 5:
                        blocker = "edge-ref-shape"
                    elif tail_bytes and tail_bytes[:1] == b"\x29":
                        blocker = "tail-0x29"
                    else:
                        curve_id, _v0, _v1, start_id, end_id = edge_refs2[0]
                        curve = records.get(curve_id)
                        start = records.get(start_id)
                        end = records.get(end_id)
                        if curve is None or start is None or end is None:
                            blocker = "missing-records"
                        else:
                            start_values = e5_planar._parameter_map(start[1]) or {}
                            end_values = e5_planar._parameter_map(end[1]) or {}
                            curve_refs = e5_planar._references(curve[1])
                            if curve_refs is None:
                                blocker = "curve-refs"
                            else:
                                flattened = []
                                for ref_id in curve_refs[0]:
                                    ref = records.get(ref_id)
                                    if ref is not None and ref[0] in (
                                        CURVE,
                                        CIRCLE_CURVE,
                                        COMPOSITE_CURVE,
                                    ):
                                        sub = e5_planar._references(ref[1])
                                        if sub is not None:
                                            flattened.extend(sub[0])
                                            continue
                                    flattened.append(ref_id)
                                evaluations = []
                                for candidate_id in flattened:
                                    candidate = records.get(candidate_id)
                                    if candidate is None or candidate[0] != PCURVE:
                                        continue
                                    candidate_refs = e5_planar._references(candidate[1])
                                    if not candidate_refs or len(candidate_refs[0]) != 1:
                                        continue
                                    candidate_surface_id = candidate_refs[0][0]
                                    candidate_surface = records.get(candidate_surface_id)
                                    if candidate_surface is None:
                                        continue
                                    start_parameter = start_values.get(candidate_id)
                                    end_parameter = end_values.get(candidate_id)
                                    if start_parameter is None or end_parameter is None:
                                        continue
                                    if candidate_surface[0] == 0xF1:
                                        if kinds_by_id.get(candidate_surface_id) != 1:
                                            continue
                                        underlying_refs = e5_planar._references(candidate_surface[1])
                                        if underlying_refs is None:
                                            continue
                                        underlying = records.get(underlying_refs[0][0])
                                        if underlying is None or underlying[0] != CYLINDER:
                                            blocker = "underlying-not-cylinder"
                                            continue
                                        surface_record = underlying
                                    else:
                                        surface_record = candidate_surface
                                    pts = e5_planar._pcurve96_points(
                                        candidate[1],
                                        candidate_surface_id,
                                        surface_record,
                                        start_parameter,
                                        end_parameter,
                                        records,
                                    )
                                    if pts is not None:
                                        evaluations.append(pts[0])
                                n_candidates = len(evaluations)
                                if len(evaluations) >= 2:
                                    first, second = evaluations[0], evaluations[1]
                                    distance = max(
                                        math.dist(first[0], second[0]),
                                        math.dist(first[-1], second[-1]),
                                    )
                                    evaluable = True
                                    exact = distance <= TOL
                                    residual = f"{distance:.12g}"
                                    if kind == 1:
                                        residuals_kind1.append(distance)
                                else:
                                    if not blocker:
                                        blocker = "not-evaluable"

                if evaluable:
                    seams_evaluable += 1
                    if exact:
                        seams_exact += 1
                    if kind == 1:
                        seams_evaluable_kind1 += 1
                        if exact:
                            seams_exact_kind1 += 1
                else:
                    if blocker:
                        blocker_counts[blocker] += 1

                seam_rows.append(
                    {
                        "sha256": sha,
                        "split": split,
                        "path": path,
                        "face_id": str(face_id),
                        "surface_id": str(surface_id),
                        "f1_kind": str(kind) if kind is not None else "",
                        "edge_id": str(edge_id),
                        "evaluable": "1" if evaluable else "0",
                        "exact": "1" if exact else "0",
                        "residual": residual,
                        "n_candidates": str(n_candidates),
                        "blocker": blocker,
                    }
                )

    if residuals_kind1:
        worst = max(residuals_kind1)
        median = statistics.median(residuals_kind1)
    else:
        worst = 0.0
        median = 0.0

    file_row = {
        "sha256": sha,
        "split": split,
        "path": path,
        "winner_faces": str(len(winner_faces)),
        "f1_faces": str(sum(1 for fid in winner_faces if (records.get(fid) and e5_planar._references(records[fid][1]) and records.get(e5_planar._references(records[fid][1])[0][0], (None,))[0] == 0xF1))),
        "f1_kinds": _f1_kinds(records, winner_faces),
        "seams_total": str(seams_total),
        "seams_evaluable": str(seams_evaluable),
        "seams_exact": str(seams_exact),
        "seams_evaluable_kind1": str(seams_evaluable_kind1),
        "seams_exact_kind1": str(seams_exact_kind1),
        "worst_residual": f"{worst:.12g}",
        "median_residual": f"{median:.12g}",
        "blocker_counts": ";".join(f"{k}:{v}" for k, v in sorted(blocker_counts.items())),
    }
    return file_row, seam_rows


def build(corpus_root: Path):
    manifest = list(csv.DictReader(MANIFEST.open(newline="", encoding="utf-8")))
    file_rows = []
    all_seam_rows = []
    for mrow in manifest:
        if mrow.get("split") != "dev":
            continue
        if mrow.get("kind") != "part":
            continue
        sha = mrow["sha256"]
        local_path = mrow.get("local_path", "")
        payload = corpus_root / local_path if local_path else None
        if payload is None or not payload.is_file():
            continue
        data = payload.read_bytes()
        try:
            records = e5_planar._record_index(data)
        except (IndexError, ValueError, struct.error):
            records = None
        if not records:
            continue
        linked = e5_planar._linked_bodies(records)
        if not linked:
            continue
        max_faces = max(len(faces) for _, faces in linked)
        winner_faces = next(faces for _, faces in linked if len(faces) == max_faces)
        # only files with 0xf1 in winner
        has_f1 = any(
            (records.get(fid) is not None)
            and (e5_planar._references(records[fid][1]) is not None)
            and records.get(e5_planar._references(records[fid][1])[0][0], (None,))[0] == 0xF1
            for fid in winner_faces
        )
        if not has_f1:
            continue
        path = mrow.get("path", "")
        fr, sr = evaluate_file(records, winner_faces, sha, "dev", path)
        file_rows.append(fr)
        all_seam_rows.extend(sr)
    file_rows.sort(key=lambda r: r["sha256"])
    all_seam_rows.sort(key=lambda r: (r["sha256"], r["face_id"], r["edge_id"]))
    return file_rows, all_seam_rows


def write_csvs(out_dir, file_rows, seam_rows):
    out_dir.mkdir(parents=True, exist_ok=True)
    file_path = out_dir / "dyn-140-f1-shadow-files.csv"
    seam_path = out_dir / "dyn-140-f1-shadow-seams.csv"
    with file_path.open("w", newline="", encoding="utf-8") as handle:
        w = csv.DictWriter(handle, fieldnames=FILE_COLUMNS, lineterminator="\n")
        w.writeheader()
        w.writerows(file_rows)
    with seam_path.open("w", newline="", encoding="utf-8") as handle:
        w = csv.DictWriter(handle, fieldnames=SEAM_COLUMNS, lineterminator="\n")
        w.writeheader()
        w.writerows(seam_rows)
    return file_path, seam_path


def check(out_dir=None):
    out_dir = out_dir or OUT_DIR
    for name, cols in (
        ("dyn-140-f1-shadow-files.csv", FILE_COLUMNS),
        ("dyn-140-f1-shadow-seams.csv", SEAM_COLUMNS),
    ):
        p = out_dir / name
        if not p.is_file():
            raise SystemExit(f"missing {p}")
        with p.open(newline="", encoding="utf-8") as handle:
            reader = csv.reader(handle)
            header = next(reader)
            if tuple(header) != cols:
                raise SystemExit(f"{p}: header mismatch")
            count = 0
            for line_no, row in enumerate(reader, 2):
                if len(row) != len(cols):
                    raise SystemExit(f"{p}:{line_no}: width {len(row)}")
                count += 1
        print(f"ok: {p} ({count} rows)")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus-root", type=Path)
    parser.add_argument("--out-dir", type=Path, default=OUT_DIR)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.check:
        return check(args.out_dir)
    if args.corpus_root is None:
        parser.error("--corpus-root is required unless --check is set")
    file_rows, seam_rows = build(args.corpus_root)
    write_csvs(args.out_dir, file_rows, seam_rows)
    print(f"wrote {len(file_rows)} files, {len(seam_rows)} seams")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
