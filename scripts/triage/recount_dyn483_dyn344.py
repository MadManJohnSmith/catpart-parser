#!/usr/bin/env python3
"""dyn-483: independent recount of dyn-344's recount of dyn-275.

dyn-344 re-derived dyn-275's replay of dyn-141's TR-1700 export-gap cause
ranking and published 291 checks: 290 MATCH and one deliberate MISMATCH
(C182).  C182 is prose: dyn-141's Límites sentence says the full ranking
order coincides with the failed-assignment order, but among the 26 strict
count-order pairs one is reversed -- ``timeout`` (2 failures) has fewer
estimated faces than ``corner-refit-shift-exceeded`` (1 failure) because
their assignments sit in STEPs with different faces per assignment.

This script re-derives every figure once more from the eight committed
source CSVs of dyn-141 and compares each derived value against the cell
dyn-344 published.  No dyn-344 aggregate is an input: its checks CSV is the
expected side of the comparison.  dyn-344's CSV is byte-identical to
dyn-275's (sha256 ``936b29ef...``), so the committed dyn-275 copy is what is
read here as the expected side; the note records the byte-identity.
The dyn-141 CSVs and the note are claim-side fixtures only.

Estimator, unchanged from dyn-141/dyn-275/dyn-344: inside a STEP the failed
pool is spread uniformly, ``faces_per_assignment = found_faces /
expanded_assignments`` and ``estimated_faces(STEP, cause) =
failed_assignments(STEP, cause) * faces_per_assignment(STEP)``.  Arithmetic
is exact (``Fraction``); rounding to 4/9/10 decimals is half-up and happens
only when formatting.  Two orders are compared pairwise: for every pair of
causes with strictly different failure counts the faces order must agree;
the 2 tie pairs impose no order.  That is the only place the output may
disagree with dyn-344, and it does at C182.

The only write is ``docs/evidence/data/dyn-483-dyn344-recount-checks.csv``.
Exit 1 by design while C182 is the sole mismatch (precedent: dyn-164,
dyn-185, dyn-275, dyn-344).  No corpus payload, STEP file, runtime JSONL or
held-out v2 data is read; no dyn-344/dyn-275/dyn-141 artifact is edited.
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

# dyn-344's checks CSV is byte-identical to dyn-275's; the committed copy is
# the expected side of every comparison (sha256 936b29eff218640f976ce143e4
# 0d46566d3f8770c572305c93dea48439112303).
CLAIMS = DATA / "dyn-275-dyn141-recount-checks.csv"
OUT = DATA / "dyn-483-dyn344-recount-checks.csv"
FIELDS = ["check_id", "category", "description", "expected", "observed",
          "result"]

SOURCE_FILES = (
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

# Committed sha256 of every read-only input; a change upstream is a hard
# error, not a silent re-baseline.
PINNED = {
    "issue83-wave6-per-step.csv":
        "e5540d96ec535afdebfe50b799e0637e55b049f16392146d15372ac1aa6ab15e",
    "issue83-wave6-summary.csv":
        "5d4d997f622e3a4798b6a1866d0d021042292a890498382ce95bf8bc4f0d6be5",
    "catia-step-oracle-join.csv":
        "63d1f4d9509753fce47ca90df7dea7c254acb33dcfca48c76a5e8d51c0286506",
    "dyn-125-dev-taxonomy.csv":
        "6338071848b3ce6466647f9019075d549c2dc23d8124219007cf467e0153f47e",
    "dyn-126-summary.csv":
        "331fb43212b727a8f7441c33fca19ddb2b8a8aed927cf57648bb144f37eb9bc3",
    "dyn-127-run-summary.csv":
        "2670c9f9f141b15f915d80afba34d8e92d4ae4c4e63effe42d00bc5b8454227d",
    "dyn-128-edge-spline-parts.csv":
        "50eeafecc4550879acb990f7318fba1cb0b1f1d73e0c46ec6cb3582e99e1930e",
    "dyn-134-far-summary.csv":
        "0588749f2f042c76f8b5a190a4c238486a3304fc1e2cf1baaaac2b85961d531c",
    "dyn-141-per-step.csv":
        "43348b4be02f717b7eed77a3619ed8a5a4a6e514961229103c477cf089b42b38",
    "dyn-141-per-step-cause.csv":
        "0a93b1e53b70efe0248264a0865b62f83a9437822ab643e4ce00ea3aaf85b0cb",
    "dyn-141-cause-ranking.csv":
        "8ec3bb7050da92869f8c98711274c7760a5c68af0f4b4c1e88666936476d514b",
    "dyn-141-dev-compare.csv":
        "85f23e67bb6ec1f517ea6b064fead1d86d32badbfa7256ef7e46d9a7e0282019",
    "dyn-185-dyn141-recount-checks.csv":
        "51c93a996c954ae5473091594952f11b268dbe7f7d88208fbd00f5ffd4174816",
    "2026-12-12-dyn-141-tr1700-export-gap.md":
        "92356790a5105656e3abb97d911bbc41e46c7232722c9a9ab8c7452ea413e50c",
}


def load(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def half_up(value: Fraction, places: int) -> str:
    """Exact rational to a fixed-point string, half-up at the last place."""
    with localcontext() as ctx:
        ctx.prec = 60
        exact = Decimal(value.numerator) / Decimal(value.denominator)
        step = Decimal(1).scaleb(-places)
        return format(exact.quantize(step, rounding=ROUND_HALF_UP), "f")


def trim(value: Fraction) -> str:
    text = half_up(value, 10)
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def causes_in(cell: str) -> Counter[str]:
    counts: Counter[str] = Counter()
    for chunk in cell.split(";"):
        if chunk:
            cause, count = chunk.rsplit(":", 1)
            counts[cause] += int(count)
    return counts


def derive() -> list[tuple[str, str, str]]:
    """Re-derive every published figure from the eight source CSVs."""
    figures: list[tuple[str, str, str]] = []

    def record(category: str, description: str, value: object) -> None:
        figures.append((category, description, str(value)))

    # --- input identity ---------------------------------------------------
    for name in SOURCE_FILES:
        path = DATA / name
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != PINNED[name]:
            raise SystemExit(f"source drift: {name} sha256 {digest}")
        record("file_hash", f"{name} sha256", digest)
    for name in CLAIM_FILES:
        path = DATA / name
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != PINNED[name]:
            raise SystemExit(f"claim fixture drift: {name} sha256 {digest}")
        record("file_hash", f"{name} sha256", digest)
    note_digest = hashlib.sha256(DYN141_NOTE.read_bytes()).hexdigest()
    if note_digest != PINNED[DYN141_NOTE.name]:
        raise SystemExit(f"note drift: sha256 {note_digest}")
    record("file_hash", f"{DYN141_NOTE.name} sha256", note_digest)

    wave6 = {row["step_file"]: row
             for row in load(DATA / SOURCE_FILES[0])}
    summary = load(DATA / SOURCE_FILES[1])
    join = load(DATA / SOURCE_FILES[2])

    failed_by_key = {row["key"]: int(row["wave6_count"])
                     for row in summary
                     if row["section"] == "part_failure"}
    missing_export = next(
        int(row["wave6_count"]) for row in summary
        if row["section"] == "unmatched_reason"
        and row["key"] == "missing_solid_export")

    dyn126 = {row["population"]: row
              for row in load(DATA / SOURCE_FILES[4])}
    dyn127 = {row["metric"]: int(row["value"])
              for row in load(DATA / SOURCE_FILES[5])}
    dyn134 = {row["metric"]: row["value"]
              for row in load(DATA / SOURCE_FILES[7])}

    # --- join, row by row -------------------------------------------------
    oracle: Counter[str] = Counter()
    found: Counter[str] = Counter()
    absent: Counter[str] = Counter()
    expanded: Counter[str] = Counter()
    multi_stem = 0
    for row in join:
        step = row["step_file"]
        faces = int(row["n_faces"])
        oracle[step] += faces
        if row["catpart_found"] == "1":
            found[step] += faces
            stems = [stem for stem in row["catpart_stem"].split(";")
                     if stem]
            expanded[step] += len(stems)
            multi_stem += int(len(stems) > 1)
        else:
            absent[step] += faces

    record("population", "wave6 per-step rows", len(wave6))
    record("population", "oracle-join rows", len(join))
    record("population", "STEP sets equal (join vs wave6)",
           sorted(oracle))
    assignments = sum(int(row["parts_total"]) for row in wave6.values())
    exported = sum(int(row["parts_exported"]) for row in wave6.values())
    failed = sum(int(row["parts_failed"]) for row in wave6.values())
    record("population", "assignments (parts_total sum)", assignments)
    record("population", "exported assignments sum", exported)
    record("population", "failed assignments sum", failed)
    record("population", "exported+failed", exported + failed)
    record("population", "exported share pct (4dp)",
           half_up(Fraction(exported, assignments) * 100, 4))
    record("population",
           "join expanded assignments == parts_total per STEP "
           "(mismatch count)",
           sum(1 for step, row in wave6.items()
               if expanded[step] != int(row["parts_total"])))
    record("population",
           "join oracle faces == wave6 oracle_faces_total per STEP "
           "(mismatch count)",
           sum(1 for step, row in wave6.items()
               if oracle[step] != int(row["oracle_faces_total"])))
    record("population", "oracle faces total", sum(oracle.values()))
    record("population", "found oracle faces total", sum(found.values()))
    record("population", "not-found oracle faces total",
           sum(absent.values()))
    record("population", "found+not-found == oracle total",
           sum(found.values()) + sum(absent.values()))
    record("population", "join expanded assignments total",
           sum(expanded.values()))
    record("population", "multi-stem join rows total", multi_stem)
    record("population", "wave6 summary part_failure total",
           sum(failed_by_key.values()))
    record("population", "missing_solid_export faces (wave6 summary)",
           missing_export)

    # --- uniform estimator, per STEP --------------------------------------
    per_assignment = {step: Fraction(found[step], expanded[step])
                      for step in wave6}
    per_step = {row["step_file"]: row
                for row in load(DATA / CLAIM_FILES[0])}
    for step in sorted(wave6):
        row = wave6[step]
        record("per_step", f"{step} expanded assignments", expanded[step])
        record("per_step", f"{step} found oracle faces", found[step])
        record("per_step", f"{step} faces/assignment (4dp)",
               half_up(per_assignment[step], 4))
        record("per_step", f"{step} estimated faces behind failed (4dp)",
               half_up(int(row["parts_failed"]) * per_assignment[step], 4))
        record("per_step", f"{step} parts_exported",
               int(row["parts_exported"]))
        record("per_step", f"{step} parts_failed",
               int(row["parts_failed"]))

    # --- (STEP, cause) cells and cause totals ------------------------------
    cell_count: dict[tuple[str, str], int] = {}
    cell_faces: dict[tuple[str, str], Fraction] = {}
    for step in sorted(wave6):
        for cause, count in causes_in(
                wave6[step]["part_failure_causes"]).items():
            cell_count[(step, cause)] = count
            cell_faces[(step, cause)] = count * per_assignment[step]

    cause_count: Counter[str] = Counter()
    cause_faces: dict[str, Fraction] = defaultdict(Fraction)
    for (step, cause), count in cell_count.items():
        cause_count[cause] += count
        cause_faces[cause] += cell_faces[(step, cause)]

    record("cause", "cause set", sorted(cause_count))
    record("cause", "cause counts sum", sum(cause_count.values()))
    record("cells", "(STEP,cause) groups recomputed", len(cell_faces))
    record("cells", "(STEP,cause) set", sorted(cell_faces))

    cell_claim = {(row["step_file"], row["cause"]): row
                  for row in load(DATA / CLAIM_FILES[1])}
    record("cells",
           "(STEP,cause) count cells vs dyn-141 csv (mismatch count)",
           sum(1 for key, row in cell_claim.items()
               if cell_count.get(key) != int(row["failed_assignments"])))
    record("cells",
           "(STEP,cause) faces cells vs dyn-141 csv 4dp (mismatch count)",
           sum(1 for key, row in cell_claim.items()
               if half_up(cell_faces.get(key, Fraction(0)), 4)
               != row["estimated_oracle_faces_behind_cause"]))

    dyn126_gained = int(dyn126["cohort_no_closed_shell"]["gained_exact"])
    dyn126_sample = int(dyn126["cohort_no_closed_shell"]["sample_size"])
    h1_in_solid = (int(dyn134["subfamily_h1_decoded_confirmed_in_solid"])
                   + int(dyn134[
                       "subfamily_h1_decoded_dense_confirmed_in_solid"]))
    far_in_solid = int(dyn134["far_groups_in_solids"])
    recovery = {cause: Fraction(0) for cause in CAUSES}
    scope = {cause: Fraction(0) for cause in CAUSES}
    recovery["no-closed-shell"] = Fraction(dyn126_gained, dyn126_sample)
    scope.update({
        "no-closed-shell": Fraction(1),
        "unfitted-faces": Fraction(h1_in_solid, far_in_solid),
        "edge-spline-exceeded": Fraction(1),
    })

    face_rank = {cause: index + 1 for index, cause in enumerate(
        sorted(cause_faces, key=lambda cause:
               (-cause_faces[cause], cause)))}
    for cause in CAUSES:
        faces = cause_faces[cause]
        record("cause", f"{cause} failed assignments", cause_count[cause])
        record("cause", f"{cause} wave6-summary part_failure count",
               failed_by_key.get(cause))
        record("cause", f"{cause} estimated faces (4dp)",
               half_up(faces, 4))
        record("cause", f"{cause} share of failed (9dp)",
               half_up(Fraction(cause_count[cause], failed), 9))
        record("cause", f"{cause} rank by estimated faces", face_rank[cause])
        record("cause", f"{cause} faces at measured ticket rate (4dp)",
               half_up(faces * recovery[cause], 4))
        record("cause", f"{cause} faces in design scope (4dp)",
               half_up(faces * scope[cause], 4))
        record("cause", f"{cause} faces outside design scope (4dp)",
               half_up(faces - faces * scope[cause], 4))
        record("cause", f"{cause} design scope fraction",
               trim(scope[cause]))
        record("cause", f"{cause} measured recovery fraction",
               trim(recovery[cause]))

    # --- ranking order and the prose claim --------------------------------
    by_faces = sorted(cause_faces, key=lambda cause:
                      (-cause_faces[cause], cause))
    by_count = sorted(cause_count, key=lambda cause:
                      (-cause_count[cause], cause))
    record("ranking", "full cause order by estimated faces",
           ">".join(by_faces))
    record("ranking", "full cause order by failed assignments",
           ">".join(by_count))
    record("ranking", "top-3 order by estimated faces",
           ">".join(by_faces[:3]))
    record("ranking", "top-3 assignments (279+130+88)",
           sum(cause_count[cause] for cause in TOP3))
    record("ranking", "top-3 share of 507 pct (4dp)",
           half_up(Fraction(sum(cause_count[cause] for cause in TOP3),
                            failed) * 100, 4))

    strict = [(first, second)
              for index, first in enumerate(by_count)
              for second in by_count[index + 1:]
              if cause_count[first] > cause_count[second]]
    ties = [(first, second)
            for index, first in enumerate(by_count)
            for second in by_count[index + 1:]
            if cause_count[first] == cause_count[second]]
    inverted = [(first, second) for first, second in strict
                if cause_faces[first] < cause_faces[second]]
    record("ranking", "strict failed-assignment order pairs", len(strict))
    record("ranking", "pairs with equal failed counts (not ordered)",
           len(ties))
    record("ranking", "only strict count-order pair whose faces order "
           "is reversed",
           ">".join(inverted[0]) if inverted else "")
    record("ranking", "that pair's order by estimated faces",
           ">".join(sorted(inverted[0], key=lambda cause:
                           -cause_faces[cause])) if inverted else "")
    record("ranking_prose",
           "dyn-141 Límites ll.196-199: strict count-order pairs whose "
           "estimated-faces order agrees",
           f"{len(strict) - len(inverted)}/{len(strict)}")

    # --- failed pool and residual -----------------------------------------
    pool_by_step = sum(Fraction(int(row["parts_failed"]))
                       * per_assignment[step]
                       for step, row in wave6.items())
    pool_by_cause = sum(cause_faces.values(), Fraction(0))
    record("pool", "failed pool, by STEP route (4dp)",
           half_up(pool_by_step, 4))
    record("pool", "failed pool, by cause route (4dp)",
           half_up(pool_by_cause, 4))
    record("pool", "dyn-141 rounded per-STEP cells sum (4dp)",
           half_up(sum((Fraction(row["estimated_faces_behind_failed"])
                        for row in per_step.values()), Fraction(0)), 4))
    record("pool", "420361 missing_solid_export minus failed pool (4dp)",
           half_up(Fraction(missing_export) - pool_by_cause, 4))

    residual = [cause for cause in by_faces if cause not in TOP3]
    residual_count = sum(cause_count[cause] for cause in residual)
    record("residual", "causes without a live ticket", len(residual))
    record("residual", "assignments in residual causes", residual_count)
    record("residual", "residual estimated faces (4dp)",
           half_up(sum((cause_faces[cause] for cause in residual),
                       Fraction(0)), 4))
    record("residual", "residual share of 507 pct (4dp)",
           half_up(Fraction(residual_count, failed) * 100, 4))

    # --- dev taxonomy comparison ------------------------------------------
    dev_rows = load(DATA / SOURCE_FILES[3])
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

    record("dev", "dev taxonomy parts total", dev_total)
    record("dev", "dev exact_ok parts", dev_exact)
    record("dev", "dev non-exact denominator", dev_non_exact)
    record("dev", "dev exact_ok pct (4dp)",
           half_up(Fraction(dev_exact, dev_total) * 100, 4))
    record("dev", "dev top-3 count",
           sum(dev_count[cause] for cause in TOP3))
    record("dev", "dev top-3 share pct (4dp)",
           half_up(Fraction(sum(dev_count[cause] for cause in TOP3),
                            dev_non_exact) * 100, 4))
    dev_claim = load(DATA / CLAIM_FILES[3])
    record("dev", "dyn-141 dev-compare rows", len(dev_claim))
    record("dev", "dyn-141 dev-compare has no exact_ok row",
           all(row["cause"] != "exact_ok" for row in dev_claim))

    for cause in CAUSES:
        tr_share = Fraction(cause_count[cause], failed)
        dev_share = Fraction(dev_count.get(cause, 0), dev_non_exact)
        record("dev", f"{cause} TR failed assignments", cause_count[cause])
        record("dev", f"{cause} dev parts", dev_count.get(cause, 0))
        record("dev", f"{cause} TR share (9dp)", half_up(tr_share, 9))
        record("dev", f"{cause} dev share (9dp)", half_up(dev_share, 9))
        record("dev", f"{cause} share delta pp (8dp)",
               half_up(tr_share * 100 - dev_share * 100, 8))
        record("dev", f"{cause} in dev taxonomy",
               int(dev_count.get(cause, 0) > 0))
        record("dev", f"{cause} dev statuses",
               ";".join(sorted(dev_status.get(cause, ()))))

    # --- ticket summaries --------------------------------------------------
    record("ticket", "dyn-126 no-closed-shell sample size", dyn126_sample)
    record("ticket", "dyn-126 no-closed-shell gained exact",
           dyn126_gained)
    record("ticket", "dyn-126 measured rate",
           f"{dyn126_gained}/{dyn126_sample}")
    record("ticket", "no-closed-shell faces at 6/100 (4dp)",
           half_up(cause_faces["no-closed-shell"]
                   * Fraction(dyn126_gained, dyn126_sample), 4))
    record("ticket", "dyn-127 unfitted sample parts",
           dyn127["cohort_sample_parts"])
    record("ticket", "dyn-127 unfitted gained exact",
           dyn127["cohort_gained_exact"])
    record("ticket", "dyn-127 measured rate",
           f"{dyn127['cohort_gained_exact']}/"
           f"{dyn127['cohort_sample_parts']}")
    record("ticket", "dyn-127 fit_complete (intermediate, not exact)",
           dyn127["cohort_fit_complete"])
    record("ticket", "dyn-127 far-bearing parts",
           dyn127["cohort_n_class_far_above_tolerance"])
    record("ticket", "dyn-134 sampled far parts",
           int(dyn134["sampled_parts"]))
    record("ticket", "dyn-134 far parts equals dyn-127 far cohort",
           int(dyn134["population_far_parts"]))
    record("ticket", "dyn-134 far groups", int(dyn134["far_groups"]))
    record("ticket", "dyn-134 in-solid far groups", far_in_solid)
    record("ticket", "dyn-134 in-solid + outside far groups",
           far_in_solid + int(dyn134["far_groups_outside_solids"]))
    record("ticket", "dyn-134p2 H1 in-solid groups", h1_in_solid)
    record("ticket", "dyn-134p2 H1 scope groups",
           f"{h1_in_solid}/{far_in_solid}")
    record("ticket", "dyn-134p2 H1 scope fraction (10dp)",
           half_up(Fraction(h1_in_solid, far_in_solid), 10))
    unfitted_in_scope = cause_faces["unfitted-faces"] * Fraction(
        h1_in_solid, far_in_solid)
    record("ticket", "unfitted faces in dyn-134p2 scope (4dp)",
           half_up(unfitted_in_scope, 4))
    record("ticket", "unfitted faces outside dyn-134p2 scope (4dp)",
           half_up(cause_faces["unfitted-faces"] - unfitted_in_scope, 4))
    dyn128 = load(DATA / SOURCE_FILES[6])
    record("ticket", "dyn-128 edge-spline census parts", len(dyn128))
    record("ticket", "dyn-128 census refused parts",
           sum(1 for row in dyn128 if row["status"] == "refused"))

    # --- MD-Compart and dyn-185 cross-check --------------------------------
    md_step = "MD-Compart-02A-mtu"
    md_cell = (md_step, "loop-role-undecided")
    record("md_compart", "MD-Compart found faces", found[md_step])
    record("md_compart", "MD-Compart expanded assignments",
           expanded[md_step])
    record("md_compart", "MD-Compart faces/assignment (4dp)",
           half_up(per_assignment[md_step], 4))
    record("md_compart", "MD-Compart loop-role assignments",
           cell_count[md_cell])
    record("md_compart", "MD-Compart loop-role faces (4dp)",
           half_up(cell_faces[md_cell], 4))
    record("md_compart", "MD-Medio loop-role faces (4dp)",
           half_up(cell_faces[("MD-Medio-Stern", "loop-role-undecided")],
                   4))
    record("md_compart", "MD-MTU loop-role faces (4dp)",
           half_up(cell_faces[("MD-MTU-16V-652-MB81",
                               "loop-role-undecided")], 4))
    record("md_compart", "loop-role assignments",
           cause_count["loop-role-undecided"])
    record("md_compart", "loop-role STEPs",
           len({step for (step, cause) in cell_count
                if cause == "loop-role-undecided"}))
    record("md_compart", "loop-role total faces (4dp)",
           half_up(cause_faces["loop-role-undecided"], 4))
    record("md_compart", "MD-Compart share of loop-role faces pct (4dp)",
           half_up(cell_faces[md_cell]
                   / cause_faces["loop-role-undecided"] * 100, 4))

    dyn185 = load(DATA / CLAIM_FILES[4])
    dyn185_mismatch = [row for row in dyn185 if row["result"] != "MATCH"]
    record("dyn185", "dyn-185 checks rows", len(dyn185))
    record("dyn185", "dyn-185 MATCH rows",
           sum(1 for row in dyn185 if row["result"] == "MATCH"))
    record("dyn185", "dyn-185 MISMATCH rows", len(dyn185_mismatch))
    record("dyn185", "dyn-185 mismatch id/category",
           f"{dyn185_mismatch[0]['check_id']}/"
           f"{dyn185_mismatch[0]['category']}"
           if len(dyn185_mismatch) == 1 else "unexpected")
    record("dyn185", "dyn-185 C109 observed equals derived MD-Compart "
           "loop-role cell (4dp)",
           dyn185_mismatch[0]["observed"] if len(dyn185_mismatch) == 1
           else "missing")

    return figures


def build_rows() -> list[dict[str, str]]:
    claims = load(CLAIMS)
    figures = derive()
    if len(figures) != len(claims):
        raise SystemExit(
            f"structure drift: derived {len(figures)} checks, "
            f"published {len(claims)}")
    rows: list[dict[str, str]] = []
    for claim, (category, description, value) in zip(claims, figures):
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
        writer = csv.DictWriter(handle, fieldnames=FIELDS,
                                lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)

    tally = Counter(row["result"] for row in rows)
    print(f"dyn-483 recount: {len(rows)} checks, "
          f"{tally['MATCH']} MATCH, {tally['MISMATCH']} MISMATCH")
    for row in rows:
        if row["result"] == "MISMATCH":
            print(f"MISMATCH {row['check_id']} [{row['category']}] "
                  f"{row['description']}: expected {row['expected']}, "
                  f"observed {row['observed']}")
    return 1 if tally["MISMATCH"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
