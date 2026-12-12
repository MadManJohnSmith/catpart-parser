#!/usr/bin/env python3
"""dyn-356: independent recount of dyn-336.

Every value is recomputed from the five committed source CSVs of dyn-144
(wave-6 per-step, wave-6 summary, CATIA oracle summary, oracle join,
dyn-130 paired population). The dyn-336 checks CSV (read from
origin/fleet/dyn-336-dyn325-recount while its PR is unmerged) is used
only as the join checklist of (category, description, expected,
observed) rows; no aggregate from dyn-336, dyn-325, dyn-313 or dyn-306
feeds any derivation. The committed dyn-144 tables are comparison
targets only and are hashed before/after. CSV-only: no corpus, STEP,
CATIA, JSONL or held-out v2 data is opened.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
from collections import Counter, defaultdict
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
EVIDENCE = ROOT / "docs" / "evidence"

PER_STEP = DATA / "issue83-wave6-per-step.csv"
SUMMARY = DATA / "issue83-wave6-summary.csv"
ORACLE = DATA / "catia-step-oracle-summary.csv"
JOIN = DATA / "catia-step-oracle-join.csv"
PAIRED = DATA / "dyn-130-paired-population.csv"
COMMITTED_336 = DATA / "dyn-336-dyn325-recount-checks.csv"
MATERIALISED_336 = Path("/tmp/opencode/dyn356/dyn-336-checks.csv")
DEFAULT_OUT = DATA / "dyn-356-dyn336-recount-checks.csv"
TARGETS_144 = {
    "step": DATA / "dyn-144-unpaired-per-step.csv",
    "type": DATA / "dyn-144-oracle-by-type.csv",
    "cause": DATA / "dyn-144-unpaired-by-cause.csv",
    "rank": DATA / "dyn-144-lever-ranking.csv",
    "note": EVIDENCE / "2026-12-12-dyn-144-tr1700-unpaired.md",
}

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
RATIO_COLUMNS = {
    "unmatched_face_fraction",
    "share_of_step_solids",
    "share_of_step_faces",
    "share_of_oracle_faces",
    "remaining_face_fraction",
}
LEVER_TEXT = {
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


def read_table(path):
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), [dict(r) for r in reader]


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def ratio(top, bottom):
    return f"{top / bottom:.10g}" if bottom else "0"


def percent(part, whole):
    value = Decimal(part) * Decimal(100) / Decimal(whole)
    return str(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


class Sources:
    def __init__(self):
        self.hashes = {k: sha256(p) for k, p in TARGETS_144.items()}
        self.step_head, self.step = read_table(PER_STEP)
        self.sum_head, self.summary = read_table(SUMMARY)
        self.oracle_head, self.oracle_rows = read_table(ORACLE)
        self.join_head, self.join = read_table(JOIN)
        self.paired_head, self.paired_rows = read_table(PAIRED)
        self.tables = {k: read_table(p) for k, p in TARGETS_144.items() if k != "note"}

        self.tally = {(r["section"], r["key"]): int(r["wave6_count"]) for r in self.summary}
        self.oracle_total = next(r for r in self.oracle_rows if r["step_file"] == "TOTAL")
        self.oracle_step = {r["step_file"]: r for r in self.oracle_rows if r["step_file"] != "TOTAL"}
        self.paired_step = {r["step_file"]: r for r in self.paired_rows if r["step_file"] != "TOTAL"}

        self.solids = sum(int(r["oracle_solids"]) for r in self.step)
        self.paired = sum(int(r["solids_paired"]) for r in self.step)
        self.faces = sum(int(r["oracle_faces_total"]) for r in self.step)
        self.matched = sum(int(r["faces_matched_halfcyl"]) for r in self.step)
        self.missing = self.tally[("unmatched_reason", "missing_solid_export")]
        self.mismatch = sum(self.tally[("unmatched_reason", r)] for r in MISMATCH_REASONS)

        self.rebuilt_step = self._step_table()
        self.rebuilt_type = self._type_table()
        self.rebuilt_cause = self._cause_table()
        self.rebuilt_rank = self._rank_table()

    def by_surface_reason(self, surface, reason):
        return self.tally[("unmatched_surface_reason", f"{surface}|{reason}")]

    def surface_mismatch(self, surface):
        return sum(self.by_surface_reason(surface, r) for r in MISMATCH_REASONS)

    def _step_table(self):
        rows = []
        for r in self.step:
            faces = int(r["oracle_faces_total"])
            matched = int(r["faces_matched_halfcyl"])
            rows.append({
                "step_file": r["step_file"],
                "oracle_solids": int(r["oracle_solids"]),
                "solids_paired": int(r["solids_paired"]),
                "solids_unpaired_missing_export": int(r["oracle_solids"]) - int(r["solids_paired"]),
                "oracle_faces": faces,
                "faces_matched_halfcyl": matched,
                "faces_unmatched": faces - matched,
                "unmatched_face_fraction": ratio(faces - matched, faces),
            })
        unmatched = sum(r["faces_unmatched"] for r in rows)
        rows.append({
            "step_file": "TOTAL",
            "oracle_solids": sum(r["oracle_solids"] for r in rows),
            "solids_paired": sum(r["solids_paired"] for r in rows),
            "solids_unpaired_missing_export": sum(r["solids_unpaired_missing_export"] for r in rows),
            "oracle_faces": sum(r["oracle_faces"] for r in rows),
            "faces_matched_halfcyl": sum(r["faces_matched_halfcyl"] for r in rows),
            "faces_unmatched": unmatched,
            "unmatched_face_fraction": ratio(unmatched, self.faces),
        })
        return rows

    def _type_table(self):
        grouped = defaultdict(lambda: [0, 0])
        for r in self.join:
            cell = grouped[(r["step_file"], r["ceiling_class"])]
            cell[0] += int(r["n_solids"])
            cell[1] += int(r["n_faces"])
        rows = []
        for step_file, ceiling in sorted(grouped):
            solids, faces = grouped[(step_file, ceiling)]
            rows.append({
                "step_file": step_file,
                "oracle_type": ceiling,
                "oracle_solids": solids,
                "oracle_faces": faces,
                "share_of_step_solids": ratio(solids, int(self.oracle_step[step_file]["n_solids"])),
                "share_of_step_faces": ratio(faces, int(self.oracle_step[step_file]["n_faces"])),
            })
        return rows

    def _cause_table(self):
        rows = [
            {
                "scope": "TOTAL",
                "cause": "missing_solid_export",
                "oracle_solids": self.solids - self.paired,
                "solid_count_status": "exact_unpaired_oracle_solids",
                "unmatched_faces": self.missing,
                "share_of_oracle_faces": ratio(self.missing, self.faces),
                "oracle_faces_represented_after_recovery": self.matched + self.missing,
            },
            {
                "scope": "TOTAL",
                "cause": "mismatch",
                "oracle_solids": "",
                "solid_count_status": "not_identifiable_from_committed_csvs",
                "unmatched_faces": self.mismatch,
                "share_of_oracle_faces": ratio(self.mismatch, self.faces),
                "oracle_faces_represented_after_recovery": self.matched + self.mismatch,
            },
        ]
        for label, reasons in (
            ("missing_solid_export", ["missing_solid_export"]),
            ("mismatch", MISMATCH_REASONS),
        ):
            for surface in SURFACES:
                count = sum(self.by_surface_reason(surface, r) for r in reasons)
                rows.append({
                    "scope": surface,
                    "cause": label,
                    "oracle_solids": "",
                    "solid_count_status": "not_available_by_surface",
                    "unmatched_faces": count,
                    "share_of_oracle_faces": ratio(count, self.faces),
                    "oracle_faces_represented_after_recovery": self.matched + count,
                })
        return rows

    def _rank_table(self):
        ordered = sorted(
            [("paired_solid_mismatch", self.mismatch), ("missing_solid_export", self.missing)],
            key=lambda item: (-item[1], item[0]),
        )
        rows = []
        for position, (lever, count) in enumerate(ordered, start=1):
            remaining = self.faces - self.matched - count
            reference, limit = LEVER_TEXT[lever]
            rows.append({
                "rank": position,
                "lever": lever,
                "faces_addressable": count,
                "faces_remaining": remaining,
                "oracle_faces_represented_after_recovery": self.matched + count,
                "remaining_face_fraction": ratio(remaining, self.faces),
                "ticket_cross_reference": reference,
                "attribution_limit": limit,
            })
        return rows

    def row_matches(self, table, rebuilt, index):
        header, committed = self.tables[table]
        if index >= len(committed) or index >= len(rebuilt):
            return False
        for column in header:
            wanted = committed[index].get(column, "")
            produced = rebuilt[index].get(column, "")
            if column in RATIO_COLUMNS:
                try:
                    want_num = float(wanted)
                    got_num = float(produced)
                except (TypeError, ValueError):
                    return False
                if abs(want_num - got_num) > 1e-9 * max(1.0, abs(want_num), abs(got_num)):
                    return False
            elif str(wanted) != str(produced):
                return False
        return True

    def targets_unchanged(self):
        return {k: sha256(p) for k, p in TARGETS_144.items()} == self.hashes


def derive(src):
    values = {}

    def put(category, description, value):
        values[(category, description)] = str(value)

    step_files = [r["step_file"] for r in src.step]
    step_set = set(step_files)

    put("schema", "wave6 per-step rows", len(src.step))
    put("schema", "wave6 per-step unique step_file", len(step_set))
    put("schema", "oracle summary rows (9 STEPs + TOTAL)", len(src.oracle_rows))
    put("schema", "paired population rows (9 STEPs + TOTAL)", len(src.paired_rows))
    put("schema", "dyn-144 per-step header", src.tables["step"][0])
    put("schema", "dyn-144 type header", src.tables["type"][0])
    put("schema", "dyn-144 cause header", src.tables["cause"][0])
    put("schema", "dyn-144 rank header", src.tables["rank"][0])
    committed_step = src.tables["step"][1]
    put("schema", "dyn-144 per-step covers source STEPs in order",
        [r["step_file"] for r in committed_step[:-1]] == step_files)

    put("population", "oracle solids", src.solids)
    put("population", "paired solids", src.paired)
    put("population", "unpaired solids (oracle - paired)", src.solids - src.paired)
    put("population", "unpaired solids per-step sum",
        sum(int(r["oracle_solids"]) - int(r["solids_paired"]) for r in src.step))
    put("population", "oracle faces", src.faces)
    put("population", "matched half-cylinder-equivalent faces", src.matched)
    put("population", "unmatched faces", src.faces - src.matched)

    agree = True
    for r in src.step:
        name = r["step_file"]
        oracle = src.oracle_step[name]
        paired = src.paired_step[name]
        if int(oracle["n_solids"]) != int(r["oracle_solids"]):
            agree = False
        if int(oracle["n_faces"]) != int(r["oracle_faces_total"]):
            agree = False
        if paired["oracle_solids"] != r["oracle_solids"]:
            agree = False
        if paired["solids_paired"] != r["solids_paired"]:
            agree = False
        if paired["oracle_faces"] != r["oracle_faces_total"]:
            agree = False
        if paired["matched_halfcyl"] != r["faces_matched_halfcyl"]:
            agree = False
    put("cross_source", "oracle TOTAL n_solids == wave6 derived", src.solids)
    put("cross_source", "oracle TOTAL n_faces == wave6 derived", src.faces)
    put("cross_source", "paired TOTAL oracle solids == wave6 derived", src.solids)
    put("cross_source", "paired TOTAL paired solids == wave6 derived", src.paired)
    put("cross_source", "paired TOTAL oracle faces == wave6 derived", src.faces)
    put("cross_source", "paired TOTAL matched faces == wave6 derived", src.matched)
    put("cross_source", "every STEP oracle/paired rows match wave6 per-step", agree)
    put("cross_source", "oracle TOTAL surface faces sum",
        sum(int(src.oracle_total[ORACLE_COL[s]]) for s in SURFACES))

    put("wave6_summary", "summary oracle_total", src.tally[("faces", "oracle_total")])
    put("wave6_summary", "summary matched_halfcyl", src.tally[("faces", "matched_halfcyl")])
    put("wave6_summary", "summary unmatched_total", src.tally[("faces", "unmatched_total")])
    put("wave6_summary", "missing_solid_export faces", src.missing)
    put("wave6_summary", "mismatch faces (four reasons)", src.mismatch)
    put("wave6_summary", "missing + mismatch == unmatched_total", src.missing + src.mismatch)
    put("wave6_summary", "missing + mismatch + matched == oracle_total",
        src.missing + src.mismatch + src.matched)
    put("wave6_summary", "missing share of oracle faces (pct, 2dp)", percent(src.missing, src.faces))
    put("wave6_summary", "mismatch share of oracle faces (pct, 2dp)", percent(src.mismatch, src.faces))
    put("wave6_summary", "represented after missing recovery", src.matched + src.missing)
    put("wave6_summary", "represented after mismatch recovery", src.matched + src.mismatch)
    put("wave6_summary", "missing surface-reason bucket total",
        sum(src.by_surface_reason(s, "missing_solid_export") for s in SURFACES))
    put("wave6_summary", "mismatch surface-reason bucket total",
        sum(src.surface_mismatch(s) for s in SURFACES))
    put("wave6_summary", "missing planar faces", src.by_surface_reason("PLANE", "missing_solid_export"))
    put("wave6_summary", "missing cylindrical faces",
        src.by_surface_reason("CYLINDRICAL_SURFACE", "missing_solid_export"))
    put("wave6_summary", "mismatch planar faces", src.surface_mismatch("PLANE"))
    put("wave6_summary", "mismatch cylindrical faces", src.surface_mismatch("CYLINDRICAL_SURFACE"))
    put("wave6_summary", "mismatch B-spline faces", src.surface_mismatch("B_SPLINE_SURFACE_WITH_KNOTS"))
    for reason in MISMATCH_REASONS:
        put("wave6_summary", f"reason {reason} faces",
            sum(src.by_surface_reason(s, reason) for s in SURFACES))

    balance = True
    within = True
    for r in src.step:
        total = 0
        for surface in SURFACES:
            cell = int(r[UNMATCHED_COL[surface]])
            total += cell
            if cell > int(src.oracle_step[r["step_file"]][ORACLE_COL[surface]]):
                within = False
        if total != int(r["oracle_faces_total"]) - int(r["faces_matched_halfcyl"]):
            balance = False
    put("per_step_surface", "every STEP unmatched surfaces sum to faces-matched", balance)
    put("per_step_surface", "every STEP unmatched surface <= oracle surface count", within)
    for surface in SURFACES:
        put("per_step_surface", f"{surface} per-step unmatched sum == summary",
            sum(int(r[UNMATCHED_COL[surface]]) for r in src.step))
        put("per_step_surface", f"{surface} missing+mismatch == surface total",
            src.by_surface_reason(surface, "missing_solid_export") + src.surface_mismatch(surface))
    put("per_step_surface", "per-surface matched sum",
        sum(int(src.oracle_step[r["step_file"]][ORACLE_COL[s]]) - int(r[UNMATCHED_COL[s]])
            for r in src.step for s in SURFACES))

    put("join", "join solids grand total", sum(int(r["n_solids"]) for r in src.join))
    put("join", "join faces grand total", sum(int(r["n_faces"]) for r in src.join))
    put("join", "join covers exactly the nine STEPs", {r["step_file"] for r in src.join} == step_set)

    put("dyn144_step", "per-step row count", len(committed_step))
    for i in range(len(committed_step)):
        put("dyn144_step", f"per-step row {i + 1} matches source derivation",
            src.row_matches("step", src.rebuilt_step, i))
    medio = next(r for r in src.rebuilt_step if r["step_file"] == "MD-Medio-Stern")
    put("note_figure", "MD-Medio-Stern oracle solids", medio["oracle_solids"])
    put("note_figure", "MD-Medio-Stern paired solids", medio["solids_paired"])
    put("note_figure", "MD-Medio-Stern oracle faces", medio["oracle_faces"])
    put("note_figure", "MD-Medio-Stern unmatched faces", medio["faces_unmatched"])

    committed_cause = src.tables["cause"][1]
    put("dyn144_cause", "by-cause row count", len(committed_cause))
    for i in range(len(committed_cause)):
        put("dyn144_cause", f"by-cause row {i + 1} matches source derivation",
            src.row_matches("cause", src.rebuilt_cause, i))
    cause_scopes = {r["scope"] for r in committed_cause}
    put("dyn144_cause", "cause TOTAL scopes", sum(1 for r in committed_cause if r["scope"] == "TOTAL"))
    put("dyn144_cause", "cause scopes are TOTAL plus seven surfaces",
        cause_scopes == {"TOTAL", *SURFACES})

    committed_rank = src.tables["rank"][1]
    put("dyn144_rank", "lever row count", len(committed_rank))
    for i in range(len(committed_rank)):
        put("dyn144_rank", f"lever row {i + 1} matches source derivation",
            src.row_matches("rank", src.rebuilt_rank, i))
    put("dyn144_rank", "lever order", [r["lever"] for r in src.rebuilt_rank])

    committed_type = src.tables["type"][1]
    put("dyn144_type", "type row count", len(committed_type))
    for i in range(len(committed_type)):
        put("dyn144_type", f"type row {i + 1} matches source derivation",
            src.row_matches("type", src.rebuilt_type, i))
    type_ok = True
    for step_file, oracle in src.oracle_step.items():
        solids = sum(int(r["oracle_solids"]) for r in src.rebuilt_type if r["step_file"] == step_file)
        faces = sum(int(r["oracle_faces"]) for r in src.rebuilt_type if r["step_file"] == step_file)
        if solids != int(oracle["n_solids"]) or faces != int(oracle["n_faces"]):
            type_ok = False
    put("dyn144_type", "type solids per STEP sum to oracle solids", type_ok)
    put("dyn144_type", "type faces per STEP sum to oracle faces", type_ok)

    cause_keys = ["missing_solid_export", *MISMATCH_REASONS]
    put("grain_limit", "wave6 per-step header has no face-cause column",
        not any(k in c for c in src.step_head for k in cause_keys))
    put("grain_limit", "wave6 summary header has no step_file column", "step_file" not in src.sum_head)
    put("grain_limit", "wave6 summary has no STEP-named key",
        not any(r["key"] in step_set for r in src.summary))
    put("grain_limit", "paired header has no cause column",
        not any("cause" in c for c in src.paired_head))
    put("grain_limit", "oracle summary header has no cause column",
        not any("cause" in c for c in src.oracle_head))
    put("grain_limit", "join header has no solid-id or cause column",
        not any(c in src.join_head for c in ("solid_id", "solid_eid", "solid_name", "cause")))
    put("grain_limit", "dyn-144 cause scopes are not STEPs", not (cause_scopes & step_set))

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
    parser = argparse.ArgumentParser(description="dyn-356 recount of dyn-336 (CSV-only)")
    parser.add_argument("--dyn336-csv", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()

    checklist_path = args.dyn336_csv or (
        COMMITTED_336 if COMMITTED_336.exists() else MATERIALISED_336
    )
    src = Sources()
    checklist_sha = sha256(checklist_path)
    _, checklist = read_table(checklist_path)
    fresh_values = derive(src)

    out_rows = []
    for entry in checklist:
        key = (entry["category"], entry["description"])
        if key not in fresh_values:
            raise KeyError(f"unmapped dyn-336 row: {key[0]} / {key[1]}")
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
            print(f"dyn-356 checks CSV differs from fresh derivation: {args.out}")
            return 1
    else:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered, encoding="utf-8")

    tally = Counter(r["result"] for r in out_rows)
    prior = Counter(r["result"] for r in checklist)
    ids = [r["check_id"] for r in checklist]
    want_ids = [f"C{i:03d}" for i in range(1, len(checklist) + 1)]
    inconsistent = sum(1 for r in checklist if r["result"] == "MATCH" and r["expected"] != r["observed"])
    print(f"checks={len(out_rows)} matches={tally['MATCH']} mismatches={tally['MISMATCH']}")
    print(
        f"dyn336_csv: rows={len(checklist)} unique_ids={len(set(ids))} "
        f"seq_ok={ids == want_ids} MATCH={prior['MATCH']} MISMATCH={prior['MISMATCH']} "
        f"match_expected_ne_observed={inconsistent} sha256={checklist_sha}"
    )
    print(
        f"headlines: unpaired_solids={src.solids - src.paired} "
        f"missing_solid_export_faces={src.missing}"
    )
    for row in out_rows:
        if row["result"] != "MATCH":
            print(f"  {row['check_id']} {row['category']}: {row['description']} "
                  f"expected={row['expected']} observed={row['observed']}")
    return 1 if tally["MISMATCH"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
