#!/usr/bin/env python3
"""dyn-506: independent recount of dyn-483's dyn-344 recount, from dyn-141 sources.

dyn-483 re-verified dyn-344's 291 checks (290 MATCH + 1 deliberate MISMATCH,
C182, the prose of dyn-141's Límites section) and published a checks CSV
byte-identical to dyn-344's and dyn-275's.  This script does not read any
dyn-483 output: it re-derives the TR-1700 export-gap cause ranking directly
from the eight committed source CSVs of dyn-141 and compares each re-derived
figure with the corresponding cell of dyn-344's published checks CSV (the
expected side of the comparison, never an input to the derivation).

Estimator (unchanged from dyn-141): within a STEP the failed pool is spread
uniformly, `faces_per_assignment = found_faces / expanded_assignments` and
`estimated_faces(STEP, cause) = failed_assignments(STEP, cause) *
faces_per_assignment(STEP)`.  All arithmetic is exact (`Fraction`); half-up
rounding to 4/9/10 decimals happens only when formatting.  Orders are
compared pairwise: every pair of causes with strictly different failure
counts must keep the same order by estimated faces; count ties impose none.

The only write is `docs/evidence/data/dyn-506-dyn483-recount-checks.csv`.
Exit 1 by design while C182 is the sole mismatch (same precedent as
dyn-185/dyn-275/dyn-344).  CSV-only, local and light: no corpus, OCCT, STEP,
runtime JSONL or held-out v2 data is read.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
from collections import Counter, defaultdict
from decimal import ROUND_HALF_UP, Decimal, localcontext
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
EXPECTED = DATA / "dyn-344-dyn275-recount-checks.csv"
OUT = DATA / "dyn-506-dyn483-recount-checks.csv"
FIELDS = ["check_id", "category", "description", "expected", "observed",
          "result"]

SOURCE_CSVS = (
    "issue83-wave6-per-step.csv",
    "issue83-wave6-summary.csv",
    "catia-step-oracle-join.csv",
    "dyn-125-dev-taxonomy.csv",
    "dyn-126-summary.csv",
    "dyn-127-run-summary.csv",
    "dyn-128-edge-spline-parts.csv",
    "dyn-134-far-summary.csv",
)
FIXTURE_CSVS = (
    "dyn-141-per-step.csv",
    "dyn-141-per-step-cause.csv",
    "dyn-141-cause-ranking.csv",
    "dyn-141-dev-compare.csv",
    "dyn-185-dyn141-recount-checks.csv",
)
DYN141_NOTE = ROOT / "docs" / "evidence" / "2026-12-12-dyn-141-tr1700-export-gap.md"

CAUSES = (
    "no-closed-shell",
    "unfitted-faces",
    "edge-spline-exceeded",
    "loop-role-undecided",
    "corner-refit-degenerate",
    "corner-refit-shift-exceeded",
    "timeout",
    "unsupported-surface",
)
TOP3 = CAUSES[:3]


def rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def half_up(value: Fraction, places: int) -> str:
    with localcontext() as ctx:
        ctx.prec = 60
        scaled = Decimal(value.numerator) / Decimal(value.denominator)
        quantum = Decimal(1).scaleb(-places)
        return format(scaled.quantize(quantum, rounding=ROUND_HALF_UP), "f")


def compact(value: Fraction) -> str:
    text = half_up(value, 10)
    return text.rstrip("0").rstrip(".") if "." in text else text


def cause_counts(cell: str) -> Counter[str]:
    counts: Counter[str] = Counter()
    for chunk in filter(None, cell.split(";")):
        cause, count = chunk.rsplit(":", 1)
        counts[cause] += int(count)
    return counts


class Ledger:
    def __init__(self) -> None:
        self.entries: list[tuple[str, str, str]] = []

    def add(self, category: str, description: str, value: object) -> None:
        self.entries.append((category, description, str(value)))


def derive() -> list[tuple[str, str, str]]:
    ledger = Ledger()
    add = ledger.add

    for name in SOURCE_CSVS + FIXTURE_CSVS:
        add("file_hash", f"{name} sha256",
            hashlib.sha256((DATA / name).read_bytes()).hexdigest())
    add("file_hash", f"{DYN141_NOTE.name} sha256",
        hashlib.sha256(DYN141_NOTE.read_bytes()).hexdigest())

    wave6 = {row["step_file"]: row for row in rows(DATA / SOURCE_CSVS[0])}
    summary = rows(DATA / SOURCE_CSVS[1])
    join = rows(DATA / SOURCE_CSVS[2])
    dev_rows = rows(DATA / SOURCE_CSVS[3])
    dyn126 = {row["population"]: row for row in rows(DATA / SOURCE_CSVS[4])}
    dyn127 = {row["metric"]: int(row["value"])
              for row in rows(DATA / SOURCE_CSVS[5])}
    dyn128 = rows(DATA / SOURCE_CSVS[6])
    dyn134 = {row["metric"]: row["value"] for row in rows(DATA / SOURCE_CSVS[7])}

    summary_failures = {row["key"]: int(row["wave6_count"])
                        for row in summary if row["section"] == "part_failure"}
    missing_export = next(
        int(row["wave6_count"]) for row in summary
        if row["section"] == "unmatched_reason"
        and row["key"] == "missing_solid_export")

    faces_total: Counter[str] = Counter()
    faces_found: Counter[str] = Counter()
    faces_unfound: Counter[str] = Counter()
    assignments: Counter[str] = Counter()
    multi_stem = 0
    for row in join:
        step = row["step_file"]
        n = int(row["n_faces"])
        faces_total[step] += n
        if row["catpart_found"] == "1":
            faces_found[step] += n
            stems = [stem for stem in row["catpart_stem"].split(";") if stem]
            assignments[step] += len(stems)
            multi_stem += len(stems) > 1
        else:
            faces_unfound[step] += n

    add("population", "wave6 per-step rows", len(wave6))
    add("population", "oracle-join rows", len(join))
    add("population", "STEP sets equal (join vs wave6)", sorted(faces_total))
    total_assignments = sum(int(row["parts_total"]) for row in wave6.values())
    exported = sum(int(row["parts_exported"]) for row in wave6.values())
    failed = sum(int(row["parts_failed"]) for row in wave6.values())
    add("population", "assignments (parts_total sum)", total_assignments)
    add("population", "exported assignments sum", exported)
    add("population", "failed assignments sum", failed)
    add("population", "exported+failed", exported + failed)
    add("population", "exported share pct (4dp)",
        half_up(Fraction(exported, total_assignments) * 100, 4))
    add("population", "join expanded assignments == parts_total per STEP "
        "(mismatch count)",
        sum(1 for step, row in wave6.items()
            if assignments[step] != int(row["parts_total"])))
    add("population", "join oracle faces == wave6 oracle_faces_total per STEP "
        "(mismatch count)",
        sum(1 for step, row in wave6.items()
            if faces_total[step] != int(row["oracle_faces_total"])))
    add("population", "oracle faces total", sum(faces_total.values()))
    add("population", "found oracle faces total", sum(faces_found.values()))
    add("population", "not-found oracle faces total",
        sum(faces_unfound.values()))
    add("population", "found+not-found == oracle total",
        sum(faces_found.values()) + sum(faces_unfound.values()))
    add("population", "join expanded assignments total",
        sum(assignments.values()))
    add("population", "multi-stem join rows total", multi_stem)
    add("population", "wave6 summary part_failure total",
        sum(summary_failures.values()))
    add("population", "missing_solid_export faces (wave6 summary)",
        missing_export)

    per_assignment = {step: Fraction(faces_found[step], assignments[step])
                      for step in wave6}
    dyn141_per_step = {row["step_file"]: row
                       for row in rows(DATA / FIXTURE_CSVS[0])}
    for step in sorted(wave6):
        row = wave6[step]
        add("per_step", f"{step} expanded assignments", assignments[step])
        add("per_step", f"{step} found oracle faces", faces_found[step])
        add("per_step", f"{step} faces/assignment (4dp)",
            half_up(per_assignment[step], 4))
        add("per_step", f"{step} estimated faces behind failed (4dp)",
            half_up(int(row["parts_failed"]) * per_assignment[step], 4))
        add("per_step", f"{step} parts_exported", int(row["parts_exported"]))
        add("per_step", f"{step} parts_failed", int(row["parts_failed"]))

    cell_assignments: dict[tuple[str, str], int] = {}
    cell_faces: dict[tuple[str, str], Fraction] = {}
    for step in sorted(wave6):
        for cause, count in cause_counts(
                wave6[step]["part_failure_causes"]).items():
            cell_assignments[(step, cause)] = count
            cell_faces[(step, cause)] = count * per_assignment[step]

    cause_assignments: Counter[str] = Counter()
    cause_faces: dict[str, Fraction] = defaultdict(Fraction)
    for (step, cause), count in cell_assignments.items():
        cause_assignments[cause] += count
        cause_faces[cause] += cell_faces[(step, cause)]

    add("cause", "cause set", sorted(cause_assignments))
    add("cause", "cause counts sum", sum(cause_assignments.values()))
    add("cells", "(STEP,cause) groups recomputed", len(cell_faces))
    add("cells", "(STEP,cause) set", sorted(cell_faces))

    dyn141_cells = {(row["step_file"], row["cause"]): row
                    for row in rows(DATA / FIXTURE_CSVS[1])}
    add("cells", "(STEP,cause) count cells vs dyn-141 csv (mismatch count)",
        sum(1 for key, row in dyn141_cells.items()
            if cell_assignments.get(key) != int(row["failed_assignments"])))
    add("cells", "(STEP,cause) faces cells vs dyn-141 csv 4dp (mismatch count)",
        sum(1 for key, row in dyn141_cells.items()
            if half_up(cell_faces.get(key, Fraction(0)), 4)
            != row["estimated_oracle_faces_behind_cause"]))

    dyn126_sample = int(dyn126["cohort_no_closed_shell"]["sample_size"])
    dyn126_gained = int(dyn126["cohort_no_closed_shell"]["gained_exact"])
    far_in_solid = int(dyn134["far_groups_in_solids"])
    h1_in_solid = (int(dyn134["subfamily_h1_decoded_confirmed_in_solid"])
                   + int(dyn134["subfamily_h1_decoded_dense_confirmed_in_solid"]))
    recovery = {cause: Fraction(0) for cause in CAUSES}
    recovery["no-closed-shell"] = Fraction(dyn126_gained, dyn126_sample)
    scope = {cause: Fraction(0) for cause in CAUSES}
    scope.update({
        "no-closed-shell": Fraction(1),
        "unfitted-faces": Fraction(h1_in_solid, far_in_solid),
        "edge-spline-exceeded": Fraction(1),
    })

    faces_order = sorted(cause_faces, key=lambda cause:
                         (-cause_faces[cause], cause))
    face_rank = {cause: index + 1 for index, cause in enumerate(faces_order)}
    for cause in CAUSES:
        faces = cause_faces[cause]
        add("cause", f"{cause} failed assignments", cause_assignments[cause])
        add("cause", f"{cause} wave6-summary part_failure count",
            summary_failures.get(cause))
        add("cause", f"{cause} estimated faces (4dp)", half_up(faces, 4))
        add("cause", f"{cause} share of failed (9dp)",
            half_up(Fraction(cause_assignments[cause], failed), 9))
        add("cause", f"{cause} rank by estimated faces", face_rank[cause])
        add("cause", f"{cause} faces at measured ticket rate (4dp)",
            half_up(faces * recovery[cause], 4))
        add("cause", f"{cause} faces in design scope (4dp)",
            half_up(faces * scope[cause], 4))
        add("cause", f"{cause} faces outside design scope (4dp)",
            half_up(faces - faces * scope[cause], 4))
        add("cause", f"{cause} design scope fraction", compact(scope[cause]))
        add("cause", f"{cause} measured recovery fraction",
            compact(recovery[cause]))

    count_order = sorted(cause_assignments, key=lambda cause:
                         (-cause_assignments[cause], cause))
    add("ranking", "full cause order by estimated faces",
        ">".join(faces_order))
    add("ranking", "full cause order by failed assignments",
        ">".join(count_order))
    add("ranking", "top-3 order by estimated faces",
        ">".join(faces_order[:3]))
    add("ranking", "top-3 assignments (279+130+88)",
        sum(cause_assignments[cause] for cause in TOP3))
    add("ranking", "top-3 share of 507 pct (4dp)",
        half_up(Fraction(sum(cause_assignments[cause] for cause in TOP3),
                         failed) * 100, 4))

    strict = [(first, second)
              for index, first in enumerate(count_order)
              for second in count_order[index + 1:]
              if cause_assignments[first] > cause_assignments[second]]
    ties = [(first, second)
            for index, first in enumerate(count_order)
            for second in count_order[index + 1:]
            if cause_assignments[first] == cause_assignments[second]]
    reversed_pairs = [(first, second) for first, second in strict
                      if cause_faces[first] < cause_faces[second]]
    add("ranking", "strict failed-assignment order pairs", len(strict))
    add("ranking", "pairs with equal failed counts (not ordered)", len(ties))
    add("ranking", "only strict count-order pair whose faces order is reversed",
        ">".join(reversed_pairs[0]) if reversed_pairs else "")
    add("ranking", "that pair's order by estimated faces",
        ">".join(sorted(reversed_pairs[0], key=lambda cause:
                        -cause_faces[cause])) if reversed_pairs else "")
    add("ranking_prose",
        "dyn-141 Límites ll.196-199: strict count-order pairs whose "
        "estimated-faces order agrees",
        f"{len(strict) - len(reversed_pairs)}/{len(strict)}")

    pool_by_step = sum((Fraction(int(row["parts_failed"]))
                        * per_assignment[step] for step, row in wave6.items()),
                       Fraction(0))
    pool_by_cause = sum(cause_faces.values(), Fraction(0))
    add("pool", "failed pool, by STEP route (4dp)", half_up(pool_by_step, 4))
    add("pool", "failed pool, by cause route (4dp)", half_up(pool_by_cause, 4))
    add("pool", "dyn-141 rounded per-STEP cells sum (4dp)",
        half_up(sum((Fraction(row["estimated_faces_behind_failed"])
                     for row in dyn141_per_step.values()), Fraction(0)), 4))
    add("pool", "420361 missing_solid_export minus failed pool (4dp)",
        half_up(Fraction(missing_export) - pool_by_cause, 4))

    residual = [cause for cause in faces_order if cause not in TOP3]
    residual_assignments = sum(cause_assignments[cause] for cause in residual)
    add("residual", "causes without a live ticket", len(residual))
    add("residual", "assignments in residual causes", residual_assignments)
    add("residual", "residual estimated faces (4dp)",
        half_up(sum((cause_faces[cause] for cause in residual),
                    Fraction(0)), 4))
    add("residual", "residual share of 507 pct (4dp)",
        half_up(Fraction(residual_assignments, failed) * 100, 4))

    dev_total = sum(int(row["count"]) for row in dev_rows)
    dev_exact = sum(int(row["count"]) for row in dev_rows
                    if row["status"] == "exact_ok")
    dev_non_exact = dev_total - dev_exact
    dev_count: Counter[str] = Counter()
    dev_statuses: dict[str, set[str]] = defaultdict(set)
    for row in dev_rows:
        if row["status"] != "exact_ok":
            dev_count[row["primary_cause"]] += int(row["count"])
            dev_statuses[row["primary_cause"]].add(row["status"])

    add("dev", "dev taxonomy parts total", dev_total)
    add("dev", "dev exact_ok parts", dev_exact)
    add("dev", "dev non-exact denominator", dev_non_exact)
    add("dev", "dev exact_ok pct (4dp)",
        half_up(Fraction(dev_exact, dev_total) * 100, 4))
    add("dev", "dev top-3 count", sum(dev_count[cause] for cause in TOP3))
    add("dev", "dev top-3 share pct (4dp)",
        half_up(Fraction(sum(dev_count[cause] for cause in TOP3),
                         dev_non_exact) * 100, 4))
    dyn141_dev = rows(DATA / FIXTURE_CSVS[3])
    add("dev", "dyn-141 dev-compare rows", len(dyn141_dev))
    add("dev", "dyn-141 dev-compare has no exact_ok row",
        all(row["cause"] != "exact_ok" for row in dyn141_dev))

    for cause in CAUSES:
        tr_share = Fraction(cause_assignments[cause], failed)
        dev_share = Fraction(dev_count.get(cause, 0), dev_non_exact)
        add("dev", f"{cause} TR failed assignments", cause_assignments[cause])
        add("dev", f"{cause} dev parts", dev_count.get(cause, 0))
        add("dev", f"{cause} TR share (9dp)", half_up(tr_share, 9))
        add("dev", f"{cause} dev share (9dp)", half_up(dev_share, 9))
        add("dev", f"{cause} share delta pp (8dp)",
            half_up(tr_share * 100 - dev_share * 100, 8))
        add("dev", f"{cause} in dev taxonomy", int(dev_count.get(cause, 0) > 0))
        add("dev", f"{cause} dev statuses",
            ";".join(sorted(dev_statuses.get(cause, ()))))

    add("ticket", "dyn-126 no-closed-shell sample size", dyn126_sample)
    add("ticket", "dyn-126 no-closed-shell gained exact", dyn126_gained)
    add("ticket", "dyn-126 measured rate", f"{dyn126_gained}/{dyn126_sample}")
    add("ticket", "no-closed-shell faces at 6/100 (4dp)",
        half_up(cause_faces["no-closed-shell"]
                * Fraction(dyn126_gained, dyn126_sample), 4))
    add("ticket", "dyn-127 unfitted sample parts",
        dyn127["cohort_sample_parts"])
    add("ticket", "dyn-127 unfitted gained exact", dyn127["cohort_gained_exact"])
    add("ticket", "dyn-127 measured rate",
        f"{dyn127['cohort_gained_exact']}/{dyn127['cohort_sample_parts']}")
    add("ticket", "dyn-127 fit_complete (intermediate, not exact)",
        dyn127["cohort_fit_complete"])
    add("ticket", "dyn-127 far-bearing parts",
        dyn127["cohort_n_class_far_above_tolerance"])
    add("ticket", "dyn-134 sampled far parts", int(dyn134["sampled_parts"]))
    add("ticket", "dyn-134 far parts equals dyn-127 far cohort",
        int(dyn134["population_far_parts"]))
    add("ticket", "dyn-134 far groups", int(dyn134["far_groups"]))
    add("ticket", "dyn-134 in-solid far groups", far_in_solid)
    add("ticket", "dyn-134 in-solid + outside far groups",
        far_in_solid + int(dyn134["far_groups_outside_solids"]))
    add("ticket", "dyn-134p2 H1 in-solid groups", h1_in_solid)
    add("ticket", "dyn-134p2 H1 scope groups",
        f"{h1_in_solid}/{far_in_solid}")
    add("ticket", "dyn-134p2 H1 scope fraction (10dp)",
        half_up(Fraction(h1_in_solid, far_in_solid), 10))
    unfitted_in_scope = (cause_faces["unfitted-faces"]
                         * Fraction(h1_in_solid, far_in_solid))
    add("ticket", "unfitted faces in dyn-134p2 scope (4dp)",
        half_up(unfitted_in_scope, 4))
    add("ticket", "unfitted faces outside dyn-134p2 scope (4dp)",
        half_up(cause_faces["unfitted-faces"] - unfitted_in_scope, 4))
    add("ticket", "dyn-128 edge-spline census parts", len(dyn128))
    add("ticket", "dyn-128 census refused parts",
        sum(1 for row in dyn128 if row["status"] == "refused"))

    md_step = "MD-Compart-02A-mtu"
    md_cell = (md_step, "loop-role-undecided")
    add("md_compart", "MD-Compart found faces", faces_found[md_step])
    add("md_compart", "MD-Compart expanded assignments", assignments[md_step])
    add("md_compart", "MD-Compart faces/assignment (4dp)",
        half_up(per_assignment[md_step], 4))
    add("md_compart", "MD-Compart loop-role assignments",
        cell_assignments[md_cell])
    add("md_compart", "MD-Compart loop-role faces (4dp)",
        half_up(cell_faces[md_cell], 4))
    add("md_compart", "MD-Medio loop-role faces (4dp)",
        half_up(cell_faces[("MD-Medio-Stern", "loop-role-undecided")], 4))
    add("md_compart", "MD-MTU loop-role faces (4dp)",
        half_up(cell_faces[("MD-MTU-16V-652-MB81", "loop-role-undecided")], 4))
    add("md_compart", "loop-role assignments",
        cause_assignments["loop-role-undecided"])
    add("md_compart", "loop-role STEPs",
        len({step for (step, cause) in cell_assignments
             if cause == "loop-role-undecided"}))
    add("md_compart", "loop-role total faces (4dp)",
        half_up(cause_faces["loop-role-undecided"], 4))
    add("md_compart", "MD-Compart share of loop-role faces pct (4dp)",
        half_up(cell_faces[md_cell]
                / cause_faces["loop-role-undecided"] * 100, 4))

    dyn185 = rows(DATA / FIXTURE_CSVS[4])
    dyn185_bad = [row for row in dyn185 if row["result"] != "MATCH"]
    add("dyn185", "dyn-185 checks rows", len(dyn185))
    add("dyn185", "dyn-185 MATCH rows",
        sum(1 for row in dyn185 if row["result"] == "MATCH"))
    add("dyn185", "dyn-185 MISMATCH rows", len(dyn185_bad))
    add("dyn185", "dyn-185 mismatch id/category",
        f"{dyn185_bad[0]['check_id']}/{dyn185_bad[0]['category']}"
        if len(dyn185_bad) == 1 else "unexpected")
    add("dyn185", "dyn-185 C109 observed equals derived MD-Compart "
        "loop-role cell (4dp)",
        dyn185_bad[0]["observed"] if len(dyn185_bad) == 1 else "missing")

    return ledger.entries


def assemble() -> list[dict[str, str]]:
    expected = rows(EXPECTED)
    derived = derive()
    if len(derived) != len(expected):
        raise SystemExit(f"structure drift: derived {len(derived)}, "
                         f"expected {len(expected)}")
    result = []
    for claim, (category, description, observed) in zip(expected, derived):
        if (claim["category"], claim["description"]) != (category, description):
            raise SystemExit(
                f"structure drift at {claim['check_id']}: expected "
                f"{claim['category']}/{claim['description']!r}, derived "
                f"{category}/{description!r}")
        result.append({
            "check_id": claim["check_id"],
            "category": category,
            "description": description,
            "expected": claim["expected"],
            "observed": observed,
            "result": "MATCH" if claim["expected"] == observed else "MISMATCH",
        })
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()

    result = assemble()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(result)

    tally = Counter(row["result"] for row in result)
    print(f"dyn-506 recount: {len(result)} checks, {tally['MATCH']} MATCH, "
          f"{tally['MISMATCH']} MISMATCH")
    for row in result:
        if row["result"] == "MISMATCH":
            print(f"MISMATCH {row['check_id']} [{row['category']}] "
                  f"{row['description']}: expected {row['expected']}, "
                  f"observed {row['observed']}")
    return 1 if tally["MISMATCH"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
