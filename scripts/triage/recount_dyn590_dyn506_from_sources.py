#!/usr/bin/env python3
"""dyn-590: independent recount of dyn-506's dyn-483/dyn-344 recount.

dyn-506 re-derived the TR-1700 export-gap cause ranking of dyn-141 from its
eight committed source CSVs and published 291 checks (290 MATCH + 1
deliberate MISMATCH, C182, the prose of dyn-141's Límites section).  This
script recounts dyn-506 without taking any dyn-506 aggregate as input: every
observed value is recomputed here from the same eight dyn-141 source CSVs,
the estimator being dyn-141's uniform intra-STEP split
(`faces_per_assignment = found_faces / expanded_assignments`,
`estimated_faces(STEP, cause) = failed_assignments(STEP, cause) *
faces_per_assignment(STEP)`).  Arithmetic is exact (`Fraction`); half-up
rounding to 4/9/10 decimals happens only when formatting.

The derivation is keyed by check description, so its order does not depend on
the published file: values are computed in groups and only then matched
against dyn-344's committed checks CSV (the expected side of the comparison,
never an input to any figure).  Orders are compared pairwise: every pair of
causes with strictly different failure counts must keep the same order by
estimated faces; count ties impose none.

The only write is `docs/evidence/data/dyn-590-dyn506-recount-checks.csv`.
Exit 1 by design while C182 is the sole mismatch (same precedent as
dyn-185/dyn-275/dyn-344/dyn-483/dyn-506).  CSV-only, local and light: no
corpus, OCCT, STEP, runtime JSONL or held-out v2 data is read.
"""

from __future__ import annotations

import csv
import hashlib
from collections import Counter, defaultdict
from decimal import ROUND_HALF_UP, Decimal, localcontext
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
EXPECTED = DATA / "dyn-344-dyn275-recount-checks.csv"
OUT = DATA / "dyn-590-dyn506-recount-checks.csv"
DYN141_NOTE = ROOT / "docs" / "evidence" / "2026-12-12-dyn-141-tr1700-export-gap.md"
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


def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def half_up(value: Fraction, places: int) -> str:
    with localcontext() as ctx:
        ctx.prec = 60
        exact = Decimal(value.numerator) / Decimal(value.denominator)
        quantum = Decimal(1).scaleb(-places)
        return format(exact.quantize(quantum, rounding=ROUND_HALF_UP), "f")


def compact(value: Fraction) -> str:
    text = half_up(value, 10)
    return text.rstrip("0").rstrip(".") if "." in text else text


def split_causes(cell: str) -> Counter[str]:
    counts: Counter[str] = Counter()
    for chunk in filter(None, cell.split(";")):
        cause, count = chunk.rsplit(":", 1)
        counts[cause] += int(count)
    return counts


def derive() -> dict[str, str]:
    observed: dict[str, str] = {}

    def put(description: str, value: object) -> None:
        if description in observed:
            raise SystemExit(f"duplicate description: {description!r}")
        observed[description] = str(value)

    for name in SOURCE_CSVS + FIXTURE_CSVS:
        put(f"{name} sha256",
            hashlib.sha256((DATA / name).read_bytes()).hexdigest())
    put(f"{DYN141_NOTE.name} sha256",
        hashlib.sha256(DYN141_NOTE.read_bytes()).hexdigest())

    wave6 = {row["step_file"]: row for row in read_rows(DATA / SOURCE_CSVS[0])}
    summary = read_rows(DATA / SOURCE_CSVS[1])
    join = read_rows(DATA / SOURCE_CSVS[2])
    dev_rows = read_rows(DATA / SOURCE_CSVS[3])
    dyn126 = {row["population"]: row for row in read_rows(DATA / SOURCE_CSVS[4])}
    dyn127 = {row["metric"]: int(row["value"])
              for row in read_rows(DATA / SOURCE_CSVS[5])}
    dyn128 = read_rows(DATA / SOURCE_CSVS[6])
    dyn134 = {row["metric"]: row["value"]
              for row in read_rows(DATA / SOURCE_CSVS[7])}

    summary_causes = {row["key"]: int(row["wave6_count"])
                      for row in summary if row["section"] == "part_failure"}
    missing_export = next(
        int(row["wave6_count"]) for row in summary
        if row["section"] == "unmatched_reason"
        and row["key"] == "missing_solid_export")

    oracle_faces: Counter[str] = Counter()
    found_faces: Counter[str] = Counter()
    unfound_faces: Counter[str] = Counter()
    expanded: Counter[str] = Counter()
    multi_stem_rows = 0
    for row in join:
        step = row["step_file"]
        faces = int(row["n_faces"])
        oracle_faces[step] += faces
        if row["catpart_found"] != "1":
            unfound_faces[step] += faces
            continue
        found_faces[step] += faces
        stems = [stem for stem in row["catpart_stem"].split(";") if stem]
        expanded[step] += len(stems)
        multi_stem_rows += len(stems) > 1

    join_steps = set(oracle_faces)
    if join_steps != set(wave6):
        raise SystemExit("STEP sets differ between oracle join and wave-6")

    put("wave6 per-step rows", len(wave6))
    put("oracle-join rows", len(join))
    put("STEP sets equal (join vs wave6)", sorted(join_steps))
    parts_total = sum(int(row["parts_total"]) for row in wave6.values())
    parts_exported = sum(int(row["parts_exported"]) for row in wave6.values())
    parts_failed = sum(int(row["parts_failed"]) for row in wave6.values())
    put("assignments (parts_total sum)", parts_total)
    put("exported assignments sum", parts_exported)
    put("failed assignments sum", parts_failed)
    put("exported+failed", parts_exported + parts_failed)
    put("exported share pct (4dp)",
        half_up(Fraction(parts_exported, parts_total) * 100, 4))
    put("join expanded assignments == parts_total per STEP (mismatch count)",
        sum(1 for step, row in wave6.items()
            if expanded[step] != int(row["parts_total"])))
    put("join oracle faces == wave6 oracle_faces_total per STEP "
        "(mismatch count)",
        sum(1 for step, row in wave6.items()
            if oracle_faces[step] != int(row["oracle_faces_total"])))
    put("oracle faces total", sum(oracle_faces.values()))
    put("found oracle faces total", sum(found_faces.values()))
    put("not-found oracle faces total", sum(unfound_faces.values()))
    put("found+not-found == oracle total",
        sum(found_faces.values()) + sum(unfound_faces.values()))
    put("join expanded assignments total", sum(expanded.values()))
    put("multi-stem join rows total", multi_stem_rows)
    put("wave6 summary part_failure total", sum(summary_causes.values()))
    put("missing_solid_export faces (wave6 summary)", missing_export)

    faces_per_assignment = {
        step: Fraction(found_faces[step], expanded[step]) for step in wave6
    }
    dyn141_per_step = {row["step_file"]: row
                       for row in read_rows(DATA / FIXTURE_CSVS[0])}
    for step in sorted(wave6):
        row = wave6[step]
        put(f"{step} expanded assignments", expanded[step])
        put(f"{step} found oracle faces", found_faces[step])
        put(f"{step} faces/assignment (4dp)",
            half_up(faces_per_assignment[step], 4))
        put(f"{step} estimated faces behind failed (4dp)",
            half_up(int(row["parts_failed"]) * faces_per_assignment[step], 4))
        put(f"{step} parts_exported", int(row["parts_exported"]))
        put(f"{step} parts_failed", int(row["parts_failed"]))

    cell_assignments: dict[tuple[str, str], int] = {}
    cell_faces: dict[tuple[str, str], Fraction] = {}
    for step in sorted(wave6):
        for cause, count in split_causes(
                wave6[step]["part_failure_causes"]).items():
            cell_assignments[(step, cause)] = count
            cell_faces[(step, cause)] = count * faces_per_assignment[step]

    cause_assignments: Counter[str] = Counter()
    cause_faces: dict[str, Fraction] = defaultdict(Fraction)
    for (step, cause), count in cell_assignments.items():
        cause_assignments[cause] += count
        cause_faces[cause] += cell_faces[(step, cause)]

    put("cause set", sorted(cause_assignments))
    put("cause counts sum", sum(cause_assignments.values()))
    put("(STEP,cause) groups recomputed", len(cell_faces))
    put("(STEP,cause) set", sorted(cell_faces))

    dyn141_cells = {(row["step_file"], row["cause"]): row
                    for row in read_rows(DATA / FIXTURE_CSVS[1])}
    put("(STEP,cause) count cells vs dyn-141 csv (mismatch count)",
        sum(1 for key, row in dyn141_cells.items()
            if cell_assignments.get(key) != int(row["failed_assignments"])))
    put("(STEP,cause) faces cells vs dyn-141 csv 4dp (mismatch count)",
        sum(1 for key, row in dyn141_cells.items()
            if half_up(cell_faces.get(key, Fraction(0)), 4)
            != row["estimated_oracle_faces_behind_cause"]))

    dyn126_sample = int(dyn126["cohort_no_closed_shell"]["sample_size"])
    dyn126_gained = int(dyn126["cohort_no_closed_shell"]["gained_exact"])
    far_in_solid = int(dyn134["far_groups_in_solids"])
    h1_in_solid = (
        int(dyn134["subfamily_h1_decoded_confirmed_in_solid"])
        + int(dyn134["subfamily_h1_decoded_dense_confirmed_in_solid"])
    )
    recovery = {cause: Fraction(0) for cause in CAUSES}
    recovery["no-closed-shell"] = Fraction(dyn126_gained, dyn126_sample)
    scope = {cause: Fraction(0) for cause in CAUSES}
    scope.update({
        "no-closed-shell": Fraction(1),
        "unfitted-faces": Fraction(h1_in_solid, far_in_solid),
        "edge-spline-exceeded": Fraction(1),
    })

    faces_order = sorted(cause_faces,
                         key=lambda cause: (-cause_faces[cause], cause))
    face_rank = {cause: rank + 1 for rank, cause in enumerate(faces_order)}
    for cause in CAUSES:
        faces = cause_faces[cause]
        put(f"{cause} failed assignments", cause_assignments[cause])
        put(f"{cause} wave6-summary part_failure count",
            summary_causes.get(cause))
        put(f"{cause} estimated faces (4dp)", half_up(faces, 4))
        put(f"{cause} share of failed (9dp)",
            half_up(Fraction(cause_assignments[cause], parts_failed), 9))
        put(f"{cause} rank by estimated faces", face_rank[cause])
        put(f"{cause} faces at measured ticket rate (4dp)",
            half_up(faces * recovery[cause], 4))
        put(f"{cause} faces in design scope (4dp)",
            half_up(faces * scope[cause], 4))
        put(f"{cause} faces outside design scope (4dp)",
            half_up(faces - faces * scope[cause], 4))
        put(f"{cause} design scope fraction", compact(scope[cause]))
        put(f"{cause} measured recovery fraction", compact(recovery[cause]))

    count_order = sorted(cause_assignments,
                         key=lambda cause: (-cause_assignments[cause], cause))
    put("full cause order by estimated faces", ">".join(faces_order))
    put("full cause order by failed assignments", ">".join(count_order))
    put("top-3 order by estimated faces", ">".join(faces_order[:3]))
    put("top-3 assignments (279+130+88)",
        sum(cause_assignments[cause] for cause in TOP3))
    put("top-3 share of 507 pct (4dp)",
        half_up(Fraction(sum(cause_assignments[cause] for cause in TOP3),
                         parts_failed) * 100, 4))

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
    put("strict failed-assignment order pairs", len(strict))
    put("pairs with equal failed counts (not ordered)", len(ties))
    put("only strict count-order pair whose faces order is reversed",
        ">".join(reversed_pairs[0]) if reversed_pairs else "")
    put("that pair's order by estimated faces",
        ">".join(sorted(reversed_pairs[0], key=lambda cause:
                        -cause_faces[cause])) if reversed_pairs else "")
    put("dyn-141 Límites ll.196-199: strict count-order pairs whose "
        "estimated-faces order agrees",
        f"{len(strict) - len(reversed_pairs)}/{len(strict)}")

    pool_by_step = sum((Fraction(int(row["parts_failed"]))
                        * faces_per_assignment[step]
                        for step, row in wave6.items()), Fraction(0))
    pool_by_cause = sum(cause_faces.values(), Fraction(0))
    put("failed pool, by STEP route (4dp)", half_up(pool_by_step, 4))
    put("failed pool, by cause route (4dp)", half_up(pool_by_cause, 4))
    put("dyn-141 rounded per-STEP cells sum (4dp)",
        half_up(sum((Fraction(row["estimated_faces_behind_failed"])
                     for row in dyn141_per_step.values()), Fraction(0)), 4))
    put("420361 missing_solid_export minus failed pool (4dp)",
        half_up(Fraction(missing_export) - pool_by_cause, 4))

    residual = [cause for cause in faces_order if cause not in TOP3]
    residual_assignments = sum(cause_assignments[cause] for cause in residual)
    put("causes without a live ticket", len(residual))
    put("assignments in residual causes", residual_assignments)
    put("residual estimated faces (4dp)",
        half_up(sum((cause_faces[cause] for cause in residual),
                    Fraction(0)), 4))
    put("residual share of 507 pct (4dp)",
        half_up(Fraction(residual_assignments, parts_failed) * 100, 4))

    dev_total = sum(int(row["count"]) for row in dev_rows)
    dev_exact = sum(int(row["count"]) for row in dev_rows
                    if row["status"] == "exact_ok")
    dev_non_exact = dev_total - dev_exact
    dev_count: Counter[str] = Counter()
    dev_statuses: dict[str, set[str]] = defaultdict(set)
    for row in dev_rows:
        if row["status"] == "exact_ok":
            continue
        dev_count[row["primary_cause"]] += int(row["count"])
        dev_statuses[row["primary_cause"]].add(row["status"])

    put("dev taxonomy parts total", dev_total)
    put("dev exact_ok parts", dev_exact)
    put("dev non-exact denominator", dev_non_exact)
    put("dev exact_ok pct (4dp)",
        half_up(Fraction(dev_exact, dev_total) * 100, 4))
    put("dev top-3 count", sum(dev_count[cause] for cause in TOP3))
    put("dev top-3 share pct (4dp)",
        half_up(Fraction(sum(dev_count[cause] for cause in TOP3),
                         dev_non_exact) * 100, 4))
    dyn141_dev = read_rows(DATA / FIXTURE_CSVS[3])
    put("dyn-141 dev-compare rows", len(dyn141_dev))
    put("dyn-141 dev-compare has no exact_ok row",
        all(row["cause"] != "exact_ok" for row in dyn141_dev))

    for cause in CAUSES:
        tr_share = Fraction(cause_assignments[cause], parts_failed)
        dev_share = Fraction(dev_count.get(cause, 0), dev_non_exact)
        put(f"{cause} TR failed assignments", cause_assignments[cause])
        put(f"{cause} dev parts", dev_count.get(cause, 0))
        put(f"{cause} TR share (9dp)", half_up(tr_share, 9))
        put(f"{cause} dev share (9dp)", half_up(dev_share, 9))
        put(f"{cause} share delta pp (8dp)",
            half_up(tr_share * 100 - dev_share * 100, 8))
        put(f"{cause} in dev taxonomy", int(dev_count.get(cause, 0) > 0))
        put(f"{cause} dev statuses",
            ";".join(sorted(dev_statuses.get(cause, ()))))

    put("dyn-126 no-closed-shell sample size", dyn126_sample)
    put("dyn-126 no-closed-shell gained exact", dyn126_gained)
    put("dyn-126 measured rate", f"{dyn126_gained}/{dyn126_sample}")
    put("no-closed-shell faces at 6/100 (4dp)",
        half_up(cause_faces["no-closed-shell"]
                * Fraction(dyn126_gained, dyn126_sample), 4))
    put("dyn-127 unfitted sample parts", dyn127["cohort_sample_parts"])
    put("dyn-127 unfitted gained exact", dyn127["cohort_gained_exact"])
    put("dyn-127 measured rate",
        f"{dyn127['cohort_gained_exact']}/{dyn127['cohort_sample_parts']}")
    put("dyn-127 fit_complete (intermediate, not exact)",
        dyn127["cohort_fit_complete"])
    put("dyn-127 far-bearing parts",
        dyn127["cohort_n_class_far_above_tolerance"])
    put("dyn-134 sampled far parts", int(dyn134["sampled_parts"]))
    put("dyn-134 far parts equals dyn-127 far cohort",
        int(dyn134["population_far_parts"]))
    put("dyn-134 far groups", int(dyn134["far_groups"]))
    put("dyn-134 in-solid far groups", far_in_solid)
    put("dyn-134 in-solid + outside far groups",
        far_in_solid + int(dyn134["far_groups_outside_solids"]))
    put("dyn-134p2 H1 in-solid groups", h1_in_solid)
    put("dyn-134p2 H1 scope groups", f"{h1_in_solid}/{far_in_solid}")
    put("dyn-134p2 H1 scope fraction (10dp)",
        half_up(Fraction(h1_in_solid, far_in_solid), 10))
    unfitted_in_scope = (cause_faces["unfitted-faces"]
                         * Fraction(h1_in_solid, far_in_solid))
    put("unfitted faces in dyn-134p2 scope (4dp)",
        half_up(unfitted_in_scope, 4))
    put("unfitted faces outside dyn-134p2 scope (4dp)",
        half_up(cause_faces["unfitted-faces"] - unfitted_in_scope, 4))
    put("dyn-128 edge-spline census parts", len(dyn128))
    put("dyn-128 census refused parts",
        sum(1 for row in dyn128 if row["status"] == "refused"))

    md_step = "MD-Compart-02A-mtu"
    md_cell = (md_step, "loop-role-undecided")
    put("MD-Compart found faces", found_faces[md_step])
    put("MD-Compart expanded assignments", expanded[md_step])
    put("MD-Compart faces/assignment (4dp)",
        half_up(faces_per_assignment[md_step], 4))
    put("MD-Compart loop-role assignments", cell_assignments[md_cell])
    put("MD-Compart loop-role faces (4dp)", half_up(cell_faces[md_cell], 4))
    put("MD-Medio loop-role faces (4dp)",
        half_up(cell_faces[("MD-Medio-Stern", "loop-role-undecided")], 4))
    put("MD-MTU loop-role faces (4dp)",
        half_up(cell_faces[("MD-MTU-16V-652-MB81", "loop-role-undecided")], 4))
    put("loop-role assignments", cause_assignments["loop-role-undecided"])
    put("loop-role STEPs",
        len({step for (step, cause) in cell_assignments
             if cause == "loop-role-undecided"}))
    put("loop-role total faces (4dp)",
        half_up(cause_faces["loop-role-undecided"], 4))
    put("MD-Compart share of loop-role faces pct (4dp)",
        half_up(cell_faces[md_cell]
                / cause_faces["loop-role-undecided"] * 100, 4))

    dyn185 = read_rows(DATA / FIXTURE_CSVS[4])
    dyn185_bad = [row for row in dyn185 if row["result"] != "MATCH"]
    put("dyn-185 checks rows", len(dyn185))
    put("dyn-185 MATCH rows",
        sum(1 for row in dyn185 if row["result"] == "MATCH"))
    put("dyn-185 MISMATCH rows", len(dyn185_bad))
    put("dyn-185 mismatch id/category",
        f"{dyn185_bad[0]['check_id']}/{dyn185_bad[0]['category']}"
        if len(dyn185_bad) == 1 else "unexpected")
    put("dyn-185 C109 observed equals derived MD-Compart loop-role cell "
        "(4dp)",
        dyn185_bad[0]["observed"] if len(dyn185_bad) == 1 else "missing")

    return observed


def assemble() -> list[dict[str, str]]:
    claims = read_rows(EXPECTED)
    derived = derive()
    claim_descriptions = {claim["description"] for claim in claims}
    if claim_descriptions != set(derived):
        missing = sorted(claim_descriptions - set(derived))
        extra = sorted(set(derived) - claim_descriptions)
        raise SystemExit(f"structure drift: missing {missing}, extra {extra}")
    result = []
    for claim in claims:
        observed = derived[claim["description"]]
        result.append({
            "check_id": claim["check_id"],
            "category": claim["category"],
            "description": claim["description"],
            "expected": claim["expected"],
            "observed": observed,
            "result": "MATCH" if claim["expected"] == observed else "MISMATCH",
        })
    return result


def main() -> int:
    result = assemble()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(result)

    tally = Counter(row["result"] for row in result)
    print(f"dyn-590 recount: {len(result)} checks, {tally['MATCH']} MATCH, "
          f"{tally['MISMATCH']} MISMATCH")
    for row in result:
        if row["result"] == "MISMATCH":
            print(f"MISMATCH {row['check_id']} [{row['category']}] "
                  f"{row['description']}: expected {row['expected']}, "
                  f"observed {row['observed']}")
    return 1 if tally["MISMATCH"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
