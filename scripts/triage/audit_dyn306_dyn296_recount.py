#!/usr/bin/env python3
"""dyn-306: independent recount of dyn-296's recount of dyn-289/dyn-144.

Every value dyn-296 published is recomputed here from the five dyn-144
source CSVs only (wave-6 per-step, wave-6 summary, CATIA oracle summary,
oracle join, dyn-130 paired population). Nothing is taken from dyn-296's
script, note, or checks CSV as a derivation input: the dyn-296 CSV
(materialized from origin/fleet/dyn-296-dyn289-recount, since its PR is
not merged) supplies only the checklist of (category, description,
expected) triples to join against. The committed dyn-144 tables are
read solely as the comparison target for the rebuilt-row checks.
CSV-only, local and light: no corpus, STEP, CATIA, JSONL, or held-out
v2 data is opened, and no dyn-296, dyn-289, or dyn-144 artifact is
written.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import re
from collections import Counter, defaultdict
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "docs" / "evidence"
DATA = EVIDENCE / "data"

WAVE6_STEP = DATA / "issue83-wave6-per-step.csv"
WAVE6_SUMMARY = DATA / "issue83-wave6-summary.csv"
ORACLE_SUMMARY = DATA / "catia-step-oracle-summary.csv"
ORACLE_JOIN = DATA / "catia-step-oracle-join.csv"
PAIRED_POP = DATA / "dyn-130-paired-population.csv"
COMMITTED = {
    "step": DATA / "dyn-144-unpaired-per-step.csv",
    "type": DATA / "dyn-144-oracle-by-type.csv",
    "cause": DATA / "dyn-144-unpaired-by-cause.csv",
    "rank": DATA / "dyn-144-lever-ranking.csv",
    "note": EVIDENCE / "2026-12-12-dyn-144-tr1700-unpaired.md",
}
COMMITTED_DYN296 = DATA / "dyn-296-dyn289-recount-checks.csv"
DEFAULT_OUT = DATA / "dyn-306-dyn296-recount-checks.csv"
FALLBACK_DYN296 = Path("/tmp/opencode/dyn306/dyn-296-checks.csv")

SURFACES = [
    "PLANE",
    "CYLINDRICAL_SURFACE",
    "CONICAL_SURFACE",
    "SPHERICAL_SURFACE",
    "TOROIDAL_SURFACE",
    "B_SPLINE_SURFACE_WITH_KNOTS",
    "UNKNOWN",
]
ORACLE_COUNT_COL = {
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
FLOAT_COLS = {
    "unmatched_face_fraction",
    "share_of_step_solids",
    "share_of_step_faces",
    "share_of_oracle_faces",
    "remaining_face_fraction",
}
LEVER_META = {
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


def load_table(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        return list(reader.fieldnames or []), [dict(r) for r in reader]


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def ratio_text(num: int, den: int) -> str:
    return f"{num / den:.10g}" if den else "0"


def percent_text(part: int, whole: int) -> str:
    scaled = (Decimal(part) * Decimal(100) / Decimal(whole)).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    return str(scaled)


class Sources:
    def __init__(self) -> None:
        self.dyn144_hashes_before = {k: digest(p) for k, p in COMMITTED.items()}
        self.step_head, self.step_rows = load_table(WAVE6_STEP)
        self.sum_head, self.sum_rows = load_table(WAVE6_SUMMARY)
        self.ora_head, self.ora_rows = load_table(ORACLE_SUMMARY)
        self.join_head, self.join_rows = load_table(ORACLE_JOIN)
        self.pair_head, self.pair_rows = load_table(PAIRED_POP)
        self.tables: dict[str, tuple[list[str], list[dict[str, str]]]] = {
            name: load_table(path) for name, path in COMMITTED.items() if name != "note"
        }
        self.summary_counts = {
            (r["section"], r["key"]): int(r["wave6_count"]) for r in self.sum_rows
        }
        self.oracle_total_row = next(r for r in self.ora_rows if r["step_file"] == "TOTAL")
        self.oracle_by_step = {
            r["step_file"]: r for r in self.ora_rows if r["step_file"] != "TOTAL"
        }
        self.paired_total_row = next(r for r in self.pair_rows if r["step_file"] == "TOTAL")
        self.paired_by_step = {
            r["step_file"]: r for r in self.pair_rows if r["step_file"] != "TOTAL"
        }
        self.total_solids = sum(int(r["oracle_solids"]) for r in self.step_rows)
        self.total_paired = sum(int(r["solids_paired"]) for r in self.step_rows)
        self.total_faces = sum(int(r["oracle_faces_total"]) for r in self.step_rows)
        self.total_matched = sum(int(r["faces_matched_halfcyl"]) for r in self.step_rows)
        self.missing_faces = self.summary_counts[("unmatched_reason", "missing_solid_export")]
        self.mismatch_faces = sum(
            self.summary_counts[("unmatched_reason", reason)] for reason in MISMATCH_REASONS
        )
        self.rebuilt_step = self._build_step_table()
        self.rebuilt_type = self._build_type_table()
        self.rebuilt_cause = self._build_cause_table()
        self.rebuilt_rank = self._build_rank_table()

    def by_surface_reason(self, surface: str, reason: str) -> int:
        return self.summary_counts[("unmatched_surface_reason", f"{surface}|{reason}")]

    def mismatch_on_surface(self, surface: str) -> int:
        return sum(self.by_surface_reason(surface, r) for r in MISMATCH_REASONS)

    def _build_step_table(self) -> list[dict[str, object]]:
        built: list[dict[str, object]] = []
        for r in self.step_rows:
            faces = int(r["oracle_faces_total"])
            matched = int(r["faces_matched_halfcyl"])
            built.append(
                {
                    "step_file": r["step_file"],
                    "oracle_solids": int(r["oracle_solids"]),
                    "solids_paired": int(r["solids_paired"]),
                    "solids_unpaired_missing_export": int(r["oracle_solids"])
                    - int(r["solids_paired"]),
                    "oracle_faces": faces,
                    "faces_matched_halfcyl": matched,
                    "faces_unmatched": faces - matched,
                    "unmatched_face_fraction": ratio_text(faces - matched, faces),
                }
            )
        unmatched = sum(int(r["faces_unmatched"]) for r in built)
        built.append(
            {
                "step_file": "TOTAL",
                "oracle_solids": sum(int(r["oracle_solids"]) for r in built),
                "solids_paired": sum(int(r["solids_paired"]) for r in built),
                "solids_unpaired_missing_export": sum(
                    int(r["solids_unpaired_missing_export"]) for r in built
                ),
                "oracle_faces": sum(int(r["oracle_faces"]) for r in built),
                "faces_matched_halfcyl": sum(int(r["faces_matched_halfcyl"]) for r in built),
                "faces_unmatched": unmatched,
                "unmatched_face_fraction": ratio_text(unmatched, self.total_faces),
            }
        )
        return built

    def _build_type_table(self) -> list[dict[str, object]]:
        grouped: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0])
        for r in self.join_rows:
            slot = grouped[(r["step_file"], r["ceiling_class"])]
            slot[0] += int(r["n_solids"])
            slot[1] += int(r["n_faces"])
        built: list[dict[str, object]] = []
        for step, ceiling in sorted(grouped):
            solids, faces = grouped[(step, ceiling)]
            built.append(
                {
                    "step_file": step,
                    "oracle_type": ceiling,
                    "oracle_solids": solids,
                    "oracle_faces": faces,
                    "share_of_step_solids": ratio_text(
                        solids, int(self.oracle_by_step[step]["n_solids"])
                    ),
                    "share_of_step_faces": ratio_text(
                        faces, int(self.oracle_by_step[step]["n_faces"])
                    ),
                }
            )
        return built

    def _build_cause_table(self) -> list[dict[str, object]]:
        matched = self.total_matched
        faces = self.total_faces
        built: list[dict[str, object]] = [
            {
                "scope": "TOTAL",
                "cause": "missing_solid_export",
                "oracle_solids": self.total_solids - self.total_paired,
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
            for surface in SURFACES:
                count = sum(self.by_surface_reason(surface, r) for r in reasons)
                built.append(
                    {
                        "scope": surface,
                        "cause": label,
                        "oracle_solids": "",
                        "solid_count_status": "not_available_by_surface",
                        "unmatched_faces": count,
                        "share_of_oracle_faces": ratio_text(count, faces),
                        "oracle_faces_represented_after_recovery": matched + count,
                    }
                )
        return built

    def _build_rank_table(self) -> list[dict[str, object]]:
        candidates = [
            ("missing_solid_export", self.missing_faces),
            ("paired_solid_mismatch", self.mismatch_faces),
        ]
        candidates.sort(key=lambda kv: (-kv[1], kv[0]))
        built: list[dict[str, object]] = []
        for position, (lever, count) in enumerate(candidates, start=1):
            remaining = self.total_faces - self.total_matched - count
            tickets, limit = LEVER_META[lever]
            built.append(
                {
                    "rank": position,
                    "lever": lever,
                    "faces_addressable": count,
                    "faces_remaining": remaining,
                    "oracle_faces_represented_after_recovery": self.total_matched + count,
                    "remaining_face_fraction": ratio_text(remaining, self.total_faces),
                    "ticket_cross_reference": tickets,
                    "attribution_limit": limit,
                }
            )
        return built

    def rebuilt_row_matches(self, table: str, index: int) -> bool:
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
                    if abs(float(want) - float(got)) > 1e-9 * max(1.0, abs(float(want)), abs(float(got))):
                        return False
                except (TypeError, ValueError):
                    return False
            elif str(want) != str(got):
                return False
        return True


def derived_value(src: Sources, category: str, description: str) -> str:
    _, committed_step = src.tables["step"]
    step_names = [r["step_file"] for r in src.step_rows]
    medio = next(r for r in src.rebuilt_step if r["step_file"] == "MD-Medio-Stern")
    row_match = re.search(r"row (\d+) matches", description)

    if category == "schema":
        values = {
            "wave6 per-step rows": str(len(src.step_rows)),
            "wave6 per-step unique step_file": str(len(set(step_names))),
            "oracle summary rows (9 STEPs + TOTAL)": str(len(src.ora_rows)),
            "paired population rows (9 STEPs + TOTAL)": str(len(src.pair_rows)),
            "dyn-144 per-step header": str(src.tables["step"][0]),
            "dyn-144 type header": str(src.tables["type"][0]),
            "dyn-144 cause header": str(src.tables["cause"][0]),
            "dyn-144 rank header": str(src.tables["rank"][0]),
            "dyn-144 per-step covers source STEPs in order": str(
                [r["step_file"] for r in committed_step[:-1]] == step_names
            ),
        }
        return values[description]

    if category == "population":
        values = {
            "oracle solids": str(src.total_solids),
            "paired solids": str(src.total_paired),
            "unpaired solids (oracle - paired)": str(src.total_solids - src.total_paired),
            "unpaired solids per-step sum": str(
                sum(int(r["oracle_solids"]) - int(r["solids_paired"]) for r in src.step_rows)
            ),
            "oracle faces": str(src.total_faces),
            "matched half-cylinder-equivalent faces": str(src.total_matched),
            "unmatched faces": str(src.total_faces - src.total_matched),
        }
        return values[description]

    if category == "cross_source":
        ot = src.oracle_total_row
        every_step = all(
            int(src.oracle_by_step[r["step_file"]]["n_solids"]) == int(r["oracle_solids"])
            and int(src.oracle_by_step[r["step_file"]]["n_faces"]) == int(r["oracle_faces_total"])
            and src.paired_by_step[r["step_file"]]["oracle_solids"] == r["oracle_solids"]
            and src.paired_by_step[r["step_file"]]["solids_paired"] == r["solids_paired"]
            and src.paired_by_step[r["step_file"]]["oracle_faces"] == r["oracle_faces_total"]
            and src.paired_by_step[r["step_file"]]["matched_halfcyl"]
            == r["faces_matched_halfcyl"]
            for r in src.step_rows
        )
        values = {
            "oracle TOTAL n_solids == wave6 derived": str(src.total_solids),
            "oracle TOTAL n_faces == wave6 derived": str(src.total_faces),
            "paired TOTAL oracle solids == wave6 derived": str(src.total_solids),
            "paired TOTAL paired solids == wave6 derived": str(src.total_paired),
            "paired TOTAL oracle faces == wave6 derived": str(src.total_faces),
            "paired TOTAL matched faces == wave6 derived": str(src.total_matched),
            "every STEP oracle/paired rows match wave6 per-step": str(every_step),
            "oracle TOTAL surface faces sum": str(
                sum(int(ot[ORACLE_COUNT_COL[s]]) for s in SURFACES)
            ),
        }
        return values[description]

    if category == "wave6_summary":
        if description.startswith("reason "):
            reason = description.removeprefix("reason ").removesuffix(" faces")
            return str(sum(src.by_surface_reason(s, reason) for s in SURFACES))
        values = {
            "summary oracle_total": str(src.summary_counts[("faces", "oracle_total")]),
            "summary matched_halfcyl": str(src.summary_counts[("faces", "matched_halfcyl")]),
            "summary unmatched_total": str(src.summary_counts[("faces", "unmatched_total")]),
            "missing_solid_export faces": str(src.missing_faces),
            "mismatch faces (four reasons)": str(src.mismatch_faces),
            "missing + mismatch == unmatched_total": str(src.missing_faces + src.mismatch_faces),
            "missing + mismatch + matched == oracle_total": str(
                src.missing_faces + src.mismatch_faces + src.total_matched
            ),
            "missing share of oracle faces (pct, 2dp)": percent_text(
                src.missing_faces, src.total_faces
            ),
            "mismatch share of oracle faces (pct, 2dp)": percent_text(
                src.mismatch_faces, src.total_faces
            ),
            "represented after missing recovery": str(src.total_matched + src.missing_faces),
            "represented after mismatch recovery": str(src.total_matched + src.mismatch_faces),
            "missing surface-reason bucket total": str(
                sum(src.by_surface_reason(s, "missing_solid_export") for s in SURFACES)
            ),
            "mismatch surface-reason bucket total": str(
                sum(src.mismatch_on_surface(s) for s in SURFACES)
            ),
            "missing planar faces": str(src.by_surface_reason("PLANE", "missing_solid_export")),
            "missing cylindrical faces": str(
                src.by_surface_reason("CYLINDRICAL_SURFACE", "missing_solid_export")
            ),
            "mismatch planar faces": str(src.mismatch_on_surface("PLANE")),
            "mismatch cylindrical faces": str(src.mismatch_on_surface("CYLINDRICAL_SURFACE")),
            "mismatch B-spline faces": str(src.mismatch_on_surface("B_SPLINE_SURFACE_WITH_KNOTS")),
        }
        return values[description]

    if category == "per_step_surface":
        if description == "every STEP unmatched surfaces sum to faces-matched":
            return str(
                all(
                    sum(int(r[UNMATCHED_COL[s]]) for s in SURFACES)
                    == int(r["oracle_faces_total"]) - int(r["faces_matched_halfcyl"])
                    for r in src.step_rows
                )
            )
        if description == "every STEP unmatched surface <= oracle surface count":
            return str(
                all(
                    int(r[UNMATCHED_COL[s]])
                    <= int(src.oracle_by_step[r["step_file"]][ORACLE_COUNT_COL[s]])
                    for r in src.step_rows
                    for s in SURFACES
                )
            )
        if description == "per-surface matched sum":
            return str(
                sum(
                    int(src.oracle_by_step[r["step_file"]][ORACLE_COUNT_COL[s]])
                    - int(r[UNMATCHED_COL[s]])
                    for r in src.step_rows
                    for s in SURFACES
                )
            )
        surface = description.split(" ", 1)[0]
        if description.endswith("per-step unmatched sum == summary"):
            return str(sum(int(r[UNMATCHED_COL[surface]]) for r in src.step_rows))
        if description.endswith("missing+mismatch == surface total"):
            return str(
                src.by_surface_reason(surface, "missing_solid_export")
                + src.mismatch_on_surface(surface)
            )

    if category == "join":
        values = {
            "join solids grand total": str(sum(int(r["n_solids"]) for r in src.join_rows)),
            "join faces grand total": str(sum(int(r["n_faces"]) for r in src.join_rows)),
            "join covers exactly the nine STEPs": str(
                {r["step_file"] for r in src.join_rows} == set(step_names)
            ),
        }
        return values[description]

    if category == "dyn144_step":
        if description == "per-step row count":
            return str(len(committed_step))
        if row_match:
            return str(src.rebuilt_row_matches("step", int(row_match.group(1)) - 1))

    if category == "note_figure":
        values = {
            "MD-Medio-Stern oracle solids": str(medio["oracle_solids"]),
            "MD-Medio-Stern paired solids": str(medio["solids_paired"]),
            "MD-Medio-Stern oracle faces": str(medio["oracle_faces"]),
            "MD-Medio-Stern unmatched faces": str(medio["faces_unmatched"]),
        }
        return values[description]

    if category == "dyn144_cause":
        _, committed_cause = src.tables["cause"]
        if description == "by-cause row count":
            return str(len(committed_cause))
        if row_match:
            return str(src.rebuilt_row_matches("cause", int(row_match.group(1)) - 1))
        if description == "cause TOTAL scopes":
            return str(sum(1 for r in committed_cause if r["scope"] == "TOTAL"))
        if description == "cause scopes are TOTAL plus seven surfaces":
            return str({r["scope"] for r in committed_cause} == {"TOTAL", *SURFACES})

    if category == "dyn144_rank":
        if description == "lever row count":
            return str(len(src.tables["rank"][1]))
        if row_match:
            return str(src.rebuilt_row_matches("rank", int(row_match.group(1)) - 1))
        if description == "lever order":
            return str([r["lever"] for r in src.rebuilt_rank])

    if category == "dyn144_type":
        if description == "type row count":
            return str(len(src.tables["type"][1]))
        if row_match:
            return str(src.rebuilt_row_matches("type", int(row_match.group(1)) - 1))
        if description == "type solids per STEP sum to oracle solids":
            return str(
                all(
                    sum(int(r["oracle_solids"]) for r in src.rebuilt_type if r["step_file"] == s)
                    == int(src.oracle_by_step[s]["n_solids"])
                    for s in src.oracle_by_step
                )
            )
        if description == "type faces per STEP sum to oracle faces":
            return str(
                all(
                    sum(int(r["oracle_faces"]) for r in src.rebuilt_type if r["step_file"] == s)
                    == int(src.oracle_by_step[s]["n_faces"])
                    for s in src.oracle_by_step
                )
            )

    if category == "grain_limit":
        cause_keys = ["missing_solid_export", *MISMATCH_REASONS]
        values = {
            "wave6 per-step header has no face-cause column": str(
                not any(k in col for col in src.step_head for k in cause_keys)
            ),
            "wave6 summary header has no step_file column": str(
                "step_file" not in src.sum_head
            ),
            "wave6 summary has no STEP-named key": str(
                not any(r["key"] in set(step_names) for r in src.sum_rows)
            ),
            "paired header has no cause column": str(
                not any("cause" in col for col in src.pair_head)
            ),
            "oracle summary header has no cause column": str(
                not any("cause" in col for col in src.ora_head)
            ),
            "join header has no solid-id or cause column": str(
                not any(
                    col in src.join_head for col in ("solid_id", "solid_eid", "solid_name", "cause")
                )
            ),
            "dyn-144 cause scopes are not STEPs": str(
                not ({r["scope"] for r in src.tables["cause"][1]} & set(step_names))
            ),
        }
        return values[description]

    if category == "integrity":
        after = {k: digest(p) for k, p in COMMITTED.items()}
        return str(after == src.dyn144_hashes_before)

    raise KeyError(f"unmapped dyn-296 row: {category} / {description}")


def render_csv(rows: list[dict[str, str]]) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(
        buffer,
        fieldnames=["check_id", "category", "description", "expected", "observed", "result"],
        lineterminator="\n",
    )
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue()


def main() -> int:
    parser = argparse.ArgumentParser(description="dyn-306 recount of dyn-296 (CSV-only)")
    parser.add_argument("--dyn296-csv", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    source_csv = args.dyn296_csv or (
        COMMITTED_DYN296 if COMMITTED_DYN296.exists() else FALLBACK_DYN296
    )
    src = Sources()
    hashes_before = digest(source_csv)
    _, checklist = load_table(source_csv)
    rebuilt_rows: list[dict[str, str]] = []
    for entry in checklist:
        mine = derived_value(src, entry["category"], entry["description"])
        verdict = (
            "MATCH"
            if entry["expected"] == mine and entry["observed"] == mine
            else "MISMATCH"
        )
        rebuilt_rows.append(
            {
                "check_id": f"C{len(rebuilt_rows) + 1:03d}",
                "category": entry["category"],
                "description": entry["description"],
                "expected": entry["expected"],
                "observed": mine,
                "result": verdict,
            }
        )
    text = render_csv(rebuilt_rows)
    if args.check:
        if not args.out.exists() or args.out.read_text(encoding="utf-8") != text:
            print(f"dyn-306 checks CSV differs from fresh derivation: {args.out}")
            return 1
    else:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    tally = Counter(r["result"] for r in rebuilt_rows)
    ids = [r["check_id"] for r in checklist]
    prior = Counter(r["result"] for r in checklist)
    inconsistent = sum(
        1 for r in checklist if r["result"] == "MATCH" and r["expected"] != r["observed"]
    )
    print(f"checks={len(rebuilt_rows)} matches={tally['MATCH']} mismatches={tally['MISMATCH']}")
    print(
        f"dyn296_csv: rows={len(checklist)} unique_ids={len(set(ids))} "
        f"seq_ok={ids == [f'C{i:03d}' for i in range(1, len(checklist) + 1)]} "
        f"MATCH={prior['MATCH']} MISMATCH={prior['MISMATCH']} "
        f"match_expected_ne_observed={inconsistent} sha256={hashes_before}"
    )
    print(
        f"headlines: unpaired_solids={src.total_solids - src.total_paired} "
        f"missing_solid_export_faces={src.missing_faces}"
    )
    for row in rebuilt_rows:
        if row["result"] != "MATCH":
            print(
                f"  {row['check_id']} {row['category']}: {row['description']} "
                f"expected={row['expected']} observed={row['observed']}"
            )
    return 1 if tally["MISMATCH"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
