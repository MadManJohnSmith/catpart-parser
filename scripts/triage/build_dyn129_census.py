#!/usr/bin/env python3
"""Build the dyn-129 L1/L2 failure census from the pinned fitness report.

The census is one row per uniquely failing Dev file (the 101 L2 failures and
the 6 L1 failures overlap on 4 CATParts, so 103 rows), with the report's
verdict columns, the reference-plane census verdict, and a lightweight E5
diagnostic (record count, linked bodies, winning body, surface classes and
the first face-level blocker).

Every row carries the class' explicit detector limit: what this census does
NOT discriminate.  The diagnostic only reads E5 ``e5 0d`` records through
:mod:`catpart.geometry.e5_planar`'s own record index; it never guesses
geometry and never writes a mesh.

Deterministic: rows sort by sha256, the class table is fixed, and no float
or timestamp reaches the CSV.  Run from the repository root:

    python scripts/triage/build_dyn129_census.py \
        --corpus-root /path/to/corpus \
        --out docs/evidence/data/dyn-129-census.csv
"""

from __future__ import annotations

import argparse
import collections
import csv
import json
import math
import struct
from pathlib import Path

from catpart.geometry import e5_planar

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "fitness/reports/20261212T020324Z-9a461f.json"
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
REFERENCE_CENSUS = ROOT / "docs/evidence/data/reference-plane-only-parts.csv"
OUT = ROOT / "docs/evidence/data/dyn-129-census.csv"

COLUMNS = (
    "sha256",
    "split",
    "path",
    "kind",
    "l1_status",
    "l2_status",
    "failed_check",
    "error_class",
    "disposition",
    "e5_records",
    "e5_linked_bodies",
    "e5_winner_faces",
    "e5_winner_surface_classes",
    "e5_f1_kinds",
    "f1_kind1_seam_identity",
    "e5_first_blocker",
    "detector_does_not_discriminate",
)

#: One explicit line per class: what the census detector cannot decide.
DETECTOR_LIMITS = {
    "stub": (
        "whether a non-V5 payload is a document or a binary stub: only the "
        "container header/magic is checked, never the payload's meaning"
    ),
    "store-ausente": (
        "whether geometry lives in an unlocated nested CATSeeBodyCont/"
        "CATXDocLinkCont stream: only the located store body is inspected"
    ),
    "reference-plane-only": (
        "whether unbounded faces are semantically reference planes or bounded "
        "surfaces trimmed away: only loop parameters are read, never intent"
    ),
    "e5-candidate-0xf1": (
        "fillet kind semantics beyond the measured kind u16 and the underlying "
        "reference class: no surface law is applied, so a kind label is not a "
        "decoded surface"
    ),
    "e5-candidate-no-link": (
        "whether a class-8 body is owned by a non-E5 link (product structure) "
        "or is a reference-plane body: only E5 class-1 links are followed"
    ),
    "e5-candidate-edge": (
        "whether edge/loop tail dialects encode orientation or trim flags: only "
        "the measured tail byte forms are accepted"
    ),
    "no-e5-geometry": (
        "whether another container dialect carries the geometry: only E5 "
        "'e5 0d' records are indexed, so absence here is not absence of shape"
    ),
}


def _f1_kinds(records, winner_faces) -> str:
    """Kind histogram of the winner body's 0xf1 surfaces (tail u16)."""
    kinds = collections.Counter()
    for face_id in winner_faces:
        face = records.get(face_id)
        refs = e5_planar._references(face[1]) if face else None
        if not refs:
            continue
        surface = records.get(refs[0][0])
        if surface is None or surface[0] != 0xF1:
            continue
        surface_refs = e5_planar._references(surface[1])
        if surface_refs is None:
            continue
        tail = surface[1][surface_refs[1] :]
        if len(tail) < 2:
            continue
        kinds[struct.unpack_from("<H", tail, 0)[0]] += 1
    return ";".join(f"{kind}:{count}" for kind, count in sorted(kinds.items()))


def _kind1_seam_identity(records, kinds) -> str:
    """Compare a kind-1 0xf1 p-curve with the paired p-curve's endpoints.

    The 0xf1 p-curve is evaluated on its underlying ref0 cylinder while
    keeping the 0xf1 record id as the surface key (the p-curve references
    that id).  Every edge whose parameter records let two candidate
    p-curves evaluate contributes one pair; a pair matches when both
    endpoints agree within 1e-6.
    """
    pairs = 0
    matches = 0
    worst = 0.0
    for face_id, (record_class, payload) in records.items():
        if record_class != e5_planar.FACE:
            continue
        face_refs = e5_planar._references(payload)
        if not face_refs:
            continue
        surface_id = face_refs[0][0]
        surface = records.get(surface_id)
        if surface is None or surface[0] != 0xF1 or kinds.get(surface_id) != 1:
            continue
        for loop_id in face_refs[0][1:]:
            loop = records.get(loop_id)
            if loop is None or loop[0] != e5_planar.LOOP:
                continue
            loop_refs = e5_planar._references(loop[1])
            if loop_refs is None:
                continue
            edge_refs = list(loop_refs[0])
            if len(edge_refs) % 2 == 1 and edge_refs[-1] == surface_id:
                edge_refs = edge_refs[:-1]
            for _pcurve_id, edge_id in zip(edge_refs[::2], edge_refs[1::2]):
                edge = records.get(edge_id)
                edge_refs2 = e5_planar._references(edge[1]) if edge else None
                if not edge_refs2 or len(edge_refs2[0]) != 5:
                    continue
                curve_id, _v0, _v1, start_id, end_id = edge_refs2[0]
                curve = records.get(curve_id)
                start = records.get(start_id)
                end = records.get(end_id)
                if curve is None or start is None or end is None:
                    continue
                start_values = e5_planar._parameter_map(start[1]) or {}
                end_values = e5_planar._parameter_map(end[1]) or {}
                curve_refs = e5_planar._references(curve[1])
                if curve_refs is None:
                    continue
                flattened = []
                for ref_id in curve_refs[0]:
                    ref = records.get(ref_id)
                    if ref is not None and ref[0] in (
                        e5_planar.CURVE,
                        e5_planar.CIRCLE_CURVE,
                        e5_planar.COMPOSITE_CURVE,
                    ):
                        sub = e5_planar._references(ref[1])
                        if sub is not None:
                            flattened.extend(sub[0])
                            continue
                    flattened.append(ref_id)
                evaluations = []
                for candidate_id in flattened:
                    candidate = records.get(candidate_id)
                    if candidate is None or candidate[0] != e5_planar.PCURVE:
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
                        if kinds.get(candidate_surface_id) != 1:
                            continue
                        underlying_refs = e5_planar._references(candidate_surface[1])
                        if underlying_refs is None:
                            continue
                        underlying = records.get(underlying_refs[0][0])
                        if underlying is None:
                            continue
                        surface_record = underlying
                    else:
                        surface_record = candidate_surface
                    points = e5_planar._pcurve96_points(
                        candidate[1],
                        candidate_surface_id,
                        surface_record,
                        start_parameter,
                        end_parameter,
                        records,
                    )
                    if points is not None:
                        evaluations.append(points[0])
                if len(evaluations) < 2:
                    continue
                first, second = evaluations[0], evaluations[1]
                distance = max(
                    math.dist(first[0], second[0]),
                    math.dist(first[-1], second[-1]),
                )
                pairs += 1
                worst = max(worst, distance)
                if distance <= 1e-6:
                    matches += 1
    if not pairs:
        return ""
    return f"pairs={pairs};match={matches};worst={worst:.6g}"


def _e5_detail(records, winner_faces):
    """Deterministic per-part E5 facts: surfaces and first face blocker."""
    surface_classes = collections.Counter()
    blockers = collections.Counter()
    for face_id in winner_faces:
        face = records.get(face_id)
        refs = e5_planar._references(face[1]) if face else None
        surface_id = refs[0][0] if refs else None
        surface_class = records.get(surface_id, (None,))[0] if surface_id is not None else None
        surface_classes[hex(surface_class) if surface_class is not None else "none"] += 1
        if e5_planar._decode_face(face_id, records) is not None:
            continue
        if surface_class not in (
            e5_planar.PLANE,
            e5_planar.CYLINDER,
            e5_planar.CONE,
            e5_planar.EXTRUSION,
        ):
            blockers[f"surface-{hex(surface_class) if surface_class is not None else 'none'}"] += 1
            continue
        blocker = "loop-record"
        for loop_id in refs[0][1:]:
            loop = records.get(loop_id)
            if loop is None or loop[0] != e5_planar.LOOP:
                continue
            loop_refs = e5_planar._references(loop[1])
            if loop_refs is None:
                continue
            edge_refs = list(loop_refs[0])
            if len(edge_refs) % 2 == 1 and edge_refs[-1] == surface_id:
                edge_refs = edge_refs[:-1]
            for pcurve_id, edge_id in zip(edge_refs[::2], edge_refs[1::2]):
                if e5_planar._decode_edge(pcurve_id, edge_id, records) is None:
                    pcurve = records.get(pcurve_id)
                    blocker = f"edge-pc-{hex(pcurve[0]) if pcurve else 'none'}"
                    break
            else:
                continue
            break
        blockers[blocker] += 1
    surface_text = ";".join(
        f"{name}:{count}" for name, count in sorted(surface_classes.items())
    )
    blocker_text = ";".join(f"{name}:{count}" for name, count in sorted(blockers.items()))
    return surface_text, blocker_text


def _classify(entry, l2, reference_verdict, records, linked, winner_faces):
    if entry.get("classification") != "clean":
        return "stub"
    if (l2 or {}).get("error_class"):
        return "store-ausente"
    if reference_verdict == "reference-plane-only":
        return "reference-plane-only"
    if records is None:
        return "no-e5-geometry"
    if not linked:
        return "e5-candidate-no-link"
    if winner_faces:
        _surfaces, blockers = _e5_detail(records, winner_faces)
        if "surface-0xf1" in blockers:
            return "e5-candidate-0xf1"
    return "e5-candidate-edge"


def build(corpus_root: Path) -> list[dict[str, str]]:
    report = json.loads(REPORT.read_text(encoding="utf-8"))
    manifest = {
        row["sha256"]: row
        for row in csv.DictReader(MANIFEST.open(newline="", encoding="utf-8"))
    }
    reference = {
        row["sha256"]: row["verdict"]
        for row in csv.DictReader(REFERENCE_CENSUS.open(newline="", encoding="utf-8"))
    }
    rows: list[dict[str, str]] = []
    for entry in report["files"]:
        if entry.get("split") != "dev":
            continue
        l2 = entry.get("l2")
        l1_failed = entry.get("classification") != "clean"
        if not l1_failed and (not l2 or l2.get("status") == "pass"):
            continue
        sha = entry["sha256"]
        row: dict[str, str] = {
            "sha256": sha,
            "split": entry["split"],
            "path": entry["path"],
            "kind": entry.get("kind") or "",
            "l1_status": entry.get("classification") or "",
            "l2_status": (l2 or {}).get("status") or "",
            "failed_check": (l2 or {}).get("failed_check") or "",
            "error_class": (l2 or {}).get("error_class") or "",
        }
        manifest_row = manifest.get(sha, {})
        payload = corpus_root / manifest_row["local_path"] if manifest_row else None
        records = None
        linked = []
        winner_faces = []
        if payload is not None and payload.is_file():
            data = payload.read_bytes()
            try:
                records = e5_planar._record_index(data)
            except (IndexError, ValueError, struct.error):
                records = None
            if records:
                linked = e5_planar._linked_bodies(records)
                if linked:
                    max_faces = max(len(faces) for _, faces in linked)
                    winner_faces = next(
                        faces for _, faces in linked if len(faces) == max_faces
                    )
        disposition = _classify(
            entry, l2, reference.get(sha), records, linked, winner_faces
        )
        surfaces, blockers = (
            _e5_detail(records, winner_faces) if records and winner_faces else ("", "")
        )
        f1_kinds = _f1_kinds(records, winner_faces) if records and winner_faces else ""
        kinds_by_id = {}
        if records:
            for record_id, (record_class, payload) in records.items():
                if record_class != 0xF1:
                    continue
                refs = e5_planar._references(payload)
                if refs is not None and len(payload) - refs[1] >= 2:
                    kinds_by_id[record_id] = struct.unpack_from("<H", payload, refs[1])[0]
        seam = _kind1_seam_identity(records, kinds_by_id) if 1 in kinds_by_id.values() else ""
        row.update(
            {
                "disposition": disposition,
                "e5_records": str(len(records) if records else 0),
                "e5_linked_bodies": str(len(linked)),
                "e5_winner_faces": str(len(winner_faces)),
                "e5_winner_surface_classes": surfaces,
                "e5_f1_kinds": f1_kinds,
                "f1_kind1_seam_identity": seam,
                "e5_first_blocker": blockers,
                "detector_does_not_discriminate": DETECTOR_LIMITS[disposition],
            }
        )
        rows.append(row)
    rows.sort(key=lambda row: row["sha256"])
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus-root", type=Path)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument(
        "--check",
        action="store_true",
        help="validate an existing CSV's header/width instead of writing",
    )
    args = parser.parse_args()
    if args.check:
        with args.out.open(newline="", encoding="utf-8") as handle:
            reader = csv.reader(handle)
            header = next(reader)
            if tuple(header) != COLUMNS:
                raise SystemExit(f"header mismatch: {header}")
            count = 0
            for line_no, row in enumerate(reader, 2):
                if len(row) != len(COLUMNS):
                    raise SystemExit(f"{args.out}:{line_no}: width {len(row)}")
                unknown = row[COLUMNS.index("disposition")]
                if unknown not in DETECTOR_LIMITS:
                    raise SystemExit(f"{args.out}:{line_no}: unknown class {unknown}")
                count += 1
        print(f"ok: {args.out} ({count} rows)")
        return 0
    if args.corpus_root is None:
        parser.error("--corpus-root is required unless --check is set")
    rows = build(args.corpus_root)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    counts = collections.Counter(row["disposition"] for row in rows)
    print(f"wrote {args.out} ({len(rows)} rows)")
    for name, count in sorted(counts.items()):
        print(f"  {name}: {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
