#!/usr/bin/env python3
"""dyn-344: independent recount of dyn-275's dyn-141 cause-ranking recount.

dyn-275 re-derived the TR-1700 export-gap cause ranking of dyn-141 and
published 291 checks with one deliberate prose mismatch (C182): dyn-141's
Límites sentence claims the full ranking order coincides with the
failed-assignment order, but ``timeout`` (2 failures) has fewer estimated
faces than ``corner-refit-shift-exceeded`` (1 failure) because their
assignments sit in STEPs with different faces per assignment.

This script repeats that derivation from the eight committed source CSVs of
dyn-141 (wave-6 per STEP, wave-6 summary, CATIA STEP/oracle join, dyn-125
dev taxonomy, dyn-126/127/128/134 ticket summaries) and compares every
re-derived figure against the cell dyn-275 published.  No dyn-275 aggregate
is used as an input: its checks CSV is the expected side of the comparison,
and the dyn-141 CSVs plus the note are claim-side fixtures only.

Estimator, unchanged from dyn-141 and dyn-275: within a STEP the failed
pool is spread uniformly, ``faces_per_assignment = found_faces /
expanded_assignments`` and ``estimated_faces(STEP, cause) =
failed_assignments(STEP, cause) * faces_per_assignment(STEP)``.  Arithmetic
is exact (``Fraction``); rounding to 4/9/10 decimals is half-up and applies
only when formatting.  Two orders are compared pairwise: for each pair of
causes with strictly different failure counts the faces order must agree;
the 2 tie pairs impose no order.  That is the only place the output is
allowed to disagree with dyn-275, and it does at C182.

The only write is ``docs/evidence/data/dyn-344-dyn275-recount-checks.csv``.
Exit 1 by design while C182 is the sole mismatch (precedent: dyn-164,
dyn-185, dyn-275).  No corpus payload, STEP file, runtime JSONL or held-out
v2 data is read; no dyn-275 or dyn-141 artifact is edited.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
from collections import Counter, defaultdict
from decimal import Decimal, ROUND_HALF_UP, localcontext
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
DYN275_CLAIMS = DATA / "dyn-275-dyn141-recount-checks.csv"
OUT = DATA / "dyn-344-dyn275-recount-checks.csv"
FIELDS = ["check_id", "category", "description", "expected", "observed",
          "result"]

SOURCES = (
    "issue83-wave6-per-step.csv",
    "issue83-wave6-summary.csv",
    "catia-step-oracle-join.csv",
    "dyn-125-dev-taxonomy.csv",
    "dyn-126-summary.csv",
    "dyn-127-run-summary.csv",
    "dyn-128-edge-spline-parts.csv",
    "dyn-134-far-summary.csv",
)
CLAIM_FILES = (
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


def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def rounded(value: Fraction, places: int) -> str:
    with localcontext() as ctx:
        ctx.prec = 60
        scaled = Decimal(value.numerator) / Decimal(value.denominator)
        return format(scaled.quantize(Decimal(1).scaleb(-places),
                                      rounding=ROUND_HALF_UP), "f")


def compact(value: Fraction) -> str:
    text = rounded(value, 10)
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def split_causes(cell: str) -> Counter[str]:
    counts: Counter[str] = Counter()
    for chunk in cell.split(";"):
        if chunk:
            cause, count = chunk.rsplit(":", 1)
            counts[cause] += int(count)
    return counts


def derived_checks() -> list[tuple[str, str, str]]:
    """Every figure re-derived from the eight source CSVs, in claim order."""
    out: list[tuple[str, str, str]] = []

    def add(category: str, description: str, value: object) -> None:
        out.append((category, description, str(value)))

    for name in SOURCES:
        path = DATA / name
        add("file_hash", f"{name} sha256",
            hashlib.sha256(path.read_bytes()).hexdigest())
    for name in CLAIM_FILES:
        path = DATA / name
        add("file_hash", f"{name} sha256",
            hashlib.sha256(path.read_bytes()).hexdigest())
    add("file_hash", f"{DYN141_NOTE.name} sha256",
        hashlib.sha256(DYN141_NOTE.read_bytes()).hexdigest())

    wave6 = {row["step_file"]: row
             for row in read_rows(DATA / SOURCES[0])}
    summary = read_rows(DATA / SOURCES[1])
    join = read_rows(DATA / SOURCES[2])

    failed_by_section = {row["key"]: int(row["wave6_count"])
                         for row in summary
                         if row["section"] == "part_failure"}
    missing_export = next(
        int(row["wave6_count"]) for row in summary
        if row["section"] == "unmatched_reason"
        and row["key"] == "missing_solid_export")

    dyn126 = {row["population"]: row
              for row in read_rows(DATA / SOURCES[4])}
    dyn127 = {row["metric"]: int(row["value"])
              for row in read_rows(DATA / SOURCES[5])}
    dyn134 = {row["metric"]: row["value"]
              for row in read_rows(DATA / SOURCES[7])}

    # --- join aggregation, row by row -------------------------------------
    oracle_faces: Counter[str] = Counter()
    found_faces: Counter[str] = Counter()
    unfound_faces: Counter[str] = Counter()
    expanded_assignments: Counter[str] = Counter()
    multi_stem_rows = 0
    for row in join:
        step = row["step_file"]
        faces = int(row["n_faces"])
        oracle_faces[step] += faces
        if row["catpart_found"] == "1":
            found_faces[step] += faces
            stems = [stem for stem in row["catpart_stem"].split(";")
                     if stem]
            expanded_assignments[step] += len(stems)
            multi_stem_rows += len(stems) > 1
        else:
            unfound_faces[step] += faces

    add("population", "wave6 per-step rows", len(wave6))
    add("population", "oracle-join rows", len(join))
    add("population", "STEP sets equal (join vs wave6)",
        sorted(oracle_faces))
    assignments = sum(int(row["parts_total"]) for row in wave6.values())
    exported = sum(int(row["parts_exported"]) for row in wave6.values())
    failed = sum(int(row["parts_failed"]) for row in wave6.values())
    add("population", "assignments (parts_total sum)", assignments)
    add("population", "exported assignments sum", exported)
    add("population", "failed assignments sum", failed)
    add("population", "exported+failed", exported + failed)
    add("population", "exported share pct (4dp)",
        rounded(Fraction(exported, assignments) * 100, 4))
    add("population", "join expanded assignments == parts_total per STEP "
        "(mismatch count)",
        sum(1 for step, row in wave6.items()
            if expanded_assignments[step] != int(row["parts_total"])))
    add("population", "join oracle faces == wave6 oracle_faces_total "
        "per STEP (mismatch count)",
        sum(1 for step, row in wave6.items()
            if oracle_faces[step] != int(row["oracle_faces_total"])))
    add("population", "oracle faces total", sum(oracle_faces.values()))
    add("population", "found oracle faces total", sum(found_faces.values()))
    add("population", "not-found oracle faces total",
        sum(unfound_faces.values()))
    add("population", "found+not-found == oracle total",
        sum(found_faces.values()) + sum(unfound_faces.values()))
    add("population", "join expanded assignments total",
        sum(expanded_assignments.values()))
    add("population", "multi-stem join rows total", multi_stem_rows)
    add("population", "wave6 summary part_failure total",
        sum(failed_by_section.values()))
    add("population", "missing_solid_export faces (wave6 summary)",
        missing_export)

    # --- uniform estimator, per STEP --------------------------------------
    faces_per_assignment = {
        step: Fraction(found_faces[step], expanded_assignments[step])
        for step in wave6
    }
    per_step_claim = {row["step_file"]: row
                      for row in read_rows(DATA / CLAIM_FILES[0])}
    for step in sorted(wave6):
        row = wave6[step]
        add("per_step", f"{step} expanded assignments",
            expanded_assignments[step])
        add("per_step", f"{step} found oracle faces", found_faces[step])
        add("per_step", f"{step} faces/assignment (4dp)",
            rounded(faces_per_assignment[step], 4))
        add("per_step", f"{step} estimated faces behind failed (4dp)",
            rounded(int(row["parts_failed"])
                    * faces_per_assignment[step], 4))
        add("per_step", f"{step} parts_exported", int(row["parts_exported"]))
        add("per_step", f"{step} parts_failed", int(row["parts_failed"]))

    # --- (STEP, cause) cells and cause totals -----------------------------
    cell_count: dict[tuple[str, str], int] = {}
    cell_faces: dict[tuple[str, str], Fraction] = {}
    for step in sorted(wave6):
        for cause, count in split_causes(
                wave6[step]["part_failure_causes"]).items():
            cell_count[(step, cause)] = count
            cell_faces[(step, cause)] = (
                count * faces_per_assignment[step])

    cause_count: Counter[str] = Counter()
    cause_faces: dict[str, Fraction] = defaultdict(Fraction)
    for (step, cause), count in cell_count.items():
        cause_count[cause] += count
        cause_faces[cause] += cell_faces[(step, cause)]

    add("cause", "cause set", sorted(cause_count))
    add("cause", "cause counts sum", sum(cause_count.values()))
    add("cells", "(STEP,cause) groups recomputed", len(cell_faces))
    add("cells", "(STEP,cause) set", sorted(cell_faces))

    cell_claim = {(row["step_file"], row["cause"]): row
                  for row in read_rows(DATA / CLAIM_FILES[1])}
    add("cells", "(STEP,cause) count cells vs dyn-141 csv "
        "(mismatch count)",
        sum(1 for key, row in cell_claim.items()
            if cell_count.get(key) != int(row["failed_assignments"])))
    add("cells", "(STEP,cause) faces cells vs dyn-141 csv 4dp "
        "(mismatch count)",
        sum(1 for key, row in cell_claim.items()
            if rounded(cell_faces.get(key, Fraction(0)), 4)
            != row["estimated_oracle_faces_behind_cause"]))

    dyn126_gained = int(dyn126["cohort_no_closed_shell"]["gained_exact"])
    dyn126_sample = int(dyn126["cohort_no_closed_shell"]["sample_size"])
    h1_in_solid = (int(dyn134["subfamily_h1_decoded_confirmed_in_solid"])
                   + int(dyn134[
                       "subfamily_h1_decoded_dense_confirmed_in_solid"]))
    far_in_solid = int(dyn134["far_groups_in_solids"])
    ticket_rate = {cause: Fraction(0) for cause in CAUSES}
    design_scope = {cause: Fraction(0) for cause in CAUSES}
    ticket_rate["no-closed-shell"] = Fraction(dyn126_gained, dyn126_sample)
    design_scope.update({
        "no-closed-shell": Fraction(1),
        "unfitted-faces": Fraction(h1_in_solid, far_in_solid),
        "edge-spline-exceeded": Fraction(1),
    })

    face_rank = {cause: index + 1 for index, cause in enumerate(
        sorted(cause_faces, key=lambda cause:
               (-cause_faces[cause], cause)))}
    for cause in CAUSES:
        faces = cause_faces[cause]
        add("cause", f"{cause} failed assignments", cause_count[cause])
        add("cause", f"{cause} wave6-summary part_failure count",
            failed_by_section.get(cause))
        add("cause", f"{cause} estimated faces (4dp)",
            rounded(faces, 4))
        add("cause", f"{cause} share of failed (9dp)",
            rounded(Fraction(cause_count[cause], failed), 9))
        add("cause", f"{cause} rank by estimated faces", face_rank[cause])
        add("cause", f"{cause} faces at measured ticket rate (4dp)",
            rounded(faces * ticket_rate[cause], 4))
        add("cause", f"{cause} faces in design scope (4dp)",
            rounded(faces * design_scope[cause], 4))
        add("cause", f"{cause} faces outside design scope (4dp)",
            rounded(faces - faces * design_scope[cause], 4))
        add("cause", f"{cause} design scope fraction",
            compact(design_scope[cause]))
        add("cause", f"{cause} measured recovery fraction",
            compact(ticket_rate[cause]))

    # --- ranking order and the prose claim --------------------------------
    by_faces = sorted(cause_faces, key=lambda cause:
                      (-cause_faces[cause], cause))
    by_count = sorted(cause_count, key=lambda cause:
                      (-cause_count[cause], cause))
    add("ranking", "full cause order by estimated faces", ">".join(by_faces))
    add("ranking", "full cause order by failed assignments",
        ">".join(by_count))
    add("ranking", "top-3 order by estimated faces",
        ">".join(by_faces[:3]))
    add("ranking", "top-3 assignments (279+130+88)",
        sum(cause_count[cause] for cause in TOP3))
    add("ranking", "top-3 share of 507 pct (4dp)",
        rounded(Fraction(sum(cause_count[cause] for cause in TOP3),
                         failed) * 100, 4))

    strict_pairs = [(first, second)
                    for index, first in enumerate(by_count)
                    for second in by_count[index + 1:]
                    if cause_count[first] > cause_count[second]]
    tie_pairs = [(first, second)
                 for index, first in enumerate(by_count)
                 for second in by_count[index + 1:]
                 if cause_count[first] == cause_count[second]]
    reversed_pairs = [(first, second) for first, second in strict_pairs
                      if cause_faces[first] < cause_faces[second]]
    add("ranking", "strict failed-assignment order pairs", len(strict_pairs))
    add("ranking", "pairs with equal failed counts (not ordered)",
        len(tie_pairs))
    add("ranking", "only strict count-order pair whose faces order "
        "is reversed",
        ">".join(reversed_pairs[0]) if reversed_pairs else "")
    add("ranking", "that pair's order by estimated faces",
        ">".join(sorted(reversed_pairs[0], key=lambda cause:
                        -cause_faces[cause])) if reversed_pairs else "")
    add("ranking_prose",
        "dyn-141 Límites ll.196-199: strict count-order pairs whose "
        "estimated-faces order agrees",
        f"{len(strict_pairs) - len(reversed_pairs)}/{len(strict_pairs)}")

    # --- failed pool and residual -----------------------------------------
    pool_by_step = sum(Fraction(int(row["parts_failed"]))
                       * faces_per_assignment[step]
                       for step, row in wave6.items())
    pool_by_cause = sum(cause_faces.values(), Fraction(0))
    add("pool", "failed pool, by STEP route (4dp)",
        rounded(pool_by_step, 4))
    add("pool", "failed pool, by cause route (4dp)",
        rounded(pool_by_cause, 4))
    add("pool", "dyn-141 rounded per-STEP cells sum (4dp)",
        rounded(sum((Fraction(row["estimated_faces_behind_failed"])
                     for row in per_step_claim.values()), Fraction(0)), 4))
    add("pool", "420361 missing_solid_export minus failed pool (4dp)",
        rounded(Fraction(missing_export) - pool_by_cause, 4))

    residual = [cause for cause in by_faces if cause not in TOP3]
    residual_count = sum(cause_count[cause] for cause in residual)
    add("residual", "causes without a live ticket", len(residual))
    add("residual", "assignments in residual causes", residual_count)
    add("residual", "residual estimated faces (4dp)",
        rounded(sum((cause_faces[cause] for cause in residual),
                    Fraction(0)), 4))
    add("residual", "residual share of 507 pct (4dp)",
        rounded(Fraction(residual_count, failed) * 100, 4))

    # --- dev taxonomy comparison ------------------------------------------
    dev_rows = read_rows(DATA / SOURCES[3])
    dev_total = sum(int(row["count"]) for row in dev_rows)
    dev_exact = sum(int(row["count"]) for row in dev_rows
                    if row["status"] == "exact_ok")
    dev_non_exact = dev_total - dev_exact
    dev_count: Counter[str] = Counter()
    dev_status: dict[str, set[str]] = defaultdict(set)
    for row in dev_rows:
        if row["status"] != "exact_ok":
            dev_count[row["primary_cause"]] += int(row["count"])
            dev_status[row["primary_cause"]].add(row["status"])

    add("dev", "dev taxonomy parts total", dev_total)
    add("dev", "dev exact_ok parts", dev_exact)
    add("dev", "dev non-exact denominator", dev_non_exact)
    add("dev", "dev exact_ok pct (4dp)",
        rounded(Fraction(dev_exact, dev_total) * 100, 4))
    add("dev", "dev top-3 count",
        sum(dev_count[cause] for cause in TOP3))
    add("dev", "dev top-3 share pct (4dp)",
        rounded(Fraction(sum(dev_count[cause] for cause in TOP3),
                         dev_non_exact) * 100, 4))
    dev_claim = read_rows(DATA / CLAIM_FILES[3])
    add("dev", "dyn-141 dev-compare rows", len(dev_claim))
    add("dev", "dyn-141 dev-compare has no exact_ok row",
        all(row["cause"] != "exact_ok" for row in dev_claim))

    for cause in CAUSES:
        tr_share = Fraction(cause_count[cause], failed)
        dev_share = Fraction(dev_count.get(cause, 0), dev_non_exact)
        add("dev", f"{cause} TR failed assignments", cause_count[cause])
        add("dev", f"{cause} dev parts", dev_count.get(cause, 0))
        add("dev", f"{cause} TR share (9dp)", rounded(tr_share, 9))
        add("dev", f"{cause} dev share (9dp)", rounded(dev_share, 9))
        add("dev", f"{cause} share delta pp (8dp)",
            rounded(tr_share * 100 - dev_share * 100, 8))
        add("dev", f"{cause} in dev taxonomy",
            int(dev_count.get(cause, 0) > 0))
        add("dev", f"{cause} dev statuses",
            ";".join(sorted(dev_status.get(cause, ()))))

    # --- ticket summaries --------------------------------------------------
    add("ticket", "dyn-126 no-closed-shell sample size", dyn126_sample)
    add("ticket", "dyn-126 no-closed-shell gained exact", dyn126_gained)
    add("ticket", "dyn-126 measured rate",
        f"{dyn126_gained}/{dyn126_sample}")
    add("ticket", "no-closed-shell faces at 6/100 (4dp)",
        rounded(cause_faces["no-closed-shell"]
                * Fraction(dyn126_gained, dyn126_sample), 4))
    add("ticket", "dyn-127 unfitted sample parts",
        dyn127["cohort_sample_parts"])
    add("ticket", "dyn-127 unfitted gained exact",
        dyn127["cohort_gained_exact"])
    add("ticket", "dyn-127 measured rate",
        f"{dyn127['cohort_gained_exact']}/"
        f"{dyn127['cohort_sample_parts']}")
    add("ticket", "dyn-127 fit_complete (intermediate, not exact)",
        dyn127["cohort_fit_complete"])
    add("ticket", "dyn-127 far-bearing parts",
        dyn127["cohort_n_class_far_above_tolerance"])
    add("ticket", "dyn-134 sampled far parts",
        int(dyn134["sampled_parts"]))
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
        rounded(Fraction(h1_in_solid, far_in_solid), 10))
    unfitted_in_scope = cause_faces["unfitted-faces"] * Fraction(
        h1_in_solid, far_in_solid)
    add("ticket", "unfitted faces in dyn-134p2 scope (4dp)",
        rounded(unfitted_in_scope, 4))
    add("ticket", "unfitted faces outside dyn-134p2 scope (4dp)",
        rounded(cause_faces["unfitted-faces"] - unfitted_in_scope, 4))
    dyn128 = read_rows(DATA / SOURCES[6])
    add("ticket", "dyn-128 edge-spline census parts", len(dyn128))
    add("ticket", "dyn-128 census refused parts",
        sum(1 for row in dyn128 if row["status"] == "refused"))

    # --- MD-Compart and dyn-185 cross-check --------------------------------
    md_step = "MD-Compart-02A-mtu"
    md_cell = (md_step, "loop-role-undecided")
    add("md_compart", "MD-Compart found faces", found_faces[md_step])
    add("md_compart", "MD-Compart expanded assignments",
        expanded_assignments[md_step])
    add("md_compart", "MD-Compart faces/assignment (4dp)",
        rounded(faces_per_assignment[md_step], 4))
    add("md_compart", "MD-Compart loop-role assignments",
        cell_count[md_cell])
    add("md_compart", "MD-Compart loop-role faces (4dp)",
        rounded(cell_faces[md_cell], 4))
    add("md_compart", "MD-Medio loop-role faces (4dp)",
        rounded(cell_faces[("MD-Medio-Stern", "loop-role-undecided")], 4))
    add("md_compart", "MD-MTU loop-role faces (4dp)",
        rounded(cell_faces[("MD-MTU-16V-652-MB81",
                            "loop-role-undecided")], 4))
    add("md_compart", "loop-role assignments",
        cause_count["loop-role-undecided"])
    add("md_compart", "loop-role STEPs",
        len({step for (step, cause) in cell_count
             if cause == "loop-role-undecided"}))
    add("md_compart", "loop-role total faces (4dp)",
        rounded(cause_faces["loop-role-undecided"], 4))
    add("md_compart", "MD-Compart share of loop-role faces pct (4dp)",
        rounded(cell_faces[md_cell]
                / cause_faces["loop-role-undecided"] * 100, 4))

    dyn185 = read_rows(DATA / CLAIM_FILES[4])
    dyn185_mismatch = [row for row in dyn185 if row["result"] != "MATCH"]
    add("dyn185", "dyn-185 checks rows", len(dyn185))
    add("dyn185", "dyn-185 MATCH rows",
        sum(1 for row in dyn185 if row["result"] == "MATCH"))
    add("dyn185", "dyn-185 MISMATCH rows", len(dyn185_mismatch))
    add("dyn185", "dyn-185 mismatch id/category",
        f"{dyn185_mismatch[0]['check_id']}/"
        f"{dyn185_mismatch[0]['category']}"
        if len(dyn185_mismatch) == 1 else "unexpected")
    add("dyn185", "dyn-185 C109 observed equals derived MD-Compart "
        "loop-role cell (4dp)",
        dyn185_mismatch[0]["observed"] if len(dyn185_mismatch) == 1
        else "missing")

    return out


def build_rows() -> list[dict[str, str]]:
    claims = read_rows(DYN275_CLAIMS)
    observed = derived_checks()
    if len(observed) != len(claims):
        raise SystemExit(
            f"structure drift: derived {len(observed)} checks, "
            f"dyn-275 published {len(claims)}")
    rows: list[dict[str, str]] = []
    for claim, (category, description, value) in zip(claims, observed):
        if claim["category"] != category or claim["description"] != description:
            raise SystemExit(
                f"structure drift at {claim['check_id']}: "
                f"claim {claim['category']}/{claim['description']!r}, "
                f"derived {category}/{description!r}")
        rows.append({
            "check_id": claim["check_id"],
            "category": category,
            "description": description,
            "expected": claim["expected"],
            "observed": value,
            "result": "MATCH" if claim["expected"] == value else "MISMATCH",
        })
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()

    rows = build_rows()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)

    tally = Counter(row["result"] for row in rows)
    print(f"dyn-344 recount: {len(rows)} checks, "
          f"{tally['MATCH']} MATCH, {tally['MISMATCH']} MISMATCH")
    for row in rows:
        if row["result"] == "MISMATCH":
            print(f"MISMATCH {row['check_id']} [{row['category']}] "
                  f"{row['description']}: expected {row['expected']}, "
                  f"observed {row['observed']}")
    return 1 if tally["MISMATCH"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
