#!/usr/bin/env python3
"""Build the dyn-130 TR-1700 paired-solid mismatch diagnosis CSVs.

Phase 1 is a diagnosis of the dyn-51 wave-6 mismatch taxonomy
(``offset_or_radius_mismatch`` 7,484 and ``angle_mismatch`` 638 among
paired solids).  Nothing here runs the corpus or the matcher: every value
is read from committed CSVs and re-aggregated deterministically.

Inputs (committed):

* ``issue83-wave6-per-step.csv`` / ``issue83-wave6-summary.csv`` -- the
  wave-6 verdict and its unmatched-reason taxonomy;
* ``dyn77-tr1700-fidelity-before-after.csv`` -- per-STEP declared unit and
  unit scale before/after dyn-77;
* ``catia-step-oracle-summary.csv`` -- per-STEP join scale and unit clause;
* ``w9-step-oracle-join-claims.csv`` -- instance-level pose walk status;
* ``catia-step-oracle-join.csv`` -- product -> CATPart ownership and faces;
* ``dyn77-record-set-summary.csv`` / ``dyn77-record-set-components.csv`` --
  the 92 decoded record-set components and their oracle-solid matches.

Outputs (committed, ``docs/evidence/data/dyn-130-*.csv``):

* ``dyn-130-paired-population.csv`` -- paired solids and faces per STEP;
* ``dyn-130-mismatch-taxonomy.csv`` -- mismatch reason x surface with the
  dyn-26 comparison, against the paired population;
* ``dyn-130-ceiling.csv`` -- the arithmetic ceiling of fixing every
  mismatch inside today's paired population;
* ``dyn-130-unit-frame.csv`` -- unit/scale per STEP (rules out unit drift);
* ``dyn-130-pose-keying.csv`` -- pose walk status per STEP;
* ``dyn-130-placement-evidence.csv`` -- the three record-set CATParts whose
  decoded components match distinct oracle solids;
* ``dyn-130-subcauses.csv`` -- the sub-cause ledger with evidence class.
"""

from __future__ import annotations

import argparse
import csv
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"

WAVE6_PER_STEP = DATA / "issue83-wave6-per-step.csv"
WAVE6_SUMMARY = DATA / "issue83-wave6-summary.csv"
DYN77_FIDELITY = DATA / "dyn77-tr1700-fidelity-before-after.csv"
ORACLE_SUMMARY = DATA / "catia-step-oracle-summary.csv"
W9_CLAIMS = DATA / "w9-step-oracle-join-claims.csv"
JOIN = DATA / "catia-step-oracle-join.csv"
RECORD_SET_SUMMARY = DATA / "dyn77-record-set-summary.csv"
RECORD_SET_COMPONENTS = DATA / "dyn77-record-set-components.csv"

OUT_PAIRED = DATA / "dyn-130-paired-population.csv"
OUT_TAXONOMY = DATA / "dyn-130-mismatch-taxonomy.csv"
OUT_CEILING = DATA / "dyn-130-ceiling.csv"
OUT_UNIT = DATA / "dyn-130-unit-frame.csv"
OUT_POSE = DATA / "dyn-130-pose-keying.csv"
OUT_PLACEMENT = DATA / "dyn-130-placement-evidence.csv"
OUT_SUBCAUSES = DATA / "dyn-130-subcauses.csv"

#: Unmatched reasons that are NOT a missing export.
MISMATCH_REASONS = (
    "angle_mismatch",
    "offset_or_radius_mismatch",
    "extra_or_missing_face_count",
    "frame_unaligned",
)
SURFACES = (
    "PLANE",
    "CYLINDRICAL_SURFACE",
    "CONICAL_SURFACE",
    "SPHERICAL_SURFACE",
    "TOROIDAL_SURFACE",
    "B_SPLINE_SURFACE_WITH_KNOTS",
    "UNKNOWN",
)
RECORD_SET_PARTS = ("Nut-Z04", "Nut-Z04B", "MD-Div-nut-Midd")

PAIRED_HEADER = [
    "step_file", "oracle_solids", "solids_paired", "paired_solid_fraction",
    "oracle_faces", "matched_halfcyl", "pct_faces_halfcyl",
    "issue83_step_halfcyl",
]
TAXONOMY_HEADER = [
    "scope", "key", "faces", "dyn26_faces", "delta_faces",
    "share_of_mismatch", "share_of_paired_faces",
]
CEILING_HEADER = ["metric", "value", "denominator", "fraction"]
UNIT_HEADER = [
    "step_file", "declared_unit_before", "declared_unit_after",
    "unit_scale_before", "unit_scale_after", "unit_changed",
    "join_scale", "unit_clause",
]
POSE_HEADER = [
    "step_file", "instances", "identity", "placed_identity",
    "placed_rotated", "undecodable", "no_walk_row", "pose_unresolved",
    "moved_but_undecodable", "max_rotation_error_deg",
    "max_position_error_raw",
]
PLACEMENT_HEADER = [
    "catpart_stem", "step_files", "join_faces", "oracle_solids",
    "oracle_matched", "components_exported", "distinct_assigned_solids",
    "match_min_mm", "match_median_mm", "match_p90_mm", "lattice_full",
]
SUBCAUSE_HEADER = [
    "subcause", "evidence_class", "measured_faces", "upper_bound_faces",
    "status", "evidence_source", "explanation",
]


def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def fmt(value: int | float) -> str:
    if isinstance(value, int):
        return str(value)
    return f"{value:.10g}"


def write_csv(path: Path, header: list[str],
              rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(header)
        for row in rows:
            writer.writerow([row.get(column, "") for column in header])


def summary_counts(rows: list[dict[str, str]]) -> dict[tuple[str, str], int]:
    return {(row["section"], row["key"]): int(row["wave6_count"])
            for row in rows}


def summary_dyn26(rows: list[dict[str, str]]) -> dict[tuple[str, str], int]:
    return {(row["section"], row["key"]): int(row["dyn26_count"])
            for row in rows}


def mismatch_total(counts: dict[tuple[str, str], int]) -> int:
    return sum(counts[("unmatched_reason", reason)]
               for reason in MISMATCH_REASONS)


# ---------------------------------------------------------------------------
# Tables
# ---------------------------------------------------------------------------


def paired_population(per_step: list[dict[str, str]],
                      counts: dict[tuple[str, str], int]) -> list[dict]:
    rows: list[dict] = []
    for row in per_step:
        oracle_solids = int(row["oracle_solids"])
        paired = int(row["solids_paired"])
        rows.append({
            "step_file": row["step_file"],
            "oracle_solids": oracle_solids,
            "solids_paired": paired,
            "paired_solid_fraction": fmt(
                paired / oracle_solids if oracle_solids else 0.0),
            "oracle_faces": int(row["oracle_faces_total"]),
            "matched_halfcyl": int(row["faces_matched_halfcyl"]),
            "pct_faces_halfcyl": row["pct_faces_halfcyl"],
            "issue83_step_halfcyl": int(row["issue83_step_halfcyl"]),
        })
    oracle_solids = sum(int(row["oracle_solids"]) for row in per_step)
    paired = sum(int(row["solids_paired"]) for row in per_step)
    oracle_faces = sum(int(row["oracle_faces_total"]) for row in per_step)
    matched = counts[("faces", "matched_halfcyl")]
    rows.append({
        "step_file": "TOTAL",
        "oracle_solids": oracle_solids,
        "solids_paired": paired,
        "paired_solid_fraction": fmt(paired / oracle_solids),
        "oracle_faces": oracle_faces,
        "matched_halfcyl": matched,
        "pct_faces_halfcyl": fmt(100.0 * matched / oracle_faces),
        "issue83_step_halfcyl": sum(
            1 for row in per_step if int(row["issue83_step_halfcyl"])),
    })
    return rows


def mismatch_taxonomy(summary: list[dict[str, str]],
                      counts: dict[tuple[str, str], int],
                      dyn26: dict[tuple[str, str], int],
                      paired_faces: int) -> list[dict]:
    total = mismatch_total(counts)
    rows: list[dict] = []
    for reason in MISMATCH_REASONS:
        faces = counts[("unmatched_reason", reason)]
        before = dyn26[("unmatched_reason", reason)]
        rows.append({
            "scope": "reason",
            "key": reason,
            "faces": faces,
            "dyn26_faces": before,
            "delta_faces": faces - before,
            "share_of_mismatch": fmt(faces / total),
            "share_of_paired_faces": fmt(faces / paired_faces),
        })
    present = {(row["section"], row["key"]) for row in summary}
    for surface in SURFACES:
        for reason in MISMATCH_REASONS:
            key = f"{surface}|{reason}"
            if ("unmatched_surface_reason", key) not in present:
                continue
            faces = counts[("unmatched_surface_reason", key)]
            before = dyn26[("unmatched_surface_reason", key)]
            if not faces and not before:
                continue
            rows.append({
                "scope": "surface_reason",
                "key": key,
                "faces": faces,
                "dyn26_faces": before,
                "delta_faces": faces - before,
                "share_of_mismatch": fmt(faces / total),
                "share_of_paired_faces": fmt(faces / paired_faces),
            })
    return rows


def ceiling(counts: dict[tuple[str, str], int],
            per_step: list[dict[str, str]]) -> list[dict]:
    oracle = counts[("faces", "oracle_total")]
    matched = counts[("faces", "matched_halfcyl")]
    strict = sum(int(row["faces_matched_strict"]) for row in per_step)
    mismatch = mismatch_total(counts)
    paired = matched + mismatch
    oracle_solids = sum(int(row["oracle_solids"]) for row in per_step)
    paired_solids = sum(int(row["solids_paired"]) for row in per_step)
    rows = [
        ("paired_faces", paired, oracle),
        ("matched_faces", matched, oracle),
        ("matched_strict_faces", strict, oracle),
        ("halfcyl_equivalence_credit", matched - strict, oracle),
        ("mismatch_faces", mismatch, paired),
        ("max_matched_if_all_mismatch_fixed", paired, oracle),
        ("paired_solids", paired_solids, oracle_solids),
        ("exported_parts", counts[("part", "parts_exported")],
         counts[("part", "parts_total")]),
        ("extra_or_missing_faces",
         counts[("unmatched_reason", "extra_or_missing_face_count")], mismatch),
        ("frame_unaligned_faces",
         counts[("unmatched_reason", "frame_unaligned")], mismatch),
        ("steps_over_50_halfcyl", counts[("verdict", "steps_over_50_halfcyl")],
         9),
        ("steps_required_for_issue83", 5, 9),
    ]
    return [{"metric": name, "value": value, "denominator": denominator,
             "fraction": fmt(value / denominator)}
            for name, value, denominator in rows]


def unit_frame(per_step: list[dict[str, str]], fidelity: list[dict[str, str]],
               oracle: list[dict[str, str]]) -> list[dict]:
    steps = [row["step_file"] for row in per_step]
    fid = {(row["step_file"], row["metric"]): row for row in fidelity}
    orc = {row["step_file"]: row for row in oracle}
    rows: list[dict] = []
    changed = 0
    for step in steps:
        unit = fid[(step, "declared_unit")]
        scale = fid[(step, "unit_scale")]
        delta = int(scale["delta"] or 0)
        changed += 1 if delta else 0
        rows.append({
            "step_file": step,
            "declared_unit_before": unit["before"],
            "declared_unit_after": unit["after"],
            "unit_scale_before": scale["before"],
            "unit_scale_after": scale["after"],
            "unit_changed": 1 if delta else 0,
            "join_scale": orc[step]["join_scale"],
            "unit_clause": orc[step]["unit_clause"],
        })
    rows.append({
        "step_file": "TOTAL",
        "declared_unit_before": "",
        "declared_unit_after": "",
        "unit_scale_before": "",
        "unit_scale_after": "",
        "unit_changed": changed,
        "join_scale": "mixed",
        "unit_clause": "mixed",
    })
    return rows


def pose_keying(claims: list[dict[str, str]]) -> list[dict]:
    by_step: dict[str, list[dict[str, str]]] = {}
    for row in claims:
        by_step.setdefault(row["step_file"], []).append(row)
    rows: list[dict] = []
    totals = Counter()
    for step in sorted(by_step):
        group = by_step[step]
        statuses = Counter(row["walk_status"] for row in group)
        rotations = [float(row["rotation_error_deg"]) for row in group
                     if row["rotation_error_deg"] not in ("", "n/a")]
        positions = [float(row["position_error_raw"]) for row in group
                     if row["position_error_raw"] not in ("", "n/a")]
        moved_undecodable = sum(
            1 for row in group
            if row["walk_status"] == "undecodable"
            and row["step_transform"] == "rotated")
        row = {
            "step_file": step,
            "instances": len(group),
            "identity": statuses["identity"],
            "placed_identity": sum(
                1 for r in group if r["walk_status"] == "placed"
                and r["step_transform"] == "identity"),
            "placed_rotated": sum(
                1 for r in group if r["walk_status"] == "placed"
                and r["step_transform"] == "rotated"),
            "undecodable": statuses["undecodable"],
            "no_walk_row": statuses["no-walk-row"],
            "pose_unresolved": statuses["undecodable"] + statuses[
                "no-walk-row"],
            "moved_but_undecodable": moved_undecodable,
            "max_rotation_error_deg": fmt(max(rotations)) if rotations else "",
            "max_position_error_raw": fmt(max(positions)) if positions else "",
        }
        totals.update(statuses)
        rows.append(row)
    rows.append({
        "step_file": "TOTAL",
        "instances": len(claims),
        "identity": totals["identity"],
        "placed_identity": sum(1 for r in claims
                               if r["walk_status"] == "placed"
                               and r["step_transform"] == "identity"),
        "placed_rotated": sum(1 for r in claims
                              if r["walk_status"] == "placed"
                              and r["step_transform"] == "rotated"),
        "undecodable": totals["undecodable"],
        "no_walk_row": totals["no-walk-row"],
        "pose_unresolved": totals["undecodable"] + totals["no-walk-row"],
        "moved_but_undecodable": sum(
            1 for r in claims if r["walk_status"] == "undecodable"
            and r["step_transform"] == "rotated"),
        "max_rotation_error_deg": fmt(max(
            float(r["rotation_error_deg"]) for r in claims
            if r["rotation_error_deg"] not in ("", "n/a"))),
        "max_position_error_raw": fmt(max(
            float(r["position_error_raw"]) for r in claims
            if r["position_error_raw"] not in ("", "n/a"))),
    })
    return rows


def placement_evidence(join: list[dict[str, str]],
                       summary: list[dict[str, str]],
                       components: list[dict[str, str]]) -> list[dict]:
    summ = {row["catpart_stem"]: row for row in summary}
    assigned: dict[str, set[str]] = {}
    for row in components:
        if row["assigned_oracle_solid_eid"] not in ("", "n/a"):
            assigned.setdefault(row["catpart_stem"], set()).add(
                row["assigned_oracle_solid_eid"])
    rows: list[dict] = []
    for part in RECORD_SET_PARTS:
        owned = [row for row in join if row["product_name"] == part]
        step_faces = ";".join(
            f"{row['step_file']}:{row['n_faces']}" for row in owned)
        row = summ[part]
        rows.append({
            "catpart_stem": part,
            "step_files": step_faces,
            "join_faces": sum(int(r["n_faces"]) for r in owned),
            "oracle_solids": row["oracle_solids"],
            "oracle_matched": row["oracle_matched"],
            "components_exported": row["components_exported"],
            "distinct_assigned_solids": len(assigned.get(part, set())),
            "match_min_mm": row["oracle_match_min_mm"],
            "match_median_mm": row["oracle_match_median_mm"],
            "match_p90_mm": row["oracle_match_p90_mm"],
            "lattice_full": row["lattice_full"],
        })
    return rows


def subcauses(counts: dict[tuple[str, str], int]) -> list[dict]:
    mismatch = mismatch_total(counts)
    return [
        {
            "subcause": "pose_placement_keying",
            "evidence_class": "proven-mechanism-unmeasured-magnitude",
            "measured_faces": "",
            "upper_bound_faces": mismatch,
            "status": "dominant-hypothesis",
            "evidence_source": (
                "2026-12-07-tr1700-pareto-blockers.md; dyn-73 commit "
                "adea689; dyn-130-placement-evidence.csv; "
                "dyn-130-pose-keying.csv"),
            "explanation": (
                "the matcher applies one product pose to every oracle solid "
                "of that product; issue83_verdict.evaluate_step_instances "
                "calls transform_for() without the occurrence index, so a "
                "per-occurrence list always resolves to occurrence 0, and "
                "multi-solid CATParts have no per-solid placement at all"),
        },
        {
            "subcause": "unit_or_scale",
            "evidence_class": "ruled-out",
            "measured_faces": 0,
            "upper_bound_faces": 0,
            "status": "ruled-out",
            "evidence_source": (
                "dyn-130-unit-frame.csv; "
                "dyn77-tr1700-fidelity-before-after.csv; "
                "catia-step-oracle-summary.csv"),
            "explanation": (
                "the declared unit and unit scale are unchanged by dyn-77 "
                "on all nine STEPs, and each STEP's join scale is explicit"),
        },
        {
            "subcause": "frame_unaligned",
            "evidence_class": "measured",
            "measured_faces": counts[("unmatched_reason", "frame_unaligned")],
            "upper_bound_faces": counts[("unmatched_reason", "frame_unaligned")],
            "status": "minor",
            "evidence_source": "dyn-130-mismatch-taxonomy.csv",
            "explanation": (
                "only the identity-pose fallback faces beyond 1 mm are "
                "labelled frame_unaligned; they are a subset of the pose "
                "problem, not a separate one"),
        },
        {
            "subcause": "half_cylinder_equivalence_limit",
            "evidence_class": "bounded",
            "measured_faces": "",
            "upper_bound_faces": counts[
                ("unmatched_reason", "extra_or_missing_face_count")],
            "status": "minor",
            "evidence_source": "dyn-130-mismatch-taxonomy.csv",
            "explanation": (
                "a half-cylinder complement that the equivalence refuses "
                "can only surface as extra_or_missing_face_count; the "
                "equivalence itself credited 79 faces (14,098 - 14,019)"),
        },
        {
            "subcause": "fitted_vs_decoded_parameters",
            "evidence_class": "unknown",
            "measured_faces": "",
            "upper_bound_faces": "",
            "status": "unmeasured",
            "evidence_source": (
                "no committed per-face angle/offset/radius CSV; "
                "src/catpart/brep/curves.py decodes 33 32/33 37/33 38"),
            "explanation": (
                "the fitter fits surfaces from the mesh while the B-rep "
                "decoder exposes exact 33 32/33 37/33 38 parameters, but no "
                "committed CSV joins a decoded record to an oracle face, so "
                "this cannot be attributed from committed data"),
        },
    ]


# ---------------------------------------------------------------------------
# Build
# ---------------------------------------------------------------------------


def build(out_dir: Path = DATA) -> dict[str, int]:
    per_step = read_rows(WAVE6_PER_STEP)
    summary = read_rows(WAVE6_SUMMARY)
    fidelity = read_rows(DYN77_FIDELITY)
    oracle = read_rows(ORACLE_SUMMARY)
    claims = read_rows(W9_CLAIMS)
    join = read_rows(JOIN)
    record_summary = read_rows(RECORD_SET_SUMMARY)
    components = read_rows(RECORD_SET_COMPONENTS)

    counts = summary_counts(summary)
    dyn26 = summary_dyn26(summary)
    mismatch = mismatch_total(counts)
    paired_faces = counts[("faces", "matched_halfcyl")] + mismatch

    tables = {
        OUT_PAIRED: (PAIRED_HEADER, paired_population(per_step, counts)),
        OUT_TAXONOMY: (TAXONOMY_HEADER, mismatch_taxonomy(
            summary, counts, dyn26, paired_faces)),
        OUT_CEILING: (CEILING_HEADER, ceiling(counts, per_step)),
        OUT_UNIT: (UNIT_HEADER, unit_frame(per_step, fidelity, oracle)),
        OUT_POSE: (POSE_HEADER, pose_keying(claims)),
        OUT_PLACEMENT: (PLACEMENT_HEADER, placement_evidence(
            join, record_summary, components)),
        OUT_SUBCAUSES: (SUBCAUSE_HEADER, subcauses(counts)),
    }
    for path, (header, rows) in tables.items():
        target = out_dir / path.name
        write_csv(target, header, rows)
    return {
        "paired_faces": paired_faces,
        "mismatch_faces": mismatch,
        "tables": len(tables),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="build_dyn130_tr1700_mismatch",
        description="Re-aggregate the committed dyn-130 mismatch CSVs.")
    parser.add_argument("--out-dir", type=Path, default=DATA,
                        help="directory for the dyn-130-*.csv tables")
    args = parser.parse_args(argv)
    result = build(args.out_dir)
    print("dyn-130: {tables} tables, paired faces {paired_faces}, "
          "mismatch faces {mismatch_faces}".format(**result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
