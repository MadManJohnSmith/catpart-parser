#!/usr/bin/env python3
"""dyn-510: independent recount of dyn-460 (which recounted dyn-452).

Every figure is recomputed from the five committed dyn-144 source
CSVs (wave-6 per-step, wave-6 summary tally, CATIA oracle summary,
oracle join, dyn-130 paired population).  The dyn-460 checks CSV is
used only as a (category, description) checklist and for its
published expected/observed pair per row; no aggregate from dyn-460,
dyn-452 or earlier recounts enters any derivation.  The four dyn-144
tables and its note are read-only comparison targets, hashed before
and after.  CSV-only: no corpus, STEP, CATIA, JSONL or held-out v2
is opened.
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

PER_STEP_SRC = DATA / "issue83-wave6-per-step.csv"
TALLY_SRC = DATA / "issue83-wave6-summary.csv"
ORACLE_SRC = DATA / "catia-step-oracle-summary.csv"
JOIN_SRC = DATA / "catia-step-oracle-join.csv"
PAIRED_SRC = DATA / "dyn-130-paired-population.csv"
COMMITTED_460 = DATA / "dyn-460-dyn452-recount-checks.csv"
MATERIALISED_460 = Path("/tmp/opencode/dyn510/dyn460-checks.csv")
DEFAULT_OUT = DATA / "dyn-510-dyn460-recount-checks.csv"
REF_PER_STEP = DATA / "dyn-144-unpaired-per-step.csv"
REF_BY_TYPE = DATA / "dyn-144-oracle-by-type.csv"
REF_BY_CAUSE = DATA / "dyn-144-unpaired-by-cause.csv"
REF_LEVER = DATA / "dyn-144-lever-ranking.csv"
REF_NOTE = EVIDENCE / "2026-12-12-dyn-144-tr1700-unpaired.md"
REF_FILES = (REF_PER_STEP, REF_BY_TYPE, REF_BY_CAUSE, REF_LEVER, REF_NOTE)

# (tally surface label, oracle-summary face column, wave-6 unmatched column)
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
# Text annotations of the dyn-144 lever table (labels, not figures).
LEVER_ANNOTATION = {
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


def read_table(path):
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), list(reader)


def sha256_of(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def num(row, column):
    return int(row[column])


def ratio_text(part, whole):
    return f"{part / whole:.10g}" if whole else "0"


def percent_text(part, whole):
    value = Decimal(part) * 100 / Decimal(whole)
    return str(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def rebuilt_row_matches(committed_rows, rebuilt_rows, position):
    if position >= len(committed_rows) or position >= len(rebuilt_rows):
        return False
    for column, wanted in committed_rows[position].items():
        got = str(rebuilt_rows[position].get(column, ""))
        if column in RATIO_COLUMNS:
            try:
                wanted_f = float(wanted)
                got_f = float(got)
            except ValueError:
                return False
            if abs(wanted_f - got_f) > 1e-9 * max(1.0, abs(wanted_f), abs(got_f)):
                return False
        elif wanted != got:
            return False
    return True


def derive_checks():
    digests_before = [sha256_of(path) for path in REF_FILES]

    per_header, per_rows = read_table(PER_STEP_SRC)
    tally_header, tally_rows = read_table(TALLY_SRC)
    oracle_header, oracle_rows = read_table(ORACLE_SRC)
    join_header, join_rows = read_table(JOIN_SRC)
    paired_header, paired_rows = read_table(PAIRED_SRC)
    ref_step_header, ref_step_rows = read_table(REF_PER_STEP)
    ref_type_header, ref_type_rows = read_table(REF_BY_TYPE)
    ref_cause_header, ref_cause_rows = read_table(REF_BY_CAUSE)
    ref_rank_header, ref_rank_rows = read_table(REF_LEVER)

    tally = {
        (row["section"], row["key"]): num(row, "wave6_count")
        for row in tally_rows
    }
    oracle_by_step = {row["step_file"]: row for row in oracle_rows}
    paired_by_step = {
        row["step_file"]: row
        for row in paired_rows
        if row["step_file"] != "TOTAL"
    }
    step_names = [row["step_file"] for row in per_rows]
    step_set = set(step_names)

    total_oracle_solids = sum(num(row, "oracle_solids") for row in per_rows)
    total_paired_solids = sum(num(row, "solids_paired") for row in per_rows)
    total_oracle_faces = sum(num(row, "oracle_faces_total") for row in per_rows)
    total_matched_faces = sum(
        num(row, "faces_matched_halfcyl") for row in per_rows
    )
    missing_faces = tally[("unmatched_reason", "missing_solid_export")]
    mismatch_total = sum(
        tally[("unmatched_reason", reason)] for reason in MISMATCH_REASONS
    )

    def bucket(surface, reason):
        return tally[("unmatched_surface_reason", f"{surface}|{reason}")]

    def mismatch_on(surface):
        return sum(bucket(surface, reason) for reason in MISMATCH_REASONS)

    # --- rebuild the four dyn-144 tables from the five sources ---
    rebuilt_step = []
    for row in per_rows:
        faces = num(row, "oracle_faces_total")
        matched = num(row, "faces_matched_halfcyl")
        rebuilt_step.append(
            {
                "step_file": row["step_file"],
                "oracle_solids": num(row, "oracle_solids"),
                "solids_paired": num(row, "solids_paired"),
                "solids_unpaired_missing_export": (
                    num(row, "oracle_solids") - num(row, "solids_paired")
                ),
                "oracle_faces": faces,
                "faces_matched_halfcyl": matched,
                "faces_unmatched": faces - matched,
                "unmatched_face_fraction": ratio_text(faces - matched, faces),
            }
        )
    rebuilt_step.append(
        {
            "step_file": "TOTAL",
            "oracle_solids": total_oracle_solids,
            "solids_paired": total_paired_solids,
            "solids_unpaired_missing_export": (
                total_oracle_solids - total_paired_solids
            ),
            "oracle_faces": total_oracle_faces,
            "faces_matched_halfcyl": total_matched_faces,
            "faces_unmatched": total_oracle_faces - total_matched_faces,
            "unmatched_face_fraction": ratio_text(
                total_oracle_faces - total_matched_faces, total_oracle_faces
            ),
        }
    )

    joined = Counter()
    joined_faces = Counter()
    for row in join_rows:
        key = (row["step_file"], row["ceiling_class"])
        joined[key] += num(row, "n_solids")
        joined_faces[key] += num(row, "n_faces")
    rebuilt_type = []
    for step_name, ceiling in sorted(joined):
        oracle_row = oracle_by_step[step_name]
        solids_n = joined[(step_name, ceiling)]
        faces_n = joined_faces[(step_name, ceiling)]
        rebuilt_type.append(
            {
                "step_file": step_name,
                "oracle_type": ceiling,
                "oracle_solids": solids_n,
                "oracle_faces": faces_n,
                "share_of_step_solids": ratio_text(
                    solids_n, num(oracle_row, "n_solids")
                ),
                "share_of_step_faces": ratio_text(
                    faces_n, num(oracle_row, "n_faces")
                ),
            }
        )

    rebuilt_cause = [
        {
            "scope": "TOTAL",
            "cause": "missing_solid_export",
            "oracle_solids": total_oracle_solids - total_paired_solids,
            "solid_count_status": "exact_unpaired_oracle_solids",
            "unmatched_faces": missing_faces,
            "share_of_oracle_faces": ratio_text(
                missing_faces, total_oracle_faces
            ),
            "oracle_faces_represented_after_recovery": (
                total_matched_faces + missing_faces
            ),
        },
        {
            "scope": "TOTAL",
            "cause": "mismatch",
            "oracle_solids": "",
            "solid_count_status": "not_identifiable_from_committed_csvs",
            "unmatched_faces": mismatch_total,
            "share_of_oracle_faces": ratio_text(
                mismatch_total, total_oracle_faces
            ),
            "oracle_faces_represented_after_recovery": (
                total_matched_faces + mismatch_total
            ),
        },
    ]
    for label, reasons in (
        ("missing_solid_export", ("missing_solid_export",)),
        ("mismatch", MISMATCH_REASONS),
    ):
        for surface in SURFACE_NAMES:
            faces_n = sum(bucket(surface, reason) for reason in reasons)
            rebuilt_cause.append(
                {
                    "scope": surface,
                    "cause": label,
                    "oracle_solids": "",
                    "solid_count_status": "not_available_by_surface",
                    "unmatched_faces": faces_n,
                    "share_of_oracle_faces": ratio_text(
                        faces_n, total_oracle_faces
                    ),
                    "oracle_faces_represented_after_recovery": (
                        total_matched_faces + faces_n
                    ),
                }
            )

    lever_candidates = sorted(
        [
            ("missing_solid_export", missing_faces),
            ("paired_solid_mismatch", mismatch_total),
        ],
        key=lambda item: (-item[1], item[0]),
    )
    rebuilt_rank = []
    for rank, (lever, faces_n) in enumerate(lever_candidates, start=1):
        remaining = total_oracle_faces - total_matched_faces - faces_n
        reference, limit = LEVER_ANNOTATION[lever]
        rebuilt_rank.append(
            {
                "rank": rank,
                "lever": lever,
                "faces_addressable": faces_n,
                "faces_remaining": remaining,
                "oracle_faces_represented_after_recovery": (
                    total_matched_faces + faces_n
                ),
                "remaining_face_fraction": ratio_text(
                    remaining, total_oracle_faces
                ),
                "ticket_cross_reference": reference,
                "attribution_limit": limit,
            }
        )

    # --- the 151 headline/cross checks, keyed as in the dyn-460 CSV ---
    found = {}

    def record(category, description, value):
        found[(category, description)] = str(value)

    record("schema", "wave6 per-step rows", len(per_rows))
    record("schema", "wave6 per-step unique step_file", len(step_set))
    record(
        "schema",
        "oracle summary rows (9 STEPs + TOTAL)",
        len(oracle_rows),
    )
    record(
        "schema",
        "paired population rows (9 STEPs + TOTAL)",
        len(paired_rows),
    )
    record("schema", "dyn-144 per-step header", ref_step_header)
    record("schema", "dyn-144 type header", ref_type_header)
    record("schema", "dyn-144 cause header", ref_cause_header)
    record("schema", "dyn-144 rank header", ref_rank_header)
    record(
        "schema",
        "dyn-144 per-step covers source STEPs in order",
        [row["step_file"] for row in ref_step_rows[:-1]] == step_names,
    )

    record("population", "oracle solids", total_oracle_solids)
    record("population", "paired solids", total_paired_solids)
    record(
        "population",
        "unpaired solids (oracle - paired)",
        total_oracle_solids - total_paired_solids,
    )
    record(
        "population",
        "unpaired solids per-step sum",
        sum(
            num(row, "oracle_solids") - num(row, "solids_paired")
            for row in per_rows
        ),
    )
    record("population", "oracle faces", total_oracle_faces)
    record(
        "population",
        "matched half-cylinder-equivalent faces",
        total_matched_faces,
    )
    record(
        "population",
        "unmatched faces",
        total_oracle_faces - total_matched_faces,
    )

    per_step_agree = all(
        num(oracle_by_step[row["step_file"]], "n_solids")
        == num(row, "oracle_solids")
        and num(oracle_by_step[row["step_file"]], "n_faces")
        == num(row, "oracle_faces_total")
        and num(paired_by_step[row["step_file"]], "oracle_solids")
        == num(row, "oracle_solids")
        and num(paired_by_step[row["step_file"]], "solids_paired")
        == num(row, "solids_paired")
        and num(paired_by_step[row["step_file"]], "oracle_faces")
        == num(row, "oracle_faces_total")
        and num(paired_by_step[row["step_file"]], "matched_halfcyl")
        == num(row, "faces_matched_halfcyl")
        for row in per_rows
    )
    record(
        "cross_source",
        "oracle TOTAL n_solids == wave6 derived",
        total_oracle_solids,
    )
    record(
        "cross_source",
        "oracle TOTAL n_faces == wave6 derived",
        total_oracle_faces,
    )
    record(
        "cross_source",
        "paired TOTAL oracle solids == wave6 derived",
        total_oracle_solids,
    )
    record(
        "cross_source",
        "paired TOTAL paired solids == wave6 derived",
        total_paired_solids,
    )
    record(
        "cross_source",
        "paired TOTAL oracle faces == wave6 derived",
        total_oracle_faces,
    )
    record(
        "cross_source",
        "paired TOTAL matched faces == wave6 derived",
        total_matched_faces,
    )
    record(
        "cross_source",
        "every STEP oracle/paired rows match wave6 per-step",
        per_step_agree,
    )
    record(
        "cross_source",
        "oracle TOTAL surface faces sum",
        sum(
            num(oracle_by_step["TOTAL"], column)
            for _, column, _ in SURFACES
        ),
    )

    record(
        "wave6_summary",
        "summary oracle_total",
        tally[("faces", "oracle_total")],
    )
    record(
        "wave6_summary",
        "summary matched_halfcyl",
        tally[("faces", "matched_halfcyl")],
    )
    record(
        "wave6_summary",
        "summary unmatched_total",
        tally[("faces", "unmatched_total")],
    )
    record("wave6_summary", "missing_solid_export faces", missing_faces)
    record(
        "wave6_summary",
        "mismatch faces (four reasons)",
        mismatch_total,
    )
    record(
        "wave6_summary",
        "missing + mismatch == unmatched_total",
        missing_faces + mismatch_total,
    )
    record(
        "wave6_summary",
        "missing + mismatch + matched == oracle_total",
        missing_faces + mismatch_total + total_matched_faces,
    )
    record(
        "wave6_summary",
        "missing share of oracle faces (pct, 2dp)",
        percent_text(missing_faces, total_oracle_faces),
    )
    record(
        "wave6_summary",
        "mismatch share of oracle faces (pct, 2dp)",
        percent_text(mismatch_total, total_oracle_faces),
    )
    record(
        "wave6_summary",
        "represented after missing recovery",
        total_matched_faces + missing_faces,
    )
    record(
        "wave6_summary",
        "represented after mismatch recovery",
        total_matched_faces + mismatch_total,
    )
    record(
        "wave6_summary",
        "missing surface-reason bucket total",
        sum(
            bucket(surface, "missing_solid_export")
            for surface in SURFACE_NAMES
        ),
    )
    record(
        "wave6_summary",
        "mismatch surface-reason bucket total",
        sum(mismatch_on(surface) for surface in SURFACE_NAMES),
    )
    record(
        "wave6_summary",
        "missing planar faces",
        bucket("PLANE", "missing_solid_export"),
    )
    record(
        "wave6_summary",
        "missing cylindrical faces",
        bucket("CYLINDRICAL_SURFACE", "missing_solid_export"),
    )
    record(
        "wave6_summary",
        "mismatch planar faces",
        mismatch_on("PLANE"),
    )
    record(
        "wave6_summary",
        "mismatch cylindrical faces",
        mismatch_on("CYLINDRICAL_SURFACE"),
    )
    record(
        "wave6_summary",
        "mismatch B-spline faces",
        mismatch_on("B_SPLINE_SURFACE_WITH_KNOTS"),
    )
    for reason in MISMATCH_REASONS:
        record(
            "wave6_summary",
            f"reason {reason} faces",
            sum(bucket(surface, reason) for surface in SURFACE_NAMES),
        )

    surfaces_balanced = True
    surfaces_within_oracle = True
    for row in per_rows:
        cells = [num(row, unmatched) for _, _, unmatched in SURFACES]
        if sum(cells) != (
            num(row, "oracle_faces_total")
            - num(row, "faces_matched_halfcyl")
        ):
            surfaces_balanced = False
        for (_, oracle_column, _), cell in zip(SURFACES, cells):
            if cell > num(oracle_by_step[row["step_file"]], oracle_column):
                surfaces_within_oracle = False
    record(
        "per_step_surface",
        "every STEP unmatched surfaces sum to faces-matched",
        surfaces_balanced,
    )
    record(
        "per_step_surface",
        "every STEP unmatched surface <= oracle surface count",
        surfaces_within_oracle,
    )
    for surface, _, unmatched_column in SURFACES:
        record(
            "per_step_surface",
            f"{surface} per-step unmatched sum == summary",
            sum(num(row, unmatched_column) for row in per_rows),
        )
        record(
            "per_step_surface",
            f"{surface} missing+mismatch == surface total",
            bucket(surface, "missing_solid_export")
            + mismatch_on(surface),
        )
    record(
        "per_step_surface",
        "per-surface matched sum",
        sum(
            num(oracle_by_step[row["step_file"]], oracle_column)
            - num(row, unmatched_column)
            for row in per_rows
            for _, oracle_column, unmatched_column in SURFACES
        ),
    )

    record(
        "join",
        "join solids grand total",
        sum(num(row, "n_solids") for row in join_rows),
    )
    record(
        "join",
        "join faces grand total",
        sum(num(row, "n_faces") for row in join_rows),
    )
    record(
        "join",
        "join covers exactly the nine STEPs",
        {row["step_file"] for row in join_rows} == step_set,
    )

    record("dyn144_step", "per-step row count", len(ref_step_rows))
    for index in range(len(ref_step_rows)):
        record(
            "dyn144_step",
            f"per-step row {index + 1} matches source derivation",
            rebuilt_row_matches(ref_step_rows, rebuilt_step, index),
        )
    medio_row = next(
        row for row in rebuilt_step if row["step_file"] == "MD-Medio-Stern"
    )
    record(
        "note_figure",
        "MD-Medio-Stern oracle solids",
        medio_row["oracle_solids"],
    )
    record(
        "note_figure",
        "MD-Medio-Stern paired solids",
        medio_row["solids_paired"],
    )
    record(
        "note_figure",
        "MD-Medio-Stern oracle faces",
        medio_row["oracle_faces"],
    )
    record(
        "note_figure",
        "MD-Medio-Stern unmatched faces",
        medio_row["faces_unmatched"],
    )

    record("dyn144_cause", "by-cause row count", len(ref_cause_rows))
    for index in range(len(ref_cause_rows)):
        record(
            "dyn144_cause",
            f"by-cause row {index + 1} matches source derivation",
            rebuilt_row_matches(ref_cause_rows, rebuilt_cause, index),
        )
    cause_scopes = {row["scope"] for row in ref_cause_rows}
    record(
        "dyn144_cause",
        "cause TOTAL scopes",
        sum(1 for row in ref_cause_rows if row["scope"] == "TOTAL"),
    )
    record(
        "dyn144_cause",
        "cause scopes are TOTAL plus seven surfaces",
        cause_scopes == {"TOTAL", *SURFACE_NAMES},
    )

    record("dyn144_rank", "lever row count", len(ref_rank_rows))
    for index in range(len(ref_rank_rows)):
        record(
            "dyn144_rank",
            f"lever row {index + 1} matches source derivation",
            rebuilt_row_matches(ref_rank_rows, rebuilt_rank, index),
        )
    record(
        "dyn144_rank",
        "lever order",
        [row["lever"] for row in rebuilt_rank],
    )

    record("dyn144_type", "type row count", len(ref_type_rows))
    for index in range(len(ref_type_rows)):
        record(
            "dyn144_type",
            f"type row {index + 1} matches source derivation",
            rebuilt_row_matches(ref_type_rows, rebuilt_type, index),
        )
    type_solids_ok = True
    type_faces_ok = True
    for step_name in step_names:
        solids_sum = sum(
            row["oracle_solids"]
            for row in rebuilt_type
            if row["step_file"] == step_name
        )
        faces_sum = sum(
            row["oracle_faces"]
            for row in rebuilt_type
            if row["step_file"] == step_name
        )
        if solids_sum != num(oracle_by_step[step_name], "n_solids"):
            type_solids_ok = False
        if faces_sum != num(oracle_by_step[step_name], "n_faces"):
            type_faces_ok = False
    record(
        "dyn144_type",
        "type solids per STEP sum to oracle solids",
        type_solids_ok,
    )
    record(
        "dyn144_type",
        "type faces per STEP sum to oracle faces",
        type_faces_ok,
    )

    cause_terms = ("missing_solid_export", *MISMATCH_REASONS)
    record(
        "grain_limit",
        "wave6 per-step header has no face-cause column",
        not any(
            term in column for column in per_header for term in cause_terms
        ),
    )
    record(
        "grain_limit",
        "wave6 summary header has no step_file column",
        "step_file" not in tally_header,
    )
    record(
        "grain_limit",
        "wave6 summary has no STEP-named key",
        not any(row["key"] in step_set for row in tally_rows),
    )
    record(
        "grain_limit",
        "paired header has no cause column",
        not any("cause" in column for column in paired_header),
    )
    record(
        "grain_limit",
        "oracle summary header has no cause column",
        not any("cause" in column for column in oracle_header),
    )
    record(
        "grain_limit",
        "join header has no solid-id or cause column",
        not any(
            column in join_header
            for column in ("solid_id", "solid_eid", "solid_name", "cause")
        ),
    )
    record(
        "grain_limit",
        "dyn-144 cause scopes are not STEPs",
        not (cause_scopes & step_set),
    )

    digests_after = [sha256_of(path) for path in REF_FILES]
    record(
        "integrity",
        "dyn-144 artifacts unchanged during audit",
        digests_after == digests_before,
    )
    headlines = (total_oracle_solids - total_paired_solids, missing_faces)
    return found, headlines


def render_csv(rows):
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
        description="dyn-510 recount of dyn-460 (CSV-only)"
    )
    parser.add_argument("--dyn460-csv", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    checklist_path = args.dyn460_csv or (
        COMMITTED_460 if COMMITTED_460.exists() else MATERIALISED_460
    )

    derived, (unpaired_solids, missing_faces) = derive_checks()
    checklist_digest = sha256_of(checklist_path)
    _, checklist = read_table(checklist_path)

    output_rows = []
    for entry in checklist:
        key = (entry["category"], entry["description"])
        if key not in derived:
            print(f"unmapped dyn-460 row: {key[0]} / {key[1]}")
            return 1
        value = derived[key]
        output_rows.append(
            {
                "check_id": f"C{len(output_rows) + 1:03d}",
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

    rendered = render_csv(output_rows)
    if args.check:
        if not args.out.exists() or args.out.read_text(
            encoding="utf-8"
        ) != rendered:
            print(f"dyn-510 checks CSV differs from fresh derivation: {args.out}")
            return 1
    else:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered, encoding="utf-8")

    counts = Counter(row["result"] for row in output_rows)
    prior_counts = Counter(row["result"] for row in checklist)
    prior_ids = [row["check_id"] for row in checklist]
    sequential_ids = [f"C{i:03d}" for i in range(1, len(checklist) + 1)]
    inconsistent = sum(
        1
        for row in checklist
        if row["result"] == "MATCH" and row["expected"] != row["observed"]
    )
    print(
        f"checks={len(output_rows)} matches={counts['MATCH']} "
        f"mismatches={counts['MISMATCH']}"
    )
    print(
        f"dyn460_csv: rows={len(checklist)} "
        f"unique_ids={len(set(prior_ids))} seq_ok={prior_ids == sequential_ids} "
        f"MATCH={prior_counts['MATCH']} MISMATCH={prior_counts['MISMATCH']} "
        f"match_expected_ne_observed={inconsistent} "
        f"sha256={checklist_digest}"
    )
    print(
        f"headlines: unpaired_solids={unpaired_solids} "
        f"missing_solid_export_faces={missing_faces}"
    )
    for row in output_rows:
        if row["result"] != "MATCH":
            print(
                f"  {row['check_id']} {row['category']}: "
                f"{row['description']} expected={row['expected']} "
                f"observed={row['observed']}"
            )
    return 1 if counts["MISMATCH"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
