#!/usr/bin/env python3
"""dyn-313: independent recount of dyn-306 (dyn-296 over dyn-289/dyn-144).

Each value dyn-306 published is recomputed here solely from the five
dyn-144 source CSVs (wave-6 per-step, wave-6 summary, CATIA oracle
summary, oracle join, dyn-130 paired population). The dyn-306 checks
CSV (materialized from origin/fleet/dyn-306-dyn296-recount, since its
PR is not merged) is used only as a checklist of (category,
description, expected, observed) rows to join against; no aggregate
from dyn-306's script, note, or CSV feeds any derivation. Committed
dyn-144 tables are read only as comparison targets for rebuilt-row
checks. CSV-only and light: no corpus, STEP, CATIA, JSONL, or
held-out v2 data is opened, and no dyn-306/dyn-296/dyn-144 artifact
is written.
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
EVIDENCE = ROOT / "docs" / "evidence"
DATA = EVIDENCE / "data"

PER_STEP = DATA / "issue83-wave6-per-step.csv"
SUMMARY = DATA / "issue83-wave6-summary.csv"
ORACLE_SUMMARY = DATA / "catia-step-oracle-summary.csv"
ORACLE_JOIN = DATA / "catia-step-oracle-join.csv"
PAIRED_POP = DATA / "dyn-130-paired-population.csv"
DY144_TABLES = {
    "step": DATA / "dyn-144-unpaired-per-step.csv",
    "type": DATA / "dyn-144-oracle-by-type.csv",
    "cause": DATA / "dyn-144-unpaired-by-cause.csv",
    "rank": DATA / "dyn-144-lever-ranking.csv",
}
DY144_NOTE = EVIDENCE / "2026-12-12-dyn-144-tr1700-unpaired.md"
COMMITTED_DYN306 = DATA / "dyn-306-dyn296-recount-checks.csv"
FALLBACK_DYN306 = Path("/tmp/opencode/dyn313/dyn-306-checks.csv")
DEFAULT_OUT = DATA / "dyn-313-dyn306-recount-checks.csv"

SURFACES = (
    "PLANE",
    "CYLINDRICAL_SURFACE",
    "CONICAL_SURFACE",
    "SPHERICAL_SURFACE",
    "TOROIDAL_SURFACE",
    "B_SPLINE_SURFACE_WITH_KNOTS",
    "UNKNOWN",
)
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
MISMATCH_REASONS = (
    "angle_mismatch",
    "offset_or_radius_mismatch",
    "extra_or_missing_face_count",
    "frame_unaligned",
)
FLOAT_COLS = {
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
    with path.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        return list(reader.fieldnames or []), [dict(r) for r in reader]


def sha_of(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def frac_text(num, den):
    return f"{num / den:.10g}" if den else "0"


def pct_text(part, whole):
    return str(
        (Decimal(part) * Decimal(100) / Decimal(whole)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
    )


class Sources:
    def __init__(self):
        self.dyn144_hash_before = {k: sha_of(p) for k, p in DY144_TABLES.items()}
        self.dyn144_hash_before["note"] = sha_of(DY144_NOTE)
        self.step_head, self.step_rows = read_table(PER_STEP)
        self.sum_head, self.sum_rows = read_table(SUMMARY)
        self.ora_head, self.ora_rows = read_table(ORACLE_SUMMARY)
        self.join_head, self.join_rows = read_table(ORACLE_JOIN)
        self.pair_head, self.pair_rows = read_table(PAIRED_POP)
        self.tables = {name: read_table(p) for name, p in DY144_TABLES.items()}
        self.counts = {
            (r["section"], r["key"]): int(r["wave6_count"]) for r in self.sum_rows
        }
        self.oracle_total = next(r for r in self.ora_rows if r["step_file"] == "TOTAL")
        self.oracle_by_step = {
            r["step_file"]: r for r in self.ora_rows if r["step_file"] != "TOTAL"
        }
        self.paired_total = next(r for r in self.pair_rows if r["step_file"] == "TOTAL")
        self.paired_by_step = {
            r["step_file"]: r for r in self.pair_rows if r["step_file"] != "TOTAL"
        }
        self.solids = sum(int(r["oracle_solids"]) for r in self.step_rows)
        self.paired = sum(int(r["solids_paired"]) for r in self.step_rows)
        self.faces = sum(int(r["oracle_faces_total"]) for r in self.step_rows)
        self.matched = sum(int(r["faces_matched_halfcyl"]) for r in self.step_rows)
        self.missing = self.counts[("unmatched_reason", "missing_solid_export")]
        self.mismatch = sum(
            self.counts[("unmatched_reason", x)] for x in MISMATCH_REASONS
        )
        self.rebuilt_step = self._step_table()
        self.rebuilt_type = self._type_table()
        self.rebuilt_cause = self._cause_table()
        self.rebuilt_rank = self._rank_table()

    def surf_reason(self, surface, reason):
        return self.counts[("unmatched_surface_reason", f"{surface}|{reason}")]

    def surf_mismatch(self, surface):
        return sum(self.surf_reason(surface, x) for x in MISMATCH_REASONS)

    def _step_table(self):
        rows = []
        for r in self.step_rows:
            faces = int(r["oracle_faces_total"])
            matched = int(r["faces_matched_halfcyl"])
            rows.append(
                {
                    "step_file": r["step_file"],
                    "oracle_solids": int(r["oracle_solids"]),
                    "solids_paired": int(r["solids_paired"]),
                    "solids_unpaired_missing_export": int(r["oracle_solids"])
                    - int(r["solids_paired"]),
                    "oracle_faces": faces,
                    "faces_matched_halfcyl": matched,
                    "faces_unmatched": faces - matched,
                    "unmatched_face_fraction": frac_text(faces - matched, faces),
                }
            )
        total_unmatched = sum(x["faces_unmatched"] for x in rows)
        rows.append(
            {
                "step_file": "TOTAL",
                "oracle_solids": sum(x["oracle_solids"] for x in rows),
                "solids_paired": sum(x["solids_paired"] for x in rows),
                "solids_unpaired_missing_export": sum(
                    x["solids_unpaired_missing_export"] for x in rows
                ),
                "oracle_faces": sum(x["oracle_faces"] for x in rows),
                "faces_matched_halfcyl": sum(x["faces_matched_halfcyl"] for x in rows),
                "faces_unmatched": total_unmatched,
                "unmatched_face_fraction": frac_text(total_unmatched, self.faces),
            }
        )
        return rows

    def _type_table(self):
        grouped = defaultdict(lambda: [0, 0])
        for r in self.join_rows:
            slot = grouped[(r["step_file"], r["ceiling_class"])]
            slot[0] += int(r["n_solids"])
            slot[1] += int(r["n_faces"])
        rows = []
        for step, ceiling in sorted(grouped):
            solids, faces = grouped[(step, ceiling)]
            rows.append(
                {
                    "step_file": step,
                    "oracle_type": ceiling,
                    "oracle_solids": solids,
                    "oracle_faces": faces,
                    "share_of_step_solids": frac_text(
                        solids, int(self.oracle_by_step[step]["n_solids"])
                    ),
                    "share_of_step_faces": frac_text(
                        faces, int(self.oracle_by_step[step]["n_faces"])
                    ),
                }
            )
        return rows

    def _cause_table(self):
        rows = [
            {
                "scope": "TOTAL",
                "cause": "missing_solid_export",
                "oracle_solids": self.solids - self.paired,
                "solid_count_status": "exact_unpaired_oracle_solids",
                "unmatched_faces": self.missing,
                "share_of_oracle_faces": frac_text(self.missing, self.faces),
                "oracle_faces_represented_after_recovery": self.matched + self.missing,
            },
            {
                "scope": "TOTAL",
                "cause": "mismatch",
                "oracle_solids": "",
                "solid_count_status": "not_identifiable_from_committed_csvs",
                "unmatched_faces": self.mismatch,
                "share_of_oracle_faces": frac_text(self.mismatch, self.faces),
                "oracle_faces_represented_after_recovery": self.matched + self.mismatch,
            },
        ]
        for label, reasons in (
            ("missing_solid_export", ("missing_solid_export",)),
            ("mismatch", MISMATCH_REASONS),
        ):
            for surface in SURFACES:
                count = sum(self.surf_reason(surface, x) for x in reasons)
                rows.append(
                    {
                        "scope": surface,
                        "cause": label,
                        "oracle_solids": "",
                        "solid_count_status": "not_available_by_surface",
                        "unmatched_faces": count,
                        "share_of_oracle_faces": frac_text(count, self.faces),
                        "oracle_faces_represented_after_recovery": self.matched + count,
                    }
                )
        return rows

    def _rank_table(self):
        ordered = sorted(
            (
                ("missing_solid_export", self.missing),
                ("paired_solid_mismatch", self.mismatch),
            ),
            key=lambda kv: (-kv[1], kv[0]),
        )
        rows = []
        for pos, (lever, count) in enumerate(ordered, start=1):
            remaining = self.faces - self.matched - count
            tickets, limit = LEVER_TEXT[lever]
            rows.append(
                {
                    "rank": pos,
                    "lever": lever,
                    "faces_addressable": count,
                    "faces_remaining": remaining,
                    "oracle_faces_represented_after_recovery": self.matched + count,
                    "remaining_face_fraction": frac_text(remaining, self.faces),
                    "ticket_cross_reference": tickets,
                    "attribution_limit": limit,
                }
            )
        return rows

    def row_matches(self, table, index):
        header, committed = self.tables[table]
        rebuilt = {
            "step": self.rebuilt_step,
            "type": self.rebuilt_type,
            "cause": self.rebuilt_cause,
            "rank": self.rebuilt_rank,
        }[table]
        if index >= len(committed) or index >= len(rebuilt):
            return False
        for col in header:
            want = committed[index].get(col, "")
            got = rebuilt[index].get(col, "")
            if col in FLOAT_COLS:
                try:
                    if abs(float(want) - float(got)) > 1e-9 * max(
                        1.0, abs(float(want)), abs(float(got))
                    ):
                        return False
                except (TypeError, ValueError):
                    return False
            elif str(want) != str(got):
                return False
        return True

    def dyn144_unchanged(self):
        now = {k: sha_of(p) for k, p in DY144_TABLES.items()}
        now["note"] = sha_of(DY144_NOTE)
        return now == self.dyn144_hash_before


def build_derived(src):
    vals = {}
    step_names = [r["step_file"] for r in src.step_rows]
    medio = next(r for r in src.rebuilt_step if r["step_file"] == "MD-Medio-Stern")
    _, committed_step = src.tables["step"]
    _, committed_cause = src.tables["cause"]

    def put(category, description, value):
        vals[(category, description)] = str(value)

    put("schema", "wave6 per-step rows", len(src.step_rows))
    put("schema", "wave6 per-step unique step_file", len(set(step_names)))
    put("schema", "oracle summary rows (9 STEPs + TOTAL)", len(src.ora_rows))
    put("schema", "paired population rows (9 STEPs + TOTAL)", len(src.pair_rows))
    for key, label in (
        ("step", "dyn-144 per-step header"),
        ("type", "dyn-144 type header"),
        ("cause", "dyn-144 cause header"),
        ("rank", "dyn-144 rank header"),
    ):
        put("schema", label, src.tables[key][0])
    put(
        "schema",
        "dyn-144 per-step covers source STEPs in order",
        [r["step_file"] for r in committed_step[:-1]] == step_names,
    )

    put("population", "oracle solids", src.solids)
    put("population", "paired solids", src.paired)
    put("population", "unpaired solids (oracle - paired)", src.solids - src.paired)
    put(
        "population",
        "unpaired solids per-step sum",
        sum(int(r["oracle_solids"]) - int(r["solids_paired"]) for r in src.step_rows),
    )
    put("population", "oracle faces", src.faces)
    put("population", "matched half-cylinder-equivalent faces", src.matched)
    put("population", "unmatched faces", src.faces - src.matched)

    every_step = all(
        int(src.oracle_by_step[r["step_file"]]["n_solids"]) == int(r["oracle_solids"])
        and int(src.oracle_by_step[r["step_file"]]["n_faces"])
        == int(r["oracle_faces_total"])
        and src.paired_by_step[r["step_file"]]["oracle_solids"] == r["oracle_solids"]
        and src.paired_by_step[r["step_file"]]["solids_paired"] == r["solids_paired"]
        and src.paired_by_step[r["step_file"]]["oracle_faces"]
        == r["oracle_faces_total"]
        and src.paired_by_step[r["step_file"]]["matched_halfcyl"]
        == r["faces_matched_halfcyl"]
        for r in src.step_rows
    )
    put("cross_source", "oracle TOTAL n_solids == wave6 derived", src.solids)
    put("cross_source", "oracle TOTAL n_faces == wave6 derived", src.faces)
    put("cross_source", "paired TOTAL oracle solids == wave6 derived", src.solids)
    put("cross_source", "paired TOTAL paired solids == wave6 derived", src.paired)
    put("cross_source", "paired TOTAL oracle faces == wave6 derived", src.faces)
    put("cross_source", "paired TOTAL matched faces == wave6 derived", src.matched)
    put("cross_source", "every STEP oracle/paired rows match wave6 per-step", every_step)
    put(
        "cross_source",
        "oracle TOTAL surface faces sum",
        sum(int(src.oracle_total[ORACLE_COL[s]]) for s in SURFACES),
    )

    put("wave6_summary", "summary oracle_total", src.counts[("faces", "oracle_total")])
    put(
        "wave6_summary",
        "summary matched_halfcyl",
        src.counts[("faces", "matched_halfcyl")],
    )
    put(
        "wave6_summary",
        "summary unmatched_total",
        src.counts[("faces", "unmatched_total")],
    )
    put("wave6_summary", "missing_solid_export faces", src.missing)
    put("wave6_summary", "mismatch faces (four reasons)", src.mismatch)
    put(
        "wave6_summary",
        "missing + mismatch == unmatched_total",
        src.missing + src.mismatch,
    )
    put(
        "wave6_summary",
        "missing + mismatch + matched == oracle_total",
        src.missing + src.mismatch + src.matched,
    )
    put(
        "wave6_summary",
        "missing share of oracle faces (pct, 2dp)",
        pct_text(src.missing, src.faces),
    )
    put(
        "wave6_summary",
        "mismatch share of oracle faces (pct, 2dp)",
        pct_text(src.mismatch, src.faces),
    )
    put("wave6_summary", "represented after missing recovery", src.matched + src.missing)
    put(
        "wave6_summary",
        "represented after mismatch recovery",
        src.matched + src.mismatch,
    )
    put(
        "wave6_summary",
        "missing surface-reason bucket total",
        sum(src.surf_reason(s, "missing_solid_export") for s in SURFACES),
    )
    put(
        "wave6_summary",
        "mismatch surface-reason bucket total",
        sum(src.surf_mismatch(s) for s in SURFACES),
    )
    put(
        "wave6_summary",
        "missing planar faces",
        src.surf_reason("PLANE", "missing_solid_export"),
    )
    put(
        "wave6_summary",
        "missing cylindrical faces",
        src.surf_reason("CYLINDRICAL_SURFACE", "missing_solid_export"),
    )
    put("wave6_summary", "mismatch planar faces", src.surf_mismatch("PLANE"))
    put(
        "wave6_summary",
        "mismatch cylindrical faces",
        src.surf_mismatch("CYLINDRICAL_SURFACE"),
    )
    put(
        "wave6_summary",
        "mismatch B-spline faces",
        src.surf_mismatch("B_SPLINE_SURFACE_WITH_KNOTS"),
    )
    for reason in MISMATCH_REASONS:
        put(
            "wave6_summary",
            f"reason {reason} faces",
            sum(src.surf_reason(s, reason) for s in SURFACES),
        )

    put(
        "per_step_surface",
        "every STEP unmatched surfaces sum to faces-matched",
        all(
            sum(int(r[UNMATCHED_COL[s]]) for s in SURFACES)
            == int(r["oracle_faces_total"]) - int(r["faces_matched_halfcyl"])
            for r in src.step_rows
        ),
    )
    put(
        "per_step_surface",
        "every STEP unmatched surface <= oracle surface count",
        all(
            int(r[UNMATCHED_COL[s]])
            <= int(src.oracle_by_step[r["step_file"]][ORACLE_COL[s]])
            for r in src.step_rows
            for s in SURFACES
        ),
    )
    for surface in SURFACES:
        put(
            "per_step_surface",
            f"{surface} per-step unmatched sum == summary",
            sum(int(r[UNMATCHED_COL[surface]]) for r in src.step_rows),
        )
        put(
            "per_step_surface",
            f"{surface} missing+mismatch == surface total",
            src.surf_reason(surface, "missing_solid_export")
            + src.surf_mismatch(surface),
        )
    put(
        "per_step_surface",
        "per-surface matched sum",
        sum(
            int(src.oracle_by_step[r["step_file"]][ORACLE_COL[s]])
            - int(r[UNMATCHED_COL[s]])
            for r in src.step_rows
            for s in SURFACES
        ),
    )

    put("join", "join solids grand total", sum(int(r["n_solids"]) for r in src.join_rows))
    put("join", "join faces grand total", sum(int(r["n_faces"]) for r in src.join_rows))
    put(
        "join",
        "join covers exactly the nine STEPs",
        {r["step_file"] for r in src.join_rows} == set(step_names),
    )

    put("dyn144_step", "per-step row count", len(committed_step))
    for i in range(1, len(committed_step) + 1):
        put(
            "dyn144_step",
            f"per-step row {i} matches source derivation",
            src.row_matches("step", i - 1),
        )

    put("note_figure", "MD-Medio-Stern oracle solids", medio["oracle_solids"])
    put("note_figure", "MD-Medio-Stern paired solids", medio["solids_paired"])
    put("note_figure", "MD-Medio-Stern oracle faces", medio["oracle_faces"])
    put("note_figure", "MD-Medio-Stern unmatched faces", medio["faces_unmatched"])

    put("dyn144_cause", "by-cause row count", len(committed_cause))
    for i in range(1, len(committed_cause) + 1):
        put(
            "dyn144_cause",
            f"by-cause row {i} matches source derivation",
            src.row_matches("cause", i - 1),
        )
    put(
        "dyn144_cause",
        "cause TOTAL scopes",
        sum(1 for r in committed_cause if r["scope"] == "TOTAL"),
    )
    put(
        "dyn144_cause",
        "cause scopes are TOTAL plus seven surfaces",
        {r["scope"] for r in committed_cause} == {"TOTAL", *SURFACES},
    )

    put("dyn144_rank", "lever row count", len(src.tables["rank"][1]))
    for i in range(1, len(src.tables["rank"][1]) + 1):
        put(
            "dyn144_rank",
            f"lever row {i} matches source derivation",
            src.row_matches("rank", i - 1),
        )
    put("dyn144_rank", "lever order", [r["lever"] for r in src.rebuilt_rank])

    put("dyn144_type", "type row count", len(src.tables["type"][1]))
    for i in range(1, len(src.tables["type"][1]) + 1):
        put(
            "dyn144_type",
            f"type row {i} matches source derivation",
            src.row_matches("type", i - 1),
        )
    put(
        "dyn144_type",
        "type solids per STEP sum to oracle solids",
        all(
            sum(int(r["oracle_solids"]) for r in src.rebuilt_type if r["step_file"] == s)
            == int(src.oracle_by_step[s]["n_solids"])
            for s in src.oracle_by_step
        ),
    )
    put(
        "dyn144_type",
        "type faces per STEP sum to oracle faces",
        all(
            sum(int(r["oracle_faces"]) for r in src.rebuilt_type if r["step_file"] == s)
            == int(src.oracle_by_step[s]["n_faces"])
            for s in src.oracle_by_step
        ),
    )

    cause_keys = ["missing_solid_export", *MISMATCH_REASONS]
    put(
        "grain_limit",
        "wave6 per-step header has no face-cause column",
        not any(k in col for col in src.step_head for k in cause_keys),
    )
    put(
        "grain_limit",
        "wave6 summary header has no step_file column",
        "step_file" not in src.sum_head,
    )
    put(
        "grain_limit",
        "wave6 summary has no STEP-named key",
        not any(r["key"] in set(step_names) for r in src.sum_rows),
    )
    put(
        "grain_limit",
        "paired header has no cause column",
        not any("cause" in col for col in src.pair_head),
    )
    put(
        "grain_limit",
        "oracle summary header has no cause column",
        not any("cause" in col for col in src.ora_head),
    )
    put(
        "grain_limit",
        "join header has no solid-id or cause column",
        not any(
            col in src.join_head for col in ("solid_id", "solid_eid", "solid_name", "cause")
        ),
    )
    put(
        "grain_limit",
        "dyn-144 cause scopes are not STEPs",
        not ({r["scope"] for r in src.tables["cause"][1]} & set(step_names)),
    )

    put("integrity", "dyn-144 artifacts unchanged during audit", src.dyn144_unchanged())
    return vals


def render_csv(rows):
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
    parser = argparse.ArgumentParser(description="dyn-313 recount of dyn-306 (CSV-only)")
    parser.add_argument("--dyn306-csv", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    source_csv = args.dyn306_csv or (
        COMMITTED_DYN306 if COMMITTED_DYN306.exists() else FALLBACK_DYN306
    )
    src = Sources()
    source_sha = sha_of(source_csv)
    _, checklist = read_table(source_csv)
    derived = build_derived(src)
    rebuilt = []
    for entry in checklist:
        key = (entry["category"], entry["description"])
        if key not in derived:
            raise KeyError(f"unmapped dyn-306 row: {key[0]} / {key[1]}")
        mine = derived[key]
        verdict = (
            "MATCH"
            if entry["expected"] == mine and entry["observed"] == mine
            else "MISMATCH"
        )
        rebuilt.append(
            {
                "check_id": f"C{len(rebuilt) + 1:03d}",
                "category": entry["category"],
                "description": entry["description"],
                "expected": entry["expected"],
                "observed": mine,
                "result": verdict,
            }
        )
    text = render_csv(rebuilt)
    if args.check:
        if not args.out.exists() or args.out.read_text(encoding="utf-8") != text:
            print(f"dyn-313 checks CSV differs from fresh derivation: {args.out}")
            return 1
    else:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    tally = Counter(r["result"] for r in rebuilt)
    ids = [r["check_id"] for r in checklist]
    prior = Counter(r["result"] for r in checklist)
    inconsistent = sum(
        1 for r in checklist if r["result"] == "MATCH" and r["expected"] != r["observed"]
    )
    print(f"checks={len(rebuilt)} matches={tally['MATCH']} mismatches={tally['MISMATCH']}")
    print(
        f"dyn306_csv: rows={len(checklist)} unique_ids={len(set(ids))} "
        f"seq_ok={ids == [f'C{i:03d}' for i in range(1, len(checklist) + 1)]} "
        f"MATCH={prior['MATCH']} MISMATCH={prior['MISMATCH']} "
        f"match_expected_ne_observed={inconsistent} sha256={source_sha}"
    )
    print(
        f"headlines: unpaired_solids={src.solids - src.paired} "
        f"missing_solid_export_faces={src.missing}"
    )
    for row in rebuilt:
        if row["result"] != "MATCH":
            print(
                f"  {row['check_id']} {row['category']}: {row['description']} "
                f"expected={row['expected']} observed={row['observed']}"
            )
    return 1 if tally["MISMATCH"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
