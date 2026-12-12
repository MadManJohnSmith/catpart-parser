#!/usr/bin/env python3
"""dyn-376: independent recount of dyn-366 (which recounted dyn-356).

Every figure is recomputed from the five committed dyn-144 source CSVs
(wave-6 per-step, wave-6 summary, CATIA STEP oracle summary, oracle join
and dyn-130 paired population). The dyn-366 checks CSV, read from
origin/fleet/dyn-366-dyn356-recount while that PR is unmerged, serves
only as the checklist of (category, description, expected, observed)
rows to join against; no aggregate published by dyn-366, dyn-356 or
dyn-336 feeds any derivation. The four committed dyn-144 tables plus
note are read-only comparison targets, hashed before and after the
audit. CSV-only: no corpus, STEP, CATIA, JSONL or held-out v2 is read.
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
COMMITTED_366 = DATA / "dyn-366-dyn356-recount-checks.csv"
MATERIALISED_366 = Path("/tmp/opencode/dyn376/dyn-366-checks.csv")
DEFAULT_OUT = DATA / "dyn-376-dyn366-recount-checks.csv"
DYN144_TARGETS = [
    DATA / "dyn-144-unpaired-per-step.csv",
    DATA / "dyn-144-oracle-by-type.csv",
    DATA / "dyn-144-unpaired-by-cause.csv",
    DATA / "dyn-144-lever-ranking.csv",
    EVIDENCE / "2026-12-12-dyn-144-tr1700-unpaired.md",
]
DYN144_PER_STEP = DYN144_TARGETS[0]
DYN144_BY_TYPE = DYN144_TARGETS[1]
DYN144_BY_CAUSE = DYN144_TARGETS[2]
DYN144_RANK = DYN144_TARGETS[3]

SURFACES = (
    "PLANE",
    "CYLINDRICAL_SURFACE",
    "CONICAL_SURFACE",
    "SPHERICAL_SURFACE",
    "TOROIDAL_SURFACE",
    "B_SPLINE_SURFACE_WITH_KNOTS",
    "UNKNOWN",
)
ORACLE_FACE_COL = dict(zip(SURFACES, (
    "n_plane", "n_cylindrical", "n_conical", "n_spherical",
    "n_toroidal", "n_bspline", "n_other_surface",
)))
UNMATCHED_FACE_COL = dict(zip(SURFACES, (
    "unmatched_plane", "unmatched_cylindrical", "unmatched_conical",
    "unmatched_spherical", "unmatched_toroidal", "unmatched_bspline",
    "unmatched_other",
)))
MISMATCH_REASONS = (
    "angle_mismatch",
    "offset_or_radius_mismatch",
    "extra_or_missing_face_count",
    "frame_unaligned",
)
FRACTION_COLS = {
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


def load(path):
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), list(reader)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def num(row, column):
    return int(row[column])


def fraction(part, whole):
    return f"{part / whole:.10g}" if whole else "0"


def pct2(part, whole):
    scaled = Decimal(part) * 100 / Decimal(whole)
    return str(scaled.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


class Sources:
    """Loads the five dyn-144 sources once and precomputes tallies."""

    def __init__(self):
        self.target_hashes = [digest(p) for p in DYN144_TARGETS]
        self.step_header, self.steps = load(WAVE6_STEP)
        self.summary_header, self.summary = load(WAVE6_SUMMARY)
        self.oracle_header, self.oracle = load(ORACLE_SUMMARY)
        self.join_header, self.join = load(ORACLE_JOIN)
        self.paired_header, self.paired = load(PAIRED_POP)
        self.step144_header, self.step144 = load(DYN144_PER_STEP)
        self.type144_header, self.type144 = load(DYN144_BY_TYPE)
        self.cause144_header, self.cause144 = load(DYN144_BY_CAUSE)
        self.rank144_header, self.rank144 = load(DYN144_RANK)

        self.tally = {}
        for row in self.summary:
            self.tally[(row["section"], row["key"])] = num(row, "wave6_count")
        self.oracle_rows = {r["step_file"]: r for r in self.oracle}
        self.paired_rows = {r["step_file"]: r for r in self.paired if r["step_file"] != "TOTAL"}
        self.step_names = [r["step_file"] for r in self.steps]

        self.total_solids = sum(num(r, "oracle_solids") for r in self.steps)
        self.total_paired = sum(num(r, "solids_paired") for r in self.steps)
        self.total_faces = sum(num(r, "oracle_faces_total") for r in self.steps)
        self.total_matched = sum(num(r, "faces_matched_halfcyl") for r in self.steps)
        self.missing_faces = self.tally[("unmatched_reason", "missing_solid_export")]
        self.mismatch_faces = sum(
            self.tally[("unmatched_reason", reason)] for reason in MISMATCH_REASONS
        )

        self.rebuilt_step = self._rebuild_step_table()
        self.rebuilt_type = self._rebuild_type_table()
        self.rebuilt_cause = self._rebuild_cause_table()
        self.rebuilt_rank = self._rebuild_rank_table()

    def faces_by_surface_reason(self, surface, reason):
        return self.tally[("unmatched_surface_reason", f"{surface}|{reason}")]

    def mismatch_by_surface(self, surface):
        return sum(self.faces_by_surface_reason(surface, r) for r in MISMATCH_REASONS)

    def _rebuild_step_table(self):
        rows = []
        for r in self.steps:
            faces, matched = num(r, "oracle_faces_total"), num(r, "faces_matched_halfcyl")
            rows.append({
                "step_file": r["step_file"],
                "oracle_solids": num(r, "oracle_solids"),
                "solids_paired": num(r, "solids_paired"),
                "solids_unpaired_missing_export": num(r, "oracle_solids") - num(r, "solids_paired"),
                "oracle_faces": faces,
                "faces_matched_halfcyl": matched,
                "faces_unmatched": faces - matched,
                "unmatched_face_fraction": fraction(faces - matched, faces),
            })
        rows.append({
            "step_file": "TOTAL",
            "oracle_solids": self.total_solids,
            "solids_paired": self.total_paired,
            "solids_unpaired_missing_export": self.total_solids - self.total_paired,
            "oracle_faces": self.total_faces,
            "faces_matched_halfcyl": self.total_matched,
            "faces_unmatched": self.total_faces - self.total_matched,
            "unmatched_face_fraction": fraction(
                self.total_faces - self.total_matched, self.total_faces),
        })
        return rows

    def _rebuild_type_table(self):
        grouped = {}
        for r in self.join:
            key = (r["step_file"], r["ceiling_class"])
            solids, faces = grouped.get(key, (0, 0))
            grouped[key] = (solids + num(r, "n_solids"), faces + num(r, "n_faces"))
        rows = []
        for (step_file, ceiling), (solids, faces) in sorted(grouped.items()):
            oracle = self.oracle_rows[step_file]
            rows.append({
                "step_file": step_file,
                "oracle_type": ceiling,
                "oracle_solids": solids,
                "oracle_faces": faces,
                "share_of_step_solids": fraction(solids, num(oracle, "n_solids")),
                "share_of_step_faces": fraction(faces, num(oracle, "n_faces")),
            })
        return rows

    def _rebuild_cause_table(self):
        rows = [
            {
                "scope": "TOTAL",
                "cause": "missing_solid_export",
                "oracle_solids": self.total_solids - self.total_paired,
                "solid_count_status": "exact_unpaired_oracle_solids",
                "unmatched_faces": self.missing_faces,
                "share_of_oracle_faces": fraction(self.missing_faces, self.total_faces),
                "oracle_faces_represented_after_recovery": self.total_matched + self.missing_faces,
            },
            {
                "scope": "TOTAL",
                "cause": "mismatch",
                "oracle_solids": "",
                "solid_count_status": "not_identifiable_from_committed_csvs",
                "unmatched_faces": self.mismatch_faces,
                "share_of_oracle_faces": fraction(self.mismatch_faces, self.total_faces),
                "oracle_faces_represented_after_recovery": self.total_matched + self.mismatch_faces,
            },
        ]
        for label, reasons in (
            ("missing_solid_export", ("missing_solid_export",)),
            ("mismatch", MISMATCH_REASONS),
        ):
            for surface in SURFACES:
                count = sum(self.faces_by_surface_reason(surface, r) for r in reasons)
                rows.append({
                    "scope": surface,
                    "cause": label,
                    "oracle_solids": "",
                    "solid_count_status": "not_available_by_surface",
                    "unmatched_faces": count,
                    "share_of_oracle_faces": fraction(count, self.total_faces),
                    "oracle_faces_represented_after_recovery": self.total_matched + count,
                })
        return rows

    def _rebuild_rank_table(self):
        candidates = [
            ("missing_solid_export", self.missing_faces),
            ("paired_solid_mismatch", self.mismatch_faces),
        ]
        candidates.sort(key=lambda item: (-item[1], item[0]))
        rows = []
        for position, (lever, count) in enumerate(candidates, start=1):
            remaining = self.total_faces - self.total_matched - count
            reference, limit = LEVER_NOTES[lever]
            rows.append({
                "rank": position,
                "lever": lever,
                "faces_addressable": count,
                "faces_remaining": remaining,
                "oracle_faces_represented_after_recovery": self.total_matched + count,
                "remaining_face_fraction": fraction(remaining, self.total_faces),
                "ticket_cross_reference": reference,
                "attribution_limit": limit,
            })
        return rows

    def rebuilt_row_agrees(self, committed, rebuilt, index):
        if index >= len(committed) or index >= len(rebuilt):
            return False
        for column, wanted in committed[index].items():
            produced = str(rebuilt[index].get(column, ""))
            if column in FRACTION_COLS:
                try:
                    if abs(float(wanted) - float(produced)) > 1e-9 * max(
                            1.0, abs(float(wanted)), abs(float(produced))):
                        return False
                except ValueError:
                    return False
            elif wanted != produced:
                return False
        return True

    def targets_unchanged(self):
        return [digest(p) for p in DYN144_TARGETS] == self.target_hashes


def derive(src):
    """Computes every checklist value from the five source CSVs only."""
    values = {}

    def put(category, description, value):
        values[(category, description)] = str(value)

    step_set = set(src.step_names)
    put("schema", "wave6 per-step rows", len(src.steps))
    put("schema", "wave6 per-step unique step_file", len(step_set))
    put("schema", "oracle summary rows (9 STEPs + TOTAL)", len(src.oracle))
    put("schema", "paired population rows (9 STEPs + TOTAL)", len(src.paired))
    put("schema", "dyn-144 per-step header", src.step144_header)
    put("schema", "dyn-144 type header", src.type144_header)
    put("schema", "dyn-144 cause header", src.cause144_header)
    put("schema", "dyn-144 rank header", src.rank144_header)
    put("schema", "dyn-144 per-step covers source STEPs in order",
        [r["step_file"] for r in src.step144[:-1]] == src.step_names)

    put("population", "oracle solids", src.total_solids)
    put("population", "paired solids", src.total_paired)
    put("population", "unpaired solids (oracle - paired)",
        src.total_solids - src.total_paired)
    put("population", "unpaired solids per-step sum",
        sum(num(r, "oracle_solids") - num(r, "solids_paired") for r in src.steps))
    put("population", "oracle faces", src.total_faces)
    put("population", "matched half-cylinder-equivalent faces", src.total_matched)
    put("population", "unmatched faces", src.total_faces - src.total_matched)

    oracle_total = src.oracle_rows["TOTAL"]
    consistent = all(
        num(src.oracle_rows[r["step_file"]], "n_solids") == num(r, "oracle_solids")
        and num(src.oracle_rows[r["step_file"]], "n_faces") == num(r, "oracle_faces_total")
        and src.paired_rows[r["step_file"]]["oracle_solids"] == r["oracle_solids"]
        and src.paired_rows[r["step_file"]]["solids_paired"] == r["solids_paired"]
        and src.paired_rows[r["step_file"]]["oracle_faces"] == r["oracle_faces_total"]
        and src.paired_rows[r["step_file"]]["matched_halfcyl"] == r["faces_matched_halfcyl"]
        for r in src.steps
    )
    put("cross_source", "oracle TOTAL n_solids == wave6 derived", src.total_solids)
    put("cross_source", "oracle TOTAL n_faces == wave6 derived", src.total_faces)
    put("cross_source", "paired TOTAL oracle solids == wave6 derived", src.total_solids)
    put("cross_source", "paired TOTAL paired solids == wave6 derived", src.total_paired)
    put("cross_source", "paired TOTAL oracle faces == wave6 derived", src.total_faces)
    put("cross_source", "paired TOTAL matched faces == wave6 derived", src.total_matched)
    put("cross_source", "every STEP oracle/paired rows match wave6 per-step", consistent)
    put("cross_source", "oracle TOTAL surface faces sum",
        sum(num(oracle_total, ORACLE_FACE_COL[s]) for s in SURFACES))

    put("wave6_summary", "summary oracle_total", src.tally[("faces", "oracle_total")])
    put("wave6_summary", "summary matched_halfcyl", src.tally[("faces", "matched_halfcyl")])
    put("wave6_summary", "summary unmatched_total", src.tally[("faces", "unmatched_total")])
    put("wave6_summary", "missing_solid_export faces", src.missing_faces)
    put("wave6_summary", "mismatch faces (four reasons)", src.mismatch_faces)
    put("wave6_summary", "missing + mismatch == unmatched_total",
        src.missing_faces + src.mismatch_faces)
    put("wave6_summary", "missing + mismatch + matched == oracle_total",
        src.missing_faces + src.mismatch_faces + src.total_matched)
    put("wave6_summary", "missing share of oracle faces (pct, 2dp)",
        pct2(src.missing_faces, src.total_faces))
    put("wave6_summary", "mismatch share of oracle faces (pct, 2dp)",
        pct2(src.mismatch_faces, src.total_faces))
    put("wave6_summary", "represented after missing recovery",
        src.total_matched + src.missing_faces)
    put("wave6_summary", "represented after mismatch recovery",
        src.total_matched + src.mismatch_faces)
    put("wave6_summary", "missing surface-reason bucket total",
        sum(src.faces_by_surface_reason(s, "missing_solid_export") for s in SURFACES))
    put("wave6_summary", "mismatch surface-reason bucket total",
        sum(src.mismatch_by_surface(s) for s in SURFACES))
    put("wave6_summary", "missing planar faces",
        src.faces_by_surface_reason("PLANE", "missing_solid_export"))
    put("wave6_summary", "missing cylindrical faces",
        src.faces_by_surface_reason("CYLINDRICAL_SURFACE", "missing_solid_export"))
    put("wave6_summary", "mismatch planar faces", src.mismatch_by_surface("PLANE"))
    put("wave6_summary", "mismatch cylindrical faces",
        src.mismatch_by_surface("CYLINDRICAL_SURFACE"))
    put("wave6_summary", "mismatch B-spline faces",
        src.mismatch_by_surface("B_SPLINE_SURFACE_WITH_KNOTS"))
    for reason in MISMATCH_REASONS:
        put("wave6_summary", f"reason {reason} faces",
            sum(src.faces_by_surface_reason(s, reason) for s in SURFACES))

    surfaces_balance = True
    surfaces_within = True
    for r in src.steps:
        cells = [num(r, UNMATCHED_FACE_COL[s]) for s in SURFACES]
        if sum(cells) != num(r, "oracle_faces_total") - num(r, "faces_matched_halfcyl"):
            surfaces_balance = False
        oracle = src.oracle_rows[r["step_file"]]
        for surface, cell in zip(SURFACES, cells):
            if cell > num(oracle, ORACLE_FACE_COL[surface]):
                surfaces_within = False
    put("per_step_surface", "every STEP unmatched surfaces sum to faces-matched",
        surfaces_balance)
    put("per_step_surface", "every STEP unmatched surface <= oracle surface count",
        surfaces_within)
    for surface in SURFACES:
        put("per_step_surface", f"{surface} per-step unmatched sum == summary",
            sum(num(r, UNMATCHED_FACE_COL[surface]) for r in src.steps))
        put("per_step_surface", f"{surface} missing+mismatch == surface total",
            src.faces_by_surface_reason(surface, "missing_solid_export")
            + src.mismatch_by_surface(surface))
    put("per_step_surface", "per-surface matched sum",
        sum(num(src.oracle_rows[r["step_file"]], ORACLE_FACE_COL[s])
            - num(r, UNMATCHED_FACE_COL[s])
            for r in src.steps for s in SURFACES))

    put("join", "join solids grand total", sum(num(r, "n_solids") for r in src.join))
    put("join", "join faces grand total", sum(num(r, "n_faces") for r in src.join))
    put("join", "join covers exactly the nine STEPs",
        {r["step_file"] for r in src.join} == step_set)

    put("dyn144_step", "per-step row count", len(src.step144))
    for i in range(len(src.step144)):
        put("dyn144_step", f"per-step row {i + 1} matches source derivation",
            src.rebuilt_row_agrees(src.step144, src.rebuilt_step, i))
    medio = next(r for r in src.rebuilt_step if r["step_file"] == "MD-Medio-Stern")
    put("note_figure", "MD-Medio-Stern oracle solids", medio["oracle_solids"])
    put("note_figure", "MD-Medio-Stern paired solids", medio["solids_paired"])
    put("note_figure", "MD-Medio-Stern oracle faces", medio["oracle_faces"])
    put("note_figure", "MD-Medio-Stern unmatched faces", medio["faces_unmatched"])

    put("dyn144_cause", "by-cause row count", len(src.cause144))
    for i in range(len(src.cause144)):
        put("dyn144_cause", f"by-cause row {i + 1} matches source derivation",
            src.rebuilt_row_agrees(src.cause144, src.rebuilt_cause, i))
    cause_scopes = {r["scope"] for r in src.cause144}
    put("dyn144_cause", "cause TOTAL scopes",
        sum(1 for r in src.cause144 if r["scope"] == "TOTAL"))
    put("dyn144_cause", "cause scopes are TOTAL plus seven surfaces",
        cause_scopes == {"TOTAL", *SURFACES})

    put("dyn144_rank", "lever row count", len(src.rank144))
    for i in range(len(src.rank144)):
        put("dyn144_rank", f"lever row {i + 1} matches source derivation",
            src.rebuilt_row_agrees(src.rank144, src.rebuilt_rank, i))
    put("dyn144_rank", "lever order", [r["lever"] for r in src.rebuilt_rank])

    put("dyn144_type", "type row count", len(src.type144))
    for i in range(len(src.type144)):
        put("dyn144_type", f"type row {i + 1} matches source derivation",
            src.rebuilt_row_agrees(src.type144, src.rebuilt_type, i))
    type_sums_ok = True
    for step_file in src.step_names:
        solids = sum(r["oracle_solids"] for r in src.rebuilt_type
                     if r["step_file"] == step_file)
        faces = sum(r["oracle_faces"] for r in src.rebuilt_type
                    if r["step_file"] == step_file)
        oracle = src.oracle_rows[step_file]
        if solids != num(oracle, "n_solids") or faces != num(oracle, "n_faces"):
            type_sums_ok = False
    put("dyn144_type", "type solids per STEP sum to oracle solids", type_sums_ok)
    put("dyn144_type", "type faces per STEP sum to oracle faces", type_sums_ok)

    cause_words = ("missing_solid_export", *MISMATCH_REASONS)
    put("grain_limit", "wave6 per-step header has no face-cause column",
        not any(word in column for column in src.step_header for word in cause_words))
    put("grain_limit", "wave6 summary header has no step_file column",
        "step_file" not in src.summary_header)
    put("grain_limit", "wave6 summary has no STEP-named key",
        not any(r["key"] in step_set for r in src.summary))
    put("grain_limit", "paired header has no cause column",
        not any("cause" in column for column in src.paired_header))
    put("grain_limit", "oracle summary header has no cause column",
        not any("cause" in column for column in src.oracle_header))
    put("grain_limit", "join header has no solid-id or cause column",
        not any(column in src.join_header
                for column in ("solid_id", "solid_eid", "solid_name", "cause")))
    put("grain_limit", "dyn-144 cause scopes are not STEPs",
        not (cause_scopes & step_set))

    put("integrity", "dyn-144 artifacts unchanged during audit", src.targets_unchanged())
    return values


def render(rows):
    buffer = io.StringIO()
    writer = csv.DictWriter(
        buffer,
        fieldnames=["check_id", "category", "description", "expected", "observed", "result"],
        lineterminator="\n",
    )
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue()


def main():
    parser = argparse.ArgumentParser(description="dyn-376 recount of dyn-366 (CSV-only)")
    parser.add_argument("--dyn366-csv", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()

    checklist_path = args.dyn366_csv or (
        COMMITTED_366 if COMMITTED_366.exists() else MATERIALISED_366
    )
    src = Sources()
    checklist_sha = digest(checklist_path)
    _, checklist = load(checklist_path)
    fresh_values = derive(src)

    out_rows = []
    for entry in checklist:
        key = (entry["category"], entry["description"])
        if key not in fresh_values:
            raise KeyError(f"unmapped dyn-366 row: {key[0]} / {key[1]}")
        fresh = fresh_values[key]
        verdict = "MATCH" if entry["expected"] == fresh == entry["observed"] else "MISMATCH"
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
        if not args.out.exists() or args.out.read_text(encoding="utf-8") != rendered:
            print(f"dyn-376 checks CSV differs from fresh derivation: {args.out}")
            return 1
    else:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered, encoding="utf-8")

    tally = Counter(r["result"] for r in out_rows)
    prior = Counter(r["result"] for r in checklist)
    ids = [r["check_id"] for r in checklist]
    want_ids = [f"C{i:03d}" for i in range(1, len(checklist) + 1)]
    inconsistent = sum(
        1 for r in checklist if r["result"] == "MATCH" and r["expected"] != r["observed"])
    print(f"checks={len(out_rows)} matches={tally['MATCH']} mismatches={tally['MISMATCH']}")
    print(
        f"dyn366_csv: rows={len(checklist)} unique_ids={len(set(ids))} "
        f"seq_ok={ids == want_ids} MATCH={prior['MATCH']} MISMATCH={prior['MISMATCH']} "
        f"match_expected_ne_observed={inconsistent} sha256={checklist_sha}"
    )
    print(
        f"headlines: unpaired_solids={src.total_solids - src.total_paired} "
        f"missing_solid_export_faces={src.missing_faces}"
    )
    for row in out_rows:
        if row["result"] != "MATCH":
            print(f"  {row['check_id']} {row['category']}: {row['description']} "
                  f"expected={row['expected']} observed={row['observed']}")
    return 1 if tally["MISMATCH"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
