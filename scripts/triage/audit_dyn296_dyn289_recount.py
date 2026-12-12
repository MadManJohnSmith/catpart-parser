#!/usr/bin/env python3
"""dyn-296: independent recount of dyn-289's recount of dyn-144.

Every figure dyn-289 published is re-derived from the five source CSVs
cited by the dyn-144 note (wave-6 per-step, wave-6 summary, oracle
summary, oracle join, dyn-130 paired population). No aggregate from
dyn-289's script, note or checks CSV is an input to the derivation:
each value is computed from the sources and only then joined back to
both the expected and the observed value dyn-289 recorded for it. The
committed dyn-144 tables are read only as the comparison target for
the rebuilt-row checks. CSV-only: no corpus, STEP, CATIA or JSONL work,
no held-out v2, and no dyn-289 or dyn-144 artifact is ever written.

dyn-289's PR is not merged yet, so its checks CSV is read from
``origin/fleet/dyn-289-dyn144-recount-retry`` with ``git show`` (the
caller materializes it); once merged, the committed path is used.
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
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"

PER_STEP = DATA / "issue83-wave6-per-step.csv"
SUMMARY = DATA / "issue83-wave6-summary.csv"
ORACLE = DATA / "catia-step-oracle-summary.csv"
JOIN = DATA / "catia-step-oracle-join.csv"
PAIRED = DATA / "dyn-130-paired-population.csv"
DYN144_STEP = DATA / "dyn-144-unpaired-per-step.csv"
DYN144_TYPE = DATA / "dyn-144-oracle-by-type.csv"
DYN144_CAUSE = DATA / "dyn-144-unpaired-by-cause.csv"
DYN144_RANK = DATA / "dyn-144-lever-ranking.csv"
DYN144_NOTE = ROOT / "docs" / "evidence" / "2026-12-12-dyn-144-tr1700-unpaired.md"
DYN144_ARTIFACTS = (DYN144_STEP, DYN144_TYPE, DYN144_CAUSE, DYN144_RANK, DYN144_NOTE)
COMMITTED_DYN289 = DATA / "dyn-289-dyn144-recount-checks.csv"
OUT = DATA / "dyn-296-dyn289-recount-checks.csv"

SURFACES = (
    "PLANE", "CYLINDRICAL_SURFACE", "CONICAL_SURFACE", "SPHERICAL_SURFACE",
    "TOROIDAL_SURFACE", "B_SPLINE_SURFACE_WITH_KNOTS", "UNKNOWN",
)
ORACLE_FIELD = {
    "PLANE": "n_plane", "CYLINDRICAL_SURFACE": "n_cylindrical",
    "CONICAL_SURFACE": "n_conical", "SPHERICAL_SURFACE": "n_spherical",
    "TOROIDAL_SURFACE": "n_toroidal", "B_SPLINE_SURFACE_WITH_KNOTS": "n_bspline",
    "UNKNOWN": "n_other_surface",
}
UNMATCHED_FIELD = {
    "PLANE": "unmatched_plane", "CYLINDRICAL_SURFACE": "unmatched_cylindrical",
    "CONICAL_SURFACE": "unmatched_conical", "SPHERICAL_SURFACE": "unmatched_spherical",
    "TOROIDAL_SURFACE": "unmatched_toroidal",
    "B_SPLINE_SURFACE_WITH_KNOTS": "unmatched_bspline", "UNKNOWN": "unmatched_other",
}
MISMATCH_REASONS = (
    "angle_mismatch", "offset_or_radius_mismatch",
    "extra_or_missing_face_count", "frame_unaligned",
)
FLOAT_FIELDS = {"unmatched_face_fraction", "share_of_step_solids",
                "share_of_step_faces", "share_of_oracle_faces", "remaining_face_fraction"}
FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]


def read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), [dict(row) for row in reader]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fmt(value: float) -> str:
    return f"{value:.10g}"


def pct2(count: int, total: int) -> str:
    return str((Decimal(count * 100) / Decimal(total)).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP))


def close(expected: Any, observed: Any) -> bool:
    if str(expected) == str(observed):
        return True
    try:
        left, right = float(expected), float(observed)
    except (TypeError, ValueError):
        return False
    return abs(left - right) <= 1e-9 * max(1.0, abs(left), abs(right))


def row_matches(committed: list[dict[str, str]], rebuilt: list[dict[str, Any]],
                header: list[str], index: int) -> bool:
    if index >= len(committed) or index >= len(rebuilt):
        return False
    want, got = committed[index], rebuilt[index]
    return all(close(want.get(f, ""), got.get(f, "")) if f in FLOAT_FIELDS
               else str(want.get(f, "")) == str(got.get(f, "")) for f in header)


def derived() -> dict[str, Any]:
    before = {p.name: sha256(p) for p in DYN144_ARTIFACTS}
    per_header, per_step = read_csv(PER_STEP)
    summary_header, summary = read_csv(SUMMARY)
    oracle_header, oracle = read_csv(ORACLE)
    join_header, join = read_csv(JOIN)
    paired_header, paired = read_csv(PAIRED)
    step_header, committed_step = read_csv(DYN144_STEP)
    type_header, committed_type = read_csv(DYN144_TYPE)
    cause_header, committed_cause = read_csv(DYN144_CAUSE)
    rank_header, committed_rank = read_csv(DYN144_RANK)

    oracle_by_step = {r["step_file"]: r for r in oracle if r["step_file"] != "TOTAL"}
    oracle_total = next(r for r in oracle if r["step_file"] == "TOTAL")
    paired_total = next(r for r in paired if r["step_file"] == "TOTAL")
    paired_by_step = {r["step_file"]: r for r in paired if r["step_file"] != "TOTAL"}
    smap = {(r["section"], r["key"]): int(r["wave6_count"]) for r in summary}

    def sreason(surface: str, reason: str) -> int:
        return smap[("unmatched_surface_reason", f"{surface}|{reason}")]

    def mismatch_for(surface: str) -> int:
        return sum(sreason(surface, r) for r in MISMATCH_REASONS)

    solids = sum(int(r["oracle_solids"]) for r in per_step)
    paired_n = sum(int(r["solids_paired"]) for r in per_step)
    faces = sum(int(r["oracle_faces_total"]) for r in per_step)
    matched = sum(int(r["faces_matched_halfcyl"]) for r in per_step)
    missing = smap[("unmatched_reason", "missing_solid_export")]
    mismatch = sum(smap[("unmatched_reason", r)] for r in MISMATCH_REASONS)

    step_rows: list[dict[str, Any]] = []
    for r in per_step:
        f, m = int(r["oracle_faces_total"]), int(r["faces_matched_halfcyl"])
        step_rows.append({
            "step_file": r["step_file"], "oracle_solids": int(r["oracle_solids"]),
            "solids_paired": int(r["solids_paired"]),
            "solids_unpaired_missing_export": int(r["oracle_solids"]) - int(r["solids_paired"]),
            "oracle_faces": f, "faces_matched_halfcyl": m, "faces_unmatched": f - m,
            "unmatched_face_fraction": fmt((f - m) / f if f else 0),
        })
    step_rows.append({
        "step_file": "TOTAL",
        "oracle_solids": sum(int(r["oracle_solids"]) for r in step_rows),
        "solids_paired": sum(int(r["solids_paired"]) for r in step_rows),
        "solids_unpaired_missing_export": sum(
            int(r["solids_unpaired_missing_export"]) for r in step_rows),
        "oracle_faces": sum(int(r["oracle_faces"]) for r in step_rows),
        "faces_matched_halfcyl": sum(int(r["faces_matched_halfcyl"]) for r in step_rows),
        "faces_unmatched": sum(int(r["faces_unmatched"]) for r in step_rows),
        "unmatched_face_fraction": fmt(
            sum(int(r["faces_unmatched"]) for r in step_rows) / faces),
    })

    counts: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0])
    for r in join:
        key = (r["step_file"], r["ceiling_class"])
        counts[key][0] += int(r["n_solids"])
        counts[key][1] += int(r["n_faces"])
    type_rows = []
    for (step, ceiling), (sn, fn) in sorted(counts.items()):
        s_total = int(oracle_by_step[step]["n_solids"])
        f_total = int(oracle_by_step[step]["n_faces"])
        type_rows.append({
            "step_file": step, "oracle_type": ceiling, "oracle_solids": sn,
            "oracle_faces": fn, "share_of_step_solids": fmt(sn / s_total if s_total else 0),
            "share_of_step_faces": fmt(fn / f_total if f_total else 0),
        })

    cause_rows: list[dict[str, Any]] = [
        {"scope": "TOTAL", "cause": "missing_solid_export", "oracle_solids": solids - paired_n,
         "solid_count_status": "exact_unpaired_oracle_solids", "unmatched_faces": missing,
         "share_of_oracle_faces": fmt(missing / faces),
         "oracle_faces_represented_after_recovery": matched + missing},
        {"scope": "TOTAL", "cause": "mismatch", "oracle_solids": "",
         "solid_count_status": "not_identifiable_from_committed_csvs",
         "unmatched_faces": mismatch, "share_of_oracle_faces": fmt(mismatch / faces),
         "oracle_faces_represented_after_recovery": matched + mismatch},
    ]
    for label, reasons in (("missing_solid_export", ("missing_solid_export",)),
                           ("mismatch", MISMATCH_REASONS)):
        for surface in SURFACES:
            n = sum(sreason(surface, r) for r in reasons)
            cause_rows.append({
                "scope": surface, "cause": label, "oracle_solids": "",
                "solid_count_status": "not_available_by_surface", "unmatched_faces": n,
                "share_of_oracle_faces": fmt(n / faces),
                "oracle_faces_represented_after_recovery": matched + n,
            })

    levers = [
        ("missing_solid_export", missing,
         "dyn-126 no-closed-shell; dyn-128 edge-spline-exceeded; dyn-134 unfitted-faces",
         "ticket cohorts are exporter failure classes; "
         "no committed TR-1700 product-to-failure join"),
        ("paired_solid_mismatch", mismatch,
         "dyn-130 phase-2 matcher/pose follow-up",
         "face cause is exact globally; affected solid count and per-STEP cause "
         "split are unavailable"),
    ]
    rank_rows = []
    for rank, (lever, n, tickets, limit) in enumerate(
            sorted(levers, key=lambda item: (-item[1], item[0])), 1):
        rank_rows.append({
            "rank": rank, "lever": lever, "faces_addressable": n,
            "faces_remaining": faces - matched - n,
            "oracle_faces_represented_after_recovery": matched + n,
            "remaining_face_fraction": fmt((faces - matched - n) / faces),
            "ticket_cross_reference": tickets, "attribution_limit": limit,
        })

    cause_keys = ("missing_solid_export",) + MISMATCH_REASONS
    medio = next(r for r in step_rows if r["step_file"] == "MD-Medio-Stern")
    return {
        "before": before, "per_header": per_header, "per_step": per_step,
        "summary_header": summary_header, "summary": summary,
        "oracle_header": oracle_header, "oracle": oracle, "oracle_by_step": oracle_by_step,
        "oracle_total": oracle_total, "paired_header": paired_header, "paired": paired,
        "paired_total": paired_total, "paired_by_step": paired_by_step,
        "join_header": join_header, "join": join,
        "step_header": step_header, "committed_step": committed_step,
        "type_header": type_header, "committed_type": committed_type,
        "cause_header": cause_header, "committed_cause": committed_cause,
        "rank_header": rank_header, "committed_rank": committed_rank,
        "smap": smap, "sreason": sreason, "mismatch_for": mismatch_for,
        "solids": solids, "paired_n": paired_n, "faces": faces, "matched": matched,
        "missing": missing, "mismatch": mismatch, "medio": medio,
        "step_rows": step_rows, "type_rows": type_rows,
        "cause_rows": cause_rows, "rank_rows": rank_rows,
        "grain": {
            "wave6 per-step header has no face-cause column":
                not any(k in f for f in per_header for k in cause_keys),
            "wave6 summary header has no step_file column":
                "step_file" not in summary_header,
            "wave6 summary has no STEP-named key":
                not any(r["key"] in {s["step_file"] for s in per_step} for r in summary),
            "paired header has no cause column":
                not any("cause" in f for f in paired_header),
            "oracle summary header has no cause column":
                not any("cause" in f for f in oracle_header),
            "join header has no solid-id or cause column":
                not any(f in join_header
                        for f in ("solid_id", "solid_eid", "solid_name", "cause")),
            "dyn-144 cause scopes are not STEPs":
                not ({r["scope"] for r in committed_cause}
                     & {r["step_file"] for r in per_step}),
        },
    }


def resolve(category: str, description: str, d: dict[str, Any]) -> str:
    smap, sreason = d["smap"], d["sreason"]
    solids, paired_n = d["solids"], d["paired_n"]
    faces, matched = d["faces"], d["matched"]
    missing, mismatch = d["missing"], d["mismatch"]
    per_step, oracle_by_step = d["per_step"], d["oracle_by_step"]
    row_num = re.search(r"row (\d+) matches", description)
    if category == "schema":
        values: dict[str, Any] = {
            "wave6 per-step rows": len(per_step),
            "wave6 per-step unique step_file": len({r["step_file"] for r in per_step}),
            "oracle summary rows (9 STEPs + TOTAL)": len(d["oracle"]),
            "paired population rows (9 STEPs + TOTAL)": len(d["paired"]),
            "dyn-144 per-step header": str(d["step_header"]),
            "dyn-144 type header": str(d["type_header"]),
            "dyn-144 cause header": str(d["cause_header"]),
            "dyn-144 rank header": str(d["rank_header"]),
            "dyn-144 per-step covers source STEPs in order":
                [r["step_file"] for r in d["committed_step"][:-1]]
                == [r["step_file"] for r in per_step],
        }
        return str(values[description])
    if category == "population":
        values = {
            "oracle solids": solids, "paired solids": paired_n,
            "unpaired solids (oracle - paired)": solids - paired_n,
            "unpaired solids per-step sum":
                sum(int(r["oracle_solids"]) - int(r["solids_paired"]) for r in per_step),
            "oracle faces": faces,
            "matched half-cylinder-equivalent faces": matched,
            "unmatched faces": faces - matched,
        }
        return str(values[description])
    if category == "cross_source":
        ot, pt = d["oracle_total"], d["paired_total"]
        values = {
            "oracle TOTAL n_solids == wave6 derived": int(ot["n_solids"]),
            "oracle TOTAL n_faces == wave6 derived": int(ot["n_faces"]),
            "paired TOTAL oracle solids == wave6 derived": int(pt["oracle_solids"]),
            "paired TOTAL paired solids == wave6 derived": int(pt["solids_paired"]),
            "paired TOTAL oracle faces == wave6 derived": int(pt["oracle_faces"]),
            "paired TOTAL matched faces == wave6 derived": int(pt["matched_halfcyl"]),
            "every STEP oracle/paired rows match wave6 per-step": all(
                int(oracle_by_step[r["step_file"]]["n_solids"]) == int(r["oracle_solids"])
                and int(oracle_by_step[r["step_file"]]["n_faces"])
                == int(r["oracle_faces_total"])
                and d["paired_by_step"][r["step_file"]]["oracle_solids"] == r["oracle_solids"]
                and d["paired_by_step"][r["step_file"]]["solids_paired"] == r["solids_paired"]
                and d["paired_by_step"][r["step_file"]]["oracle_faces"]
                == r["oracle_faces_total"]
                and d["paired_by_step"][r["step_file"]]["matched_halfcyl"]
                == r["faces_matched_halfcyl"] for r in per_step),
            "oracle TOTAL surface faces sum":
                sum(int(ot[ORACLE_FIELD[s]]) for s in SURFACES),
        }
        return str(values[description])
    if category == "wave6_summary":
        if description.startswith("reason "):
            reason = description[len("reason "):-len(" faces")]
            return str(sum(sreason(s, reason) for s in SURFACES))
        values = {
            "summary oracle_total": smap[("faces", "oracle_total")],
            "summary matched_halfcyl": smap[("faces", "matched_halfcyl")],
            "summary unmatched_total": smap[("faces", "unmatched_total")],
            "missing_solid_export faces": missing,
            "mismatch faces (four reasons)": mismatch,
            "missing + mismatch == unmatched_total": missing + mismatch,
            "missing + mismatch + matched == oracle_total": missing + mismatch + matched,
            "missing share of oracle faces (pct, 2dp)": pct2(missing, faces),
            "mismatch share of oracle faces (pct, 2dp)": pct2(mismatch, faces),
            "represented after missing recovery": matched + missing,
            "represented after mismatch recovery": matched + mismatch,
            "missing surface-reason bucket total":
                sum(sreason(s, "missing_solid_export") for s in SURFACES),
            "mismatch surface-reason bucket total":
                sum(d["mismatch_for"](s) for s in SURFACES),
            "missing planar faces": sreason("PLANE", "missing_solid_export"),
            "missing cylindrical faces": sreason("CYLINDRICAL_SURFACE", "missing_solid_export"),
            "mismatch planar faces": d["mismatch_for"]("PLANE"),
            "mismatch cylindrical faces": d["mismatch_for"]("CYLINDRICAL_SURFACE"),
            "mismatch B-spline faces": d["mismatch_for"]("B_SPLINE_SURFACE_WITH_KNOTS"),
        }
        return str(values[description])
    if category == "per_step_surface":
        if description == "every STEP unmatched surfaces sum to faces-matched":
            return str(all(sum(int(r[UNMATCHED_FIELD[s]]) for s in SURFACES)
                           == int(r["oracle_faces_total"]) - int(r["faces_matched_halfcyl"])
                           for r in per_step))
        if description == "every STEP unmatched surface <= oracle surface count":
            return str(all(int(r[UNMATCHED_FIELD[s]])
                           <= int(oracle_by_step[r["step_file"]][ORACLE_FIELD[s]])
                           for r in per_step for s in SURFACES))
        if description == "per-surface matched sum":
            return str(sum(int(oracle_by_step[r["step_file"]][ORACLE_FIELD[s]])
                           - int(r[UNMATCHED_FIELD[s]]) for r in per_step for s in SURFACES))
        surface = description.split(" ")[0]
        if description.endswith("per-step unmatched sum == summary"):
            return str(sum(int(r[UNMATCHED_FIELD[surface]]) for r in per_step))
        if description.endswith("missing+mismatch == surface total"):
            return str(sreason(surface, "missing_solid_export") + d["mismatch_for"](surface))
    if category == "join":
        values = {
            "join solids grand total": sum(int(r["n_solids"]) for r in d["join"]),
            "join faces grand total": sum(int(r["n_faces"]) for r in d["join"]),
            "join covers exactly the nine STEPs":
                {r["step_file"] for r in d["join"]} == {r["step_file"] for r in per_step},
        }
        return str(values[description])
    if category == "dyn144_step":
        if description == "per-step row count":
            return str(len(d["committed_step"]))
        if row_num:
            return str(row_matches(d["committed_step"], d["step_rows"],
                                   d["step_header"], int(row_num.group(1)) - 1))
    if category == "note_figure":
        medio = d["medio"]
        values = {
            "MD-Medio-Stern oracle solids": medio["oracle_solids"],
            "MD-Medio-Stern paired solids": medio["solids_paired"],
            "MD-Medio-Stern oracle faces": medio["oracle_faces"],
            "MD-Medio-Stern unmatched faces": medio["faces_unmatched"],
        }
        return str(values[description])
    if category == "dyn144_cause":
        if description == "by-cause row count":
            return str(len(d["committed_cause"]))
        if row_num:
            return str(row_matches(d["committed_cause"], d["cause_rows"],
                                   d["cause_header"], int(row_num.group(1)) - 1))
        if description == "cause TOTAL scopes":
            return str(sum(1 for r in d["committed_cause"] if r["scope"] == "TOTAL"))
        if description == "cause scopes are TOTAL plus seven surfaces":
            return str({r["scope"] for r in d["committed_cause"]} == {"TOTAL", *SURFACES})
    if category == "dyn144_rank":
        if description == "lever row count":
            return str(len(d["committed_rank"]))
        if row_num:
            return str(row_matches(d["committed_rank"], d["rank_rows"],
                                   d["rank_header"], int(row_num.group(1)) - 1))
        if description == "lever order":
            return str([r["lever"] for r in d["rank_rows"]])
    if category == "dyn144_type":
        if description == "type row count":
            return str(len(d["committed_type"]))
        if row_num:
            return str(row_matches(d["committed_type"], d["type_rows"],
                                   d["type_header"], int(row_num.group(1)) - 1))
        if description == "type solids per STEP sum to oracle solids":
            return str(all(sum(int(r["oracle_solids"]) for r in d["type_rows"]
                               if r["step_file"] == s)
                           == int(oracle_by_step[s]["n_solids"]) for s in oracle_by_step))
        if description == "type faces per STEP sum to oracle faces":
            return str(all(sum(int(r["oracle_faces"]) for r in d["type_rows"]
                               if r["step_file"] == s)
                           == int(oracle_by_step[s]["n_faces"]) for s in oracle_by_step))
    if category == "grain_limit":
        return str(d["grain"][description])
    if category == "integrity":
        after = {p.name: sha256(p) for p in DYN144_ARTIFACTS}
        return str(after == d["before"])
    raise KeyError(f"unmapped dyn-289 row: {category} / {description}")


def render(rows: list[dict[str, str]]) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dyn289-csv", type=Path, default=None,
                        help="materialized dyn-289 checks CSV (default: committed path "
                             "if present, else /tmp/opencode/dyn296/dyn-289-checks.csv)")
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--check", action="store_true",
                        help="compare a fresh derivation with --out without writing")
    args = parser.parse_args()
    dyn289_csv = args.dyn289_csv or (
        COMMITTED_DYN289 if COMMITTED_DYN289.exists()
        else Path("/tmp/opencode/dyn296/dyn-289-checks.csv"))

    d = derived()
    _, dyn289 = read_csv(dyn289_csv)
    rows: list[dict[str, str]] = []
    for row in dyn289:
        mine = resolve(row["category"], row["description"], d)
        result = "MATCH" if row["expected"] == mine and row["observed"] == mine else "MISMATCH"
        rows.append({
            "check_id": f"C{len(rows) + 1:03d}", "category": row["category"],
            "description": row["description"], "expected": row["expected"],
            "observed": mine, "result": result,
        })

    rendered = render(rows)
    if args.check:
        if not args.out.exists() or args.out.read_text(encoding="utf-8") != rendered:
            print(f"dyn-296 checks CSV differs from fresh derivation: {args.out}")
            return 1
    else:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered, encoding="utf-8")

    counts = Counter(r["result"] for r in rows)
    ids = [r["check_id"] for r in dyn289]
    verdicts = Counter(r["result"] for r in dyn289)
    bad_match = sum(1 for r in dyn289
                    if r["result"] == "MATCH" and r["expected"] != r["observed"])
    print(f"checks={len(rows)} matches={counts['MATCH']} mismatches={counts['MISMATCH']}")
    print(f"dyn289_csv: rows={len(dyn289)} unique_ids={len(set(ids))} "
          f"seq_ok={ids == [f'C{i:03d}' for i in range(1, len(dyn289) + 1)]} "
          f"MATCH={verdicts['MATCH']} MISMATCH={verdicts['MISMATCH']} "
          f"match_expected_ne_observed={bad_match} sha256={sha256(dyn289_csv)}")
    print(f"headlines: unpaired_solids={d['solids'] - d['paired_n']} "
          f"missing_solid_export_faces={d['missing']}")
    for r in rows:
        if r["result"] != "MATCH":
            print(f"  {r['check_id']} {r['category']}: {r['description']} "
                  f"expected={r['expected']} observed={r['observed']}")
    return 1 if counts["MISMATCH"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
