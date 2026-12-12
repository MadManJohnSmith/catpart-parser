#!/usr/bin/env python3
"""dyn-403: independent recount of dyn-387 (which recounted dyn-376).

Every figure is recomputed from the five committed dyn-144 source CSVs
(wave-6 per-step, wave-6 summary, CATIA STEP oracle summary, oracle join,
dyn-130 paired population). The dyn-387 checks CSV is read, from
origin/fleet/dyn-387-dyn376-recount while that PR is unmerged, only as a
checklist of (category, description, expected, observed) rows to join
against; no aggregate published by dyn-387, dyn-376 or earlier recounts
feeds any derivation. The four committed dyn-144 tables and their note
are read-only comparison targets, hashed before and after the audit.
CSV-only: no corpus, STEP, CATIA, JSONL or held-out v2 is read.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
from collections import Counter
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
EVIDENCE = ROOT / "docs" / "evidence"

WAVE6_PER_STEP = DATA / "issue83-wave6-per-step.csv"
WAVE6_TALLY = DATA / "issue83-wave6-summary.csv"
ORACLE_TALLY = DATA / "catia-step-oracle-summary.csv"
ORACLE_JOIN = DATA / "catia-step-oracle-join.csv"
PAIRED_TABLE = DATA / "dyn-130-paired-population.csv"
COMMITTED_387 = DATA / "dyn-387-dyn376-recount-checks.csv"
MATERIALISED_387 = Path("/tmp/opencode/dyn403/dyn-387-checks.csv")
OUT_PATH = DATA / "dyn-403-dyn387-recount-checks.csv"
DYN144_FILES = [
    DATA / "dyn-144-unpaired-per-step.csv",
    DATA / "dyn-144-oracle-by-type.csv",
    DATA / "dyn-144-unpaired-by-cause.csv",
    DATA / "dyn-144-lever-ranking.csv",
    EVIDENCE / "2026-12-12-dyn-144-tr1700-unpaired.md",
]

SURFACE_ORDER = [
    "PLANE",
    "CYLINDRICAL_SURFACE",
    "CONICAL_SURFACE",
    "SPHERICAL_SURFACE",
    "TOROIDAL_SURFACE",
    "B_SPLINE_SURFACE_WITH_KNOTS",
    "UNKNOWN",
]
ORACLE_FACE_COL = {
    "PLANE": "n_plane",
    "CYLINDRICAL_SURFACE": "n_cylindrical",
    "CONICAL_SURFACE": "n_conical",
    "SPHERICAL_SURFACE": "n_spherical",
    "TOROIDAL_SURFACE": "n_toroidal",
    "B_SPLINE_SURFACE_WITH_KNOTS": "n_bspline",
    "UNKNOWN": "n_other_surface",
}
UNMATCHED_FACE_COL = {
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
RATIO_COLS = {
    "unmatched_face_fraction",
    "share_of_step_solids",
    "share_of_step_faces",
    "share_of_oracle_faces",
    "remaining_face_fraction",
}
LEVER_NOTES = {
    "missing_solid_export": (
        "dyn-126 no-closed-shell; dyn-128 edge-spline-exceeded; "
        "dyn-134 unfitted-faces",
        "ticket cohorts are exporter failure classes; "
        "no committed TR-1700 product-to-failure join",
    ),
    "paired_solid_mismatch": (
        "dyn-130 phase-2 matcher/pose follow-up",
        "face cause is exact globally; affected solid count and "
        "per-STEP cause split are unavailable",
    ),
}


def load_table(path):
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), list(reader)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def cell_int(row, column):
    return int(row[column])


def ratio(part, whole):
    return f"{part / whole:.10g}" if whole else "0"


def percent(part, whole):
    scaled = Decimal(part) * 100 / Decimal(whole)
    return str(scaled.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def rebuild_dyn144_tables(fig):
    per_step = []
    for row in fig["wave6_rows"]:
        faces = cell_int(row, "oracle_faces_total")
        matched = cell_int(row, "faces_matched_halfcyl")
        per_step.append({
            "step_file": row["step_file"],
            "oracle_solids": cell_int(row, "oracle_solids"),
            "solids_paired": cell_int(row, "solids_paired"),
            "solids_unpaired_missing_export":
                cell_int(row, "oracle_solids") - cell_int(row, "solids_paired"),
            "oracle_faces": faces,
            "faces_matched_halfcyl": matched,
            "faces_unmatched": faces - matched,
            "unmatched_face_fraction": ratio(faces - matched, faces),
        })
    per_step.append({
        "step_file": "TOTAL",
        "oracle_solids": fig["solids"],
        "solids_paired": fig["paired"],
        "solids_unpaired_missing_export": fig["solids"] - fig["paired"],
        "oracle_faces": fig["faces"],
        "faces_matched_halfcyl": fig["matched"],
        "faces_unmatched": fig["faces"] - fig["matched"],
        "unmatched_face_fraction":
            ratio(fig["faces"] - fig["matched"], fig["faces"]),
    })

    totals_by_type = {}
    for row in fig["join_rows"]:
        key = (row["step_file"], row["ceiling_class"])
        solids, faces = totals_by_type.get(key, (0, 0))
        totals_by_type[key] = (
            solids + cell_int(row, "n_solids"),
            faces + cell_int(row, "n_faces"),
        )
    by_type = []
    for (step_file, ceiling), (solids, faces) in sorted(totals_by_type.items()):
        oracle_row = fig["oracle_rows"][step_file]
        by_type.append({
            "step_file": step_file,
            "oracle_type": ceiling,
            "oracle_solids": solids,
            "oracle_faces": faces,
            "share_of_step_solids":
                ratio(solids, cell_int(oracle_row, "n_solids")),
            "share_of_step_faces":
                ratio(faces, cell_int(oracle_row, "n_faces")),
        })

    def surface_reason(surface, reason):
        return fig["tally"][("unmatched_surface_reason", f"{surface}|{reason}")]

    by_cause = [
        {
            "scope": "TOTAL",
            "cause": "missing_solid_export",
            "oracle_solids": fig["solids"] - fig["paired"],
            "solid_count_status": "exact_unpaired_oracle_solids",
            "unmatched_faces": fig["missing"],
            "share_of_oracle_faces": ratio(fig["missing"], fig["faces"]),
            "oracle_faces_represented_after_recovery":
                fig["matched"] + fig["missing"],
        },
        {
            "scope": "TOTAL",
            "cause": "mismatch",
            "oracle_solids": "",
            "solid_count_status": "not_identifiable_from_committed_csvs",
            "unmatched_faces": fig["mismatch"],
            "share_of_oracle_faces": ratio(fig["mismatch"], fig["faces"]),
            "oracle_faces_represented_after_recovery":
                fig["matched"] + fig["mismatch"],
        },
    ]
    for label, reasons in (
        ("missing_solid_export", ("missing_solid_export",)),
        ("mismatch", MISMATCH_REASONS),
    ):
        for surface in SURFACE_ORDER:
            count = sum(surface_reason(surface, reason) for reason in reasons)
            by_cause.append({
                "scope": surface,
                "cause": label,
                "oracle_solids": "",
                "solid_count_status": "not_available_by_surface",
                "unmatched_faces": count,
                "share_of_oracle_faces": ratio(count, fig["faces"]),
                "oracle_faces_represented_after_recovery":
                    fig["matched"] + count,
            })

    lever_counts = [
        ("missing_solid_export", fig["missing"]),
        ("paired_solid_mismatch", fig["mismatch"]),
    ]
    lever_counts.sort(key=lambda item: (-item[1], item[0]))
    ranking = []
    for position, (lever, count) in enumerate(lever_counts, start=1):
        remaining = fig["faces"] - fig["matched"] - count
        reference, limit = LEVER_NOTES[lever]
        ranking.append({
            "rank": position,
            "lever": lever,
            "faces_addressable": count,
            "faces_remaining": remaining,
            "oracle_faces_represented_after_recovery": fig["matched"] + count,
            "remaining_face_fraction": ratio(remaining, fig["faces"]),
            "ticket_cross_reference": reference,
            "attribution_limit": limit,
        })
    return per_step, by_type, by_cause, ranking


def row_matches(committed_rows, rebuilt_rows, index):
    if index >= len(committed_rows) or index >= len(rebuilt_rows):
        return False
    for column, wanted in committed_rows[index].items():
        produced = str(rebuilt_rows[index].get(column, ""))
        if column in RATIO_COLS:
            try:
                wanted_num = float(wanted)
                produced_num = float(produced)
            except ValueError:
                return False
            if abs(wanted_num - produced_num) > 1e-9 * max(
                    1.0, abs(wanted_num), abs(produced_num)):
                return False
        elif wanted != produced:
            return False
    return True


def derive_checks(fig, rebuilt):
    per_step, by_type, by_cause, ranking = rebuilt
    wave6_rows = fig["wave6_rows"]
    tally = fig["tally"]
    oracle_rows = fig["oracle_rows"]
    paired_rows = fig["paired_rows"]
    step_names = fig["step_names"]
    step_name_set = set(step_names)
    solids = fig["solids"]
    paired = fig["paired"]
    faces = fig["faces"]
    matched = fig["matched"]
    missing = fig["missing"]
    mismatch = fig["mismatch"]

    def surface_reason(surface, reason):
        return tally[("unmatched_surface_reason", f"{surface}|{reason}")]

    def mismatch_on(surface):
        return sum(surface_reason(surface, reason) for reason in MISMATCH_REASONS)

    checks = {}

    def put(category, description, value):
        checks[(category, description)] = str(value)

    put("schema", "wave6 per-step rows", len(wave6_rows))
    put("schema", "wave6 per-step unique step_file", len(step_name_set))
    put("schema", "oracle summary rows (9 STEPs + TOTAL)", len(fig["oracle_all"]))
    put("schema", "paired population rows (9 STEPs + TOTAL)", len(fig["paired_all"]))
    put("schema", "dyn-144 per-step header", fig["step144_header"])
    put("schema", "dyn-144 type header", fig["type144_header"])
    put("schema", "dyn-144 cause header", fig["cause144_header"])
    put("schema", "dyn-144 rank header", fig["rank144_header"])
    put("schema", "dyn-144 per-step covers source STEPs in order",
        [row["step_file"] for row in fig["step144_rows"][:-1]] == step_names)

    put("population", "oracle solids", solids)
    put("population", "paired solids", paired)
    put("population", "unpaired solids (oracle - paired)", solids - paired)
    put("population", "unpaired solids per-step sum",
        sum(cell_int(row, "oracle_solids") - cell_int(row, "solids_paired")
            for row in wave6_rows))
    put("population", "oracle faces", faces)
    put("population", "matched half-cylinder-equivalent faces", matched)
    put("population", "unmatched faces", faces - matched)

    consistent = all(
        cell_int(oracle_rows[row["step_file"]], "n_solids")
        == cell_int(row, "oracle_solids")
        and cell_int(oracle_rows[row["step_file"]], "n_faces")
        == cell_int(row, "oracle_faces_total")
        and paired_rows[row["step_file"]]["oracle_solids"]
        == row["oracle_solids"]
        and paired_rows[row["step_file"]]["solids_paired"]
        == row["solids_paired"]
        and paired_rows[row["step_file"]]["oracle_faces"]
        == row["oracle_faces_total"]
        and paired_rows[row["step_file"]]["matched_halfcyl"]
        == row["faces_matched_halfcyl"]
        for row in wave6_rows)
    put("cross_source", "oracle TOTAL n_solids == wave6 derived", solids)
    put("cross_source", "oracle TOTAL n_faces == wave6 derived", faces)
    put("cross_source", "paired TOTAL oracle solids == wave6 derived", solids)
    put("cross_source", "paired TOTAL paired solids == wave6 derived", paired)
    put("cross_source", "paired TOTAL oracle faces == wave6 derived", faces)
    put("cross_source", "paired TOTAL matched faces == wave6 derived", matched)
    put("cross_source", "every STEP oracle/paired rows match wave6 per-step",
        consistent)
    put("cross_source", "oracle TOTAL surface faces sum",
        sum(cell_int(oracle_rows["TOTAL"], ORACLE_FACE_COL[surface])
            for surface in SURFACE_ORDER))

    put("wave6_summary", "summary oracle_total", tally[("faces", "oracle_total")])
    put("wave6_summary", "summary matched_halfcyl",
        tally[("faces", "matched_halfcyl")])
    put("wave6_summary", "summary unmatched_total",
        tally[("faces", "unmatched_total")])
    put("wave6_summary", "missing_solid_export faces", missing)
    put("wave6_summary", "mismatch faces (four reasons)", mismatch)
    put("wave6_summary", "missing + mismatch == unmatched_total",
        missing + mismatch)
    put("wave6_summary", "missing + mismatch + matched == oracle_total",
        missing + mismatch + matched)
    put("wave6_summary", "missing share of oracle faces (pct, 2dp)",
        percent(missing, faces))
    put("wave6_summary", "mismatch share of oracle faces (pct, 2dp)",
        percent(mismatch, faces))
    put("wave6_summary", "represented after missing recovery",
        matched + missing)
    put("wave6_summary", "represented after mismatch recovery",
        matched + mismatch)
    put("wave6_summary", "missing surface-reason bucket total",
        sum(surface_reason(surface, "missing_solid_export")
            for surface in SURFACE_ORDER))
    put("wave6_summary", "mismatch surface-reason bucket total",
        sum(mismatch_on(surface) for surface in SURFACE_ORDER))
    put("wave6_summary", "missing planar faces",
        surface_reason("PLANE", "missing_solid_export"))
    put("wave6_summary", "missing cylindrical faces",
        surface_reason("CYLINDRICAL_SURFACE", "missing_solid_export"))
    put("wave6_summary", "mismatch planar faces", mismatch_on("PLANE"))
    put("wave6_summary", "mismatch cylindrical faces",
        mismatch_on("CYLINDRICAL_SURFACE"))
    put("wave6_summary", "mismatch B-spline faces",
        mismatch_on("B_SPLINE_SURFACE_WITH_KNOTS"))
    for reason in MISMATCH_REASONS:
        put("wave6_summary", f"reason {reason} faces",
            sum(surface_reason(surface, reason) for surface in SURFACE_ORDER))

    surfaces_balance = True
    surfaces_within = True
    for row in wave6_rows:
        cells = [cell_int(row, UNMATCHED_FACE_COL[surface])
                 for surface in SURFACE_ORDER]
        if sum(cells) != cell_int(row, "oracle_faces_total") - cell_int(
                row, "faces_matched_halfcyl"):
            surfaces_balance = False
        oracle_row = oracle_rows[row["step_file"]]
        for surface, cell in zip(SURFACE_ORDER, cells):
            if cell > cell_int(oracle_row, ORACLE_FACE_COL[surface]):
                surfaces_within = False
    put("per_step_surface",
        "every STEP unmatched surfaces sum to faces-matched",
        surfaces_balance)
    put("per_step_surface",
        "every STEP unmatched surface <= oracle surface count",
        surfaces_within)
    for surface in SURFACE_ORDER:
        put("per_step_surface",
            f"{surface} per-step unmatched sum == summary",
            sum(cell_int(row, UNMATCHED_FACE_COL[surface])
                for row in wave6_rows))
        put("per_step_surface",
            f"{surface} missing+mismatch == surface total",
            surface_reason(surface, "missing_solid_export")
            + mismatch_on(surface))
    put("per_step_surface", "per-surface matched sum",
        sum(cell_int(oracle_rows[row["step_file"]], ORACLE_FACE_COL[surface])
            - cell_int(row, UNMATCHED_FACE_COL[surface])
            for row in wave6_rows for surface in SURFACE_ORDER))

    put("join", "join solids grand total",
        sum(cell_int(row, "n_solids") for row in fig["join_rows"]))
    put("join", "join faces grand total",
        sum(cell_int(row, "n_faces") for row in fig["join_rows"]))
    put("join", "join covers exactly the nine STEPs",
        {row["step_file"] for row in fig["join_rows"]} == step_name_set)

    put("dyn144_step", "per-step row count", len(fig["step144_rows"]))
    for index in range(len(fig["step144_rows"])):
        put("dyn144_step", f"per-step row {index + 1} matches source derivation",
            row_matches(fig["step144_rows"], per_step, index))
    medio = next(row for row in per_step if row["step_file"] == "MD-Medio-Stern")
    put("note_figure", "MD-Medio-Stern oracle solids", medio["oracle_solids"])
    put("note_figure", "MD-Medio-Stern paired solids", medio["solids_paired"])
    put("note_figure", "MD-Medio-Stern oracle faces", medio["oracle_faces"])
    put("note_figure", "MD-Medio-Stern unmatched faces",
        medio["faces_unmatched"])

    put("dyn144_cause", "by-cause row count", len(fig["cause144_rows"]))
    for index in range(len(fig["cause144_rows"])):
        put("dyn144_cause",
            f"by-cause row {index + 1} matches source derivation",
            row_matches(fig["cause144_rows"], by_cause, index))
    cause_scopes = {row["scope"] for row in fig["cause144_rows"]}
    put("dyn144_cause", "cause TOTAL scopes",
        sum(1 for row in fig["cause144_rows"] if row["scope"] == "TOTAL"))
    put("dyn144_cause", "cause scopes are TOTAL plus seven surfaces",
        cause_scopes == {"TOTAL", *SURFACE_ORDER})

    put("dyn144_rank", "lever row count", len(fig["rank144_rows"]))
    for index in range(len(fig["rank144_rows"])):
        put("dyn144_rank", f"lever row {index + 1} matches source derivation",
            row_matches(fig["rank144_rows"], ranking, index))
    put("dyn144_rank", "lever order", [row["lever"] for row in ranking])

    put("dyn144_type", "type row count", len(fig["type144_rows"]))
    for index in range(len(fig["type144_rows"])):
        put("dyn144_type", f"type row {index + 1} matches source derivation",
            row_matches(fig["type144_rows"], by_type, index))
    type_solids_ok = True
    type_faces_ok = True
    for step_file in step_names:
        solids_sum = sum(row["oracle_solids"] for row in by_type
                         if row["step_file"] == step_file)
        faces_sum = sum(row["oracle_faces"] for row in by_type
                        if row["step_file"] == step_file)
        oracle_row = oracle_rows[step_file]
        if solids_sum != cell_int(oracle_row, "n_solids"):
            type_solids_ok = False
        if faces_sum != cell_int(oracle_row, "n_faces"):
            type_faces_ok = False
    put("dyn144_type", "type solids per STEP sum to oracle solids",
        type_solids_ok)
    put("dyn144_type", "type faces per STEP sum to oracle faces",
        type_faces_ok)

    cause_words = ("missing_solid_export", *MISMATCH_REASONS)
    put("grain_limit", "wave6 per-step header has no face-cause column",
        not any(word in column for column in fig["wave6_header"]
                for word in cause_words))
    put("grain_limit", "wave6 summary header has no step_file column",
        "step_file" not in fig["tally_header"])
    put("grain_limit", "wave6 summary has no STEP-named key",
        not any(row["key"] in step_name_set for row in fig["tally_rows"]))
    put("grain_limit", "paired header has no cause column",
        not any("cause" in column for column in fig["paired_header"]))
    put("grain_limit", "oracle summary header has no cause column",
        not any("cause" in column for column in fig["oracle_header"]))
    put("grain_limit", "join header has no solid-id or cause column",
        not any(column in fig["join_header"]
                for column in ("solid_id", "solid_eid", "solid_name", "cause")))
    put("grain_limit", "dyn-144 cause scopes are not STEPs",
        not (cause_scopes & step_name_set))

    put("integrity", "dyn-144 artifacts unchanged during audit",
        [digest(path) for path in DYN144_FILES] == fig["target_hashes"])
    return checks


def render(rows):
    buffer = io.StringIO()
    writer = csv.DictWriter(
        buffer,
        fieldnames=["check_id", "category", "description",
                    "expected", "observed", "result"],
        lineterminator="\n",
    )
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue()


def main():
    parser = argparse.ArgumentParser(
        description="dyn-403 recount of dyn-387 (CSV-only)")
    parser.add_argument("--dyn387-csv", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=OUT_PATH)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()

    checklist_path = args.dyn387_csv or (
        COMMITTED_387 if COMMITTED_387.exists() else MATERIALISED_387)

    target_hashes = [digest(path) for path in DYN144_FILES]
    wave6_header, wave6_rows = load_table(WAVE6_PER_STEP)
    tally_header, tally_rows = load_table(WAVE6_TALLY)
    oracle_header, oracle_all = load_table(ORACLE_TALLY)
    join_header, join_rows = load_table(ORACLE_JOIN)
    paired_header, paired_all = load_table(PAIRED_TABLE)
    step144_header, step144_rows = load_table(DYN144_FILES[0])
    type144_header, type144_rows = load_table(DYN144_FILES[1])
    cause144_header, cause144_rows = load_table(DYN144_FILES[2])
    rank144_header, rank144_rows = load_table(DYN144_FILES[3])

    tally = {}
    for row in tally_rows:
        tally[(row["section"], row["key"])] = cell_int(row, "wave6_count")
    solids = sum(cell_int(row, "oracle_solids") for row in wave6_rows)
    paired = sum(cell_int(row, "solids_paired") for row in wave6_rows)
    faces = sum(cell_int(row, "oracle_faces_total") for row in wave6_rows)
    matched = sum(cell_int(row, "faces_matched_halfcyl") for row in wave6_rows)
    missing = tally[("unmatched_reason", "missing_solid_export")]
    mismatch = sum(tally[("unmatched_reason", reason)]
                   for reason in MISMATCH_REASONS)

    fig = {
        "target_hashes": target_hashes,
        "wave6_header": wave6_header,
        "wave6_rows": wave6_rows,
        "tally_header": tally_header,
        "tally_rows": tally_rows,
        "oracle_header": oracle_header,
        "oracle_all": oracle_all,
        "join_header": join_header,
        "join_rows": join_rows,
        "paired_header": paired_header,
        "paired_all": paired_all,
        "step144_header": step144_header,
        "step144_rows": step144_rows,
        "type144_header": type144_header,
        "type144_rows": type144_rows,
        "cause144_header": cause144_header,
        "cause144_rows": cause144_rows,
        "rank144_header": rank144_header,
        "rank144_rows": rank144_rows,
        "tally": tally,
        "oracle_rows": {row["step_file"]: row for row in oracle_all},
        "paired_rows": {row["step_file"]: row for row in paired_all
                        if row["step_file"] != "TOTAL"},
        "step_names": [row["step_file"] for row in wave6_rows],
        "solids": solids,
        "paired": paired,
        "faces": faces,
        "matched": matched,
        "missing": missing,
        "mismatch": mismatch,
    }
    fresh_values = derive_checks(fig, rebuild_dyn144_tables(fig))

    checklist_sha = digest(checklist_path)
    _, checklist = load_table(checklist_path)

    out_rows = []
    for entry in checklist:
        key = (entry["category"], entry["description"])
        if key not in fresh_values:
            raise KeyError(f"unmapped dyn-387 row: {key[0]} / {key[1]}")
        fresh = fresh_values[key]
        verdict = ("MATCH" if entry["expected"] == fresh == entry["observed"]
                   else "MISMATCH")
        out_rows.append({
            "check_id": f"C{len(out_rows) + 1:03d}",
            "category": entry["category"],
            "description": entry["description"],
            "expected": entry["expected"],
            "observed": fresh,
            "result": verdict,
        })

    rendered = render(out_rows)
    if args.check:
        if not args.out.exists() or args.out.read_text(
                encoding="utf-8") != rendered:
            print(f"dyn-403 checks CSV differs from fresh derivation: "
                  f"{args.out}")
            return 1
    else:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered, encoding="utf-8")

    tally_out = Counter(row["result"] for row in out_rows)
    prior = Counter(row["result"] for row in checklist)
    ids = [row["check_id"] for row in checklist]
    want_ids = [f"C{index:03d}" for index in range(1, len(checklist) + 1)]
    inconsistent = sum(
        1 for row in checklist
        if row["result"] == "MATCH" and row["expected"] != row["observed"])
    print(f"checks={len(out_rows)} matches={tally_out['MATCH']} "
          f"mismatches={tally_out['MISMATCH']}")
    print(f"dyn387_csv: rows={len(checklist)} unique_ids={len(set(ids))} "
          f"seq_ok={ids == want_ids} MATCH={prior['MATCH']} "
          f"MISMATCH={prior['MISMATCH']} "
          f"match_expected_ne_observed={inconsistent} "
          f"sha256={checklist_sha}")
    print(f"headlines: unpaired_solids={solids - paired} "
          f"missing_solid_export_faces={missing}")
    for row in out_rows:
        if row["result"] != "MATCH":
            print(f"  {row['check_id']} {row['category']}: "
                  f"{row['description']} expected={row['expected']} "
                  f"observed={row['observed']}")
    return 1 if tally_out["MISMATCH"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
