#!/usr/bin/env python3
"""Independent recount audit of the dyn-144 TR-1700 unpaired-solid census.

Every dyn-144 headline is re-derived here from the committed wave-6, oracle,
paired-population and dyn-144 CSVs, without importing the dyn-144 builder.
This is a CSV-only audit: it does not open the corpus, CATIA/STEP payloads,
matchers or runtime JSONL, and it never writes a dyn-144 artifact.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import sys
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"

PER_STEP = DATA / "issue83-wave6-per-step.csv"
SUMMARY = DATA / "issue83-wave6-summary.csv"
ORACLE = DATA / "catia-step-oracle-summary.csv"
JOIN = DATA / "catia-step-oracle-join.csv"
PAIRED = DATA / "dyn-130-paired-population.csv"
PHASE2 = DATA / "dyn-130-phase2-summary.csv"

DYN144_STEP = DATA / "dyn-144-unpaired-per-step.csv"
DYN144_TYPE = DATA / "dyn-144-oracle-by-type.csv"
DYN144_CAUSE = DATA / "dyn-144-unpaired-by-cause.csv"
DYN144_RANK = DATA / "dyn-144-lever-ranking.csv"
DYN144_NOTE = ROOT / "docs" / "evidence" / "2026-12-12-dyn-144-tr1700-unpaired.md"

DYN144_ARTIFACTS = (DYN144_STEP, DYN144_TYPE, DYN144_CAUSE, DYN144_RANK, DYN144_NOTE)

SURFACES = (
    "PLANE",
    "CYLINDRICAL_SURFACE",
    "CONICAL_SURFACE",
    "SPHERICAL_SURFACE",
    "TOROIDAL_SURFACE",
    "B_SPLINE_SURFACE_WITH_KNOTS",
    "UNKNOWN",
)
SURFACE_ORACLE_FIELD = {
    "PLANE": "n_plane",
    "CYLINDRICAL_SURFACE": "n_cylindrical",
    "CONICAL_SURFACE": "n_conical",
    "SPHERICAL_SURFACE": "n_spherical",
    "TOROIDAL_SURFACE": "n_toroidal",
    "B_SPLINE_SURFACE_WITH_KNOTS": "n_bspline",
    "UNKNOWN": "n_other_surface",
}
SURFACE_UNMATCHED_FIELD = {
    "PLANE": "unmatched_plane",
    "CYLINDRICAL_SURFACE": "unmatched_cylindrical",
    "CONICAL_SURFACE": "unmatched_conical",
    "SPHERICAL_SURFACE": "unmatched_spherical",
    "TOROIDAL_SURFACE": "unmatched_toroidal",
    "B_SPLINE_SURFACE_WITH_KNOTS": "unmatched_bspline",
    "UNKNOWN": "unmatched_other",
}
MISMATCH_REASONS = (
    "angle_mismatch",
    "offset_or_radius_mismatch",
    "extra_or_missing_face_count",
    "frame_unaligned",
)
#: Face-cause keys that would make a per-STEP or per-solid cause split possible.
FACE_CAUSE_KEYS = ("missing_solid_export",) + MISMATCH_REASONS
STEP_HEADER = [
    "step_file",
    "oracle_solids",
    "solids_paired",
    "solids_unpaired_missing_export",
    "oracle_faces",
    "faces_matched_halfcyl",
    "faces_unmatched",
    "unmatched_face_fraction",
]
TYPE_HEADER = [
    "step_file",
    "oracle_type",
    "oracle_solids",
    "oracle_faces",
    "share_of_step_solids",
    "share_of_step_faces",
]
CAUSE_HEADER = [
    "scope",
    "cause",
    "oracle_solids",
    "solid_count_status",
    "unmatched_faces",
    "share_of_oracle_faces",
    "oracle_faces_represented_after_recovery",
]
RANK_HEADER = [
    "rank",
    "lever",
    "faces_addressable",
    "faces_remaining",
    "oracle_faces_represented_after_recovery",
    "remaining_face_fraction",
    "ticket_cross_reference",
    "attribution_limit",
]
FLOAT_FIELDS = {
    "unmatched_face_fraction",
    "share_of_step_solids",
    "share_of_step_faces",
    "share_of_oracle_faces",
    "remaining_face_fraction",
}


def read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), [dict(row) for row in reader]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fmt(value: float) -> str:
    return f"{value:.10g}"


def pct2(count: int, total: int) -> str:
    value = (Decimal(count * 100) / Decimal(total)).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    return str(value)


def close(expected: Any, observed: Any) -> bool:
    if expected == observed:
        return True
    try:
        a, b = float(expected), float(observed)
    except (TypeError, ValueError):
        return False
    return abs(a - b) <= 1e-9 * max(1.0, abs(a), abs(b))


def compare_rows(
    audit: "Audit", category: str, label: str,
    committed: list[dict[str, str]], recomputed: list[dict[str, Any]],
    header: list[str],
) -> None:
    audit.add(category, label + " row count", len(committed), len(recomputed))
    if len(committed) != len(recomputed):
        return
    for index, (want, got) in enumerate(zip(committed, recomputed), 1):
        diffs = []
        for field in header:
            a, b = want.get(field, ""), got.get(field, "")
            ok = close(a, b) if field in FLOAT_FIELDS else str(a) == str(b)
            if not ok:
                diffs.append("%s committed=%r recomputed=%r" % (field, a, b))
        description = "%s row %d matches recomputation" % (label, index)
        if diffs:
            description += " [" + "; ".join(diffs) + "]"
        audit.add(category, description, True, not diffs)


class Audit:
    def __init__(self) -> None:
        self.checks: list[dict[str, str]] = []
        self.n = 0

    def add(self, category: str, description: str, expected: Any, observed: Any) -> None:
        self.n += 1
        cid = "C%03d" % self.n
        match = close(expected, observed)
        self.checks.append(
            {
                "check_id": cid,
                "category": category,
                "description": description,
                "expected": str(expected),
                "observed": str(observed),
                "result": "MATCH" if match else "MISMATCH",
            }
        )

    @property
    def failures(self) -> list[dict[str, str]]:
        return [c for c in self.checks if c["result"] == "MISMATCH"]

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(
                handle,
                fieldnames=["check_id", "category", "description", "expected", "observed", "result"],
            )
            writer.writeheader()
            writer.writerows(self.checks)


def build_per_step_rows(
    step_rows: list[dict[str, str]], total_faces: int
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for r in step_rows:
        solids = int(r["oracle_solids"])
        paired = int(r["solids_paired"])
        faces = int(r["oracle_faces_total"])
        matched = int(r["faces_matched_halfcyl"])
        residual = faces - matched
        rows.append({
            "step_file": r["step_file"],
            "oracle_solids": solids,
            "solids_paired": paired,
            "solids_unpaired_missing_export": solids - paired,
            "oracle_faces": faces,
            "faces_matched_halfcyl": matched,
            "faces_unmatched": residual,
            "unmatched_face_fraction": fmt(residual / faces if faces else 0),
        })
    rows.append({
        "step_file": "TOTAL",
        "oracle_solids": sum(int(r["oracle_solids"]) for r in rows),
        "solids_paired": sum(int(r["solids_paired"]) for r in rows),
        "solids_unpaired_missing_export": sum(
            int(r["solids_unpaired_missing_export"]) for r in rows),
        "oracle_faces": sum(int(r["oracle_faces"]) for r in rows),
        "faces_matched_halfcyl": sum(int(r["faces_matched_halfcyl"]) for r in rows),
        "faces_unmatched": sum(int(r["faces_unmatched"]) for r in rows),
        "unmatched_face_fraction": fmt(
            sum(int(r["faces_unmatched"]) for r in rows) / total_faces),
    })
    return rows


def build_type_rows(
    join_rows: list[dict[str, str]], oracle_rows: list[dict[str, str]]
) -> list[dict[str, Any]]:
    step_totals = {
        r["step_file"]: (int(r["n_solids"]), int(r["n_faces"]))
        for r in oracle_rows if r["step_file"] != "TOTAL"
    }
    counts: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0])
    for r in join_rows:
        key = (r["step_file"], r["ceiling_class"])
        counts[key][0] += int(r["n_solids"])
        counts[key][1] += int(r["n_faces"])
    rows = []
    for (step, ceiling), (solids, faces) in sorted(counts.items()):
        solids_total, faces_total = step_totals[step]
        rows.append({
            "step_file": step,
            "oracle_type": ceiling,
            "oracle_solids": solids,
            "oracle_faces": faces,
            "share_of_step_solids": fmt(solids / solids_total if solids_total else 0),
            "share_of_step_faces": fmt(faces / faces_total if faces_total else 0),
        })
    return rows


def build_cause_rows(
    summary_map: dict[tuple[str, str], dict[str, str]],
    unpaired_solids: int,
    total_faces: int,
    matched_faces: int,
) -> list[dict[str, Any]]:
    missing_faces = int(summary_map[("unmatched_reason", "missing_solid_export")]["wave6_count"])
    mismatch_faces = sum(
        int(summary_map[("unmatched_reason", reason)]["wave6_count"])
        for reason in MISMATCH_REASONS
    )
    rows = [
        {
            "scope": "TOTAL",
            "cause": "missing_solid_export",
            "oracle_solids": unpaired_solids,
            "solid_count_status": "exact_unpaired_oracle_solids",
            "unmatched_faces": missing_faces,
            "share_of_oracle_faces": fmt(missing_faces / total_faces),
            "oracle_faces_represented_after_recovery": matched_faces + missing_faces,
        },
        {
            "scope": "TOTAL",
            "cause": "mismatch",
            "oracle_solids": "",
            "solid_count_status": "not_identifiable_from_committed_csvs",
            "unmatched_faces": mismatch_faces,
            "share_of_oracle_faces": fmt(mismatch_faces / total_faces),
            "oracle_faces_represented_after_recovery": matched_faces + mismatch_faces,
        },
    ]
    for surface in SURFACES:
        n = int(summary_map[("unmatched_surface_reason", f"{surface}|missing_solid_export")]["wave6_count"])
        rows.append({
            "scope": surface,
            "cause": "missing_solid_export",
            "oracle_solids": "",
            "solid_count_status": "not_available_by_surface",
            "unmatched_faces": n,
            "share_of_oracle_faces": fmt(n / total_faces),
            "oracle_faces_represented_after_recovery": matched_faces + n,
        })
    for surface in SURFACES:
        n = sum(
            int(summary_map[("unmatched_surface_reason", f"{surface}|{reason}")]["wave6_count"])
            for reason in MISMATCH_REASONS
        )
        rows.append({
            "scope": surface,
            "cause": "mismatch",
            "oracle_solids": "",
            "solid_count_status": "not_available_by_surface",
            "unmatched_faces": n,
            "share_of_oracle_faces": fmt(n / total_faces),
            "oracle_faces_represented_after_recovery": matched_faces + n,
        })
    return rows


def build_rank_rows(
    missing_faces: int, mismatch_faces: int, total_faces: int, matched_faces: int
) -> list[dict[str, Any]]:
    levers = [
        (
            "missing_solid_export",
            missing_faces,
            "dyn-126 no-closed-shell; dyn-128 edge-spline-exceeded; dyn-134 unfitted-faces",
            "ticket cohorts are exporter failure classes; no committed TR-1700 product-to-failure join",
        ),
        (
            "paired_solid_mismatch",
            mismatch_faces,
            "dyn-130 phase-2 matcher/pose follow-up",
            "face cause is exact globally; affected solid count and per-STEP cause split are unavailable",
        ),
    ]
    rows = []
    for rank, (lever, n, tickets, limit) in enumerate(
            sorted(levers, key=lambda item: (-item[1], item[0])), 1):
        rows.append({
            "rank": rank,
            "lever": lever,
            "faces_addressable": n,
            "faces_remaining": total_faces - matched_faces - n,
            "oracle_faces_represented_after_recovery": matched_faces + n,
            "remaining_face_fraction": fmt((total_faces - matched_faces - n) / total_faces),
            "ticket_cross_reference": tickets,
            "attribution_limit": limit,
        })
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path,
                        default=DATA / "dyn-181-dyn144-recount-checks.csv")
    args = parser.parse_args()

    audit = Audit()
    before = {path.name: sha256(path) for path in DYN144_ARTIFACTS}

    per_step_header, per_step = read_csv(PER_STEP)
    summary_header, summary = read_csv(SUMMARY)
    oracle_header, oracle = read_csv(ORACLE)
    join_header, join = read_csv(JOIN)
    paired_header, paired = read_csv(PAIRED)
    phase2_header, phase2 = read_csv(PHASE2)
    step_header, committed_step = read_csv(DYN144_STEP)
    type_header, committed_type = read_csv(DYN144_TYPE)
    cause_header, committed_cause = read_csv(DYN144_CAUSE)
    rank_header, committed_rank = read_csv(DYN144_RANK)

    for label, header, expected in (
        ("dyn-144 per-step header", step_header, STEP_HEADER),
        ("dyn-144 type header", type_header, TYPE_HEADER),
        ("dyn-144 cause header", cause_header, CAUSE_HEADER),
        ("dyn-144 rank header", rank_header, RANK_HEADER),
    ):
        audit.add("schema", label, expected, header)
    audit.add("schema", "wave6 per-step has required source columns", True,
              {"step_file", "oracle_solids", "oracle_faces_total",
               "faces_matched_halfcyl", "solids_paired", *SURFACE_UNMATCHED_FIELD.values()}
              <= set(per_step_header))
    audit.add("schema", "wave6 per-step has nine STEP rows", 9, len(per_step))
    audit.add("schema", "wave6 per-step unique step_file", 9,
              len({r["step_file"] for r in per_step}))
    audit.add("schema", "dyn-144 per-step covers same STEPs", True,
              [r["step_file"] for r in committed_step[:-1]] == [r["step_file"] for r in per_step])
    audit.add("schema", "oracle summary has nine STEP rows plus TOTAL", 10, len(oracle))
    audit.add("schema", "paired population has nine STEP rows plus TOTAL", 10, len(paired))

    oracle_by_step = {r["step_file"]: r for r in oracle if r["step_file"] != "TOTAL"}
    oracle_total = next(r for r in oracle if r["step_file"] == "TOTAL")
    paired_total = next(r for r in paired if r["step_file"] == "TOTAL")
    summary_map = {(r["section"], r["key"]): r for r in summary}
    audit.add("schema", "wave6 summary has required sections", True,
              {("faces", "oracle_total"), ("faces", "matched_halfcyl"),
               ("faces", "unmatched_total"), ("unmatched_reason", "missing_solid_export"),
               ("unmatched_surface", "PLANE")} <= set(summary_map))

    # --- population and totals -------------------------------------------------
    n_steps = len(per_step)
    oracle_solids = sum(int(r["oracle_solids"]) for r in per_step)
    paired_solids = sum(int(r["solids_paired"]) for r in per_step)
    unpaired_solids = oracle_solids - paired_solids
    oracle_faces = sum(int(r["oracle_faces_total"]) for r in per_step)
    matched_faces = sum(int(r["faces_matched_halfcyl"]) for r in per_step)
    unmatched_faces = oracle_faces - matched_faces
    missing_faces = int(summary_map[("unmatched_reason", "missing_solid_export")]["wave6_count"])
    mismatch_faces = sum(
        int(summary_map[("unmatched_reason", reason)]["wave6_count"])
        for reason in MISMATCH_REASONS
    )

    audit.add("population", "STEP rows", 9, n_steps)
    audit.add("population", "oracle solids", 20694, oracle_solids)
    audit.add("population", "paired solids", 2109, paired_solids)
    audit.add("population", "unpaired solids (oracle - paired)", 18585, unpaired_solids)
    audit.add("population", "unpaired solids row sum", 18585,
              sum(int(r["oracle_solids"]) - int(r["solids_paired"]) for r in per_step))
    audit.add("population", "oracle faces", 442668, oracle_faces)
    audit.add("population", "matched half-cylinder-equivalent faces", 14098, matched_faces)
    audit.add("population", "unmatched faces", 428570, unmatched_faces)
    audit.add("population", "unmatched faces row sum", 428570,
              sum(int(r["oracle_faces_total"]) - int(r["faces_matched_halfcyl"]) for r in per_step))
    audit.add("population", "oracle solids minus paired equals 18,585", 18585, oracle_solids - paired_solids)
    audit.add("population", "oracle summary n_solids", 20694, int(oracle_total["n_solids"]))
    audit.add("population", "oracle summary n_faces", 442668, int(oracle_total["n_faces"]))
    audit.add("population", "paired population oracle solids", 20694, int(paired_total["oracle_solids"]))
    audit.add("population", "paired population paired solids", 2109, int(paired_total["solids_paired"]))
    audit.add("population", "paired population oracle faces", 442668, int(paired_total["oracle_faces"]))
    audit.add("population", "paired population matched faces", 14098, int(paired_total["matched_halfcyl"]))

    # --- wave-6 summary totals -------------------------------------------------
    audit.add("wave6_totals", "summary oracle_total", 442668,
              int(summary_map[("faces", "oracle_total")]["wave6_count"]))
    audit.add("wave6_totals", "summary matched_halfcyl", 14098,
              int(summary_map[("faces", "matched_halfcyl")]["wave6_count"]))
    audit.add("wave6_totals", "summary unmatched_total", 428570,
              int(summary_map[("faces", "unmatched_total")]["wave6_count"]))
    audit.add("wave6_totals", "summary unmatched_total == per-step residual", True,
              int(summary_map[("faces", "unmatched_total")]["wave6_count"]) == unmatched_faces)
    audit.add("wave6_totals", "summary missing_solid_export faces", 420361, missing_faces)
    audit.add("wave6_totals", "summary mismatch faces (four reasons)", 8209, mismatch_faces)
    audit.add("wave6_totals", "missing + mismatch == unmatched_total", 428570,
              missing_faces + mismatch_faces)
    audit.add("wave6_totals", "missing + mismatch + matched == oracle_total", 442668,
              missing_faces + mismatch_faces + matched_faces)
    audit.add("wave6_totals", "missing share of oracle faces rounded", "94.96",
              pct2(missing_faces, oracle_faces))
    audit.add("wave6_totals", "mismatch share of oracle faces rounded", "1.85",
              pct2(mismatch_faces, oracle_faces))
    audit.add("wave6_totals", "missing recovery floor", 434459, matched_faces + missing_faces)
    audit.add("wave6_totals", "mismatch recovery floor", 22307, matched_faces + mismatch_faces)
    audit.add("wave6_totals", "missing recovery leaves mismatch faces", 8209,
              oracle_faces - matched_faces - missing_faces)
    audit.add("wave6_totals", "mismatch recovery leaves missing faces", 420361,
              oracle_faces - matched_faces - mismatch_faces)
    audit.add("wave6_totals", "missing surface bucket total", 420361,
              sum(int(summary_map[("unmatched_surface_reason", f"{s}|missing_solid_export")]["wave6_count"])
                  for s in SURFACES))
    audit.add("wave6_totals", "mismatch surface bucket total", 8209,
              sum(int(summary_map[("unmatched_surface_reason", f"{s}|{reason}")]["wave6_count"])
                  for s in SURFACES for reason in MISMATCH_REASONS))
    audit.add("wave6_totals", "missing planar faces", 316842,
              int(summary_map[("unmatched_surface_reason", "PLANE|missing_solid_export")]["wave6_count"]))
    audit.add("wave6_totals", "missing cylindrical faces", 93012,
              int(summary_map[("unmatched_surface_reason", "CYLINDRICAL_SURFACE|missing_solid_export")]["wave6_count"]))
    audit.add("wave6_totals", "mismatch planar faces", 6767,
              sum(int(summary_map[("unmatched_surface_reason", f"PLANE|{reason}")]["wave6_count"])
                  for reason in MISMATCH_REASONS))
    audit.add("wave6_totals", "mismatch cylindrical faces", 1439,
              sum(int(summary_map[("unmatched_surface_reason", f"CYLINDRICAL_SURFACE|{reason}")]["wave6_count"])
                  for reason in MISMATCH_REASONS))
    audit.add("wave6_totals", "mismatch B-spline faces", 3,
              sum(int(summary_map[("unmatched_surface_reason", f"B_SPLINE_SURFACE_WITH_KNOTS|{reason}")]["wave6_count"])
                  for reason in MISMATCH_REASONS))

    # --- independent dyn-130 phase-2 rerun cross-source -----------------------
    phase2_map = {(r["section"], r["key"]): r for r in phase2}
    audit.add("phase2_cross", "phase2 summary has required columns", True,
              {"phase2_count", "wave6_count", "delta_vs_wave6"} <= set(phase2_header))
    audit.add("phase2_cross", "dyn-130 phase2 summary rows", 80, len(phase2))
    audit.add("phase2_cross", "every phase2 count equals its wave6 count", True,
              all(r["phase2_count"] == r["wave6_count"] for r in phase2))
    audit.add("phase2_cross", "every phase2 delta_vs_wave6 is zero", True,
              all(r["delta_vs_wave6"] == "0" for r in phase2))
    mismatched = [
        "%s|%s wave6=%s summary=%s" % (r["section"], r["key"], r["wave6_count"],
                                       summary_map[(r["section"], r["key"])]["wave6_count"])
        for r in phase2
        if r["wave6_count"] != summary_map[(r["section"], r["key"])]["wave6_count"]
    ]
    audit.add("phase2_cross", "phase2 wave6 column equals issue83-wave6-summary" +
              ("" if not mismatched else " [" + "; ".join(mismatched) + "]"), True, not mismatched)
    phase2_missing = int(phase2_map[("unmatched_reason", "missing_solid_export")]["phase2_count"])
    phase2_mismatch = sum(
        int(phase2_map[("unmatched_reason", reason)]["phase2_count"])
        for reason in MISMATCH_REASONS
    )
    audit.add("phase2_cross", "phase2 missing_solid_export faces", 420361, phase2_missing)
    audit.add("phase2_cross", "phase2 mismatch faces", 8209, phase2_mismatch)
    audit.add("phase2_cross", "phase2 oracle faces", 442668,
              int(phase2_map[("faces", "oracle_total")]["phase2_count"]))
    audit.add("phase2_cross", "phase2 matched half-cylinder faces", 14098,
              int(phase2_map[("faces", "matched_halfcyl")]["phase2_count"]))
    audit.add("phase2_cross", "phase2 unmatched faces", 428570,
              int(phase2_map[("faces", "unmatched_total")]["phase2_count"]))

    # --- per-STEP cross-consistency -------------------------------------------
    step_surface_sum_ok = True
    surface_le_oracle_ok = True
    oracle_step_match_ok = True
    paired_step_match_ok = True
    for r in per_step:
        step = r["step_file"]
        faces = int(r["oracle_faces_total"])
        matched = int(r["faces_matched_halfcyl"])
        surface_sum = sum(int(r[SURFACE_UNMATCHED_FIELD[s]]) for s in SURFACES)
        if surface_sum != faces - matched:
            step_surface_sum_ok = False
        for surface in SURFACES:
            if int(r[SURFACE_UNMATCHED_FIELD[surface]]) > int(oracle_by_step[step][SURFACE_ORACLE_FIELD[surface]]):
                surface_le_oracle_ok = False
        if (int(oracle_by_step[step]["n_solids"]) != int(r["oracle_solids"])
                or int(oracle_by_step[step]["n_faces"]) != faces):
            oracle_step_match_ok = False
        paired_row = next(p for p in paired if p["step_file"] == step)
        if (paired_row["oracle_solids"] != r["oracle_solids"]
                or paired_row["solids_paired"] != r["solids_paired"]
                or paired_row["oracle_faces"] != r["oracle_faces_total"]
                or paired_row["matched_halfcyl"] != r["faces_matched_halfcyl"]):
            paired_step_match_ok = False

    audit.add("per_step_cross", "every STEP surface unmatched sum == faces - matched", True,
              step_surface_sum_ok)
    audit.add("per_step_cross", "every STEP surface unmatched <= oracle surface count", True,
              surface_le_oracle_ok)
    audit.add("per_step_cross", "every STEP oracle solids/faces match oracle summary", True,
              oracle_step_match_ok)
    audit.add("per_step_cross", "every STEP paired population matches wave-6", True,
              paired_step_match_ok)

    for surface in SURFACES:
        per_step_sum = sum(int(r[SURFACE_UNMATCHED_FIELD[surface]]) for r in per_step)
        summary_count = int(summary_map[("unmatched_surface", surface)]["wave6_count"])
        audit.add("surface_totals", surface + " per-step sum == summary", summary_count, per_step_sum)
        oracle_count = sum(int(oracle_by_step[r["step_file"]][SURFACE_ORACLE_FIELD[surface]])
                           for r in per_step)
        matched_count = oracle_count - per_step_sum
        audit.add("surface_totals", surface + " matched == oracle - unmatched", True,
                  matched_count >= 0)
    audit.add("surface_totals", "per-surface matched faces sum to 14,098", 14098,
              sum(int(oracle_by_step[r["step_file"]][SURFACE_ORACLE_FIELD[s]])
                  - int(r[SURFACE_UNMATCHED_FIELD[s]])
                  for r in per_step for s in SURFACES))
    audit.add("surface_totals", "oracle surface counts sum to 442,668", 442668,
              sum(int(oracle_total[SURFACE_ORACLE_FIELD[s]]) for s in SURFACES))

    for surface in SURFACES:
        miss = int(summary_map[("unmatched_surface_reason", f"{surface}|missing_solid_export")]["wave6_count"])
        mism = sum(int(summary_map[("unmatched_surface_reason", f"{surface}|{reason}")]["wave6_count"])
                   for reason in MISMATCH_REASONS)
        total = int(summary_map[("unmatched_surface", surface)]["wave6_count"])
        audit.add("surface_cause", surface + " missing + mismatch == surface total", total, miss + mism)

    # --- committed dyn-144 per-step table -------------------------------------
    recomputed_step = build_per_step_rows(per_step, oracle_faces)
    compare_rows(audit, "dyn144_step", "per-step", committed_step, recomputed_step, STEP_HEADER)
    t = recomputed_step[-1]
    audit.add("dyn144_step", "TOTAL oracle solids is STEP sum", 20694, t["oracle_solids"])
    audit.add("dyn144_step", "TOTAL paired solids is STEP sum", 2109, t["solids_paired"])
    audit.add("dyn144_step", "TOTAL unpaired solids is STEP sum", 18585,
              t["solids_unpaired_missing_export"])
    audit.add("dyn144_step", "TOTAL unmatched faces is STEP sum", 428570, t["faces_unmatched"])
    medio = next(r for r in recomputed_step if r["step_file"] == "MD-Medio-Stern")
    audit.add("note_figure", "MD-Medio-Stern oracle solids", 10995, medio["oracle_solids"])
    audit.add("note_figure", "MD-Medio-Stern paired solids", 1381, medio["solids_paired"])
    audit.add("note_figure", "MD-Medio-Stern oracle faces", 196231, medio["oracle_faces"])
    audit.add("note_figure", "MD-Medio-Stern unmatched faces", 186967, medio["faces_unmatched"])

    # --- committed dyn-144 cause table ---------------------------------------
    recomputed_cause = build_cause_rows(summary_map, unpaired_solids, oracle_faces, matched_faces)
    compare_rows(audit, "dyn144_cause", "by-cause", committed_cause, recomputed_cause, CAUSE_HEADER)
    audit.add("dyn144_cause", "TOTAL scopes", 2,
              sum(1 for r in committed_cause if r["scope"] == "TOTAL"))
    audit.add("dyn144_cause", "scopes are TOTAL plus seven surfaces", True,
              {r["scope"] for r in committed_cause} == {"TOTAL", *SURFACES})

    # --- committed dyn-144 lever table ---------------------------------------
    recomputed_rank = build_rank_rows(missing_faces, mismatch_faces, oracle_faces, matched_faces)
    compare_rows(audit, "dyn144_rank", "lever", committed_rank, recomputed_rank, RANK_HEADER)
    audit.add("dyn144_rank", "ranks are 1,2", [1, 2], [int(r["rank"]) for r in committed_rank])
    audit.add("dyn144_rank", "lever order", ["missing_solid_export", "paired_solid_mismatch"],
              [r["lever"] for r in committed_rank])
    audit.add("dyn144_rank", "rank 1 addressable faces", 420361,
              int(committed_rank[0]["faces_addressable"]))
    audit.add("dyn144_rank", "rank 2 addressable faces", 8209,
              int(committed_rank[1]["faces_addressable"]))

    # --- committed dyn-144 type table ----------------------------------------
    recomputed_type = build_type_rows(join, oracle)
    compare_rows(audit, "dyn144_type", "type", committed_type, recomputed_type, TYPE_HEADER)
    audit.add("dyn144_type", "type row count", len(recomputed_type), len(committed_type))
    audit.add("dyn144_type", "type STEPs equal wave-6 STEPs", True,
              {r["step_file"] for r in committed_type} == {r["step_file"] for r in per_step})
    audit.add("dyn144_type", "type solids per STEP sum to oracle solids", True,
              all(sum(int(r["oracle_solids"]) for r in recomputed_type if r["step_file"] == s)
                  == int(oracle_by_step[s]["n_solids"]) for s in oracle_by_step))
    audit.add("dyn144_type", "type faces per STEP sum to oracle faces", True,
              all(sum(int(r["oracle_faces"]) for r in recomputed_type if r["step_file"] == s)
                  == int(oracle_by_step[s]["n_faces"]) for s in oracle_by_step))
    audit.add("dyn144_type", "join solids grand total == oracle solids", 20694,
              sum(int(r["n_solids"]) for r in join))
    audit.add("dyn144_type", "join faces grand total == oracle faces", 442668,
              sum(int(r["n_faces"]) for r in join))

    # --- source-grain limits claimed by the dyn-144 note ----------------------
    audit.add("grain_limit", "wave6 per-step has no face-cause column", True,
              not any(key in per_step_header for key in FACE_CAUSE_KEYS))
    audit.add("grain_limit", "wave6 summary has no step_file column", True,
              "step_file" not in summary_header)
    audit.add("grain_limit", "wave6 summary has no STEP-named key", True,
              not any(r["key"] in {s["step_file"] for s in per_step} for r in summary))
    audit.add("grain_limit", "paired population has no cause column", True,
              not any("cause" in field for field in paired_header))
    audit.add("grain_limit", "oracle summary has no cause column", True,
              not any("cause" in field for field in oracle_header))
    audit.add("grain_limit", "join has no solid-id column", True,
              not any(field in join_header for field in ("solid_id", "solid_eid", "solid_name")))
    audit.add("grain_limit", "join has no cause column", True,
              not any("cause" in field for field in join_header))
    audit.add("grain_limit", "dyn-144 per-step has no face-cause column", True,
              not any(key in step_header for key in FACE_CAUSE_KEYS))
    audit.add("grain_limit", "dyn-144 cause table has no step_file column", True,
              "step_file" not in cause_header)
    audit.add("grain_limit", "dyn-144 cause scopes are not STEPs", True,
              not ({r["scope"] for r in committed_cause} & {r["step_file"] for r in per_step}))

    step_cause_files: list[str] = []
    solid_cause_files: list[str] = []
    for path in sorted(DATA.glob("*.csv")):
        try:
            with path.open(newline="", encoding="utf-8") as handle:
                header = next(csv.reader(handle))
        except (OSError, StopIteration, UnicodeDecodeError):
            continue
        lowered = [field.lower() for field in header]
        has_step = any("step" in field for field in lowered)
        has_solid = any("solid" in field for field in lowered)
        has_face_cause = any(key in field for field in lowered for key in FACE_CAUSE_KEYS)
        if has_step and has_face_cause:
            step_cause_files.append(path.name)
        if has_solid and has_face_cause:
            solid_cause_files.append(path.name)
    audit.add("grain_limit", "no committed CSV has STEP + named face-cause", [], step_cause_files)
    audit.add("grain_limit", "no committed CSV has solid id + named face-cause", [],
              solid_cause_files)

    after = {path.name: sha256(path) for path in DYN144_ARTIFACTS}
    audit.add("integrity", "dyn-144 artifacts unchanged during audit", True, before == after)

    audit.write(args.out)

    print("dyn-144 recount audit: %d STEPs, %d checks, %d mismatches"
          % (9, len(audit.checks), len(audit.failures)))
    print("output: %s" % args.out)
    if audit.failures:
        print("MISMATCHES:")
        for c in audit.failures:
            print("  %s %s: %s expected=%s observed=%s"
                  % (c["check_id"], c["category"], c["description"],
                     c["expected"], c["observed"]))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
