#!/usr/bin/env python3
"""dyn-587: independent recount of dyn-510 (which recounted dyn-460).

Every figure is recomputed from the five committed dyn-144 source
CSVs (wave-6 per-step, wave-6 summary tally, CATIA oracle summary,
oracle join, dyn-130 paired population).  The dyn-510 checks CSV is
used only as a (category, description) checklist and for its
published expected/observed pair per row; no aggregate from dyn-510
or earlier recounts enters any derivation.  The four dyn-144 tables
and its note are read-only comparison targets, hashed before and
after.  CSV-only: no corpus, STEP, CATIA, JSONL or held-out v2 is
opened.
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
ORACLE_SUMMARY = DATA / "catia-step-oracle-summary.csv"
ORACLE_JOIN = DATA / "catia-step-oracle-join.csv"
PAIRED_POP = DATA / "dyn-130-paired-population.csv"
COMMITTED_510 = DATA / "dyn-510-dyn460-recount-checks.csv"
MATERIALISED_510 = Path("/tmp/opencode/dyn587/dyn510-checks.csv")
DEFAULT_OUT = DATA / "dyn-587-dyn510-recount-checks.csv"
REF_STEP = DATA / "dyn-144-unpaired-per-step.csv"
REF_TYPE = DATA / "dyn-144-oracle-by-type.csv"
REF_CAUSE = DATA / "dyn-144-unpaired-by-cause.csv"
REF_RANK = DATA / "dyn-144-lever-ranking.csv"
REF_NOTE = EVIDENCE / "2026-12-12-dyn-144-tr1700-unpaired.md"
REF_FILES = (REF_STEP, REF_TYPE, REF_CAUSE, REF_RANK, REF_NOTE)

# (surface label in the tally, oracle-summary face column,
# wave-6 per-step unmatched column)
SURFACES = (
    ("PLANE", "n_plane", "unmatched_plane"),
    ("CYLINDRICAL_SURFACE", "n_cylindrical", "unmatched_cylindrical"),
    ("CONICAL_SURFACE", "n_conical", "unmatched_conical"),
    ("SPHERICAL_SURFACE", "n_spherical", "unmatched_spherical"),
    ("TOROIDAL_SURFACE", "n_toroidal", "unmatched_toroidal"),
    ("B_SPLINE_SURFACE_WITH_KNOTS", "n_bspline", "unmatched_bspline"),
    ("UNKNOWN", "n_other_surface", "unmatched_other"),
)
SURFACE_NAMES = [entry[0] for entry in SURFACES]
MISMATCH_REASONS = (
    "angle_mismatch",
    "offset_or_radius_mismatch",
    "extra_or_missing_face_count",
    "frame_unaligned",
)
RATIO_COLUMNS = {
    "unmatched_face_fraction",
    "share_of_step_solids",
    "share_of_step_faces",
    "share_of_oracle_faces",
    "remaining_face_fraction",
}
LEVER_TEXT = {
    "missing_solid_export": {
        "ticket_cross_reference": (
            "dyn-126 no-closed-shell; dyn-128 edge-spline-exceeded; "
            "dyn-134 unfitted-faces"
        ),
        "attribution_limit": (
            "ticket cohorts are exporter failure classes; "
            "no committed TR-1700 product-to-failure join"
        ),
    },
    "paired_solid_mismatch": {
        "ticket_cross_reference": "dyn-130 phase-2 matcher/pose follow-up",
        "attribution_limit": (
            "face cause is exact globally; affected solid count and "
            "per-STEP cause split are unavailable"
        ),
    },
}


def load(path):
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), list(reader)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def integer(row, column):
    return int(row[column])


def as_ratio(part, whole):
    return f"{part / whole:.10g}" if whole else "0"


def as_percent(part, whole):
    scaled = Decimal(part) * 100 / Decimal(whole)
    return str(scaled.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def row_matches(committed, rebuilt, index):
    if index >= len(committed) or index >= len(rebuilt):
        return False
    for column, wanted in committed[index].items():
        got = str(rebuilt[index].get(column, ""))
        if column in RATIO_COLUMNS:
            try:
                wanted_value = float(wanted)
                got_value = float(got)
            except ValueError:
                return False
            tolerance = 1e-9 * max(1.0, abs(wanted_value), abs(got_value))
            if abs(wanted_value - got_value) > tolerance:
                return False
        elif wanted != got:
            return False
    return True


def derive():
    hashes_before = [digest(path) for path in REF_FILES]

    per_head, per = load(WAVE6_PER_STEP)
    tally_head, tally_rows = load(WAVE6_TALLY)
    oracle_head, oracle = load(ORACLE_SUMMARY)
    join_head, join = load(ORACLE_JOIN)
    paired_head, paired = load(PAIRED_POP)
    ref_step_head, ref_step = load(REF_STEP)
    ref_type_head, ref_type = load(REF_TYPE)
    ref_cause_head, ref_cause = load(REF_CAUSE)
    ref_rank_head, ref_rank = load(REF_RANK)

    tally = {}
    for row in tally_rows:
        tally[(row["section"], row["key"])] = integer(row, "wave6_count")
    oracle_by_name = {row["step_file"]: row for row in oracle}
    paired_by_name = {
        row["step_file"]: row for row in paired if row["step_file"] != "TOTAL"
    }
    step_names = [row["step_file"] for row in per]
    step_set = set(step_names)

    solids = sum(integer(r, "oracle_solids") for r in per)
    paired_solids = sum(integer(r, "solids_paired") for r in per)
    faces = sum(integer(r, "oracle_faces_total") for r in per)
    matched = sum(integer(r, "faces_matched_halfcyl") for r in per)
    missing = tally[("unmatched_reason", "missing_solid_export")]

    def bucket(surface, reason):
        return tally[("unmatched_surface_reason", surface + "|" + reason)]

    def mismatch_for(surface):
        return sum(bucket(surface, r) for r in MISMATCH_REASONS)

    mismatch = sum(mismatch_for(s) for s in SURFACE_NAMES)

    step_table = []
    for row in per:
        row_faces = integer(row, "oracle_faces_total")
        row_matched = integer(row, "faces_matched_halfcyl")
        step_table.append(
            {
                "step_file": row["step_file"],
                "oracle_solids": integer(row, "oracle_solids"),
                "solids_paired": integer(row, "solids_paired"),
                "solids_unpaired_missing_export": (
                    integer(row, "oracle_solids") - integer(row, "solids_paired")
                ),
                "oracle_faces": row_faces,
                "faces_matched_halfcyl": row_matched,
                "faces_unmatched": row_faces - row_matched,
                "unmatched_face_fraction": as_ratio(
                    row_faces - row_matched, row_faces
                ),
            }
        )
    step_table.append(
        {
            "step_file": "TOTAL",
            "oracle_solids": solids,
            "solids_paired": paired_solids,
            "solids_unpaired_missing_export": solids - paired_solids,
            "oracle_faces": faces,
            "faces_matched_halfcyl": matched,
            "faces_unmatched": faces - matched,
            "unmatched_face_fraction": as_ratio(faces - matched, faces),
        }
    )

    join_solids = Counter()
    join_faces = Counter()
    for row in join:
        key = (row["step_file"], row["ceiling_class"])
        join_solids[key] += integer(row, "n_solids")
        join_faces[key] += integer(row, "n_faces")
    type_table = []
    for step_name, ceiling in sorted(join_solids):
        oracle_row = oracle_by_name[step_name]
        type_table.append(
            {
                "step_file": step_name,
                "oracle_type": ceiling,
                "oracle_solids": join_solids[(step_name, ceiling)],
                "oracle_faces": join_faces[(step_name, ceiling)],
                "share_of_step_solids": as_ratio(
                    join_solids[(step_name, ceiling)],
                    integer(oracle_row, "n_solids"),
                ),
                "share_of_step_faces": as_ratio(
                    join_faces[(step_name, ceiling)],
                    integer(oracle_row, "n_faces"),
                ),
            }
        )

    cause_table = [
        {
            "scope": "TOTAL",
            "cause": "missing_solid_export",
            "oracle_solids": solids - paired_solids,
            "solid_count_status": "exact_unpaired_oracle_solids",
            "unmatched_faces": missing,
            "share_of_oracle_faces": as_ratio(missing, faces),
            "oracle_faces_represented_after_recovery": matched + missing,
        },
        {
            "scope": "TOTAL",
            "cause": "mismatch",
            "oracle_solids": "",
            "solid_count_status": "not_identifiable_from_committed_csvs",
            "unmatched_faces": mismatch,
            "share_of_oracle_faces": as_ratio(mismatch, faces),
            "oracle_faces_represented_after_recovery": matched + mismatch,
        },
    ]
    for label, reasons in (
        ("missing_solid_export", ("missing_solid_export",)),
        ("mismatch", MISMATCH_REASONS),
    ):
        for surface in SURFACE_NAMES:
            count = sum(bucket(surface, r) for r in reasons)
            cause_table.append(
                {
                    "scope": surface,
                    "cause": label,
                    "oracle_solids": "",
                    "solid_count_status": "not_available_by_surface",
                    "unmatched_faces": count,
                    "share_of_oracle_faces": as_ratio(count, faces),
                    "oracle_faces_represented_after_recovery": matched + count,
                }
            )

    levers = sorted(
        [("missing_solid_export", missing), ("paired_solid_mismatch", mismatch)],
        key=lambda pair: (-pair[1], pair[0]),
    )
    rank_table = []
    for position, (lever, count) in enumerate(levers, start=1):
        remaining = faces - matched - count
        rank_table.append(
            {
                "rank": position,
                "lever": lever,
                "faces_addressable": count,
                "faces_remaining": remaining,
                "oracle_faces_represented_after_recovery": matched + count,
                "remaining_face_fraction": as_ratio(remaining, faces),
                "ticket_cross_reference": LEVER_TEXT[lever][
                    "ticket_cross_reference"
                ],
                "attribution_limit": LEVER_TEXT[lever]["attribution_limit"],
            }
        )

    found = {}

    def put(category, description, value):
        found[(category, description)] = str(value)

    put("schema", "wave6 per-step rows", len(per))
    put("schema", "wave6 per-step unique step_file", len(step_set))
    put("schema", "oracle summary rows (9 STEPs + TOTAL)", len(oracle))
    put("schema", "paired population rows (9 STEPs + TOTAL)", len(paired))
    put("schema", "dyn-144 per-step header", ref_step_head)
    put("schema", "dyn-144 type header", ref_type_head)
    put("schema", "dyn-144 cause header", ref_cause_head)
    put("schema", "dyn-144 rank header", ref_rank_head)
    put(
        "schema",
        "dyn-144 per-step covers source STEPs in order",
        [r["step_file"] for r in ref_step[:-1]] == step_names,
    )

    put("population", "oracle solids", solids)
    put("population", "paired solids", paired_solids)
    put("population", "unpaired solids (oracle - paired)", solids - paired_solids)
    put(
        "population",
        "unpaired solids per-step sum",
        sum(
            integer(r, "oracle_solids") - integer(r, "solids_paired") for r in per
        ),
    )
    put("population", "oracle faces", faces)
    put("population", "matched half-cylinder-equivalent faces", matched)
    put("population", "unmatched faces", faces - matched)

    agree = True
    for row in per:
        name = row["step_file"]
        checks = (
            (oracle_by_name[name], "n_solids", row, "oracle_solids"),
            (oracle_by_name[name], "n_faces", row, "oracle_faces_total"),
            (paired_by_name[name], "oracle_solids", row, "oracle_solids"),
            (paired_by_name[name], "solids_paired", row, "solids_paired"),
            (paired_by_name[name], "oracle_faces", row, "oracle_faces_total"),
            (
                paired_by_name[name],
                "matched_halfcyl",
                row,
                "faces_matched_halfcyl",
            ),
        )
        for left_row, left_col, right_row, right_col in checks:
            if integer(left_row, left_col) != integer(right_row, right_col):
                agree = False
    put("cross_source", "oracle TOTAL n_solids == wave6 derived", solids)
    put("cross_source", "oracle TOTAL n_faces == wave6 derived", faces)
    put(
        "cross_source",
        "paired TOTAL oracle solids == wave6 derived",
        solids,
    )
    put(
        "cross_source",
        "paired TOTAL paired solids == wave6 derived",
        paired_solids,
    )
    put("cross_source", "paired TOTAL oracle faces == wave6 derived", faces)
    put(
        "cross_source",
        "paired TOTAL matched faces == wave6 derived",
        matched,
    )
    put(
        "cross_source",
        "every STEP oracle/paired rows match wave6 per-step",
        agree,
    )
    put(
        "cross_source",
        "oracle TOTAL surface faces sum",
        sum(
            integer(oracle_by_name["TOTAL"], col) for _, col, _ in SURFACES
        ),
    )

    put("wave6_summary", "summary oracle_total", tally[("faces", "oracle_total")])
    put(
        "wave6_summary",
        "summary matched_halfcyl",
        tally[("faces", "matched_halfcyl")],
    )
    put(
        "wave6_summary",
        "summary unmatched_total",
        tally[("faces", "unmatched_total")],
    )
    put("wave6_summary", "missing_solid_export faces", missing)
    put("wave6_summary", "mismatch faces (four reasons)", mismatch)
    put(
        "wave6_summary",
        "missing + mismatch == unmatched_total",
        missing + mismatch,
    )
    put(
        "wave6_summary",
        "missing + mismatch + matched == oracle_total",
        missing + mismatch + matched,
    )
    put(
        "wave6_summary",
        "missing share of oracle faces (pct, 2dp)",
        as_percent(missing, faces),
    )
    put(
        "wave6_summary",
        "mismatch share of oracle faces (pct, 2dp)",
        as_percent(mismatch, faces),
    )
    put(
        "wave6_summary",
        "represented after missing recovery",
        matched + missing,
    )
    put(
        "wave6_summary",
        "represented after mismatch recovery",
        matched + mismatch,
    )
    put(
        "wave6_summary",
        "missing surface-reason bucket total",
        sum(bucket(s, "missing_solid_export") for s in SURFACE_NAMES),
    )
    put(
        "wave6_summary",
        "mismatch surface-reason bucket total",
        sum(mismatch_for(s) for s in SURFACE_NAMES),
    )
    put(
        "wave6_summary",
        "missing planar faces",
        bucket("PLANE", "missing_solid_export"),
    )
    put(
        "wave6_summary",
        "missing cylindrical faces",
        bucket("CYLINDRICAL_SURFACE", "missing_solid_export"),
    )
    put("wave6_summary", "mismatch planar faces", mismatch_for("PLANE"))
    put(
        "wave6_summary",
        "mismatch cylindrical faces",
        mismatch_for("CYLINDRICAL_SURFACE"),
    )
    put(
        "wave6_summary",
        "mismatch B-spline faces",
        mismatch_for("B_SPLINE_SURFACE_WITH_KNOTS"),
    )
    for reason in MISMATCH_REASONS:
        put(
            "wave6_summary",
            f"reason {reason} faces",
            sum(bucket(s, reason) for s in SURFACE_NAMES),
        )

    balanced = True
    within = True
    for row in per:
        unmatched_cells = [integer(row, col) for _, _, col in SURFACES]
        expected_unmatched = integer(row, "oracle_faces_total") - integer(
            row, "faces_matched_halfcyl"
        )
        if sum(unmatched_cells) != expected_unmatched:
            balanced = False
        for (_, oracle_col, _), cell in zip(SURFACES, unmatched_cells):
            if cell > integer(oracle_by_name[row["step_file"]], oracle_col):
                within = False
    put(
        "per_step_surface",
        "every STEP unmatched surfaces sum to faces-matched",
        balanced,
    )
    put(
        "per_step_surface",
        "every STEP unmatched surface <= oracle surface count",
        within,
    )
    for surface, _, unmatched_col in SURFACES:
        put(
            "per_step_surface",
            f"{surface} per-step unmatched sum == summary",
            sum(integer(r, unmatched_col) for r in per),
        )
        put(
            "per_step_surface",
            f"{surface} missing+mismatch == surface total",
            bucket(surface, "missing_solid_export") + mismatch_for(surface),
        )
    put(
        "per_step_surface",
        "per-surface matched sum",
        sum(
            integer(oracle_by_name[r["step_file"]], oracle_col)
            - integer(r, unmatched_col)
            for r in per
            for _, oracle_col, unmatched_col in SURFACES
        ),
    )

    put("join", "join solids grand total", sum(integer(r, "n_solids") for r in join))
    put("join", "join faces grand total", sum(integer(r, "n_faces") for r in join))
    put(
        "join",
        "join covers exactly the nine STEPs",
        {r["step_file"] for r in join} == step_set,
    )

    put("dyn144_step", "per-step row count", len(ref_step))
    for index in range(len(ref_step)):
        put(
            "dyn144_step",
            f"per-step row {index + 1} matches source derivation",
            row_matches(ref_step, step_table, index),
        )
    stern = next(r for r in step_table if r["step_file"] == "MD-Medio-Stern")
    put("note_figure", "MD-Medio-Stern oracle solids", stern["oracle_solids"])
    put("note_figure", "MD-Medio-Stern paired solids", stern["solids_paired"])
    put("note_figure", "MD-Medio-Stern oracle faces", stern["oracle_faces"])
    put(
        "note_figure",
        "MD-Medio-Stern unmatched faces",
        stern["faces_unmatched"],
    )

    put("dyn144_cause", "by-cause row count", len(ref_cause))
    for index in range(len(ref_cause)):
        put(
            "dyn144_cause",
            f"by-cause row {index + 1} matches source derivation",
            row_matches(ref_cause, cause_table, index),
        )
    scopes = {r["scope"] for r in ref_cause}
    put(
        "dyn144_cause",
        "cause TOTAL scopes",
        sum(1 for r in ref_cause if r["scope"] == "TOTAL"),
    )
    put(
        "dyn144_cause",
        "cause scopes are TOTAL plus seven surfaces",
        scopes == {"TOTAL", *SURFACE_NAMES},
    )

    put("dyn144_rank", "lever row count", len(ref_rank))
    for index in range(len(ref_rank)):
        put(
            "dyn144_rank",
            f"lever row {index + 1} matches source derivation",
            row_matches(ref_rank, rank_table, index),
        )
    put("dyn144_rank", "lever order", [r["lever"] for r in rank_table])

    put("dyn144_type", "type row count", len(ref_type))
    for index in range(len(ref_type)):
        put(
            "dyn144_type",
            f"type row {index + 1} matches source derivation",
            row_matches(ref_type, type_table, index),
        )
    type_solids_ok = True
    type_faces_ok = True
    for name in step_names:
        if sum(
            r["oracle_solids"] for r in type_table if r["step_file"] == name
        ) != integer(oracle_by_name[name], "n_solids"):
            type_solids_ok = False
        if sum(
            r["oracle_faces"] for r in type_table if r["step_file"] == name
        ) != integer(oracle_by_name[name], "n_faces"):
            type_faces_ok = False
    put(
        "dyn144_type",
        "type solids per STEP sum to oracle solids",
        type_solids_ok,
    )
    put(
        "dyn144_type",
        "type faces per STEP sum to oracle faces",
        type_faces_ok,
    )

    cause_terms = ("missing_solid_export", *MISMATCH_REASONS)
    put(
        "grain_limit",
        "wave6 per-step header has no face-cause column",
        not any(term in col for col in per_head for term in cause_terms),
    )
    put(
        "grain_limit",
        "wave6 summary header has no step_file column",
        "step_file" not in tally_head,
    )
    put(
        "grain_limit",
        "wave6 summary has no STEP-named key",
        not any(r["key"] in step_set for r in tally_rows),
    )
    put(
        "grain_limit",
        "paired header has no cause column",
        not any("cause" in col for col in paired_head),
    )
    put(
        "grain_limit",
        "oracle summary header has no cause column",
        not any("cause" in col for col in oracle_head),
    )
    put(
        "grain_limit",
        "join header has no solid-id or cause column",
        not any(
            col in join_head
            for col in ("solid_id", "solid_eid", "solid_name", "cause")
        ),
    )
    put(
        "grain_limit",
        "dyn-144 cause scopes are not STEPs",
        not (scopes & step_set),
    )

    hashes_after = [digest(path) for path in REF_FILES]
    put(
        "integrity",
        "dyn-144 artifacts unchanged during audit",
        hashes_after == hashes_before,
    )
    return found, solids - paired_solids, missing


def render(rows):
    buffer = io.StringIO()
    writer = csv.DictWriter(
        buffer,
        fieldnames=[
            "check_id",
            "category",
            "description",
            "expected",
            "observed",
            "result",
        ],
        lineterminator="\n",
    )
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue()


def main():
    parser = argparse.ArgumentParser(
        description="dyn-587 recount of dyn-510 (CSV-only)"
    )
    parser.add_argument("--dyn510-csv", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    checklist_path = args.dyn510_csv or (
        COMMITTED_510 if COMMITTED_510.exists() else MATERIALISED_510
    )

    derived, unpaired, missing = derive()
    checklist_sha = digest(checklist_path)
    _, checklist = load(checklist_path)

    rows = []
    for entry in checklist:
        key = (entry["category"], entry["description"])
        if key not in derived:
            print(f"unmapped dyn-510 row: {key[0]} / {key[1]}")
            return 1
        value = derived[key]
        rows.append(
            {
                "check_id": f"C{len(rows) + 1:03d}",
                "category": entry["category"],
                "description": entry["description"],
                "expected": entry["expected"],
                "observed": value,
                "result": (
                    "MATCH"
                    if entry["expected"] == value == entry["observed"]
                    else "MISMATCH"
                ),
            }
        )

    rendered = render(rows)
    if args.check:
        if not args.out.exists() or args.out.read_text(
            encoding="utf-8"
        ) != rendered:
            print(f"dyn-587 checks CSV differs from fresh derivation: {args.out}")
            return 1
    else:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered, encoding="utf-8")

    counts = Counter(r["result"] for r in rows)
    prior = Counter(r["result"] for r in checklist)
    prior_ids = [r["check_id"] for r in checklist]
    sequential = [f"C{i:03d}" for i in range(1, len(checklist) + 1)]
    inconsistent = sum(
        1
        for r in checklist
        if r["result"] == "MATCH" and r["expected"] != r["observed"]
    )
    print(
        f"checks={len(rows)} matches={counts['MATCH']} "
        f"mismatches={counts['MISMATCH']}"
    )
    print(
        f"dyn510_csv: rows={len(checklist)} "
        f"unique_ids={len(set(prior_ids))} seq_ok={prior_ids == sequential} "
        f"MATCH={prior['MATCH']} MISMATCH={prior['MISMATCH']} "
        f"match_expected_ne_observed={inconsistent} sha256={checklist_sha}"
    )
    print(
        f"headlines: unpaired_solids={unpaired} "
        f"missing_solid_export_faces={missing}"
    )
    for row in rows:
        if row["result"] != "MATCH":
            print(
                f"  {row['check_id']} {row['category']}: "
                f"{row['description']} expected={row['expected']} "
                f"observed={row['observed']}"
            )
    return 1 if counts["MISMATCH"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
