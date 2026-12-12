#!/usr/bin/env python3
"""dyn-414: independent recount of dyn-403 (which recounted dyn-387).

All figures are recomputed from the five committed dyn-144 source CSVs:
wave-6 per-step, wave-6 summary, CATIA STEP oracle summary, oracle
join and the dyn-130 paired population. The dyn-403 checks CSV is read
only as a checklist of (category, description, expected, observed)
rows to join against, materialised from
origin/fleet/dyn-403-dyn387-recount while that PR is unmerged; no
aggregate published by dyn-403, dyn-387 or earlier recounts feeds any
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

PER_STEP_SRC = DATA / "issue83-wave6-per-step.csv"
SUMMARY_SRC = DATA / "issue83-wave6-summary.csv"
ORACLE_SRC = DATA / "catia-step-oracle-summary.csv"
JOIN_SRC = DATA / "catia-step-oracle-join.csv"
PAIRED_SRC = DATA / "dyn-130-paired-population.csv"
COMMITTED_403 = DATA / "dyn-403-dyn387-recount-checks.csv"
MATERIALISED_403 = Path("/tmp/opencode/dyn414/dyn-403-checks.csv")
OUT_PATH = DATA / "dyn-414-dyn403-recount-checks.csv"
DYN144 = [
    DATA / "dyn-144-unpaired-per-step.csv",
    DATA / "dyn-144-oracle-by-type.csv",
    DATA / "dyn-144-unpaired-by-cause.csv",
    DATA / "dyn-144-lever-ranking.csv",
    EVIDENCE / "2026-12-12-dyn-144-tr1700-unpaired.md",
]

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
REASONS = (
    "angle_mismatch",
    "offset_or_radius_mismatch",
    "extra_or_missing_face_count",
    "frame_unaligned",
)
RATIO_COLS = {
    "unmatched_face_fraction",
    "share_of_step_solids",
    "share_of_step_faces",
    "share_of_oracle_faces",
    "remaining_face_fraction",
}
LEVER_META = {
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


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def num(row, col):
    return int(row[col])


def frac(part, whole):
    return f"{part / whole:.10g}" if whole else "0"


def pct(part, whole):
    value = Decimal(part) * 100 / Decimal(whole)
    return str(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def rows_equal(committed, rebuilt, idx):
    if idx >= len(committed) or idx >= len(rebuilt):
        return False
    for col, want in committed[idx].items():
        got = str(rebuilt[idx].get(col, ""))
        if col in RATIO_COLS:
            try:
                if abs(float(want) - float(got)) > 1e-9 * max(
                        1.0, abs(float(want)), abs(float(got))):
                    return False
            except ValueError:
                return False
        elif want != got:
            return False
    return True


def rebuild_tables(c):
    per_step = []
    for r in c["wave6"]:
        faces = num(r, "oracle_faces_total")
        matched = num(r, "faces_matched_halfcyl")
        per_step.append({
            "step_file": r["step_file"],
            "oracle_solids": num(r, "oracle_solids"),
            "solids_paired": num(r, "solids_paired"),
            "solids_unpaired_missing_export":
                num(r, "oracle_solids") - num(r, "solids_paired"),
            "oracle_faces": faces,
            "faces_matched_halfcyl": matched,
            "faces_unmatched": faces - matched,
            "unmatched_face_fraction": frac(faces - matched, faces),
        })
    per_step.append({
        "step_file": "TOTAL",
        "oracle_solids": c["solids"],
        "solids_paired": c["paired"],
        "solids_unpaired_missing_export": c["solids"] - c["paired"],
        "oracle_faces": c["faces"],
        "faces_matched_halfcyl": c["matched"],
        "faces_unmatched": c["faces"] - c["matched"],
        "unmatched_face_fraction":
            frac(c["faces"] - c["matched"], c["faces"]),
    })

    grouped = {}
    for r in c["join"]:
        soma = grouped.get((r["step_file"], r["ceiling_class"]), (0, 0))
        grouped[(r["step_file"], r["ceiling_class"])] = (
            soma[0] + num(r, "n_solids"), soma[1] + num(r, "n_faces"))
    by_type = []
    for (step_name, ceiling), (solids_n, faces_n) in sorted(grouped.items()):
        ora = c["oracle"][step_name]
        by_type.append({
            "step_file": step_name,
            "oracle_type": ceiling,
            "oracle_solids": solids_n,
            "oracle_faces": faces_n,
            "share_of_step_solids": frac(solids_n, num(ora, "n_solids")),
            "share_of_step_faces": frac(faces_n, num(ora, "n_faces")),
        })

    def bucket(surface, reason):
        return c["tally"][("unmatched_surface_reason", f"{surface}|{reason}")]

    def mismatch_on(surface):
        return sum(bucket(surface, x) for x in REASONS)

    by_cause = [
        {"scope": "TOTAL", "cause": "missing_solid_export",
         "oracle_solids": c["solids"] - c["paired"],
         "solid_count_status": "exact_unpaired_oracle_solids",
         "unmatched_faces": c["missing"],
         "share_of_oracle_faces": frac(c["missing"], c["faces"]),
         "oracle_faces_represented_after_recovery":
             c["matched"] + c["missing"]},
        {"scope": "TOTAL", "cause": "mismatch", "oracle_solids": "",
         "solid_count_status": "not_identifiable_from_committed_csvs",
         "unmatched_faces": c["mismatch"],
         "share_of_oracle_faces": frac(c["mismatch"], c["faces"]),
         "oracle_faces_represented_after_recovery":
             c["matched"] + c["mismatch"]},
    ]
    for label, reasons in (
            ("missing_solid_export", ("missing_solid_export",)),
            ("mismatch", REASONS)):
        for surface in SURFACES:
            total = sum(bucket(surface, x) for x in reasons)
            by_cause.append({
                "scope": surface, "cause": label, "oracle_solids": "",
                "solid_count_status": "not_available_by_surface",
                "unmatched_faces": total,
                "share_of_oracle_faces": frac(total, c["faces"]),
                "oracle_faces_represented_after_recovery":
                    c["matched"] + total,
            })

    levers = sorted(
        [("missing_solid_export", c["missing"]),
         ("paired_solid_mismatch", c["mismatch"])],
        key=lambda item: (-item[1], item[0]))
    ranking = []
    for pos, (lever, total) in enumerate(levers, start=1):
        remaining = c["faces"] - c["matched"] - total
        ref, limit = LEVER_META[lever]
        ranking.append({
            "rank": pos, "lever": lever, "faces_addressable": total,
            "faces_remaining": remaining,
            "oracle_faces_represented_after_recovery": c["matched"] + total,
            "remaining_face_fraction": frac(remaining, c["faces"]),
            "ticket_cross_reference": ref, "attribution_limit": limit,
        })
    return per_step, by_type, by_cause, ranking


def derive(c, rebuilt):
    per_step, by_type, by_cause, ranking = rebuilt
    tally = c["tally"]
    wave6 = c["wave6"]
    oracle = c["oracle"]
    paired_by = c["paired_by_step"]
    names = c["names"]
    name_set = set(names)

    def bucket(surface, reason):
        return tally[("unmatched_surface_reason", f"{surface}|{reason}")]

    def mismatch_on(surface):
        return sum(bucket(surface, x) for x in REASONS)

    out = {}

    def put(cat, desc, value):
        out[(cat, desc)] = str(value)

    put("schema", "wave6 per-step rows", len(wave6))
    put("schema", "wave6 per-step unique step_file", len(name_set))
    put("schema", "oracle summary rows (9 STEPs + TOTAL)", len(c["oracle_all"]))
    put("schema", "paired population rows (9 STEPs + TOTAL)", len(c["paired_all"]))
    put("schema", "dyn-144 per-step header", c["h144_step"])
    put("schema", "dyn-144 type header", c["h144_type"])
    put("schema", "dyn-144 cause header", c["h144_cause"])
    put("schema", "dyn-144 rank header", c["h144_rank"])
    put("schema", "dyn-144 per-step covers source STEPs in order",
        [r["step_file"] for r in c["step144"][:-1]] == names)

    put("population", "oracle solids", c["solids"])
    put("population", "paired solids", c["paired"])
    put("population", "unpaired solids (oracle - paired)",
        c["solids"] - c["paired"])
    put("population", "unpaired solids per-step sum",
        sum(num(r, "oracle_solids") - num(r, "solids_paired") for r in wave6))
    put("population", "oracle faces", c["faces"])
    put("population", "matched half-cylinder-equivalent faces", c["matched"])
    put("population", "unmatched faces", c["faces"] - c["matched"])

    agree = all(
        num(oracle[r["step_file"]], "n_solids") == num(r, "oracle_solids")
        and num(oracle[r["step_file"]], "n_faces")
        == num(r, "oracle_faces_total")
        and paired_by[r["step_file"]]["oracle_solids"] == r["oracle_solids"]
        and paired_by[r["step_file"]]["solids_paired"] == r["solids_paired"]
        and paired_by[r["step_file"]]["oracle_faces"]
        == r["oracle_faces_total"]
        and paired_by[r["step_file"]]["matched_halfcyl"]
        == r["faces_matched_halfcyl"]
        for r in wave6)
    put("cross_source", "oracle TOTAL n_solids == wave6 derived", c["solids"])
    put("cross_source", "oracle TOTAL n_faces == wave6 derived", c["faces"])
    put("cross_source", "paired TOTAL oracle solids == wave6 derived",
        c["solids"])
    put("cross_source", "paired TOTAL paired solids == wave6 derived",
        c["paired"])
    put("cross_source", "paired TOTAL oracle faces == wave6 derived",
        c["faces"])
    put("cross_source", "paired TOTAL matched faces == wave6 derived",
        c["matched"])
    put("cross_source",
        "every STEP oracle/paired rows match wave6 per-step", agree)
    put("cross_source", "oracle TOTAL surface faces sum",
        sum(num(oracle["TOTAL"], ORACLE_COL[s]) for s in SURFACES))

    put("wave6_summary", "summary oracle_total",
        tally[("faces", "oracle_total")])
    put("wave6_summary", "summary matched_halfcyl",
        tally[("faces", "matched_halfcyl")])
    put("wave6_summary", "summary unmatched_total",
        tally[("faces", "unmatched_total")])
    put("wave6_summary", "missing_solid_export faces", c["missing"])
    put("wave6_summary", "mismatch faces (four reasons)", c["mismatch"])
    put("wave6_summary", "missing + mismatch == unmatched_total",
        c["missing"] + c["mismatch"])
    put("wave6_summary", "missing + mismatch + matched == oracle_total",
        c["missing"] + c["mismatch"] + c["matched"])
    put("wave6_summary", "missing share of oracle faces (pct, 2dp)",
        pct(c["missing"], c["faces"]))
    put("wave6_summary", "mismatch share of oracle faces (pct, 2dp)",
        pct(c["mismatch"], c["faces"]))
    put("wave6_summary", "represented after missing recovery",
        c["matched"] + c["missing"])
    put("wave6_summary", "represented after mismatch recovery",
        c["matched"] + c["mismatch"])
    put("wave6_summary", "missing surface-reason bucket total",
        sum(bucket(s, "missing_solid_export") for s in SURFACES))
    put("wave6_summary", "mismatch surface-reason bucket total",
        sum(mismatch_on(s) for s in SURFACES))
    put("wave6_summary", "missing planar faces",
        bucket("PLANE", "missing_solid_export"))
    put("wave6_summary", "missing cylindrical faces",
        bucket("CYLINDRICAL_SURFACE", "missing_solid_export"))
    put("wave6_summary", "mismatch planar faces", mismatch_on("PLANE"))
    put("wave6_summary", "mismatch cylindrical faces",
        mismatch_on("CYLINDRICAL_SURFACE"))
    put("wave6_summary", "mismatch B-spline faces",
        mismatch_on("B_SPLINE_SURFACE_WITH_KNOTS"))
    for reason in REASONS:
        put("wave6_summary", f"reason {reason} faces",
            sum(bucket(s, reason) for s in SURFACES))

    balanced = True
    within = True
    for r in wave6:
        cells = [num(r, UNMATCHED_COL[s]) for s in SURFACES]
        if sum(cells) != num(r, "oracle_faces_total") - num(
                r, "faces_matched_halfcyl"):
            balanced = False
        for surface, cell in zip(SURFACES, cells):
            if cell > num(oracle[r["step_file"]], ORACLE_COL[surface]):
                within = False
    put("per_step_surface",
        "every STEP unmatched surfaces sum to faces-matched", balanced)
    put("per_step_surface",
        "every STEP unmatched surface <= oracle surface count", within)
    for surface in SURFACES:
        put("per_step_surface",
            f"{surface} per-step unmatched sum == summary",
            sum(num(r, UNMATCHED_COL[surface]) for r in wave6))
        put("per_step_surface",
            f"{surface} missing+mismatch == surface total",
            bucket(surface, "missing_solid_export") + mismatch_on(surface))
    put("per_step_surface", "per-surface matched sum",
        sum(num(oracle[r["step_file"]], ORACLE_COL[s])
            - num(r, UNMATCHED_COL[s]) for r in wave6 for s in SURFACES))

    put("join", "join solids grand total",
        sum(num(r, "n_solids") for r in c["join"]))
    put("join", "join faces grand total",
        sum(num(r, "n_faces") for r in c["join"]))
    put("join", "join covers exactly the nine STEPs",
        {r["step_file"] for r in c["join"]} == name_set)

    put("dyn144_step", "per-step row count", len(c["step144"]))
    for i in range(len(c["step144"])):
        put("dyn144_step", f"per-step row {i + 1} matches source derivation",
            rows_equal(c["step144"], per_step, i))
    medio = next(r for r in per_step if r["step_file"] == "MD-Medio-Stern")
    put("note_figure", "MD-Medio-Stern oracle solids",
        medio["oracle_solids"])
    put("note_figure", "MD-Medio-Stern paired solids",
        medio["solids_paired"])
    put("note_figure", "MD-Medio-Stern oracle faces", medio["oracle_faces"])
    put("note_figure", "MD-Medio-Stern unmatched faces",
        medio["faces_unmatched"])

    put("dyn144_cause", "by-cause row count", len(c["cause144"]))
    for i in range(len(c["cause144"])):
        put("dyn144_cause",
            f"by-cause row {i + 1} matches source derivation",
            rows_equal(c["cause144"], by_cause, i))
    scopes = {r["scope"] for r in c["cause144"]}
    put("dyn144_cause", "cause TOTAL scopes",
        sum(1 for r in c["cause144"] if r["scope"] == "TOTAL"))
    put("dyn144_cause", "cause scopes are TOTAL plus seven surfaces",
        scopes == {"TOTAL", *SURFACES})

    put("dyn144_rank", "lever row count", len(c["rank144"]))
    for i in range(len(c["rank144"])):
        put("dyn144_rank", f"lever row {i + 1} matches source derivation",
            rows_equal(c["rank144"], ranking, i))
    put("dyn144_rank", "lever order", [r["lever"] for r in ranking])

    put("dyn144_type", "type row count", len(c["type144"]))
    for i in range(len(c["type144"])):
        put("dyn144_type", f"type row {i + 1} matches source derivation",
            rows_equal(c["type144"], by_type, i))
    solids_ok = True
    faces_ok = True
    for step_name in names:
        s_sum = sum(r["oracle_solids"] for r in by_type
                    if r["step_file"] == step_name)
        f_sum = sum(r["oracle_faces"] for r in by_type
                    if r["step_file"] == step_name)
        if s_sum != num(oracle[step_name], "n_solids"):
            solids_ok = False
        if f_sum != num(oracle[step_name], "n_faces"):
            faces_ok = False
    put("dyn144_type", "type solids per STEP sum to oracle solids",
        solids_ok)
    put("dyn144_type", "type faces per STEP sum to oracle faces", faces_ok)

    cause_words = ("missing_solid_export", *REASONS)
    put("grain_limit", "wave6 per-step header has no face-cause column",
        not any(w in col for col in c["wave6_header"] for w in cause_words))
    put("grain_limit", "wave6 summary header has no step_file column",
        "step_file" not in c["tally_header"])
    put("grain_limit", "wave6 summary has no STEP-named key",
        not any(r["key"] in name_set for r in c["tally_rows"]))
    put("grain_limit", "paired header has no cause column",
        not any("cause" in col for col in c["paired_header"]))
    put("grain_limit", "oracle summary header has no cause column",
        not any("cause" in col for col in c["oracle_header"]))
    put("grain_limit", "join header has no solid-id or cause column",
        not any(col in c["join_header"]
                for col in ("solid_id", "solid_eid", "solid_name",
                            "cause")))
    put("grain_limit", "dyn-144 cause scopes are not STEPs",
        not (scopes & name_set))

    put("integrity", "dyn-144 artifacts unchanged during audit",
        [sha(p) for p in DYN144] == c["target_hashes"])
    return out


def render(rows):
    buf = io.StringIO()
    writer = csv.DictWriter(
        buf,
        fieldnames=["check_id", "category", "description", "expected",
                    "observed", "result"],
        lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def main():
    parser = argparse.ArgumentParser(
        description="dyn-414 recount of dyn-403 (CSV-only)")
    parser.add_argument("--dyn403-csv", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=OUT_PATH)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    checklist_path = args.dyn403_csv or (
        COMMITTED_403 if COMMITTED_403.exists() else MATERIALISED_403)

    wave6_header, wave6 = read_table(PER_STEP_SRC)
    tally_header, tally_rows = read_table(SUMMARY_SRC)
    oracle_header, oracle_all = read_table(ORACLE_SRC)
    join_header, join = read_table(JOIN_SRC)
    paired_header, paired_all = read_table(PAIRED_SRC)
    h144_step, step144 = read_table(DYN144[0])
    h144_type, type144 = read_table(DYN144[1])
    h144_cause, cause144 = read_table(DYN144[2])
    h144_rank, rank144 = read_table(DYN144[3])

    tally = {(r["section"], r["key"]): num(r, "wave6_count")
             for r in tally_rows}
    ctx = {
        "target_hashes": [sha(p) for p in DYN144],
        "wave6_header": wave6_header, "wave6": wave6,
        "tally_header": tally_header, "tally_rows": tally_rows,
        "oracle_header": oracle_header, "oracle_all": oracle_all,
        "join_header": join_header, "join": join,
        "paired_header": paired_header, "paired_all": paired_all,
        "h144_step": h144_step, "step144": step144,
        "h144_type": h144_type, "type144": type144,
        "h144_cause": h144_cause, "cause144": cause144,
        "h144_rank": h144_rank, "rank144": rank144,
        "tally": tally,
        "oracle": {r["step_file"]: r for r in oracle_all},
        "paired_by_step": {r["step_file"]: r for r in paired_all
                           if r["step_file"] != "TOTAL"},
        "names": [r["step_file"] for r in wave6],
        "solids": sum(num(r, "oracle_solids") for r in wave6),
        "paired": sum(num(r, "solids_paired") for r in wave6),
        "faces": sum(num(r, "oracle_faces_total") for r in wave6),
        "matched": sum(num(r, "faces_matched_halfcyl") for r in wave6),
        "missing": tally[("unmatched_reason", "missing_solid_export")],
        "mismatch": sum(tally[("unmatched_reason", x)] for x in REASONS),
    }
    fresh = derive(ctx, rebuild_tables(ctx))
    checklist_sha = sha(checklist_path)
    _, checklist = read_table(checklist_path)

    rows = []
    for entry in checklist:
        key = (entry["category"], entry["description"])
        if key not in fresh:
            raise KeyError(f"unmapped dyn-403 row: {key[0]} / {key[1]}")
        value = fresh[key]
        rows.append({
            "check_id": f"C{len(rows) + 1:03d}",
            "category": entry["category"],
            "description": entry["description"],
            "expected": entry["expected"],
            "observed": value,
            "result": "MATCH" if entry["expected"] == value
            == entry["observed"] else "MISMATCH",
        })

    rendered = render(rows)
    if args.check:
        if not args.out.exists() or args.out.read_text(
                encoding="utf-8") != rendered:
            print(f"dyn-414 checks CSV differs from fresh derivation: "
                  f"{args.out}")
            return 1
    else:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered, encoding="utf-8")

    counts = Counter(r["result"] for r in rows)
    prior = Counter(r["result"] for r in checklist)
    ids = [r["check_id"] for r in checklist]
    want_ids = [f"C{i:03d}" for i in range(1, len(checklist) + 1)]
    inconsistent = sum(1 for r in checklist
                        if r["result"] == "MATCH"
                        and r["expected"] != r["observed"])
    print(f"checks={len(rows)} matches={counts['MATCH']} "
          f"mismatches={counts['MISMATCH']}")
    print(f"dyn403_csv: rows={len(checklist)} "
          f"unique_ids={len(set(ids))} seq_ok={ids == want_ids} "
          f"MATCH={prior['MATCH']} MISMATCH={prior['MISMATCH']} "
          f"match_expected_ne_observed={inconsistent} "
          f"sha256={checklist_sha}")
    print(f"headlines: unpaired_solids={ctx['solids'] - ctx['paired']} "
          f"missing_solid_export_faces={ctx['missing']}")
    for r in rows:
        if r["result"] != "MATCH":
            print(f"  {r['check_id']} {r['category']}: "
                  f"{r['description']} expected={r['expected']} "
                  f"observed={r['observed']}")
    return 1 if counts["MISMATCH"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
