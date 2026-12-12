#!/usr/bin/env python3
"""dyn-429: independent recount of dyn-414 (which recounted dyn-403).

Every figure is re-derived from the five committed dyn-144 source CSVs
(wave-6 per-step, wave-6 summary, CATIA STEP oracle summary, oracle
join, dyn-130 paired population). The dyn-414 checks CSV is used only
as a checklist of (check_id, category, description, expected,
observed) rows to join against, materialised from
origin/fleet/dyn-414-dyn403-recount while that PR is unmerged. No
aggregate published by dyn-414, dyn-403 or earlier recounts feeds any
derivation. The committed dyn-144 tables and note are read-only
comparison targets, hashed before and after the audit. CSV-only: no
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

WAVE6 = DATA / "issue83-wave6-per-step.csv"
WAVE6_SUMMARY = DATA / "issue83-wave6-summary.csv"
ORACLE = DATA / "catia-step-oracle-summary.csv"
JOIN = DATA / "catia-step-oracle-join.csv"
PAIRED = DATA / "dyn-130-paired-population.csv"
COMMITTED_414 = DATA / "dyn-414-dyn403-recount-checks.csv"
MATERIALISED_414 = Path("/tmp/opencode/dyn429/dyn414-checks.csv")
OUT_PATH = DATA / "dyn-429-dyn414-recount-checks.csv"
DYN144_FILES = [
    DATA / "dyn-144-unpaired-per-step.csv",
    DATA / "dyn-144-oracle-by-type.csv",
    DATA / "dyn-144-unpaired-by-cause.csv",
    DATA / "dyn-144-lever-ranking.csv",
    EVIDENCE / "2026-12-12-dyn-144-tr1700-unpaired.md",
]

SURFACES = (
    "PLANE",
    "CYLINDRICAL_SURFACE",
    "CONICAL_SURFACE",
    "SPHERICAL_SURFACE",
    "TOROIDAL_SURFACE",
    "B_SPLINE_SURFACE_WITH_KNOTS",
    "UNKNOWN",
)
ORACLE_SURFACE_COL = {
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
# Verbatim dyn-144 lever annotations, needed to rebuild the ranking
# table row-for-row; every numeric field is derived from the sources.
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


def read_csv(path):
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), list(reader)


def file_sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def as_int(row, column):
    return int(row[column])


def fraction(part, whole):
    return f"{part / whole:.10g}" if whole else "0"


def percent_2dp(part, whole):
    value = Decimal(part) * 100 / Decimal(whole)
    return str(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def rebuilt_row_matches(committed, rebuilt, index):
    if index >= len(committed) or index >= len(rebuilt):
        return False
    for column, wanted in committed[index].items():
        got = str(rebuilt[index].get(column, ""))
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


class Recount:
    def __init__(self):
        self.hashes_before = [file_sha256(p) for p in DYN144_FILES]
        self.wave6_header, self.wave6 = read_csv(WAVE6)
        self.tally_header, self.tally_rows = read_csv(WAVE6_SUMMARY)
        self.oracle_header, self.oracle_all = read_csv(ORACLE)
        self.join_header, self.join_rows = read_csv(JOIN)
        self.paired_header, self.paired_all = read_csv(PAIRED)
        self.step144_header, self.step144 = read_csv(DYN144_FILES[0])
        self.type144_header, self.type144 = read_csv(DYN144_FILES[1])
        self.cause144_header, self.cause144 = read_csv(DYN144_FILES[2])
        self.rank144_header, self.rank144 = read_csv(DYN144_FILES[3])

        self.tally = {
            (r["section"], r["key"]): as_int(r, "wave6_count")
            for r in self.tally_rows
        }
        self.oracle_by_step = {r["step_file"]: r for r in self.oracle_all}
        self.paired_by_step = {
            r["step_file"]: r
            for r in self.paired_all
            if r["step_file"] != "TOTAL"
        }
        self.step_names = [r["step_file"] for r in self.wave6]
        self.total_solids = sum(as_int(r, "oracle_solids") for r in self.wave6)
        self.total_paired = sum(as_int(r, "solids_paired") for r in self.wave6)
        self.total_faces = sum(
            as_int(r, "oracle_faces_total") for r in self.wave6)
        self.total_matched = sum(
            as_int(r, "faces_matched_halfcyl") for r in self.wave6)
        self.missing_faces = self.tally[
            ("unmatched_reason", "missing_solid_export")]
        self.mismatch_faces = sum(
            self.tally[("unmatched_reason", reason)]
            for reason in MISMATCH_REASONS
        )

    def bucket(self, surface, reason):
        return self.tally[("unmatched_surface_reason", f"{surface}|{reason}")]

    def mismatch_on_surface(self, surface):
        return sum(self.bucket(surface, r) for r in MISMATCH_REASONS)

    def rebuild_dyn144_tables(self):
        per_step = []
        for r in self.wave6:
            faces = as_int(r, "oracle_faces_total")
            matched = as_int(r, "faces_matched_halfcyl")
            per_step.append({
                "step_file": r["step_file"],
                "oracle_solids": as_int(r, "oracle_solids"),
                "solids_paired": as_int(r, "solids_paired"),
                "solids_unpaired_missing_export":
                    as_int(r, "oracle_solids") - as_int(r, "solids_paired"),
                "oracle_faces": faces,
                "faces_matched_halfcyl": matched,
                "faces_unmatched": faces - matched,
                "unmatched_face_fraction": fraction(faces - matched, faces),
            })
        per_step.append({
            "step_file": "TOTAL",
            "oracle_solids": self.total_solids,
            "solids_paired": self.total_paired,
            "solids_unpaired_missing_export":
                self.total_solids - self.total_paired,
            "oracle_faces": self.total_faces,
            "faces_matched_halfcyl": self.total_matched,
            "faces_unmatched": self.total_faces - self.total_matched,
            "unmatched_face_fraction": fraction(
                self.total_faces - self.total_matched, self.total_faces),
        })

        grouped = {}
        for r in self.join_rows:
            key = (r["step_file"], r["ceiling_class"])
            solids_n, faces_n = grouped.get(key, (0, 0))
            grouped[key] = (
                solids_n + as_int(r, "n_solids"),
                faces_n + as_int(r, "n_faces"),
            )
        by_type = []
        for (step_name, ceiling), (solids_n, faces_n) in sorted(grouped.items()):
            oracle_row = self.oracle_by_step[step_name]
            by_type.append({
                "step_file": step_name,
                "oracle_type": ceiling,
                "oracle_solids": solids_n,
                "oracle_faces": faces_n,
                "share_of_step_solids": fraction(
                    solids_n, as_int(oracle_row, "n_solids")),
                "share_of_step_faces": fraction(
                    faces_n, as_int(oracle_row, "n_faces")),
            })

        by_cause = [
            {
                "scope": "TOTAL",
                "cause": "missing_solid_export",
                "oracle_solids": self.total_solids - self.total_paired,
                "solid_count_status": "exact_unpaired_oracle_solids",
                "unmatched_faces": self.missing_faces,
                "share_of_oracle_faces": fraction(
                    self.missing_faces, self.total_faces),
                "oracle_faces_represented_after_recovery":
                    self.total_matched + self.missing_faces,
            },
            {
                "scope": "TOTAL",
                "cause": "mismatch",
                "oracle_solids": "",
                "solid_count_status": "not_identifiable_from_committed_csvs",
                "unmatched_faces": self.mismatch_faces,
                "share_of_oracle_faces": fraction(
                    self.mismatch_faces, self.total_faces),
                "oracle_faces_represented_after_recovery":
                    self.total_matched + self.mismatch_faces,
            },
        ]
        for label, reasons in (
            ("missing_solid_export", ("missing_solid_export",)),
            ("mismatch", MISMATCH_REASONS),
        ):
            for surface in SURFACES:
                total = sum(self.bucket(surface, r) for r in reasons)
                by_cause.append({
                    "scope": surface,
                    "cause": label,
                    "oracle_solids": "",
                    "solid_count_status": "not_available_by_surface",
                    "unmatched_faces": total,
                    "share_of_oracle_faces": fraction(total, self.total_faces),
                    "oracle_faces_represented_after_recovery":
                        self.total_matched + total,
                })

        levers = sorted(
            [
                ("missing_solid_export", self.missing_faces),
                ("paired_solid_mismatch", self.mismatch_faces),
            ],
            key=lambda item: (-item[1], item[0]),
        )
        ranking = []
        for position, (lever, total) in enumerate(levers, start=1):
            remaining = self.total_faces - self.total_matched - total
            reference, limit = LEVER_ANNOTATION[lever]
            ranking.append({
                "rank": position,
                "lever": lever,
                "faces_addressable": total,
                "faces_remaining": remaining,
                "oracle_faces_represented_after_recovery":
                    self.total_matched + total,
                "remaining_face_fraction": fraction(
                    remaining, self.total_faces),
                "ticket_cross_reference": reference,
                "attribution_limit": limit,
            })
        return per_step, by_type, by_cause, ranking

    def derived_values(self):
        per_step, by_type, by_cause, ranking = self.rebuild_dyn144_tables()
        name_set = set(self.step_names)
        values = {}

        def put(category, description, value):
            values[(category, description)] = str(value)

        put("schema", "wave6 per-step rows", len(self.wave6))
        put("schema", "wave6 per-step unique step_file", len(name_set))
        put("schema", "oracle summary rows (9 STEPs + TOTAL)",
            len(self.oracle_all))
        put("schema", "paired population rows (9 STEPs + TOTAL)",
            len(self.paired_all))
        put("schema", "dyn-144 per-step header", self.step144_header)
        put("schema", "dyn-144 type header", self.type144_header)
        put("schema", "dyn-144 cause header", self.cause144_header)
        put("schema", "dyn-144 rank header", self.rank144_header)
        put(
            "schema",
            "dyn-144 per-step covers source STEPs in order",
            [r["step_file"] for r in self.step144[:-1]] == self.step_names,
        )

        put("population", "oracle solids", self.total_solids)
        put("population", "paired solids", self.total_paired)
        put("population", "unpaired solids (oracle - paired)",
            self.total_solids - self.total_paired)
        put(
            "population",
            "unpaired solids per-step sum",
            sum(
                as_int(r, "oracle_solids") - as_int(r, "solids_paired")
                for r in self.wave6
            ),
        )
        put("population", "oracle faces", self.total_faces)
        put("population", "matched half-cylinder-equivalent faces",
            self.total_matched)
        put("population", "unmatched faces",
            self.total_faces - self.total_matched)

        rows_agree = all(
            as_int(self.oracle_by_step[r["step_file"]], "n_solids")
            == as_int(r, "oracle_solids")
            and as_int(self.oracle_by_step[r["step_file"]], "n_faces")
            == as_int(r, "oracle_faces_total")
            and as_int(self.paired_by_step[r["step_file"]], "oracle_solids")
            == as_int(r, "oracle_solids")
            and as_int(self.paired_by_step[r["step_file"]], "solids_paired")
            == as_int(r, "solids_paired")
            and as_int(self.paired_by_step[r["step_file"]], "oracle_faces")
            == as_int(r, "oracle_faces_total")
            and as_int(self.paired_by_step[r["step_file"]], "matched_halfcyl")
            == as_int(r, "faces_matched_halfcyl")
            for r in self.wave6
        )
        put("cross_source", "oracle TOTAL n_solids == wave6 derived",
            self.total_solids)
        put("cross_source", "oracle TOTAL n_faces == wave6 derived",
            self.total_faces)
        put("cross_source",
            "paired TOTAL oracle solids == wave6 derived", self.total_solids)
        put("cross_source",
            "paired TOTAL paired solids == wave6 derived", self.total_paired)
        put("cross_source",
            "paired TOTAL oracle faces == wave6 derived", self.total_faces)
        put("cross_source",
            "paired TOTAL matched faces == wave6 derived",
            self.total_matched)
        put("cross_source",
            "every STEP oracle/paired rows match wave6 per-step", rows_agree)
        put(
            "cross_source",
            "oracle TOTAL surface faces sum",
            sum(
                as_int(self.oracle_by_step["TOTAL"], ORACLE_SURFACE_COL[s])
                for s in SURFACES
            ),
        )

        put("wave6_summary", "summary oracle_total",
            self.tally[("faces", "oracle_total")])
        put("wave6_summary", "summary matched_halfcyl",
            self.tally[("faces", "matched_halfcyl")])
        put("wave6_summary", "summary unmatched_total",
            self.tally[("faces", "unmatched_total")])
        put("wave6_summary", "missing_solid_export faces", self.missing_faces)
        put("wave6_summary", "mismatch faces (four reasons)",
            self.mismatch_faces)
        put("wave6_summary", "missing + mismatch == unmatched_total",
            self.missing_faces + self.mismatch_faces)
        put("wave6_summary",
            "missing + mismatch + matched == oracle_total",
            self.missing_faces + self.mismatch_faces + self.total_matched)
        put("wave6_summary", "missing share of oracle faces (pct, 2dp)",
            percent_2dp(self.missing_faces, self.total_faces))
        put("wave6_summary", "mismatch share of oracle faces (pct, 2dp)",
            percent_2dp(self.mismatch_faces, self.total_faces))
        put("wave6_summary", "represented after missing recovery",
            self.total_matched + self.missing_faces)
        put("wave6_summary", "represented after mismatch recovery",
            self.total_matched + self.mismatch_faces)
        put(
            "wave6_summary",
            "missing surface-reason bucket total",
            sum(self.bucket(s, "missing_solid_export") for s in SURFACES),
        )
        put(
            "wave6_summary",
            "mismatch surface-reason bucket total",
            sum(self.mismatch_on_surface(s) for s in SURFACES),
        )
        put("wave6_summary", "missing planar faces",
            self.bucket("PLANE", "missing_solid_export"))
        put("wave6_summary", "missing cylindrical faces",
            self.bucket("CYLINDRICAL_SURFACE", "missing_solid_export"))
        put("wave6_summary", "mismatch planar faces",
            self.mismatch_on_surface("PLANE"))
        put("wave6_summary", "mismatch cylindrical faces",
            self.mismatch_on_surface("CYLINDRICAL_SURFACE"))
        put("wave6_summary", "mismatch B-spline faces",
            self.mismatch_on_surface("B_SPLINE_SURFACE_WITH_KNOTS"))
        for reason in MISMATCH_REASONS:
            put(
                "wave6_summary",
                f"reason {reason} faces",
                sum(self.bucket(s, reason) for s in SURFACES),
            )

        balanced = True
        within_oracle = True
        for r in self.wave6:
            cells = [as_int(r, UNMATCHED_COL[s]) for s in SURFACES]
            if sum(cells) != (
                as_int(r, "oracle_faces_total")
                - as_int(r, "faces_matched_halfcyl")
            ):
                balanced = False
            for surface, cell in zip(SURFACES, cells):
                oracle_count = as_int(
                    self.oracle_by_step[r["step_file"]],
                    ORACLE_SURFACE_COL[surface],
                )
                if cell > oracle_count:
                    within_oracle = False
        put("per_step_surface",
            "every STEP unmatched surfaces sum to faces-matched", balanced)
        put("per_step_surface",
            "every STEP unmatched surface <= oracle surface count",
            within_oracle)
        for surface in SURFACES:
            put(
                "per_step_surface",
                f"{surface} per-step unmatched sum == summary",
                sum(as_int(r, UNMATCHED_COL[surface]) for r in self.wave6),
            )
            put(
                "per_step_surface",
                f"{surface} missing+mismatch == surface total",
                self.bucket(surface, "missing_solid_export")
                + self.mismatch_on_surface(surface),
            )
        put(
            "per_step_surface",
            "per-surface matched sum",
            sum(
                as_int(self.oracle_by_step[r["step_file"]],
                       ORACLE_SURFACE_COL[s])
                - as_int(r, UNMATCHED_COL[s])
                for r in self.wave6
                for s in SURFACES
            ),
        )

        put("join", "join solids grand total",
            sum(as_int(r, "n_solids") for r in self.join_rows))
        put("join", "join faces grand total",
            sum(as_int(r, "n_faces") for r in self.join_rows))
        put("join", "join covers exactly the nine STEPs",
            {r["step_file"] for r in self.join_rows} == name_set)

        put("dyn144_step", "per-step row count", len(self.step144))
        for i in range(len(self.step144)):
            put("dyn144_step",
                f"per-step row {i + 1} matches source derivation",
                rebuilt_row_matches(self.step144, per_step, i))
        medio = next(r for r in per_step if r["step_file"] == "MD-Medio-Stern")
        put("note_figure", "MD-Medio-Stern oracle solids",
            medio["oracle_solids"])
        put("note_figure", "MD-Medio-Stern paired solids",
            medio["solids_paired"])
        put("note_figure", "MD-Medio-Stern oracle faces",
            medio["oracle_faces"])
        put("note_figure", "MD-Medio-Stern unmatched faces",
            medio["faces_unmatched"])

        put("dyn144_cause", "by-cause row count", len(self.cause144))
        for i in range(len(self.cause144)):
            put("dyn144_cause",
                f"by-cause row {i + 1} matches source derivation",
                rebuilt_row_matches(self.cause144, by_cause, i))
        scopes = {r["scope"] for r in self.cause144}
        put("dyn144_cause", "cause TOTAL scopes",
            sum(1 for r in self.cause144 if r["scope"] == "TOTAL"))
        put("dyn144_cause", "cause scopes are TOTAL plus seven surfaces",
            scopes == {"TOTAL", *SURFACES})

        put("dyn144_rank", "lever row count", len(self.rank144))
        for i in range(len(self.rank144)):
            put("dyn144_rank",
                f"lever row {i + 1} matches source derivation",
                rebuilt_row_matches(self.rank144, ranking, i))
        put("dyn144_rank", "lever order", [r["lever"] for r in ranking])

        put("dyn144_type", "type row count", len(self.type144))
        for i in range(len(self.type144)):
            put("dyn144_type",
                f"type row {i + 1} matches source derivation",
                rebuilt_row_matches(self.type144, by_type, i))
        solids_ok = True
        faces_ok = True
        for step_name in self.step_names:
            solids_sum = sum(
                r["oracle_solids"]
                for r in by_type
                if r["step_file"] == step_name
            )
            faces_sum = sum(
                r["oracle_faces"]
                for r in by_type
                if r["step_file"] == step_name
            )
            if solids_sum != as_int(
                    self.oracle_by_step[step_name], "n_solids"):
                solids_ok = False
            if faces_sum != as_int(
                    self.oracle_by_step[step_name], "n_faces"):
                faces_ok = False
        put("dyn144_type", "type solids per STEP sum to oracle solids",
            solids_ok)
        put("dyn144_type", "type faces per STEP sum to oracle faces",
            faces_ok)

        cause_words = ("missing_solid_export", *MISMATCH_REASONS)
        put(
            "grain_limit",
            "wave6 per-step header has no face-cause column",
            not any(
                word in column
                for column in self.wave6_header
                for word in cause_words
            ),
        )
        put("grain_limit", "wave6 summary header has no step_file column",
            "step_file" not in self.tally_header)
        put("grain_limit", "wave6 summary has no STEP-named key",
            not any(r["key"] in name_set for r in self.tally_rows))
        put("grain_limit", "paired header has no cause column",
            not any("cause" in col for col in self.paired_header))
        put("grain_limit", "oracle summary header has no cause column",
            not any("cause" in col for col in self.oracle_header))
        put(
            "grain_limit",
            "join header has no solid-id or cause column",
            not any(
                col in self.join_header
                for col in ("solid_id", "solid_eid", "solid_name", "cause")
            ),
        )
        put("grain_limit", "dyn-144 cause scopes are not STEPs",
            not (scopes & name_set))

        hashes_after = [file_sha256(p) for p in DYN144_FILES]
        put("integrity", "dyn-144 artifacts unchanged during audit",
            hashes_after == self.hashes_before)
        return values


def render(rows):
    buffer = io.StringIO()
    writer = csv.DictWriter(
        buffer,
        fieldnames=[
            "check_id", "category", "description",
            "expected", "observed", "result",
        ],
        lineterminator="\n",
    )
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue()


def main():
    parser = argparse.ArgumentParser(
        description="dyn-429 recount of dyn-414 (CSV-only)")
    parser.add_argument("--dyn414-csv", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=OUT_PATH)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    checklist_path = args.dyn414_csv or (
        COMMITTED_414 if COMMITTED_414.exists() else MATERIALISED_414
    )

    recount = Recount()
    derived = recount.derived_values()
    checklist_sha = file_sha256(checklist_path)
    _, checklist = read_csv(checklist_path)

    rows = []
    for entry in checklist:
        key = (entry["category"], entry["description"])
        if key not in derived:
            print(f"unmapped dyn-414 row: {key[0]} / {key[1]}")
            return 1
        value = derived[key]
        rows.append({
            "check_id": f"C{len(rows) + 1:03d}",
            "category": entry["category"],
            "description": entry["description"],
            "expected": entry["expected"],
            "observed": value,
            "result": "MATCH" if entry["expected"] == value == entry["observed"]
            else "MISMATCH",
        })

    rendered = render(rows)
    if args.check:
        if not args.out.exists() or args.out.read_text(
                encoding="utf-8") != rendered:
            print(f"dyn-429 checks CSV differs from fresh derivation: "
                  f"{args.out}")
            return 1
    else:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered, encoding="utf-8")

    counts = Counter(r["result"] for r in rows)
    prior = Counter(r["result"] for r in checklist)
    ids = [r["check_id"] for r in checklist]
    wanted_ids = [f"C{i:03d}" for i in range(1, len(checklist) + 1)]
    inconsistent = sum(
        1
        for r in checklist
        if r["result"] == "MATCH" and r["expected"] != r["observed"]
    )
    print(f"checks={len(rows)} matches={counts['MATCH']} "
          f"mismatches={counts['MISMATCH']}")
    print(f"dyn414_csv: rows={len(checklist)} "
          f"unique_ids={len(set(ids))} seq_ok={ids == wanted_ids} "
          f"MATCH={prior['MATCH']} MISMATCH={prior['MISMATCH']} "
          f"match_expected_ne_observed={inconsistent} "
          f"sha256={checklist_sha}")
    print(f"headlines: unpaired_solids="
          f"{recount.total_solids - recount.total_paired} "
          f"missing_solid_export_faces={recount.missing_faces}")
    for r in rows:
        if r["result"] != "MATCH":
            print(f"  {r['check_id']} {r['category']}: "
                  f"{r['description']} expected={r['expected']} "
                  f"observed={r['observed']}")
    return 1 if counts["MISMATCH"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
