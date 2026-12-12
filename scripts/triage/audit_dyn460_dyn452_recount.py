#!/usr/bin/env python3
"""dyn-460: independent recount of dyn-452 (which recounted dyn-429).

Every figure below is recomputed from the five committed dyn-144
source CSVs (wave-6 per-step, wave-6 summary tally, CATIA oracle
summary, oracle join, dyn-130 paired population).  The dyn-452
checks CSV serves only as a (category, description) checklist plus
the published expected values to join against; no aggregate from
dyn-452, dyn-429 or earlier recounts enters any derivation.  The
four dyn-144 tables and its note are read-only comparison targets,
hashed before and after the audit.  CSV-only: no corpus, STEP,
CATIA, JSONL or held-out v2 is opened.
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
PAIRED_POPULATION = DATA / "dyn-130-paired-population.csv"
COMMITTED_452 = DATA / "dyn-452-dyn429-recount-checks.csv"
MATERIALISED_452 = Path("/tmp/opencode/dyn460/dyn452-checks.csv")
DEFAULT_OUT = DATA / "dyn-460-dyn452-recount-checks.csv"
DYN144_PER_STEP = DATA / "dyn-144-unpaired-per-step.csv"
DYN144_BY_TYPE = DATA / "dyn-144-oracle-by-type.csv"
DYN144_BY_CAUSE = DATA / "dyn-144-unpaired-by-cause.csv"
DYN144_LEVER = DATA / "dyn-144-lever-ranking.csv"
DYN144_NOTE = EVIDENCE / "2026-12-12-dyn-144-tr1700-unpaired.md"
DYN144_ARTIFACTS = (
    DYN144_PER_STEP,
    DYN144_BY_TYPE,
    DYN144_BY_CAUSE,
    DYN144_LEVER,
    DYN144_NOTE,
)

# (surface label in the tally, oracle-summary face column,
#  wave-6 per-step unmatched column)
SURFACE_TRIPLES = (
    ("PLANE", "n_plane", "unmatched_plane"),
    ("CYLINDRICAL_SURFACE", "n_cylindrical", "unmatched_cylindrical"),
    ("CONICAL_SURFACE", "n_conical", "unmatched_conical"),
    ("SPHERICAL_SURFACE", "n_spherical", "unmatched_spherical"),
    ("TOROIDAL_SURFACE", "n_toroidal", "unmatched_toroidal"),
    ("B_SPLINE_SURFACE_WITH_KNOTS", "n_bspline", "unmatched_bspline"),
    ("UNKNOWN", "n_other_surface", "unmatched_other"),
)
SURFACE_LABELS = tuple(t[0] for t in SURFACE_TRIPLES)
MISMATCH_CAUSES = (
    "angle_mismatch",
    "offset_or_radius_mismatch",
    "extra_or_missing_face_count",
    "frame_unaligned",
)
FLOAT_COLUMNS = {
    "unmatched_face_fraction",
    "share_of_step_solids",
    "share_of_step_faces",
    "share_of_oracle_faces",
    "remaining_face_fraction",
}
# Text annotations of the dyn-144 lever table (labels, not figures);
# every numeric field of the rebuilt ranking comes from the sources.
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


def load_table(path):
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), list(reader)


def file_digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def as_int(row, column):
    return int(row[column])


def fmt_ratio(part, whole):
    return f"{part / whole:.10g}" if whole else "0"


def fmt_percent(part, whole):
    scaled = Decimal(part) * 100 / Decimal(whole)
    return str(scaled.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def rows_agree(committed, rebuilt, index):
    if index >= len(committed) or index >= len(rebuilt):
        return False
    for column, wanted in committed[index].items():
        got = str(rebuilt[index].get(column, ""))
        if column in FLOAT_COLUMNS:
            try:
                want_f = float(wanted)
                got_f = float(got)
            except ValueError:
                return False
            if abs(want_f - got_f) > 1e-9 * max(1.0, abs(want_f), abs(got_f)):
                return False
        elif wanted != got:
            return False
    return True


class Dyn144Sources:
    def __init__(self):
        self.dyn144_digests = [file_digest(p) for p in DYN144_ARTIFACTS]
        self.w6_header, self.w6_rows = load_table(WAVE6_PER_STEP)
        self.tally_header, self.tally_rows = load_table(WAVE6_TALLY)
        self.oracle_header, self.oracle_rows = load_table(ORACLE_SUMMARY)
        self.join_header, self.join_rows = load_table(ORACLE_JOIN)
        self.paired_header, self.paired_rows = load_table(PAIRED_POPULATION)
        self.ref_step_header, self.ref_step = load_table(DYN144_PER_STEP)
        self.ref_type_header, self.ref_type = load_table(DYN144_BY_TYPE)
        self.ref_cause_header, self.ref_cause = load_table(DYN144_BY_CAUSE)
        self.ref_rank_header, self.ref_rank = load_table(DYN144_LEVER)

        self.tally = {}
        for row in self.tally_rows:
            self.tally[(row["section"], row["key"])] = as_int(row, "wave6_count")
        self.oracle_by_name = {r["step_file"]: r for r in self.oracle_rows}
        self.paired_by_name = {
            r["step_file"]: r
            for r in self.paired_rows
            if r["step_file"] != "TOTAL"
        }
        self.step_order = [r["step_file"] for r in self.w6_rows]
        self.total_solids = sum(as_int(r, "oracle_solids") for r in self.w6_rows)
        self.total_paired = sum(as_int(r, "solids_paired") for r in self.w6_rows)
        self.total_faces = sum(
            as_int(r, "oracle_faces_total") for r in self.w6_rows
        )
        self.total_matched = sum(
            as_int(r, "faces_matched_halfcyl") for r in self.w6_rows
        )
        self.faces_missing_export = self.tally[
            ("unmatched_reason", "missing_solid_export")
        ]
        self.faces_mismatch = sum(
            self.tally[("unmatched_reason", cause)]
            for cause in MISMATCH_CAUSES
        )

    def bucket_faces(self, surface, reason):
        return self.tally[("unmatched_surface_reason", f"{surface}|{reason}")]

    def mismatch_faces_on(self, surface):
        return sum(self.bucket_faces(surface, r) for r in MISMATCH_CAUSES)

    def build_reference_tables(self):
        step_rows = []
        for row in self.w6_rows:
            faces = as_int(row, "oracle_faces_total")
            matched = as_int(row, "faces_matched_halfcyl")
            step_rows.append(
                {
                    "step_file": row["step_file"],
                    "oracle_solids": as_int(row, "oracle_solids"),
                    "solids_paired": as_int(row, "solids_paired"),
                    "solids_unpaired_missing_export": (
                        as_int(row, "oracle_solids") - as_int(row, "solids_paired")
                    ),
                    "oracle_faces": faces,
                    "faces_matched_halfcyl": matched,
                    "faces_unmatched": faces - matched,
                    "unmatched_face_fraction": fmt_ratio(faces - matched, faces),
                }
            )
        step_rows.append(
            {
                "step_file": "TOTAL",
                "oracle_solids": self.total_solids,
                "solids_paired": self.total_paired,
                "solids_unpaired_missing_export": (
                    self.total_solids - self.total_paired
                ),
                "oracle_faces": self.total_faces,
                "faces_matched_halfcyl": self.total_matched,
                "faces_unmatched": self.total_faces - self.total_matched,
                "unmatched_face_fraction": fmt_ratio(
                    self.total_faces - self.total_matched, self.total_faces
                ),
            }
        )

        type_totals = {}
        for row in self.join_rows:
            key = (row["step_file"], row["ceiling_class"])
            solids_n, faces_n = type_totals.get(key, (0, 0))
            type_totals[key] = (
                solids_n + as_int(row, "n_solids"),
                faces_n + as_int(row, "n_faces"),
            )
        type_rows = []
        for (step_name, ceiling), (solids_n, faces_n) in sorted(
            type_totals.items()
        ):
            oracle_row = self.oracle_by_name[step_name]
            type_rows.append(
                {
                    "step_file": step_name,
                    "oracle_type": ceiling,
                    "oracle_solids": solids_n,
                    "oracle_faces": faces_n,
                    "share_of_step_solids": fmt_ratio(
                        solids_n, as_int(oracle_row, "n_solids")
                    ),
                    "share_of_step_faces": fmt_ratio(
                        faces_n, as_int(oracle_row, "n_faces")
                    ),
                }
            )

        cause_rows = [
            {
                "scope": "TOTAL",
                "cause": "missing_solid_export",
                "oracle_solids": self.total_solids - self.total_paired,
                "solid_count_status": "exact_unpaired_oracle_solids",
                "unmatched_faces": self.faces_missing_export,
                "share_of_oracle_faces": fmt_ratio(
                    self.faces_missing_export, self.total_faces
                ),
                "oracle_faces_represented_after_recovery": (
                    self.total_matched + self.faces_missing_export
                ),
            },
            {
                "scope": "TOTAL",
                "cause": "mismatch",
                "oracle_solids": "",
                "solid_count_status": "not_identifiable_from_committed_csvs",
                "unmatched_faces": self.faces_mismatch,
                "share_of_oracle_faces": fmt_ratio(
                    self.faces_mismatch, self.total_faces
                ),
                "oracle_faces_represented_after_recovery": (
                    self.total_matched + self.faces_mismatch
                ),
            },
        ]
        for label, reasons in (
            ("missing_solid_export", ("missing_solid_export",)),
            ("mismatch", MISMATCH_CAUSES),
        ):
            for surface in SURFACE_LABELS:
                total = sum(self.bucket_faces(surface, r) for r in reasons)
                cause_rows.append(
                    {
                        "scope": surface,
                        "cause": label,
                        "oracle_solids": "",
                        "solid_count_status": "not_available_by_surface",
                        "unmatched_faces": total,
                        "share_of_oracle_faces": fmt_ratio(
                            total, self.total_faces
                        ),
                        "oracle_faces_represented_after_recovery": (
                            self.total_matched + total
                        ),
                    }
                )

        lever_candidates = sorted(
            [
                ("missing_solid_export", self.faces_missing_export),
                ("paired_solid_mismatch", self.faces_mismatch),
            ],
            key=lambda item: (-item[1], item[0]),
        )
        rank_rows = []
        for position, (lever, total) in enumerate(lever_candidates, start=1):
            remaining = self.total_faces - self.total_matched - total
            reference, limit = LEVER_TEXT[lever]
            rank_rows.append(
                {
                    "rank": position,
                    "lever": lever,
                    "faces_addressable": total,
                    "faces_remaining": remaining,
                    "oracle_faces_represented_after_recovery": (
                        self.total_matched + total
                    ),
                    "remaining_face_fraction": fmt_ratio(
                        remaining, self.total_faces
                    ),
                    "ticket_cross_reference": reference,
                    "attribution_limit": limit,
                }
            )
        return step_rows, type_rows, cause_rows, rank_rows

    def collect_checks(self):
        step_rows, type_rows, cause_rows, rank_rows = self.build_reference_tables()
        step_set = set(self.step_order)
        found = {}

        def record(category, description, value):
            found[(category, description)] = str(value)

        record("schema", "wave6 per-step rows", len(self.w6_rows))
        record("schema", "wave6 per-step unique step_file", len(step_set))
        record(
            "schema",
            "oracle summary rows (9 STEPs + TOTAL)",
            len(self.oracle_rows),
        )
        record(
            "schema",
            "paired population rows (9 STEPs + TOTAL)",
            len(self.paired_rows),
        )
        record("schema", "dyn-144 per-step header", self.ref_step_header)
        record("schema", "dyn-144 type header", self.ref_type_header)
        record("schema", "dyn-144 cause header", self.ref_cause_header)
        record("schema", "dyn-144 rank header", self.ref_rank_header)
        record(
            "schema",
            "dyn-144 per-step covers source STEPs in order",
            [r["step_file"] for r in self.ref_step[:-1]] == self.step_order,
        )

        record("population", "oracle solids", self.total_solids)
        record("population", "paired solids", self.total_paired)
        record(
            "population",
            "unpaired solids (oracle - paired)",
            self.total_solids - self.total_paired,
        )
        record(
            "population",
            "unpaired solids per-step sum",
            sum(
                as_int(r, "oracle_solids") - as_int(r, "solids_paired")
                for r in self.w6_rows
            ),
        )
        record("population", "oracle faces", self.total_faces)
        record(
            "population",
            "matched half-cylinder-equivalent faces",
            self.total_matched,
        )
        record(
            "population",
            "unmatched faces",
            self.total_faces - self.total_matched,
        )

        per_step_agree = all(
            as_int(self.oracle_by_name[r["step_file"]], "n_solids")
            == as_int(r, "oracle_solids")
            and as_int(self.oracle_by_name[r["step_file"]], "n_faces")
            == as_int(r, "oracle_faces_total")
            and as_int(self.paired_by_name[r["step_file"]], "oracle_solids")
            == as_int(r, "oracle_solids")
            and as_int(self.paired_by_name[r["step_file"]], "solids_paired")
            == as_int(r, "solids_paired")
            and as_int(self.paired_by_name[r["step_file"]], "oracle_faces")
            == as_int(r, "oracle_faces_total")
            and as_int(self.paired_by_name[r["step_file"]], "matched_halfcyl")
            == as_int(r, "faces_matched_halfcyl")
            for r in self.w6_rows
        )
        record(
            "cross_source",
            "oracle TOTAL n_solids == wave6 derived",
            self.total_solids,
        )
        record(
            "cross_source",
            "oracle TOTAL n_faces == wave6 derived",
            self.total_faces,
        )
        record(
            "cross_source",
            "paired TOTAL oracle solids == wave6 derived",
            self.total_solids,
        )
        record(
            "cross_source",
            "paired TOTAL paired solids == wave6 derived",
            self.total_paired,
        )
        record(
            "cross_source",
            "paired TOTAL oracle faces == wave6 derived",
            self.total_faces,
        )
        record(
            "cross_source",
            "paired TOTAL matched faces == wave6 derived",
            self.total_matched,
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
                as_int(self.oracle_by_name["TOTAL"], oracle_col)
                for _, oracle_col, _ in SURFACE_TRIPLES
            ),
        )

        record(
            "wave6_summary",
            "summary oracle_total",
            self.tally[("faces", "oracle_total")],
        )
        record(
            "wave6_summary",
            "summary matched_halfcyl",
            self.tally[("faces", "matched_halfcyl")],
        )
        record(
            "wave6_summary",
            "summary unmatched_total",
            self.tally[("faces", "unmatched_total")],
        )
        record(
            "wave6_summary",
            "missing_solid_export faces",
            self.faces_missing_export,
        )
        record(
            "wave6_summary",
            "mismatch faces (four reasons)",
            self.faces_mismatch,
        )
        record(
            "wave6_summary",
            "missing + mismatch == unmatched_total",
            self.faces_missing_export + self.faces_mismatch,
        )
        record(
            "wave6_summary",
            "missing + mismatch + matched == oracle_total",
            self.faces_missing_export
            + self.faces_mismatch
            + self.total_matched,
        )
        record(
            "wave6_summary",
            "missing share of oracle faces (pct, 2dp)",
            fmt_percent(self.faces_missing_export, self.total_faces),
        )
        record(
            "wave6_summary",
            "mismatch share of oracle faces (pct, 2dp)",
            fmt_percent(self.faces_mismatch, self.total_faces),
        )
        record(
            "wave6_summary",
            "represented after missing recovery",
            self.total_matched + self.faces_missing_export,
        )
        record(
            "wave6_summary",
            "represented after mismatch recovery",
            self.total_matched + self.faces_mismatch,
        )
        record(
            "wave6_summary",
            "missing surface-reason bucket total",
            sum(
                self.bucket_faces(s, "missing_solid_export")
                for s in SURFACE_LABELS
            ),
        )
        record(
            "wave6_summary",
            "mismatch surface-reason bucket total",
            sum(self.mismatch_faces_on(s) for s in SURFACE_LABELS),
        )
        record(
            "wave6_summary",
            "missing planar faces",
            self.bucket_faces("PLANE", "missing_solid_export"),
        )
        record(
            "wave6_summary",
            "missing cylindrical faces",
            self.bucket_faces(
                "CYLINDRICAL_SURFACE", "missing_solid_export"
            ),
        )
        record(
            "wave6_summary",
            "mismatch planar faces",
            self.mismatch_faces_on("PLANE"),
        )
        record(
            "wave6_summary",
            "mismatch cylindrical faces",
            self.mismatch_faces_on("CYLINDRICAL_SURFACE"),
        )
        record(
            "wave6_summary",
            "mismatch B-spline faces",
            self.mismatch_faces_on("B_SPLINE_SURFACE_WITH_KNOTS"),
        )
        for cause in MISMATCH_CAUSES:
            record(
                "wave6_summary",
                f"reason {cause} faces",
                sum(self.bucket_faces(s, cause) for s in SURFACE_LABELS),
            )

        surfaces_balanced = True
        surfaces_within_oracle = True
        for row in self.w6_rows:
            cells = [
                as_int(row, unmatched_col)
                for _, _, unmatched_col in SURFACE_TRIPLES
            ]
            if sum(cells) != (
                as_int(row, "oracle_faces_total")
                - as_int(row, "faces_matched_halfcyl")
            ):
                surfaces_balanced = False
            for (_, oracle_col, _), cell in zip(SURFACE_TRIPLES, cells):
                if cell > as_int(
                    self.oracle_by_name[row["step_file"]], oracle_col
                ):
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
        for surface, _, unmatched_col in SURFACE_TRIPLES:
            record(
                "per_step_surface",
                f"{surface} per-step unmatched sum == summary",
                sum(as_int(r, unmatched_col) for r in self.w6_rows),
            )
            record(
                "per_step_surface",
                f"{surface} missing+mismatch == surface total",
                self.bucket_faces(surface, "missing_solid_export")
                + self.mismatch_faces_on(surface),
            )
        record(
            "per_step_surface",
            "per-surface matched sum",
            sum(
                as_int(self.oracle_by_name[r["step_file"]], oracle_col)
                - as_int(r, unmatched_col)
                for r in self.w6_rows
                for _, oracle_col, unmatched_col in SURFACE_TRIPLES
            ),
        )

        record(
            "join",
            "join solids grand total",
            sum(as_int(r, "n_solids") for r in self.join_rows),
        )
        record(
            "join",
            "join faces grand total",
            sum(as_int(r, "n_faces") for r in self.join_rows),
        )
        record(
            "join",
            "join covers exactly the nine STEPs",
            {r["step_file"] for r in self.join_rows} == step_set,
        )

        record("dyn144_step", "per-step row count", len(self.ref_step))
        for index in range(len(self.ref_step)):
            record(
                "dyn144_step",
                f"per-step row {index + 1} matches source derivation",
                rows_agree(self.ref_step, step_rows, index),
            )
        medio = next(
            r for r in step_rows if r["step_file"] == "MD-Medio-Stern"
        )
        record(
            "note_figure",
            "MD-Medio-Stern oracle solids",
            medio["oracle_solids"],
        )
        record(
            "note_figure",
            "MD-Medio-Stern paired solids",
            medio["solids_paired"],
        )
        record(
            "note_figure",
            "MD-Medio-Stern oracle faces",
            medio["oracle_faces"],
        )
        record(
            "note_figure",
            "MD-Medio-Stern unmatched faces",
            medio["faces_unmatched"],
        )

        record("dyn144_cause", "by-cause row count", len(self.ref_cause))
        for index in range(len(self.ref_cause)):
            record(
                "dyn144_cause",
                f"by-cause row {index + 1} matches source derivation",
                rows_agree(self.ref_cause, cause_rows, index),
            )
        cause_scopes = {r["scope"] for r in self.ref_cause}
        record(
            "dyn144_cause",
            "cause TOTAL scopes",
            sum(1 for r in self.ref_cause if r["scope"] == "TOTAL"),
        )
        record(
            "dyn144_cause",
            "cause scopes are TOTAL plus seven surfaces",
            cause_scopes == {"TOTAL", *SURFACE_LABELS},
        )

        record("dyn144_rank", "lever row count", len(self.ref_rank))
        for index in range(len(self.ref_rank)):
            record(
                "dyn144_rank",
                f"lever row {index + 1} matches source derivation",
                rows_agree(self.ref_rank, rank_rows, index),
            )
        record(
            "dyn144_rank",
            "lever order",
            [r["lever"] for r in rank_rows],
        )

        record("dyn144_type", "type row count", len(self.ref_type))
        for index in range(len(self.ref_type)):
            record(
                "dyn144_type",
                f"type row {index + 1} matches source derivation",
                rows_agree(self.ref_type, type_rows, index),
            )
        type_solids_ok = True
        type_faces_ok = True
        for step_name in self.step_order:
            solids_sum = sum(
                r["oracle_solids"]
                for r in type_rows
                if r["step_file"] == step_name
            )
            faces_sum = sum(
                r["oracle_faces"]
                for r in type_rows
                if r["step_file"] == step_name
            )
            if solids_sum != as_int(
                self.oracle_by_name[step_name], "n_solids"
            ):
                type_solids_ok = False
            if faces_sum != as_int(
                self.oracle_by_name[step_name], "n_faces"
            ):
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

        cause_words = ("missing_solid_export", *MISMATCH_CAUSES)
        record(
            "grain_limit",
            "wave6 per-step header has no face-cause column",
            not any(
                word in column
                for column in self.w6_header
                for word in cause_words
            ),
        )
        record(
            "grain_limit",
            "wave6 summary header has no step_file column",
            "step_file" not in self.tally_header,
        )
        record(
            "grain_limit",
            "wave6 summary has no STEP-named key",
            not any(r["key"] in step_set for r in self.tally_rows),
        )
        record(
            "grain_limit",
            "paired header has no cause column",
            not any("cause" in col for col in self.paired_header),
        )
        record(
            "grain_limit",
            "oracle summary header has no cause column",
            not any("cause" in col for col in self.oracle_header),
        )
        record(
            "grain_limit",
            "join header has no solid-id or cause column",
            not any(
                col in self.join_header
                for col in ("solid_id", "solid_eid", "solid_name", "cause")
            ),
        )
        record(
            "grain_limit",
            "dyn-144 cause scopes are not STEPs",
            not (cause_scopes & step_set),
        )

        digests_now = [file_digest(p) for p in DYN144_ARTIFACTS]
        record(
            "integrity",
            "dyn-144 artifacts unchanged during audit",
            digests_now == self.dyn144_digests,
        )
        return found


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
        description="dyn-460 recount of dyn-452 (CSV-only)"
    )
    parser.add_argument("--dyn452-csv", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    checklist_path = args.dyn452_csv or (
        COMMITTED_452 if COMMITTED_452.exists() else MATERIALISED_452
    )

    sources = Dyn144Sources()
    derived = sources.collect_checks()
    checklist_digest = file_digest(checklist_path)
    _, checklist = load_table(checklist_path)

    output_rows = []
    for entry in checklist:
        key = (entry["category"], entry["description"])
        if key not in derived:
            print(f"unmapped dyn-452 row: {key[0]} / {key[1]}")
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
            print(f"dyn-460 checks CSV differs from fresh derivation: {args.out}")
            return 1
    else:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered, encoding="utf-8")

    counts = Counter(r["result"] for r in output_rows)
    prior_counts = Counter(r["result"] for r in checklist)
    prior_ids = [r["check_id"] for r in checklist]
    sequential_ids = [f"C{i:03d}" for i in range(1, len(checklist) + 1)]
    inconsistent = sum(
        1
        for r in checklist
        if r["result"] == "MATCH" and r["expected"] != r["observed"]
    )
    print(
        f"checks={len(output_rows)} matches={counts['MATCH']} "
        f"mismatches={counts['MISMATCH']}"
    )
    print(
        f"dyn452_csv: rows={len(checklist)} "
        f"unique_ids={len(set(prior_ids))} seq_ok={prior_ids == sequential_ids} "
        f"MATCH={prior_counts['MATCH']} MISMATCH={prior_counts['MISMATCH']} "
        f"match_expected_ne_observed={inconsistent} "
        f"sha256={checklist_digest}"
    )
    print(
        f"headlines: unpaired_solids="
        f"{sources.total_solids - sources.total_paired} "
        f"missing_solid_export_faces={sources.faces_missing_export}"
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
