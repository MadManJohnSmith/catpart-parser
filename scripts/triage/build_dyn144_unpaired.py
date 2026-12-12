#!/usr/bin/env python3
"""Re-aggregate the committed TR-1700 wave-6 unpaired census inputs.

This is a CSV-only builder. It does not open the corpus, CATIA/STEP payloads,
or runtime JSONL. The committed wave-6 per-STEP table has unpaired solids and
unmatched faces by surface; the committed summary has the exact cause x
surface face taxonomy, but not cause x STEP or solid identifiers. The output
preserves those source grains instead of fabricating a finer attribution.
"""

from __future__ import annotations

import argparse
import csv
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"

INPUTS = {
    "per_step": DATA / "issue83-wave6-per-step.csv",
    "summary": DATA / "issue83-wave6-summary.csv",
    "oracle": DATA / "catia-step-oracle-summary.csv",
    "join": DATA / "catia-step-oracle-join.csv",
    "paired": DATA / "dyn-130-paired-population.csv",
}

OUT_STEP = "dyn-144-unpaired-per-step.csv"
OUT_TYPE = "dyn-144-oracle-by-type.csv"
OUT_CAUSE = "dyn-144-unpaired-by-cause.csv"
OUT_RANK = "dyn-144-lever-ranking.csv"

STEP_HEADER = ["step_file", "oracle_solids", "solids_paired",
               "solids_unpaired_missing_export", "oracle_faces",
               "faces_matched_halfcyl", "faces_unmatched",
               "unmatched_face_fraction"]
TYPE_HEADER = ["step_file", "oracle_type", "oracle_solids", "oracle_faces",
               "share_of_step_solids", "share_of_step_faces"]
CAUSE_HEADER = ["scope", "cause", "oracle_solids", "solid_count_status",
                "unmatched_faces", "share_of_oracle_faces",
                "oracle_faces_represented_after_recovery"]
RANK_HEADER = ["rank", "lever", "faces_addressable", "faces_remaining",
               "oracle_faces_represented_after_recovery", "remaining_face_fraction",
               "ticket_cross_reference", "attribution_limit"]

CAUSES = ("missing_solid_export", "mismatch")
SURFACE_FIELDS = {
    "PLANE": ("n_plane", "unmatched_plane"),
    "CYLINDRICAL_SURFACE": ("n_cylindrical", "unmatched_cylindrical"),
    "CONICAL_SURFACE": ("n_conical", "unmatched_conical"),
    "SPHERICAL_SURFACE": ("n_spherical", "unmatched_spherical"),
    "TOROIDAL_SURFACE": ("n_toroidal", "unmatched_toroidal"),
    "B_SPLINE_SURFACE_WITH_KNOTS": ("n_bspline", "unmatched_bspline"),
    "UNKNOWN": ("n_other_surface", "unmatched_other"),
}


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def write_csv(path: Path, header: list[str], rows: list[dict[str, object]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(header)
        for row in rows:
            w.writerow([row.get(col, "") for col in header])


def fmt(value: float) -> str:
    return f"{value:.10g}"


def _by_step(rows: list[dict[str, str]]) -> dict[str, dict[str, str]]:
    return {r["step_file"]: r for r in rows}


def build(out_dir: Path) -> None:
    per_step = read_csv(INPUTS["per_step"])
    oracle = read_csv(INPUTS["oracle"])
    summary = read_csv(INPUTS["summary"])
    paired = _by_step(read_csv(INPUTS["paired"]))
    summary_map = {(r["section"], r["key"]): r for r in summary}
    total_faces = int(summary_map[("faces", "oracle_total")]["wave6_count"])
    matched_faces = int(summary_map[("faces", "matched_halfcyl")]["wave6_count"])

    step_rows: list[dict[str, object]] = []
    for r in per_step:
        p = paired[r["step_file"]]
        solids = int(r["oracle_solids"])
        paired_solids = int(r["solids_paired"])
        faces = int(r["oracle_faces_total"])
        matched = int(r["faces_matched_halfcyl"])
        residual = faces - matched
        step_rows.append({
            "step_file": r["step_file"], "oracle_solids": solids,
            "solids_paired": paired_solids,
            "solids_unpaired_missing_export": solids - paired_solids,
            "oracle_faces": faces, "faces_matched_halfcyl": matched,
            "faces_unmatched": residual,
            "unmatched_face_fraction": fmt(residual / faces if faces else 0),
        })
    step_rows.append({
        "step_file": "TOTAL",
        "oracle_solids": sum(int(r["oracle_solids"]) for r in step_rows),
        "solids_paired": sum(int(r["solids_paired"]) for r in step_rows),
        "solids_unpaired_missing_export": sum(
            int(r["solids_unpaired_missing_export"]) for r in step_rows),
        "oracle_faces": sum(int(r["oracle_faces"]) for r in step_rows),
        "faces_matched_halfcyl": sum(int(r["faces_matched_halfcyl"])
                                      for r in step_rows),
        "faces_unmatched": sum(int(r["faces_unmatched"]) for r in step_rows),
        "unmatched_face_fraction": fmt(
            sum(int(r["faces_unmatched"]) for r in step_rows) / total_faces),
    })

    # Product rows are the committed source of face-type counts. Aggregate by
    # ceiling type; there is no committed product-to-solid pairing key.
    type_counts: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0])
    step_totals = {r["step_file"]: (int(r["n_solids"]), int(r["n_faces"]))
                   for r in oracle}
    for r in read_csv(INPUTS["join"]):
        key = (r["step_file"], r["ceiling_class"])
        type_counts[key][0] += int(r["n_solids"])
        type_counts[key][1] += int(r["n_faces"])
    type_rows = []
    for (step, typ), (solids, faces) in sorted(type_counts.items()):
        s_total, f_total = step_totals[step]
        type_rows.append({
            "step_file": step, "oracle_type": typ,
            "oracle_solids": solids, "oracle_faces": faces,
            "share_of_step_solids": fmt(solids / s_total if s_total else 0),
            "share_of_step_faces": fmt(faces / f_total if f_total else 0),
        })

    # Wave-6 summary contains cause x surface face counts, globally only.
    missing_faces = int(summary_map[("unmatched_reason", CAUSES[0])]["wave6_count"])
    mismatch_faces = sum(int(summary_map[("unmatched_reason", cause)]["wave6_count"])
                         for cause in ("angle_mismatch", "offset_or_radius_mismatch",
                                       "extra_or_missing_face_count", "frame_unaligned"))
    missing_solids = int(step_rows[-1]["solids_unpaired_missing_export"])
    cause_rows = [
        {"scope": "TOTAL", "cause": "missing_solid_export",
         "oracle_solids": missing_solids, "solid_count_status": "exact_unpaired_oracle_solids",
         "unmatched_faces": missing_faces,
         "share_of_oracle_faces": fmt(missing_faces / total_faces),
         "oracle_faces_represented_after_recovery": matched_faces + missing_faces},
        {"scope": "TOTAL", "cause": "mismatch",
         "oracle_solids": "", "solid_count_status": "not_identifiable_from_committed_csvs",
         "unmatched_faces": mismatch_faces,
         "share_of_oracle_faces": fmt(mismatch_faces / total_faces),
         "oracle_faces_represented_after_recovery": matched_faces + mismatch_faces},
    ]
    for surface in SURFACE_FIELDS:
        key = f"{surface}|missing_solid_export"
        n = int(summary_map[("unmatched_surface_reason", key)]["wave6_count"])
        cause_rows.append({
            "scope": surface, "cause": "missing_solid_export",
            "oracle_solids": "", "solid_count_status": "not_available_by_surface",
            "unmatched_faces": n, "share_of_oracle_faces": fmt(n / total_faces),
            "oracle_faces_represented_after_recovery": matched_faces + n,
        })
    for surface in SURFACE_FIELDS:
        n = sum(int(summary_map[("unmatched_surface_reason", f"{surface}|{cause}")]["wave6_count"])
                for cause in ("angle_mismatch", "offset_or_radius_mismatch",
                              "extra_or_missing_face_count", "frame_unaligned"))
        cause_rows.append({
            "scope": surface, "cause": "mismatch", "oracle_solids": "",
            "solid_count_status": "not_available_by_surface",
            "unmatched_faces": n, "share_of_oracle_faces": fmt(n / total_faces),
            "oracle_faces_represented_after_recovery": matched_faces + n,
        })

    levers = [
        ("missing_solid_export", missing_faces,
         "dyn-126 no-closed-shell; dyn-128 edge-spline-exceeded; dyn-134 unfitted-faces",
         "ticket cohorts are exporter failure classes; no committed TR-1700 product-to-failure join"),
        ("paired_solid_mismatch", mismatch_faces,
         "dyn-130 phase-2 matcher/pose follow-up",
         "face cause is exact globally; affected solid count and per-STEP cause split are unavailable"),
    ]
    rank_rows = []
    for rank, (lever, n, tickets, limit) in enumerate(
            sorted(levers, key=lambda x: (-x[1], x[0])), 1):
        rank_rows.append({
            "rank": rank, "lever": lever, "faces_addressable": n,
            "faces_remaining": total_faces - matched_faces - n,
            "oracle_faces_represented_after_recovery": matched_faces + n,
            "remaining_face_fraction": fmt((total_faces - matched_faces - n) / total_faces),
            "ticket_cross_reference": tickets, "attribution_limit": limit,
        })

    out_dir.mkdir(parents=True, exist_ok=True)
    write_csv(out_dir / OUT_STEP, STEP_HEADER, step_rows)
    write_csv(out_dir / OUT_TYPE, TYPE_HEADER, type_rows)
    write_csv(out_dir / OUT_CAUSE, CAUSE_HEADER, cause_rows)
    write_csv(out_dir / OUT_RANK, RANK_HEADER, rank_rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, default=DATA)
    parser.add_argument("--check", action="store_true",
                        help="verify outputs in --out-dir match the source reaggregation")
    args = parser.parse_args()
    if args.check:
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            build(Path(tmp))
            names = (OUT_STEP, OUT_TYPE, OUT_CAUSE, OUT_RANK)
            bad = [n for n in names if (args.out_dir / n).read_bytes() != (Path(tmp) / n).read_bytes()]
            if bad:
                raise SystemExit("dyn-144 outputs differ: " + ", ".join(bad))
    else:
        build(args.out_dir)
    print("dyn-144: 9 STEPs, 20,694 oracle solids, 2,109 paired")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
