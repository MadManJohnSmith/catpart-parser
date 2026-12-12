#!/usr/bin/env python3
"""dyn-289: independent recount of the dyn-144 TR-1700 unpaired census.

Every headline is re-derived from the five source CSVs cited by the
dyn-144 note (wave-6 per-step, wave-6 summary, oracle summary, oracle
join, dyn-130 paired population). No dyn-144 aggregate is an input to
the derivation; the committed dyn-144 tables are read only as the
comparison target. CSV-only: no corpus, STEP, CATIA or JSONL work,
and no dyn-144 artifact is ever written.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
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

DYN144_STEP = DATA / "dyn-144-unpaired-per-step.csv"
DYN144_TYPE = DATA / "dyn-144-oracle-by-type.csv"
DYN144_CAUSE = DATA / "dyn-144-unpaired-by-cause.csv"
DYN144_RANK = DATA / "dyn-144-lever-ranking.csv"
DYN144_NOTE = ROOT / "docs" / "evidence" / "2026-12-12-dyn-144-tr1700-unpaired.md"
DYN144_ARTIFACTS = (DYN144_STEP, DYN144_TYPE, DYN144_CAUSE, DYN144_RANK, DYN144_NOTE)

SURFACES = (
    "PLANE", "CYLINDRICAL_SURFACE", "CONICAL_SURFACE", "SPHERICAL_SURFACE",
    "TOROIDAL_SURFACE", "B_SPLINE_SURFACE_WITH_KNOTS", "UNKNOWN",
)
ORACLE_FIELD = {
    "PLANE": "n_plane", "CYLINDRICAL_SURFACE": "n_cylindrical",
    "CONICAL_SURFACE": "n_conical", "SPHERICAL_SURFACE": "n_spherical",
    "TOROIDAL_SURFACE": "n_toroidal", "B_SPLINE_SURFACE_WITH_KNOTS": "n_bspline",
    "UNKNOWN": "n_other_surface",
}
UNMATCHED_FIELD = {
    "PLANE": "unmatched_plane", "CYLINDRICAL_SURFACE": "unmatched_cylindrical",
    "CONICAL_SURFACE": "unmatched_conical", "SPHERICAL_SURFACE": "unmatched_spherical",
    "TOROIDAL_SURFACE": "unmatched_toroidal",
    "B_SPLINE_SURFACE_WITH_KNOTS": "unmatched_bspline", "UNKNOWN": "unmatched_other",
}
MISMATCH_REASONS = (
    "angle_mismatch", "offset_or_radius_mismatch",
    "extra_or_missing_face_count", "frame_unaligned",
)
STEP_HEADER = ["step_file", "oracle_solids", "solids_paired",
               "solids_unpaired_missing_export", "oracle_faces",
               "faces_matched_halfcyl", "faces_unmatched", "unmatched_face_fraction"]
TYPE_HEADER = ["step_file", "oracle_type", "oracle_solids", "oracle_faces",
               "share_of_step_solids", "share_of_step_faces"]
CAUSE_HEADER = ["scope", "cause", "oracle_solids", "solid_count_status",
                "unmatched_faces", "share_of_oracle_faces",
                "oracle_faces_represented_after_recovery"]
RANK_HEADER = ["rank", "lever", "faces_addressable", "faces_remaining",
               "oracle_faces_represented_after_recovery", "remaining_face_fraction",
               "ticket_cross_reference", "attribution_limit"]
FLOAT_FIELDS = {"unmatched_face_fraction", "share_of_step_solids",
                "share_of_step_faces", "share_of_oracle_faces", "remaining_face_fraction"}
CHECKS_HEADER = ["check_id", "category", "description", "expected", "observed", "result"]


def read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), [dict(row) for row in reader]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fmt(value: float) -> str:
    return f"{value:.10g}"


def pct2(count: int, total: int) -> str:
    return str((Decimal(count * 100) / Decimal(total)).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP))


def close(expected: Any, observed: Any) -> bool:
    if expected == observed:
        return True
    try:
        left, right = float(expected), float(observed)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return False
    return abs(left - right) <= 1e-9 * max(1.0, abs(left), abs(right))


class Audit:
    def __init__(self) -> None:
        self.checks: list[dict[str, str]] = []

    def add(self, category: str, description: str, expected: Any, observed: Any) -> None:
        self.checks.append({
            "check_id": "C%03d" % (len(self.checks) + 1),
            "category": category,
            "description": description,
            "expected": str(expected),
            "observed": str(observed),
            "result": "MATCH" if close(expected, observed) else "MISMATCH",
        })

    @property
    def failures(self) -> list[dict[str, str]]:
        return [c for c in self.checks if c["result"] == "MISMATCH"]

    def render(self) -> str:
        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, fieldnames=CHECKS_HEADER, lineterminator="\n")
        writer.writeheader()
        writer.writerows(self.checks)
        return buffer.getvalue()


def compare_rows(audit: Audit, category: str, label: str,
                 committed: list[dict[str, str]], recomputed: list[dict[str, Any]],
                 header: list[str]) -> None:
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
        desc = "%s row %d matches source derivation" % (label, index)
        if diffs:
            desc += " [" + "; ".join(diffs) + "]"
        audit.add(category, desc, True, not diffs)


def build_per_step(per_step: list[dict[str, str]], total_faces: int) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for r in per_step:
        faces = int(r["oracle_faces_total"])
        matched = int(r["faces_matched_halfcyl"])
        rows.append({
            "step_file": r["step_file"], "oracle_solids": int(r["oracle_solids"]),
            "solids_paired": int(r["solids_paired"]),
            "solids_unpaired_missing_export": int(r["oracle_solids"]) - int(r["solids_paired"]),
            "oracle_faces": faces, "faces_matched_halfcyl": matched,
            "faces_unmatched": faces - matched,
            "unmatched_face_fraction": fmt((faces - matched) / faces if faces else 0),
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


def build_type_rows(join: list[dict[str, str]],
                    oracle_by_step: dict[str, dict[str, str]]) -> list[dict[str, Any]]:
    counts: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0])
    for r in join:
        key = (r["step_file"], r["ceiling_class"])
        counts[key][0] += int(r["n_solids"])
        counts[key][1] += int(r["n_faces"])
    rows = []
    for (step, ceiling), (solids, faces) in sorted(counts.items()):
        s_total = int(oracle_by_step[step]["n_solids"])
        f_total = int(oracle_by_step[step]["n_faces"])
        rows.append({
            "step_file": step, "oracle_type": ceiling,
            "oracle_solids": solids, "oracle_faces": faces,
            "share_of_step_solids": fmt(solids / s_total if s_total else 0),
            "share_of_step_faces": fmt(faces / f_total if f_total else 0),
        })
    return rows


def build_cause_rows(summary_map: dict[tuple[str, str], dict[str, str]],
                     unpaired: int, total_faces: int,
                     matched: int) -> list[dict[str, Any]]:
    missing = int(summary_map[("unmatched_reason", "missing_solid_export")]["wave6_count"])
    mismatch = sum(int(summary_map[("unmatched_reason", r)]["wave6_count"])
                   for r in MISMATCH_REASONS)
    rows: list[dict[str, Any]] = [
        {"scope": "TOTAL", "cause": "missing_solid_export", "oracle_solids": unpaired,
         "solid_count_status": "exact_unpaired_oracle_solids", "unmatched_faces": missing,
         "share_of_oracle_faces": fmt(missing / total_faces),
         "oracle_faces_represented_after_recovery": matched + missing},
        {"scope": "TOTAL", "cause": "mismatch", "oracle_solids": "",
         "solid_count_status": "not_identifiable_from_committed_csvs",
         "unmatched_faces": mismatch, "share_of_oracle_faces": fmt(mismatch / total_faces),
         "oracle_faces_represented_after_recovery": matched + mismatch},
    ]
    for label, reasons in (("missing_solid_export", ("missing_solid_export",)),
                           ("mismatch", MISMATCH_REASONS)):
        for surface in SURFACES:
            n = sum(int(summary_map[("unmatched_surface_reason",
                                     "%s|%s" % (surface, reason))]["wave6_count"])
                    for reason in reasons)
            rows.append({
                "scope": surface, "cause": label, "oracle_solids": "",
                "solid_count_status": "not_available_by_surface", "unmatched_faces": n,
                "share_of_oracle_faces": fmt(n / total_faces),
                "oracle_faces_represented_after_recovery": matched + n,
            })
    return rows


def build_rank_rows(missing: int, mismatch: int, total_faces: int,
                    matched: int) -> list[dict[str, Any]]:
    levers = [
        ("missing_solid_export", missing,
         "dyn-126 no-closed-shell; dyn-128 edge-spline-exceeded; dyn-134 unfitted-faces",
         "ticket cohorts are exporter failure classes; no committed TR-1700 product-to-failure join"),
        ("paired_solid_mismatch", mismatch,
         "dyn-130 phase-2 matcher/pose follow-up",
         "face cause is exact globally; affected solid count and per-STEP cause split are unavailable"),
    ]
    rows = []
    for rank, (lever, n, tickets, limit) in enumerate(
            sorted(levers, key=lambda item: (-item[1], item[0])), 1):
        rows.append({
            "rank": rank, "lever": lever, "faces_addressable": n,
            "faces_remaining": total_faces - matched - n,
            "oracle_faces_represented_after_recovery": matched + n,
            "remaining_face_fraction": fmt((total_faces - matched - n) / total_faces),
            "ticket_cross_reference": tickets, "attribution_limit": limit,
        })
    return rows


def run_audit() -> Audit:
    audit = Audit()
    before = {path.name: sha256(path) for path in DYN144_ARTIFACTS}

    per_header, per_step = read_csv(PER_STEP)
    summary_header, summary = read_csv(SUMMARY)
    oracle_header, oracle = read_csv(ORACLE)
    join_header, join = read_csv(JOIN)
    paired_header, paired = read_csv(PAIRED)
    step_header, committed_step = read_csv(DYN144_STEP)
    type_header, committed_type = read_csv(DYN144_TYPE)
    cause_header, committed_cause = read_csv(DYN144_CAUSE)
    rank_header, committed_rank = read_csv(DYN144_RANK)

    # --- schema of the five sources and of the dyn-144 comparison targets ---
    audit.add("schema", "wave6 per-step rows", 9, len(per_step))
    audit.add("schema", "wave6 per-step unique step_file", 9,
              len({r["step_file"] for r in per_step}))
    audit.add("schema", "oracle summary rows (9 STEPs + TOTAL)", 10, len(oracle))
    audit.add("schema", "paired population rows (9 STEPs + TOTAL)", 10, len(paired))
    audit.add("schema", "dyn-144 per-step header", STEP_HEADER, step_header)
    audit.add("schema", "dyn-144 type header", TYPE_HEADER, type_header)
    audit.add("schema", "dyn-144 cause header", CAUSE_HEADER, cause_header)
    audit.add("schema", "dyn-144 rank header", RANK_HEADER, rank_header)
    audit.add("schema", "dyn-144 per-step covers source STEPs in order", True,
              [r["step_file"] for r in committed_step[:-1]]
              == [r["step_file"] for r in per_step])

    oracle_by_step = {r["step_file"]: r for r in oracle if r["step_file"] != "TOTAL"}
    oracle_total = next(r for r in oracle if r["step_file"] == "TOTAL")
    paired_total = next(r for r in paired if r["step_file"] == "TOTAL")
    paired_by_step = {r["step_file"]: r for r in paired if r["step_file"] != "TOTAL"}
    summary_map = {(r["section"], r["key"]): r for r in summary}

    # --- population, derived only from wave6 per-step ---
    oracle_solids = sum(int(r["oracle_solids"]) for r in per_step)
    paired_solids = sum(int(r["solids_paired"]) for r in per_step)
    unpaired_solids = oracle_solids - paired_solids
    oracle_faces = sum(int(r["oracle_faces_total"]) for r in per_step)
    matched_faces = sum(int(r["faces_matched_halfcyl"]) for r in per_step)
    unmatched_faces = oracle_faces - matched_faces
    audit.add("population", "oracle solids", 20694, oracle_solids)
    audit.add("population", "paired solids", 2109, paired_solids)
    audit.add("population", "unpaired solids (oracle - paired)", 18585, unpaired_solids)
    audit.add("population", "unpaired solids per-step sum", 18585,
              sum(int(r["oracle_solids"]) - int(r["solids_paired"]) for r in per_step))
    audit.add("population", "oracle faces", 442668, oracle_faces)
    audit.add("population", "matched half-cylinder-equivalent faces", 14098, matched_faces)
    audit.add("population", "unmatched faces", 428570, unmatched_faces)

    # --- cross-source agreement among the five sources ---
    audit.add("cross_source", "oracle TOTAL n_solids == wave6 derived", oracle_solids,
              int(oracle_total["n_solids"]))
    audit.add("cross_source", "oracle TOTAL n_faces == wave6 derived", oracle_faces,
              int(oracle_total["n_faces"]))
    audit.add("cross_source", "paired TOTAL oracle solids == wave6 derived", oracle_solids,
              int(paired_total["oracle_solids"]))
    audit.add("cross_source", "paired TOTAL paired solids == wave6 derived", paired_solids,
              int(paired_total["solids_paired"]))
    audit.add("cross_source", "paired TOTAL oracle faces == wave6 derived", oracle_faces,
              int(paired_total["oracle_faces"]))
    audit.add("cross_source", "paired TOTAL matched faces == wave6 derived", matched_faces,
              int(paired_total["matched_halfcyl"]))
    audit.add("cross_source", "every STEP oracle/paired rows match wave6 per-step", True,
              all(int(oracle_by_step[r["step_file"]]["n_solids"]) == int(r["oracle_solids"])
                  and int(oracle_by_step[r["step_file"]]["n_faces"])
                  == int(r["oracle_faces_total"])
                  and paired_by_step[r["step_file"]]["oracle_solids"] == r["oracle_solids"]
                  and paired_by_step[r["step_file"]]["solids_paired"] == r["solids_paired"]
                  and paired_by_step[r["step_file"]]["oracle_faces"]
                  == r["oracle_faces_total"]
                  and paired_by_step[r["step_file"]]["matched_halfcyl"]
                  == r["faces_matched_halfcyl"]
                  for r in per_step))
    audit.add("cross_source", "oracle TOTAL surface faces sum", oracle_faces,
              sum(int(oracle_total[ORACLE_FIELD[s]]) for s in SURFACES))

    # --- wave6 summary face taxonomy ---
    audit.add("wave6_summary", "summary oracle_total", oracle_faces,
              int(summary_map[("faces", "oracle_total")]["wave6_count"]))
    audit.add("wave6_summary", "summary matched_halfcyl", matched_faces,
              int(summary_map[("faces", "matched_halfcyl")]["wave6_count"]))
    audit.add("wave6_summary", "summary unmatched_total", unmatched_faces,
              int(summary_map[("faces", "unmatched_total")]["wave6_count"]))
    missing_faces = int(summary_map[("unmatched_reason", "missing_solid_export")]["wave6_count"])
    mismatch_faces = sum(int(summary_map[("unmatched_reason", r)]["wave6_count"])
                         for r in MISMATCH_REASONS)
    audit.add("wave6_summary", "missing_solid_export faces", 420361, missing_faces)
    audit.add("wave6_summary", "mismatch faces (four reasons)", 8209, mismatch_faces)
    audit.add("wave6_summary", "missing + mismatch == unmatched_total", unmatched_faces,
              missing_faces + mismatch_faces)
    audit.add("wave6_summary", "missing + mismatch + matched == oracle_total", oracle_faces,
              missing_faces + mismatch_faces + matched_faces)
    audit.add("wave6_summary", "missing share of oracle faces (pct, 2dp)", "94.96",
              pct2(missing_faces, oracle_faces))
    audit.add("wave6_summary", "mismatch share of oracle faces (pct, 2dp)", "1.85",
              pct2(mismatch_faces, oracle_faces))
    audit.add("wave6_summary", "represented after missing recovery", 434459,
              matched_faces + missing_faces)
    audit.add("wave6_summary", "represented after mismatch recovery", 22307,
              matched_faces + mismatch_faces)
    audit.add("wave6_summary", "missing surface-reason bucket total", missing_faces,
              sum(int(summary_map[("unmatched_surface_reason",
                                   "%s|missing_solid_export" % s)]["wave6_count"])
                  for s in SURFACES))
    audit.add("wave6_summary", "mismatch surface-reason bucket total", mismatch_faces,
              sum(int(summary_map[("unmatched_surface_reason", "%s|%s" % (s, r))]["wave6_count"])
                  for s in SURFACES for r in MISMATCH_REASONS))
    audit.add("wave6_summary", "missing planar faces", 316842,
              int(summary_map[("unmatched_surface_reason",
                               "PLANE|missing_solid_export")]["wave6_count"]))
    audit.add("wave6_summary", "missing cylindrical faces", 93012,
              int(summary_map[("unmatched_surface_reason",
                               "CYLINDRICAL_SURFACE|missing_solid_export")]["wave6_count"]))
    audit.add("wave6_summary", "mismatch planar faces", 6767,
              sum(int(summary_map[("unmatched_surface_reason",
                                   "PLANE|%s" % r)]["wave6_count"]) for r in MISMATCH_REASONS))
    audit.add("wave6_summary", "mismatch cylindrical faces", 1439,
              sum(int(summary_map[("unmatched_surface_reason",
                                   "CYLINDRICAL_SURFACE|%s" % r)]["wave6_count"])
                  for r in MISMATCH_REASONS))
    audit.add("wave6_summary", "mismatch B-spline faces", 3,
              sum(int(summary_map[("unmatched_surface_reason",
                                   "B_SPLINE_SURFACE_WITH_KNOTS|%s" % r)]["wave6_count"])
                  for r in MISMATCH_REASONS))
    for r in MISMATCH_REASONS:
        audit.add("wave6_summary", "reason %s faces" % r,
                  int(summary_map[("unmatched_reason", r)]["wave6_count"]),
                  sum(int(summary_map[("unmatched_surface_reason",
                                       "%s|%s" % (s, r))]["wave6_count"]) for s in SURFACES))

    # --- per-step surface residuals ---
    audit.add("per_step_surface", "every STEP unmatched surfaces sum to faces-matched", True,
              all(sum(int(r[UNMATCHED_FIELD[s]]) for s in SURFACES)
                  == int(r["oracle_faces_total"]) - int(r["faces_matched_halfcyl"])
                  for r in per_step))
    audit.add("per_step_surface", "every STEP unmatched surface <= oracle surface count", True,
              all(int(r[UNMATCHED_FIELD[s]])
                  <= int(oracle_by_step[r["step_file"]][ORACLE_FIELD[s]])
                  for r in per_step for s in SURFACES))
    for surface in SURFACES:
        audit.add("per_step_surface", "%s per-step unmatched sum == summary" % surface,
                  int(summary_map[("unmatched_surface", surface)]["wave6_count"]),
                  sum(int(r[UNMATCHED_FIELD[surface]]) for r in per_step))
        miss = int(summary_map[("unmatched_surface_reason",
                                "%s|missing_solid_export" % surface)]["wave6_count"])
        mism = sum(int(summary_map[("unmatched_surface_reason",
                                    "%s|%s" % (surface, reason))]["wave6_count"])
                   for reason in MISMATCH_REASONS)
        audit.add("per_step_surface", "%s missing+mismatch == surface total" % surface,
                  int(summary_map[("unmatched_surface", surface)]["wave6_count"]), miss + mism)
    audit.add("per_step_surface", "per-surface matched sum", matched_faces,
              sum(int(oracle_by_step[r["step_file"]][ORACLE_FIELD[s]])
                  - int(r[UNMATCHED_FIELD[s]]) for r in per_step for s in SURFACES))

    # --- oracle join (type grain) ---
    audit.add("join", "join solids grand total", oracle_solids,
              sum(int(r["n_solids"]) for r in join))
    audit.add("join", "join faces grand total", oracle_faces,
              sum(int(r["n_faces"]) for r in join))
    audit.add("join", "join covers exactly the nine STEPs", True,
              {r["step_file"] for r in join} == {r["step_file"] for r in per_step})

    # --- re-derived dyn-144 tables vs committed dyn-144 tables ---
    recomputed_step = build_per_step(per_step, oracle_faces)
    compare_rows(audit, "dyn144_step", "per-step", committed_step, recomputed_step, STEP_HEADER)
    medio = next(r for r in recomputed_step if r["step_file"] == "MD-Medio-Stern")
    audit.add("note_figure", "MD-Medio-Stern oracle solids", 10995, medio["oracle_solids"])
    audit.add("note_figure", "MD-Medio-Stern paired solids", 1381, medio["solids_paired"])
    audit.add("note_figure", "MD-Medio-Stern oracle faces", 196231, medio["oracle_faces"])
    audit.add("note_figure", "MD-Medio-Stern unmatched faces", 186967, medio["faces_unmatched"])

    recomputed_cause = build_cause_rows(summary_map, unpaired_solids, oracle_faces, matched_faces)
    compare_rows(audit, "dyn144_cause", "by-cause", committed_cause, recomputed_cause, CAUSE_HEADER)
    audit.add("dyn144_cause", "cause TOTAL scopes", 2,
              sum(1 for r in committed_cause if r["scope"] == "TOTAL"))
    audit.add("dyn144_cause", "cause scopes are TOTAL plus seven surfaces", True,
              {r["scope"] for r in committed_cause} == {"TOTAL", *SURFACES})

    recomputed_rank = build_rank_rows(missing_faces, mismatch_faces, oracle_faces, matched_faces)
    compare_rows(audit, "dyn144_rank", "lever", committed_rank, recomputed_rank, RANK_HEADER)
    audit.add("dyn144_rank", "lever order",
              ["missing_solid_export", "paired_solid_mismatch"],
              [r["lever"] for r in committed_rank])

    recomputed_type = build_type_rows(join, oracle_by_step)
    compare_rows(audit, "dyn144_type", "type", committed_type, recomputed_type, TYPE_HEADER)
    audit.add("dyn144_type", "type solids per STEP sum to oracle solids", True,
              all(sum(int(r["oracle_solids"]) for r in recomputed_type
                      if r["step_file"] == s) == int(oracle_by_step[s]["n_solids"])
                  for s in oracle_by_step))
    audit.add("dyn144_type", "type faces per STEP sum to oracle faces", True,
              all(sum(int(r["oracle_faces"]) for r in recomputed_type
                      if r["step_file"] == s) == int(oracle_by_step[s]["n_faces"])
                  for s in oracle_by_step))

    # --- source-grain limits claimed by the dyn-144 note ---
    cause_keys = ("missing_solid_export",) + MISMATCH_REASONS
    audit.add("grain_limit", "wave6 per-step header has no face-cause column", True,
              not any(k in field for field in per_header for k in cause_keys))
    audit.add("grain_limit", "wave6 summary header has no step_file column", True,
              "step_file" not in summary_header)
    audit.add("grain_limit", "wave6 summary has no STEP-named key", True,
              not any(r["key"] in {s["step_file"] for s in per_step} for r in summary))
    audit.add("grain_limit", "paired header has no cause column", True,
              not any("cause" in field for field in paired_header))
    audit.add("grain_limit", "oracle summary header has no cause column", True,
              not any("cause" in field for field in oracle_header))
    audit.add("grain_limit", "join header has no solid-id or cause column", True,
              not any(field in join_header
                      for field in ("solid_id", "solid_eid", "solid_name", "cause")))
    audit.add("grain_limit", "dyn-144 cause scopes are not STEPs", True,
              not ({r["scope"] for r in committed_cause}
                   & {r["step_file"] for r in per_step}))

    after = {path.name: sha256(path) for path in DYN144_ARTIFACTS}
    audit.add("integrity", "dyn-144 artifacts unchanged during audit", True, before == after)
    return audit


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path,
                        default=DATA / "dyn-289-dyn144-recount-checks.csv")
    parser.add_argument("--check", action="store_true",
                        help="verify the committed checks CSV matches a fresh derivation")
    args = parser.parse_args()
    audit = run_audit()
    rendered = audit.render()
    if args.check:
        if not args.out.exists() or args.out.read_text(encoding="utf-8") != rendered:
            print("dyn-289 checks CSV differs from fresh derivation: %s" % args.out)
            return 1
    else:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered, encoding="utf-8")
    print("dyn-289 dyn-144 recount: %d checks, %d mismatches"
          % (len(audit.checks), len(audit.failures)))
    print("output: %s" % args.out)
    for c in audit.failures:
        print("  %s %s: %s expected=%s observed=%s"
              % (c["check_id"], c["category"], c["description"], c["expected"], c["observed"]))
    return 1 if audit.failures else 0


if __name__ == "__main__":
    sys.exit(main())
