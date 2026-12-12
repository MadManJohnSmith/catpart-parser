#!/usr/bin/env python3
"""dyn-387: independent recount of dyn-376 (which recounted dyn-366).

All figures are recomputed from the five committed dyn-144 source CSVs
(wave-6 per-step, wave-6 summary, CATIA STEP oracle summary, oracle join,
dyn-130 paired population). The dyn-376 checks CSV, read from
origin/fleet/dyn-376-dyn366-recount while that PR is unmerged, is used
only as the (category, description, expected, observed) checklist to
join against; no aggregate published by dyn-376, dyn-366 or dyn-356
feeds any derivation. The four committed dyn-144 tables and note are
read-only comparison targets, hashed before and after. CSV-only: no
corpus, STEP, CATIA, JSONL or held-out v2 is read.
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

WAVE6_STEP = DATA / "issue83-wave6-per-step.csv"
WAVE6_SUMMARY = DATA / "issue83-wave6-summary.csv"
ORACLE_SUMMARY = DATA / "catia-step-oracle-summary.csv"
ORACLE_JOIN = DATA / "catia-step-oracle-join.csv"
PAIRED_POP = DATA / "dyn-130-paired-population.csv"
COMMITTED_376 = DATA / "dyn-376-dyn366-recount-checks.csv"
MATERIALISED_376 = Path("/tmp/opencode/dyn387/dyn-376-checks.csv")
DEFAULT_OUT = DATA / "dyn-387-dyn376-recount-checks.csv"
DYN144_TARGETS = [
    DATA / "dyn-144-unpaired-per-step.csv",
    DATA / "dyn-144-oracle-by-type.csv",
    DATA / "dyn-144-unpaired-by-cause.csv",
    DATA / "dyn-144-lever-ranking.csv",
    EVIDENCE / "2026-12-12-dyn-144-tr1700-unpaired.md",
]

SURFACES = [
    "PLANE",
    "CYLINDRICAL_SURFACE",
    "CONICAL_SURFACE",
    "SPHERICAL_SURFACE",
    "TOROIDAL_SURFACE",
    "B_SPLINE_SURFACE_WITH_KNOTS",
    "UNKNOWN",
]
ORACLE_COL = {
    "PLANE": "n_plane",
    "CYLINDRICAL_SURFACE": "n_cylindrical",
    "CONICAL_SURFACE": "n_conical",
    "SPHERICAL_SURFACE": "n_spherical",
    "TOROIDAL_SURFACE": "n_toroidal",
    "B_SPLINE_SURFACE_WITH_KNOTS": "n_bspline",
    "UNKNOWN": "n_other_surface",
}
UNMATCHED_COL = {
    "PLANE": "unmatched_plane",
    "CYLINDRICAL_SURFACE": "unmatched_cylindrical",
    "CONICAL_SURFACE": "unmatched_conical",
    "SPHERICAL_SURFACE": "unmatched_spherical",
    "TOROIDAL_SURFACE": "unmatched_toroidal",
    "B_SPLINE_SURFACE_WITH_KNOTS": "unmatched_bspline",
    "UNKNOWN": "unmatched_other",
}
MISMATCH_REASONS = [
    "angle_mismatch",
    "offset_or_radius_mismatch",
    "extra_or_missing_face_count",
    "frame_unaligned",
]
FRACTION_COLS = {
    "unmatched_face_fraction",
    "share_of_step_solids",
    "share_of_step_faces",
    "share_of_oracle_faces",
    "remaining_face_fraction",
}
LEVER_TEXT = {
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


def read_csv(path):
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), list(reader)


def sha_of(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def as_int(row, column):
    return int(row[column])


def ratio_text(part, whole):
    return f"{part / whole:.10g}" if whole else "0"


def percent_text(part, whole):
    scaled = Decimal(part) * 100 / Decimal(whole)
    return str(scaled.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def build_tables(ctx):
    steps = ctx["steps"]
    oracle_by_step = ctx["oracle_by_step"]
    total_solids = ctx["total_solids"]
    total_paired = ctx["total_paired"]
    total_faces = ctx["total_faces"]
    total_matched = ctx["total_matched"]
    missing = ctx["missing_faces"]
    mismatch = ctx["mismatch_faces"]
    tally = ctx["tally"]

    def surface_reason(surface, reason):
        return tally[("unmatched_surface_reason", f"{surface}|{reason}")]

    def mismatch_on(surface):
        return sum(surface_reason(surface, r) for r in MISMATCH_REASONS)

    per_step = []
    for row in steps:
        faces = as_int(row, "oracle_faces_total")
        matched = as_int(row, "faces_matched_halfcyl")
        per_step.append({
            "step_file": row["step_file"],
            "oracle_solids": as_int(row, "oracle_solids"),
            "solids_paired": as_int(row, "solids_paired"),
            "solids_unpaired_missing_export":
                as_int(row, "oracle_solids") - as_int(row, "solids_paired"),
            "oracle_faces": faces,
            "faces_matched_halfcyl": matched,
            "faces_unmatched": faces - matched,
            "unmatched_face_fraction": ratio_text(faces - matched, faces),
        })
    per_step.append({
        "step_file": "TOTAL",
        "oracle_solids": total_solids,
        "solids_paired": total_paired,
        "solids_unpaired_missing_export": total_solids - total_paired,
        "oracle_faces": total_faces,
        "faces_matched_halfcyl": total_matched,
        "faces_unmatched": total_faces - total_matched,
        "unmatched_face_fraction": ratio_text(
            total_faces - total_matched, total_faces),
    })

    grouped = {}
    for row in ctx["join"]:
        key = (row["step_file"], row["ceiling_class"])
        solids, faces = grouped.get(key, (0, 0))
        grouped[key] = (solids + as_int(row, "n_solids"),
                        faces + as_int(row, "n_faces"))
    by_type = []
    for (step_file, ceiling), (solids, faces) in sorted(grouped.items()):
        oracle = oracle_by_step[step_file]
        by_type.append({
            "step_file": step_file,
            "oracle_type": ceiling,
            "oracle_solids": solids,
            "oracle_faces": faces,
            "share_of_step_solids": ratio_text(
                solids, as_int(oracle, "n_solids")),
            "share_of_step_faces": ratio_text(
                faces, as_int(oracle, "n_faces")),
        })

    by_cause = [
        {
            "scope": "TOTAL",
            "cause": "missing_solid_export",
            "oracle_solids": total_solids - total_paired,
            "solid_count_status": "exact_unpaired_oracle_solids",
            "unmatched_faces": missing,
            "share_of_oracle_faces": ratio_text(missing, total_faces),
            "oracle_faces_represented_after_recovery": total_matched + missing,
        },
        {
            "scope": "TOTAL",
            "cause": "mismatch",
            "oracle_solids": "",
            "solid_count_status": "not_identifiable_from_committed_csvs",
            "unmatched_faces": mismatch,
            "share_of_oracle_faces": ratio_text(mismatch, total_faces),
            "oracle_faces_represented_after_recovery": total_matched + mismatch,
        },
    ]
    for label, reasons in (
        ("missing_solid_export", ("missing_solid_export",)),
        ("mismatch", tuple(MISMATCH_REASONS)),
    ):
        for surface in SURFACES:
            count = sum(surface_reason(surface, r) for r in reasons)
            by_cause.append({
                "scope": surface,
                "cause": label,
                "oracle_solids": "",
                "solid_count_status": "not_available_by_surface",
                "unmatched_faces": count,
                "share_of_oracle_faces": ratio_text(count, total_faces),
                "oracle_faces_represented_after_recovery": total_matched + count,
            })

    levers = [("missing_solid_export", missing),
              ("paired_solid_mismatch", mismatch)]
    levers.sort(key=lambda item: (-item[1], item[0]))
    ranking = []
    for position, (lever, count) in enumerate(levers, start=1):
        remaining = total_faces - total_matched - count
        reference, limit = LEVER_TEXT[lever]
        ranking.append({
            "rank": position,
            "lever": lever,
            "faces_addressable": count,
            "faces_remaining": remaining,
            "oracle_faces_represented_after_recovery": total_matched + count,
            "remaining_face_fraction": ratio_text(remaining, total_faces),
            "ticket_cross_reference": reference,
            "attribution_limit": limit,
        })
    return per_step, by_type, by_cause, ranking


def rows_agree(committed, rebuilt, index):
    if index >= len(committed) or index >= len(rebuilt):
        return False
    for column, wanted in committed[index].items():
        produced = str(rebuilt[index].get(column, ""))
        if column in FRACTION_COLS:
            try:
                wanted_f = float(wanted)
                produced_f = float(produced)
            except ValueError:
                return False
            if abs(wanted_f - produced_f) > 1e-9 * max(
                    1.0, abs(wanted_f), abs(produced_f)):
                return False
        elif wanted != produced:
            return False
    return True


def derive(ctx, rebuilt):
    per_step, by_type, by_cause, ranking = rebuilt
    steps = ctx["steps"]
    tally = ctx["tally"]
    oracle_by_step = ctx["oracle_by_step"]
    paired_by_step = ctx["paired_by_step"]
    step_names = ctx["step_names"]
    step_set = set(step_names)
    total_solids = ctx["total_solids"]
    total_paired = ctx["total_paired"]
    total_faces = ctx["total_faces"]
    total_matched = ctx["total_matched"]
    missing = ctx["missing_faces"]
    mismatch = ctx["mismatch_faces"]

    def surface_reason(surface, reason):
        return tally[("unmatched_surface_reason", f"{surface}|{reason}")]

    def mismatch_on(surface):
        return sum(surface_reason(surface, r) for r in MISMATCH_REASONS)

    values = {}

    def put(category, description, value):
        values[(category, description)] = str(value)

    put("schema", "wave6 per-step rows", len(steps))
    put("schema", "wave6 per-step unique step_file", len(step_set))
    put("schema", "oracle summary rows (9 STEPs + TOTAL)", len(ctx["oracle"]))
    put("schema", "paired population rows (9 STEPs + TOTAL)", len(ctx["paired"]))
    put("schema", "dyn-144 per-step header", ctx["step144_header"])
    put("schema", "dyn-144 type header", ctx["type144_header"])
    put("schema", "dyn-144 cause header", ctx["cause144_header"])
    put("schema", "dyn-144 rank header", ctx["rank144_header"])
    put("schema", "dyn-144 per-step covers source STEPs in order",
        [r["step_file"] for r in ctx["step144"][:-1]] == step_names)

    put("population", "oracle solids", total_solids)
    put("population", "paired solids", total_paired)
    put("population", "unpaired solids (oracle - paired)",
        total_solids - total_paired)
    put("population", "unpaired solids per-step sum",
        sum(as_int(r, "oracle_solids") - as_int(r, "solids_paired")
            for r in steps))
    put("population", "oracle faces", total_faces)
    put("population", "matched half-cylinder-equivalent faces", total_matched)
    put("population", "unmatched faces", total_faces - total_matched)

    consistent = all(
        as_int(oracle_by_step[r["step_file"]], "n_solids")
        == as_int(r, "oracle_solids")
        and as_int(oracle_by_step[r["step_file"]], "n_faces")
        == as_int(r, "oracle_faces_total")
        and paired_by_step[r["step_file"]]["oracle_solids"]
        == r["oracle_solids"]
        and paired_by_step[r["step_file"]]["solids_paired"]
        == r["solids_paired"]
        and paired_by_step[r["step_file"]]["oracle_faces"]
        == r["oracle_faces_total"]
        and paired_by_step[r["step_file"]]["matched_halfcyl"]
        == r["faces_matched_halfcyl"]
        for r in steps)
    put("cross_source", "oracle TOTAL n_solids == wave6 derived", total_solids)
    put("cross_source", "oracle TOTAL n_faces == wave6 derived", total_faces)
    put("cross_source", "paired TOTAL oracle solids == wave6 derived",
        total_solids)
    put("cross_source", "paired TOTAL paired solids == wave6 derived",
        total_paired)
    put("cross_source", "paired TOTAL oracle faces == wave6 derived",
        total_faces)
    put("cross_source", "paired TOTAL matched faces == wave6 derived",
        total_matched)
    put("cross_source", "every STEP oracle/paired rows match wave6 per-step",
        consistent)
    put("cross_source", "oracle TOTAL surface faces sum",
        sum(as_int(oracle_by_step["TOTAL"], ORACLE_COL[s]) for s in SURFACES))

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
        missing + mismatch + total_matched)
    put("wave6_summary", "missing share of oracle faces (pct, 2dp)",
        percent_text(missing, total_faces))
    put("wave6_summary", "mismatch share of oracle faces (pct, 2dp)",
        percent_text(mismatch, total_faces))
    put("wave6_summary", "represented after missing recovery",
        total_matched + missing)
    put("wave6_summary", "represented after mismatch recovery",
        total_matched + mismatch)
    put("wave6_summary", "missing surface-reason bucket total",
        sum(surface_reason(s, "missing_solid_export") for s in SURFACES))
    put("wave6_summary", "mismatch surface-reason bucket total",
        sum(mismatch_on(s) for s in SURFACES))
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
            sum(surface_reason(s, reason) for s in SURFACES))

    surfaces_balance = True
    surfaces_within = True
    for row in steps:
        cells = [as_int(row, UNMATCHED_COL[s]) for s in SURFACES]
        if sum(cells) != as_int(row, "oracle_faces_total") - as_int(
                row, "faces_matched_halfcyl"):
            surfaces_balance = False
        oracle = oracle_by_step[row["step_file"]]
        for surface, cell in zip(SURFACES, cells):
            if cell > as_int(oracle, ORACLE_COL[surface]):
                surfaces_within = False
    put("per_step_surface",
        "every STEP unmatched surfaces sum to faces-matched",
        surfaces_balance)
    put("per_step_surface",
        "every STEP unmatched surface <= oracle surface count",
        surfaces_within)
    for surface in SURFACES:
        put("per_step_surface",
            f"{surface} per-step unmatched sum == summary",
            sum(as_int(r, UNMATCHED_COL[surface]) for r in steps))
        put("per_step_surface",
            f"{surface} missing+mismatch == surface total",
            surface_reason(surface, "missing_solid_export")
            + mismatch_on(surface))
    put("per_step_surface", "per-surface matched sum",
        sum(as_int(oracle_by_step[r["step_file"]], ORACLE_COL[s])
            - as_int(r, UNMATCHED_COL[s])
            for r in steps for s in SURFACES))

    put("join", "join solids grand total",
        sum(as_int(r, "n_solids") for r in ctx["join"]))
    put("join", "join faces grand total",
        sum(as_int(r, "n_faces") for r in ctx["join"]))
    put("join", "join covers exactly the nine STEPs",
        {r["step_file"] for r in ctx["join"]} == step_set)

    put("dyn144_step", "per-step row count", len(ctx["step144"]))
    for i in range(len(ctx["step144"])):
        put("dyn144_step", f"per-step row {i + 1} matches source derivation",
            rows_agree(ctx["step144"], per_step, i))
    medio = next(r for r in per_step if r["step_file"] == "MD-Medio-Stern")
    put("note_figure", "MD-Medio-Stern oracle solids", medio["oracle_solids"])
    put("note_figure", "MD-Medio-Stern paired solids", medio["solids_paired"])
    put("note_figure", "MD-Medio-Stern oracle faces", medio["oracle_faces"])
    put("note_figure", "MD-Medio-Stern unmatched faces",
        medio["faces_unmatched"])

    put("dyn144_cause", "by-cause row count", len(ctx["cause144"]))
    for i in range(len(ctx["cause144"])):
        put("dyn144_cause", f"by-cause row {i + 1} matches source derivation",
            rows_agree(ctx["cause144"], by_cause, i))
    cause_scopes = {r["scope"] for r in ctx["cause144"]}
    put("dyn144_cause", "cause TOTAL scopes",
        sum(1 for r in ctx["cause144"] if r["scope"] == "TOTAL"))
    put("dyn144_cause", "cause scopes are TOTAL plus seven surfaces",
        cause_scopes == {"TOTAL", *SURFACES})

    put("dyn144_rank", "lever row count", len(ctx["rank144"]))
    for i in range(len(ctx["rank144"])):
        put("dyn144_rank", f"lever row {i + 1} matches source derivation",
            rows_agree(ctx["rank144"], ranking, i))
    put("dyn144_rank", "lever order", [r["lever"] for r in ranking])

    put("dyn144_type", "type row count", len(ctx["type144"]))
    for i in range(len(ctx["type144"])):
        put("dyn144_type", f"type row {i + 1} matches source derivation",
            rows_agree(ctx["type144"], by_type, i))
    type_solids_ok = True
    type_faces_ok = True
    for step_file in step_names:
        solids = sum(r["oracle_solids"] for r in by_type
                     if r["step_file"] == step_file)
        faces = sum(r["oracle_faces"] for r in by_type
                    if r["step_file"] == step_file)
        oracle = oracle_by_step[step_file]
        if solids != as_int(oracle, "n_solids"):
            type_solids_ok = False
        if faces != as_int(oracle, "n_faces"):
            type_faces_ok = False
    put("dyn144_type", "type solids per STEP sum to oracle solids",
        type_solids_ok)
    put("dyn144_type", "type faces per STEP sum to oracle faces",
        type_faces_ok)

    cause_words = ("missing_solid_export", *MISMATCH_REASONS)
    put("grain_limit", "wave6 per-step header has no face-cause column",
        not any(word in column for column in ctx["step_header"]
                for word in cause_words))
    put("grain_limit", "wave6 summary header has no step_file column",
        "step_file" not in ctx["summary_header"])
    put("grain_limit", "wave6 summary has no STEP-named key",
        not any(r["key"] in step_set for r in ctx["summary"]))
    put("grain_limit", "paired header has no cause column",
        not any("cause" in column for column in ctx["paired_header"]))
    put("grain_limit", "oracle summary header has no cause column",
        not any("cause" in column for column in ctx["oracle_header"]))
    put("grain_limit", "join header has no solid-id or cause column",
        not any(column in ctx["join_header"]
                for column in ("solid_id", "solid_eid", "solid_name", "cause")))
    put("grain_limit", "dyn-144 cause scopes are not STEPs",
        not (cause_scopes & step_set))

    put("integrity", "dyn-144 artifacts unchanged during audit",
        [sha_of(p) for p in DYN144_TARGETS] == ctx["target_hashes"])
    return values


def render_csv(rows):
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
        description="dyn-387 recount of dyn-376 (CSV-only)")
    parser.add_argument("--dyn376-csv", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()

    checklist_path = args.dyn376_csv or (
        COMMITTED_376 if COMMITTED_376.exists() else MATERIALISED_376)

    target_hashes = [sha_of(p) for p in DYN144_TARGETS]
    step_header, steps = read_csv(WAVE6_STEP)
    summary_header, summary = read_csv(WAVE6_SUMMARY)
    oracle_header, oracle = read_csv(ORACLE_SUMMARY)
    join_header, join = read_csv(ORACLE_JOIN)
    paired_header, paired = read_csv(PAIRED_POP)
    step144_header, step144 = read_csv(DYN144_TARGETS[0])
    type144_header, type144 = read_csv(DYN144_TARGETS[1])
    cause144_header, cause144 = read_csv(DYN144_TARGETS[2])
    rank144_header, rank144 = read_csv(DYN144_TARGETS[3])

    tally = {}
    for row in summary:
        tally[(row["section"], row["key"])] = as_int(row, "wave6_count")
    total_solids = sum(as_int(r, "oracle_solids") for r in steps)
    total_paired = sum(as_int(r, "solids_paired") for r in steps)
    total_faces = sum(as_int(r, "oracle_faces_total") for r in steps)
    total_matched = sum(as_int(r, "faces_matched_halfcyl") for r in steps)
    missing = tally[("unmatched_reason", "missing_solid_export")]
    mismatch = sum(tally[("unmatched_reason", r)] for r in MISMATCH_REASONS)

    ctx = {
        "target_hashes": target_hashes,
        "step_header": step_header,
        "steps": steps,
        "summary_header": summary_header,
        "summary": summary,
        "oracle_header": oracle_header,
        "oracle": oracle,
        "join_header": join_header,
        "join": join,
        "paired_header": paired_header,
        "paired": paired,
        "step144_header": step144_header,
        "step144": step144,
        "type144_header": type144_header,
        "type144": type144,
        "cause144_header": cause144_header,
        "cause144": cause144,
        "rank144_header": rank144_header,
        "rank144": rank144,
        "tally": tally,
        "oracle_by_step": {r["step_file"]: r for r in oracle},
        "paired_by_step": {r["step_file"]: r for r in paired
                           if r["step_file"] != "TOTAL"},
        "step_names": [r["step_file"] for r in steps],
        "total_solids": total_solids,
        "total_paired": total_paired,
        "total_faces": total_faces,
        "total_matched": total_matched,
        "missing_faces": missing,
        "mismatch_faces": mismatch,
    }
    fresh_values = derive(ctx, build_tables(ctx))

    checklist_sha = sha_of(checklist_path)
    _, checklist = read_csv(checklist_path)

    out_rows = []
    for entry in checklist:
        key = (entry["category"], entry["description"])
        if key not in fresh_values:
            raise KeyError(f"unmapped dyn-376 row: {key[0]} / {key[1]}")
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

    rendered = render_csv(out_rows)
    if args.check:
        if not args.out.exists() or args.out.read_text(
                encoding="utf-8") != rendered:
            print(f"dyn-387 checks CSV differs from fresh derivation: "
                  f"{args.out}")
            return 1
    else:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered, encoding="utf-8")

    tally_out = Counter(r["result"] for r in out_rows)
    prior = Counter(r["result"] for r in checklist)
    ids = [r["check_id"] for r in checklist]
    want_ids = [f"C{i:03d}" for i in range(1, len(checklist) + 1)]
    inconsistent = sum(
        1 for r in checklist
        if r["result"] == "MATCH" and r["expected"] != r["observed"])
    print(f"checks={len(out_rows)} matches={tally_out['MATCH']} "
          f"mismatches={tally_out['MISMATCH']}")
    print(f"dyn376_csv: rows={len(checklist)} unique_ids={len(set(ids))} "
          f"seq_ok={ids == want_ids} MATCH={prior['MATCH']} "
          f"MISMATCH={prior['MISMATCH']} "
          f"match_expected_ne_observed={inconsistent} "
          f"sha256={checklist_sha}")
    print(f"headlines: unpaired_solids={total_solids - total_paired} "
          f"missing_solid_export_faces={missing}")
    for row in out_rows:
        if row["result"] != "MATCH":
            print(f"  {row['check_id']} {row['category']}: "
                  f"{row['description']} expected={row['expected']} "
                  f"observed={row['observed']}")
    return 1 if tally_out["MISMATCH"] else 0


if __name__ == "__main__":
    raise SystemExit(main())