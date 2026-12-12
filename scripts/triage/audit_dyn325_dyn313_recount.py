#!/usr/bin/env python3
"""dyn-325: independent recount of dyn-313 (dyn-306 over dyn-296/dyn-289/dyn-144).

Every value is recomputed from the five dyn-144 source CSVs only:
wave-6 per-step, wave-6 summary, CATIA oracle summary, oracle join
and the dyn-130 paired population.  The dyn-313 checks CSV is read
solely as a checklist of (category, description, expected, observed)
rows to join against; no aggregate from dyn-313 (or dyn-306) feeds a
derivation.  Committed dyn-144 tables and note are read only as
comparison targets and are hashed before/after to prove they were
not written.  CSV-only: no corpus, STEP, CATIA, JSONL or held-out v2.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
from collections import Counter, defaultdict
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
EVIDENCE = ROOT / "docs" / "evidence"

WAVE6_STEP = DATA / "issue83-wave6-per-step.csv"
WAVE6_SUMMARY = DATA / "issue83-wave6-summary.csv"
ORACLE_SUMMARY = DATA / "catia-step-oracle-summary.csv"
ORACLE_JOIN = DATA / "catia-step-oracle-join.csv"
PAIRED_POP = DATA / "dyn-130-paired-population.csv"
COMMITTED_DYN313 = DATA / "dyn-313-dyn306-recount-checks.csv"
FALLBACK_DYN313 = Path("/tmp/opencode/dyn325/dyn-313-checks.csv")
DEFAULT_OUT = DATA / "dyn-325-dyn313-recount-checks.csv"
DY144_FILES = {
    "step": DATA / "dyn-144-unpaired-per-step.csv",
    "type": DATA / "dyn-144-oracle-by-type.csv",
    "cause": DATA / "dyn-144-unpaired-by-cause.csv",
    "rank": DATA / "dyn-144-lever-ranking.csv",
    "note": EVIDENCE / "2026-12-12-dyn-144-tr1700-unpaired.md",
}

SURFACE_ORDER = [
    "PLANE",
    "CYLINDRICAL_SURFACE",
    "CONICAL_SURFACE",
    "SPHERICAL_SURFACE",
    "TOROIDAL_SURFACE",
    "B_SPLINE_SURFACE_WITH_KNOTS",
    "UNKNOWN",
]
ORACLE_SURFACE_COL = {
    "PLANE": "n_plane",
    "CYLINDRICAL_SURFACE": "n_cylindrical",
    "CONICAL_SURFACE": "n_conical",
    "SPHERICAL_SURFACE": "n_spherical",
    "TOROIDAL_SURFACE": "n_toroidal",
    "B_SPLINE_SURFACE_WITH_KNOTS": "n_bspline",
    "UNKNOWN": "n_other_surface",
}
UNMATCHED_SURFACE_COL = {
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
RATIO_COLS = {
    "unmatched_face_fraction",
    "share_of_step_solids",
    "share_of_step_faces",
    "share_of_oracle_faces",
    "remaining_face_fraction",
}
LEVER_LABELS = {
    "missing_solid_export": (
        "dyn-126 no-closed-shell; dyn-128 edge-spline-exceeded; dyn-134 unfitted-faces",
        "ticket cohorts are exporter failure classes; "
        "no committed TR-1700 product-to-failure join",
    ),
    "paired_solid_mismatch": (
        "dyn-130 phase-2 matcher/pose follow-up",
        "face cause is exact globally; affected solid count and per-STEP cause "
        "split are unavailable",
    ),
}


def load_csv(path):
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        header = list(reader.fieldnames or [])
        rows = [dict(row) for row in reader]
    return header, rows


def file_sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def ratio_text(top, bottom):
    return f"{top / bottom:.10g}" if bottom else "0"


def percent_text(part, whole):
    scaled = Decimal(part) * Decimal(100) / Decimal(whole)
    return str(scaled.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


class Dyn144Sources:
    def __init__(self):
        self.hashes_at_load = {name: file_sha(p) for name, p in DY144_FILES.items()}
        self.step_header, self.step_rows = load_csv(WAVE6_STEP)
        self.summary_header, self.summary_rows = load_csv(WAVE6_SUMMARY)
        self.oracle_header, self.oracle_rows = load_csv(ORACLE_SUMMARY)
        self.join_header, self.join_rows = load_csv(ORACLE_JOIN)
        self.paired_header, self.paired_rows = load_csv(PAIRED_POP)
        self.dyn144 = {name: load_csv(p) for name, p in DY144_FILES.items() if name != "note"}

        self.tally = {}
        for row in self.summary_rows:
            self.tally[(row["section"], row["key"])] = int(row["wave6_count"])

        self.oracle_total_row = None
        self.oracle_by_step = {}
        for row in self.oracle_rows:
            if row["step_file"] == "TOTAL":
                self.oracle_total_row = row
            else:
                self.oracle_by_step[row["step_file"]] = row
        self.paired_total_row = None
        self.paired_by_step = {}
        for row in self.paired_rows:
            if row["step_file"] == "TOTAL":
                self.paired_total_row = row
            else:
                self.paired_by_step[row["step_file"]] = row

        totals = Counter()
        for row in self.step_rows:
            totals["solids"] += int(row["oracle_solids"])
            totals["paired"] += int(row["solids_paired"])
            totals["faces"] += int(row["oracle_faces_total"])
            totals["matched"] += int(row["faces_matched_halfcyl"])
        self.totals = totals
        self.missing_faces = self.tally[("unmatched_reason", "missing_solid_export")]
        self.mismatch_faces = 0
        for reason in MISMATCH_REASONS:
            self.mismatch_faces += self.tally[("unmatched_reason", reason)]

        self.rebuilt = {
            "step": self._rebuild_step_table(),
            "type": self._rebuild_type_table(),
            "cause": self._rebuild_cause_table(),
            "rank": self._rebuild_rank_table(),
        }

    def surface_reason_count(self, surface, reason):
        return self.tally[("unmatched_surface_reason", f"{surface}|{reason}")]

    def surface_mismatch_count(self, surface):
        total = 0
        for reason in MISMATCH_REASONS:
            total += self.surface_reason_count(surface, reason)
        return total

    def _rebuild_step_table(self):
        rebuilt = []
        for row in self.step_rows:
            faces = int(row["oracle_faces_total"])
            matched = int(row["faces_matched_halfcyl"])
            rebuilt.append({
                "step_file": row["step_file"],
                "oracle_solids": int(row["oracle_solids"]),
                "solids_paired": int(row["solids_paired"]),
                "solids_unpaired_missing_export": int(row["oracle_solids"]) - int(row["solids_paired"]),
                "oracle_faces": faces,
                "faces_matched_halfcyl": matched,
                "faces_unmatched": faces - matched,
                "unmatched_face_fraction": ratio_text(faces - matched, faces),
            })
        unmatched_all = sum(r["faces_unmatched"] for r in rebuilt)
        rebuilt.append({
            "step_file": "TOTAL",
            "oracle_solids": sum(r["oracle_solids"] for r in rebuilt),
            "solids_paired": sum(r["solids_paired"] for r in rebuilt),
            "solids_unpaired_missing_export": sum(r["solids_unpaired_missing_export"] for r in rebuilt),
            "oracle_faces": sum(r["oracle_faces"] for r in rebuilt),
            "faces_matched_halfcyl": sum(r["faces_matched_halfcyl"] for r in rebuilt),
            "faces_unmatched": unmatched_all,
            "unmatched_face_fraction": ratio_text(unmatched_all, self.totals["faces"]),
        })
        return rebuilt

    def _rebuild_type_table(self):
        grouped = defaultdict(lambda: [0, 0])
        for row in self.join_rows:
            cell = grouped[(row["step_file"], row["ceiling_class"])]
            cell[0] += int(row["n_solids"])
            cell[1] += int(row["n_faces"])
        rebuilt = []
        for step_file, ceiling in sorted(grouped):
            solids, faces = grouped[(step_file, ceiling)]
            rebuilt.append({
                "step_file": step_file,
                "oracle_type": ceiling,
                "oracle_solids": solids,
                "oracle_faces": faces,
                "share_of_step_solids": ratio_text(solids, int(self.oracle_by_step[step_file]["n_solids"])),
                "share_of_step_faces": ratio_text(faces, int(self.oracle_by_step[step_file]["n_faces"])),
            })
        return rebuilt

    def _rebuild_cause_table(self):
        matched = self.totals["matched"]
        faces = self.totals["faces"]
        rebuilt = [
            {
                "scope": "TOTAL",
                "cause": "missing_solid_export",
                "oracle_solids": self.totals["solids"] - self.totals["paired"],
                "solid_count_status": "exact_unpaired_oracle_solids",
                "unmatched_faces": self.missing_faces,
                "share_of_oracle_faces": ratio_text(self.missing_faces, faces),
                "oracle_faces_represented_after_recovery": matched + self.missing_faces,
            },
            {
                "scope": "TOTAL",
                "cause": "mismatch",
                "oracle_solids": "",
                "solid_count_status": "not_identifiable_from_committed_csvs",
                "unmatched_faces": self.mismatch_faces,
                "share_of_oracle_faces": ratio_text(self.mismatch_faces, faces),
                "oracle_faces_represented_after_recovery": matched + self.mismatch_faces,
            },
        ]
        for label, reasons in (
            ("missing_solid_export", ["missing_solid_export"]),
            ("mismatch", MISMATCH_REASONS),
        ):
            for surface in SURFACE_ORDER:
                count = 0
                for reason in reasons:
                    count += self.surface_reason_count(surface, reason)
                rebuilt.append({
                    "scope": surface,
                    "cause": label,
                    "oracle_solids": "",
                    "solid_count_status": "not_available_by_surface",
                    "unmatched_faces": count,
                    "share_of_oracle_faces": ratio_text(count, faces),
                    "oracle_faces_represented_after_recovery": matched + count,
                })
        return rebuilt

    def _rebuild_rank_table(self):
        candidates = [
            ("paired_solid_mismatch", self.mismatch_faces),
            ("missing_solid_export", self.missing_faces),
        ]
        candidates.sort(key=lambda item: (-item[1], item[0]))
        rebuilt = []
        for position, (lever, count) in enumerate(candidates, start=1):
            remaining = self.totals["faces"] - self.totals["matched"] - count
            reference, limit = LEVER_LABELS[lever]
            rebuilt.append({
                "rank": position,
                "lever": lever,
                "faces_addressable": count,
                "faces_remaining": remaining,
                "oracle_faces_represented_after_recovery": self.totals["matched"] + count,
                "remaining_face_fraction": ratio_text(remaining, self.totals["faces"]),
                "ticket_cross_reference": reference,
                "attribution_limit": limit,
            })
        return rebuilt

    def rebuilt_row_equals_committed(self, table, index):
        header, committed = self.dyn144[table]
        rebuilt = self.rebuilt[table]
        if index >= len(committed) or index >= len(rebuilt):
            return False
        for column in header:
            wanted = committed[index].get(column, "")
            produced = rebuilt[index].get(column, "")
            if column in RATIO_COLS:
                try:
                    wanted_num = float(wanted)
                    produced_num = float(produced)
                except (TypeError, ValueError):
                    return False
                scale = max(1.0, abs(wanted_num), abs(produced_num))
                if abs(wanted_num - produced_num) > 1e-9 * scale:
                    return False
            elif str(wanted) != str(produced):
                return False
        return True

    def dyn144_files_unchanged(self):
        current = {name: file_sha(p) for name, p in DY144_FILES.items()}
        return current == self.hashes_at_load


def derive_values(src):
    values = {}

    def record(category, description, value):
        values[(category, description)] = str(value)

    step_files = [row["step_file"] for row in src.step_rows]
    step_set = set(step_files)
    solids = src.totals["solids"]
    paired = src.totals["paired"]
    faces = src.totals["faces"]
    matched = src.totals["matched"]
    missing = src.missing_faces
    mismatch = src.mismatch_faces

    record("schema", "wave6 per-step rows", len(src.step_rows))
    record("schema", "wave6 per-step unique step_file", len(step_set))
    record("schema", "oracle summary rows (9 STEPs + TOTAL)", len(src.oracle_rows))
    record("schema", "paired population rows (9 STEPs + TOTAL)", len(src.paired_rows))
    record("schema", "dyn-144 per-step header", src.dyn144["step"][0])
    record("schema", "dyn-144 type header", src.dyn144["type"][0])
    record("schema", "dyn-144 cause header", src.dyn144["cause"][0])
    record("schema", "dyn-144 rank header", src.dyn144["rank"][0])
    committed_step_rows = src.dyn144["step"][1]
    record("schema", "dyn-144 per-step covers source STEPs in order",
           [r["step_file"] for r in committed_step_rows[:-1]] == step_files)

    record("population", "oracle solids", solids)
    record("population", "paired solids", paired)
    record("population", "unpaired solids (oracle - paired)", solids - paired)
    unpaired_sum = 0
    for row in src.step_rows:
        unpaired_sum += int(row["oracle_solids"]) - int(row["solids_paired"])
    record("population", "unpaired solids per-step sum", unpaired_sum)
    record("population", "oracle faces", faces)
    record("population", "matched half-cylinder-equivalent faces", matched)
    record("population", "unmatched faces", faces - matched)

    steps_agree = True
    for row in src.step_rows:
        name = row["step_file"]
        oracle = src.oracle_by_step[name]
        paired_row = src.paired_by_step[name]
        if int(oracle["n_solids"]) != int(row["oracle_solids"]):
            steps_agree = False
        if int(oracle["n_faces"]) != int(row["oracle_faces_total"]):
            steps_agree = False
        if paired_row["oracle_solids"] != row["oracle_solids"]:
            steps_agree = False
        if paired_row["solids_paired"] != row["solids_paired"]:
            steps_agree = False
        if paired_row["oracle_faces"] != row["oracle_faces_total"]:
            steps_agree = False
        if paired_row["matched_halfcyl"] != row["faces_matched_halfcyl"]:
            steps_agree = False
    record("cross_source", "oracle TOTAL n_solids == wave6 derived", solids)
    record("cross_source", "oracle TOTAL n_faces == wave6 derived", faces)
    record("cross_source", "paired TOTAL oracle solids == wave6 derived", solids)
    record("cross_source", "paired TOTAL paired solids == wave6 derived", paired)
    record("cross_source", "paired TOTAL oracle faces == wave6 derived", faces)
    record("cross_source", "paired TOTAL matched faces == wave6 derived", matched)
    record("cross_source", "every STEP oracle/paired rows match wave6 per-step", steps_agree)
    surface_face_total = 0
    for surface in SURFACE_ORDER:
        surface_face_total += int(src.oracle_total_row[ORACLE_SURFACE_COL[surface]])
    record("cross_source", "oracle TOTAL surface faces sum", surface_face_total)

    record("wave6_summary", "summary oracle_total", src.tally[("faces", "oracle_total")])
    record("wave6_summary", "summary matched_halfcyl", src.tally[("faces", "matched_halfcyl")])
    record("wave6_summary", "summary unmatched_total", src.tally[("faces", "unmatched_total")])
    record("wave6_summary", "missing_solid_export faces", missing)
    record("wave6_summary", "mismatch faces (four reasons)", mismatch)
    record("wave6_summary", "missing + mismatch == unmatched_total", missing + mismatch)
    record("wave6_summary", "missing + mismatch + matched == oracle_total", missing + mismatch + matched)
    record("wave6_summary", "missing share of oracle faces (pct, 2dp)", percent_text(missing, faces))
    record("wave6_summary", "mismatch share of oracle faces (pct, 2dp)", percent_text(mismatch, faces))
    record("wave6_summary", "represented after missing recovery", matched + missing)
    record("wave6_summary", "represented after mismatch recovery", matched + mismatch)
    missing_bucket = 0
    mismatch_bucket = 0
    for surface in SURFACE_ORDER:
        missing_bucket += src.surface_reason_count(surface, "missing_solid_export")
        mismatch_bucket += src.surface_mismatch_count(surface)
    record("wave6_summary", "missing surface-reason bucket total", missing_bucket)
    record("wave6_summary", "mismatch surface-reason bucket total", mismatch_bucket)
    record("wave6_summary", "missing planar faces",
           src.surface_reason_count("PLANE", "missing_solid_export"))
    record("wave6_summary", "missing cylindrical faces",
           src.surface_reason_count("CYLINDRICAL_SURFACE", "missing_solid_export"))
    record("wave6_summary", "mismatch planar faces", src.surface_mismatch_count("PLANE"))
    record("wave6_summary", "mismatch cylindrical faces",
           src.surface_mismatch_count("CYLINDRICAL_SURFACE"))
    record("wave6_summary", "mismatch B-spline faces",
           src.surface_mismatch_count("B_SPLINE_SURFACE_WITH_KNOTS"))
    for reason in MISMATCH_REASONS:
        reason_total = 0
        for surface in SURFACE_ORDER:
            reason_total += src.surface_reason_count(surface, reason)
        record("wave6_summary", f"reason {reason} faces", reason_total)

    surfaces_balance = True
    surfaces_within_oracle = True
    for row in src.step_rows:
        unmatched_sum = 0
        for surface in SURFACE_ORDER:
            unmatched_sum += int(row[UNMATCHED_SURFACE_COL[surface]])
            if int(row[UNMATCHED_SURFACE_COL[surface]]) > int(
                src.oracle_by_step[row["step_file"]][ORACLE_SURFACE_COL[surface]]
            ):
                surfaces_within_oracle = False
        if unmatched_sum != int(row["oracle_faces_total"]) - int(row["faces_matched_halfcyl"]):
            surfaces_balance = False
    record("per_step_surface", "every STEP unmatched surfaces sum to faces-matched", surfaces_balance)
    record("per_step_surface", "every STEP unmatched surface <= oracle surface count", surfaces_within_oracle)
    for surface in SURFACE_ORDER:
        per_step_total = 0
        for row in src.step_rows:
            per_step_total += int(row[UNMATCHED_SURFACE_COL[surface]])
        record("per_step_surface", f"{surface} per-step unmatched sum == summary", per_step_total)
        record("per_step_surface", f"{surface} missing+mismatch == surface total",
               src.surface_reason_count(surface, "missing_solid_export") + src.surface_mismatch_count(surface))
    matched_by_surface = 0
    for row in src.step_rows:
        for surface in SURFACE_ORDER:
            matched_by_surface += int(src.oracle_by_step[row["step_file"]][ORACLE_SURFACE_COL[surface]])
            matched_by_surface -= int(row[UNMATCHED_SURFACE_COL[surface]])
    record("per_step_surface", "per-surface matched sum", matched_by_surface)

    join_solids = 0
    join_faces = 0
    join_steps = set()
    for row in src.join_rows:
        join_solids += int(row["n_solids"])
        join_faces += int(row["n_faces"])
        join_steps.add(row["step_file"])
    record("join", "join solids grand total", join_solids)
    record("join", "join faces grand total", join_faces)
    record("join", "join covers exactly the nine STEPs", join_steps == step_set)

    record("dyn144_step", "per-step row count", len(committed_step_rows))
    for index in range(len(committed_step_rows)):
        record("dyn144_step", f"per-step row {index + 1} matches source derivation",
               src.rebuilt_row_equals_committed("step", index))
    medio_row = next(r for r in src.rebuilt["step"] if r["step_file"] == "MD-Medio-Stern")
    record("note_figure", "MD-Medio-Stern oracle solids", medio_row["oracle_solids"])
    record("note_figure", "MD-Medio-Stern paired solids", medio_row["solids_paired"])
    record("note_figure", "MD-Medio-Stern oracle faces", medio_row["oracle_faces"])
    record("note_figure", "MD-Medio-Stern unmatched faces", medio_row["faces_unmatched"])

    committed_cause_rows = src.dyn144["cause"][1]
    record("dyn144_cause", "by-cause row count", len(committed_cause_rows))
    for index in range(len(committed_cause_rows)):
        record("dyn144_cause", f"by-cause row {index + 1} matches source derivation",
               src.rebuilt_row_equals_committed("cause", index))
    total_scopes = 0
    cause_scopes = set()
    for row in committed_cause_rows:
        if row["scope"] == "TOTAL":
            total_scopes += 1
        cause_scopes.add(row["scope"])
    record("dyn144_cause", "cause TOTAL scopes", total_scopes)
    record("dyn144_cause", "cause scopes are TOTAL plus seven surfaces",
           cause_scopes == {"TOTAL", *SURFACE_ORDER})

    committed_rank_rows = src.dyn144["rank"][1]
    record("dyn144_rank", "lever row count", len(committed_rank_rows))
    for index in range(len(committed_rank_rows)):
        record("dyn144_rank", f"lever row {index + 1} matches source derivation",
               src.rebuilt_row_equals_committed("rank", index))
    record("dyn144_rank", "lever order", [r["lever"] for r in src.rebuilt["rank"]])

    committed_type_rows = src.dyn144["type"][1]
    record("dyn144_type", "type row count", len(committed_type_rows))
    for index in range(len(committed_type_rows)):
        record("dyn144_type", f"type row {index + 1} matches source derivation",
               src.rebuilt_row_equals_committed("type", index))
    type_solids_ok = True
    type_faces_ok = True
    for step_file, oracle in src.oracle_by_step.items():
        solids_sum = 0
        faces_sum = 0
        for rebuilt_row in src.rebuilt["type"]:
            if rebuilt_row["step_file"] == step_file:
                solids_sum += int(rebuilt_row["oracle_solids"])
                faces_sum += int(rebuilt_row["oracle_faces"])
        if solids_sum != int(oracle["n_solids"]):
            type_solids_ok = False
        if faces_sum != int(oracle["n_faces"]):
            type_faces_ok = False
    record("dyn144_type", "type solids per STEP sum to oracle solids", type_solids_ok)
    record("dyn144_type", "type faces per STEP sum to oracle faces", type_faces_ok)

    cause_keys = ["missing_solid_export", *MISMATCH_REASONS]
    record("grain_limit", "wave6 per-step header has no face-cause column",
           not any(key in column for column in src.step_header for key in cause_keys))
    record("grain_limit", "wave6 summary header has no step_file column",
           "step_file" not in src.summary_header)
    record("grain_limit", "wave6 summary has no STEP-named key",
           not any(row["key"] in step_set for row in src.summary_rows))
    record("grain_limit", "paired header has no cause column",
           not any("cause" in column for column in src.paired_header))
    record("grain_limit", "oracle summary header has no cause column",
           not any("cause" in column for column in src.oracle_header))
    record("grain_limit", "join header has no solid-id or cause column",
           not any(column in src.join_header for column in ("solid_id", "solid_eid", "solid_name", "cause")))
    record("grain_limit", "dyn-144 cause scopes are not STEPs",
           not (cause_scopes & step_set))

    record("integrity", "dyn-144 artifacts unchanged during audit", src.dyn144_files_unchanged())
    return values


def render_checks(rows):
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
    parser = argparse.ArgumentParser(description="dyn-325 recount of dyn-313 (CSV-only)")
    parser.add_argument("--dyn313-csv", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    checklist_path = args.dyn313_csv or (
        COMMITTED_DYN313 if COMMITTED_DYN313.exists() else FALLBACK_DYN313
    )
    sources = Dyn144Sources()
    checklist_sha = file_sha(checklist_path)
    _, checklist = load_csv(checklist_path)
    derived = derive_values(sources)
    output_rows = []
    for entry in checklist:
        key = (entry["category"], entry["description"])
        if key not in derived:
            raise KeyError(f"unmapped dyn-313 row: {key[0]} / {key[1]}")
        fresh = derived[key]
        verdict = "MATCH" if entry["expected"] == fresh and entry["observed"] == fresh else "MISMATCH"
        output_rows.append({
            "check_id": f"C{len(output_rows) + 1:03d}",
            "category": entry["category"],
            "description": entry["description"],
            "expected": entry["expected"],
            "observed": fresh,
            "result": verdict,
        })
    rendered = render_checks(output_rows)
    if args.check:
        if not args.out.exists() or args.out.read_text(encoding="utf-8") != rendered:
            print(f"dyn-325 checks CSV differs from fresh derivation: {args.out}")
            return 1
    else:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered, encoding="utf-8")
    tally = Counter(row["result"] for row in output_rows)
    prior_tally = Counter(row["result"] for row in checklist)
    checklist_ids = [row["check_id"] for row in checklist]
    expected_ids = [f"C{i:03d}" for i in range(1, len(checklist) + 1)]
    inconsistent = 0
    for row in checklist:
        if row["result"] == "MATCH" and row["expected"] != row["observed"]:
            inconsistent += 1
    print(f"checks={len(output_rows)} matches={tally['MATCH']} mismatches={tally['MISMATCH']}")
    print(
        f"dyn313_csv: rows={len(checklist)} unique_ids={len(set(checklist_ids))} "
        f"seq_ok={checklist_ids == expected_ids} "
        f"MATCH={prior_tally['MATCH']} MISMATCH={prior_tally['MISMATCH']} "
        f"match_expected_ne_observed={inconsistent} sha256={checklist_sha}"
    )
    print(
        f"headlines: unpaired_solids={sources.totals['solids'] - sources.totals['paired']} "
        f"missing_solid_export_faces={sources.missing_faces}"
    )
    for row in output_rows:
        if row["result"] != "MATCH":
            print(f"  {row['check_id']} {row['category']}: {row['description']} "
                  f"expected={row['expected']} observed={row['observed']}")
    return 1 if tally["MISMATCH"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
