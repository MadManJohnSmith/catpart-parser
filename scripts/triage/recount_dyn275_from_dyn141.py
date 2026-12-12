#!/usr/bin/env python3
"""Independent recount of dyn-141's TR-1700 export-gap cause ranking.

Re-derives the ranking from the source CSVs cited by dyn-141 -- the wave-6
per-STEP failure causes, the CATIA STEP/oracle join, the dyn-125 dev
taxonomy, and the dyn-126/dyn-127/dyn-128/dyn-134 ticket summaries -- with
exact ``Fraction`` arithmetic for the uniform within-STEP estimator
``found_faces / expanded_assignments``.  No dyn-141 aggregate cell is used
as an input: the dyn-141 CSVs and the note's printed figures enter only as
the expected side of a check.

Ranking is by estimated oracle faces behind each cause.  The derivation also
records the failed-assignment order so the two can be compared.  They agree
for the first four causes but not for the full ranking: ``timeout`` has 2
failed assignments and 302.1818 estimated faces, while
``corner-refit-shift-exceeded`` has 1 failed assignment and 379.7989 faces,
because the two causes sit in STEPs with different faces per assignment
(151.0909 in BW-section-bow vs 379.7989 in MD-MTU-16V-652-MB81).  dyn-141's
Límites sentence says the full ranking order coincides with the
failed-assignment order; that is the one deliberate MISMATCH below (26
strict count-order pairs, 25 agreements).  Exit 1 by design with that single
mismatch listed (precedent: dyn-164, dyn-185).

The only write is ``docs/evidence/data/dyn-275-dyn141-recount-checks.csv``.
No dyn-141 artifact is edited; no corpus payload, STEP file, runtime JSONL or
held-out v2 data is read.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
from collections import Counter, defaultdict
from decimal import Decimal, ROUND_HALF_UP, getcontext
from fractions import Fraction
from pathlib import Path
from typing import Any

getcontext().prec = 50

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
OUT = DATA / "dyn-275-dyn141-recount-checks.csv"
FIELDS = ["check_id", "category", "description", "expected", "observed",
          "result"]

WAVE6_PER_STEP = DATA / "issue83-wave6-per-step.csv"
WAVE6_SUMMARY = DATA / "issue83-wave6-summary.csv"
JOIN = DATA / "catia-step-oracle-join.csv"
DYN125 = DATA / "dyn-125-dev-taxonomy.csv"
DYN126 = DATA / "dyn-126-summary.csv"
DYN127 = DATA / "dyn-127-run-summary.csv"
DYN128 = DATA / "dyn-128-edge-spline-parts.csv"
DYN134 = DATA / "dyn-134-far-summary.csv"
DYN141_PER_STEP = DATA / "dyn-141-per-step.csv"
DYN141_CELLS = DATA / "dyn-141-per-step-cause.csv"
DYN141_RANKING = DATA / "dyn-141-cause-ranking.csv"
DYN141_DEV = DATA / "dyn-141-dev-compare.csv"
DYN185_CHECKS = DATA / "dyn-185-dyn141-recount-checks.csv"
DYN141_NOTE = ROOT / "docs" / "evidence" / "2026-12-12-dyn-141-tr1700-export-gap.md"

HASHES = {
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
        return [dict(row) for row in csv.DictReader(handle)]


def fmt(value: Fraction, places: int) -> str:
    quant = Decimal(1).scaleb(-places)
    dec = Decimal(value.numerator) / Decimal(value.denominator)
    return format(dec.quantize(quant, rounding=ROUND_HALF_UP), "f")


def fmt4(value: Fraction) -> str:
    return fmt(value, 4)


def fmt9(value: Fraction) -> str:
    return fmt(value, 9)


def fmt10(value: Fraction) -> str:
    return fmt(value, 10)


def fmt_compact(value: Fraction) -> str:
    text = fmt10(value)
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def norm(value: str, places: int) -> str:
    quant = Decimal(1).scaleb(-places)
    return format(Decimal(value).quantize(quant, rounding=ROUND_HALF_UP), "f")


def parse_causes(cell: str) -> Counter[str]:
    counts: Counter[str] = Counter()
    for part in cell.split(";"):
        if not part:
            continue
        cause, count = part.rsplit(":", 1)
        counts[cause] += int(count)
    return counts


class Recount:
    def __init__(self) -> None:
        self.checks: list[dict[str, str]] = []

    def add(self, category: str, description: str,
            expected: Any, observed: Any) -> None:
        expected_text = str(expected)
        observed_text = str(observed)
        self.checks.append({
            "check_id": "C%03d" % (len(self.checks) + 1),
            "category": category,
            "description": description,
            "expected": expected_text,
            "observed": observed_text,
            "result": "MATCH" if expected_text == observed_text else "MISMATCH",
        })

    @property
    def failures(self) -> list[dict[str, str]]:
        return [row for row in self.checks if row["result"] == "MISMATCH"]

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS,
                                    lineterminator="\n")
            writer.writeheader()
            writer.writerows(self.checks)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()

    recount = Recount()

    for name, pinned in HASHES.items():
        path = DYN141_NOTE if name == DYN141_NOTE.name else DATA / name
        recount.add("file_hash", f"{name} sha256", pinned,
                    hashlib.sha256(path.read_bytes()).hexdigest())

    wave6_rows = read_rows(WAVE6_PER_STEP)
    summary_rows = read_rows(WAVE6_SUMMARY)
    join_rows = read_rows(JOIN)
    dev_rows = read_rows(DYN125)
    dyn126 = {row["population"]: row for row in read_rows(DYN126)}
    dyn127 = {row["metric"]: row["value"] for row in read_rows(DYN127)}
    dyn128_rows = read_rows(DYN128)
    dyn134 = {row["metric"]: row["value"] for row in read_rows(DYN134)}
    dyn141_per_step = {row["step_file"]: row
                       for row in read_rows(DYN141_PER_STEP)}
    dyn141_cells = {(row["step_file"], row["cause"]): row
                    for row in read_rows(DYN141_CELLS)}
    dyn141_ranking = {row["cause"]: row for row in read_rows(DYN141_RANKING)}
    dyn141_dev = {row["cause"]: row for row in read_rows(DYN141_DEV)}
    dyn185 = read_rows(DYN185_CHECKS)

    wave6 = {row["step_file"]: row for row in wave6_rows}
    summary_failed = {row["key"]: int(row["wave6_count"])
                      for row in summary_rows
                      if row["section"] == "part_failure"}
    summary_reason = {row["key"]: int(row["wave6_count"])
                      for row in summary_rows
                      if row["section"] == "unmatched_reason"}

    dyn126_gained = int(dyn126["cohort_no_closed_shell"]["gained_exact"])
    dyn126_sample = int(dyn126["cohort_no_closed_shell"]["sample_size"])
    h1_in_solid = (int(dyn134["subfamily_h1_decoded_confirmed_in_solid"])
                   + int(dyn134["subfamily_h1_decoded_dense_confirmed_in_solid"]))
    far_in_solid = int(dyn134["far_groups_in_solids"])
    ticket_rates = {cause: (Fraction(0), Fraction(0)) for cause in CAUSES}
    ticket_rates.update({
        "no-closed-shell": (Fraction(dyn126_gained, dyn126_sample),
                            Fraction(1)),
        "unfitted-faces": (Fraction(0), Fraction(h1_in_solid, far_in_solid)),
        "edge-spline-exceeded": (Fraction(0), Fraction(1)),
    })

    # --- join aggregation, row by row -------------------------------------
    found_faces: Counter[str] = Counter()
    notfound_faces: Counter[str] = Counter()
    oracle_faces: Counter[str] = Counter()
    expanded: Counter[str] = Counter()
    multi_stem: Counter[str] = Counter()
    for row in join_rows:
        step = row["step_file"]
        faces = int(row["n_faces"])
        oracle_faces[step] += faces
        if row["catpart_found"] == "1":
            found_faces[step] += faces
            stems = [stem for stem in row["catpart_stem"].split(";") if stem]
            expanded[step] += len(stems)
            multi_stem[step] += int(len(stems) > 1)
        else:
            notfound_faces[step] += faces

    recount.add("population", "wave6 per-step rows", 9, len(wave6_rows))
    recount.add("population", "oracle-join rows", 730, len(join_rows))
    recount.add("population", "STEP sets equal (join vs wave6)",
                sorted(wave6), sorted(oracle_faces))

    total_assignments = sum(int(row["parts_total"]) for row in wave6_rows)
    total_exported = sum(int(row["parts_exported"]) for row in wave6_rows)
    total_failed = sum(int(row["parts_failed"]) for row in wave6_rows)
    recount.add("population", "assignments (parts_total sum)", 710,
                total_assignments)
    recount.add("population", "exported assignments sum", 203, total_exported)
    recount.add("population", "failed assignments sum", 507, total_failed)
    recount.add("population", "exported+failed", 710,
                total_exported + total_failed)
    recount.add("population", "exported share pct (4dp)", "28.5915",
                fmt4(Fraction(total_exported, total_assignments) * 100))
    recount.add("population", "join expanded assignments == parts_total "
                "per STEP (mismatch count)", 0,
                sum(1 for step in wave6
                    if expanded[step] != int(wave6[step]["parts_total"])))
    recount.add("population", "join oracle faces == wave6 oracle_faces_total "
                "per STEP (mismatch count)", 0,
                sum(1 for step in wave6
                    if oracle_faces[step]
                    != int(wave6[step]["oracle_faces_total"])))
    recount.add("population", "oracle faces total", 442668,
                sum(oracle_faces.values()))
    recount.add("population", "found oracle faces total", 433380,
                sum(found_faces.values()))
    recount.add("population", "not-found oracle faces total", 9288,
                sum(notfound_faces.values()))
    recount.add("population", "found+not-found == oracle total", 442668,
                sum(found_faces.values()) + sum(notfound_faces.values()))
    recount.add("population", "join expanded assignments total", 710,
                sum(expanded.values()))
    recount.add("population", "multi-stem join rows total", 1,
                sum(multi_stem.values()))
    recount.add("population", "wave6 summary part_failure total", 507,
                sum(summary_failed.values()))
    recount.add("population", "missing_solid_export faces (wave6 summary)",
                420361, summary_reason.get("missing_solid_export"))

    # --- uniform estimator and per-STEP reconciliation ---------------------
    faces_per_assignment = {
        step: Fraction(found_faces[step], expanded[step]) for step in wave6
    }
    for step in sorted(wave6):
        source = wave6[step]
        derived = dyn141_per_step[step]
        recount.add("per_step", f"{step} expanded assignments",
                    derived["assignments_join_expanded"], expanded[step])
        recount.add("per_step", f"{step} found oracle faces",
                    derived["found_oracle_faces"], found_faces[step])
        recount.add("per_step", f"{step} faces/assignment (4dp)",
                    derived["faces_per_assignment_found_est"],
                    fmt4(faces_per_assignment[step]))
        recount.add("per_step", f"{step} estimated faces behind failed (4dp)",
                    derived["estimated_faces_behind_failed"],
                    fmt4(int(source["parts_failed"])
                         * faces_per_assignment[step]))
        recount.add("per_step", f"{step} parts_exported",
                    derived["parts_exported"], source["parts_exported"])
        recount.add("per_step", f"{step} parts_failed",
                    derived["parts_failed"], source["parts_failed"])

    # --- cause counts and estimated faces ---------------------------------
    cause_counts: Counter[str] = Counter()
    cause_faces: dict[str, Fraction] = defaultdict(Fraction)
    cell_counts: dict[tuple[str, str], int] = {}
    cell_faces: dict[tuple[str, str], Fraction] = {}
    for step in sorted(wave6):
        for cause, count in parse_causes(
                wave6[step]["part_failure_causes"]).items():
            estimate = count * faces_per_assignment[step]
            cause_counts[cause] += count
            cause_faces[cause] += estimate
            cell_counts[(step, cause)] = count
            cell_faces[(step, cause)] = estimate

    recount.add("cause", "cause set", sorted(CAUSES), sorted(cause_counts))
    recount.add("cause", "cause counts sum", 507, sum(cause_counts.values()))
    recount.add("cells", "(STEP,cause) groups recomputed", 29,
                len(cell_faces))
    recount.add("cells", "(STEP,cause) set", sorted(dyn141_cells),
                sorted(cell_faces))
    recount.add("cells", "(STEP,cause) count cells vs dyn-141 csv "
                "(mismatch count)", 0,
                sum(1 for key, row in dyn141_cells.items()
                    if cell_counts.get(key) != int(row["failed_assignments"])))
    recount.add("cells", "(STEP,cause) faces cells vs dyn-141 csv 4dp "
                "(mismatch count)", 0,
                sum(1 for key, row in dyn141_cells.items()
                    if fmt4(cell_faces.get(key, Fraction(0)))
                    != row["estimated_oracle_faces_behind_cause"]))

    for cause in CAUSES:
        ranking_row = dyn141_ranking[cause]
        rate, scope = ticket_rates[cause]
        at_rate = cause_faces[cause] * rate
        in_scope = cause_faces[cause] * scope
        recount.add("cause", f"{cause} failed assignments",
                    ranking_row["failed_assignments"], cause_counts[cause])
        recount.add("cause", f"{cause} wave6-summary part_failure count",
                    summary_failed.get(cause), cause_counts[cause])
        recount.add("cause", f"{cause} estimated faces (4dp)",
                    ranking_row["estimated_oracle_faces_behind_cause"],
                    fmt4(cause_faces[cause]))
        recount.add("cause", f"{cause} share of failed (9dp)",
                    norm(ranking_row["share_of_failed"], 9),
                    fmt9(Fraction(cause_counts[cause], total_failed)))
        recount.add("cause", f"{cause} rank by estimated faces",
                    ranking_row["rank_by_estimated_faces"],
                    sorted(cause_faces, key=lambda item:
                           (-cause_faces[item], item)).index(cause) + 1)
        recount.add("cause", f"{cause} faces at measured ticket rate (4dp)",
                    ranking_row["estimated_faces_at_measured_rate"],
                    fmt4(at_rate))
        recount.add("cause", f"{cause} faces in design scope (4dp)",
                    ranking_row["estimated_faces_in_design_scope"],
                    fmt4(in_scope))
        recount.add("cause", f"{cause} faces outside design scope (4dp)",
                    ranking_row["estimated_faces_outside_design_scope"],
                    fmt4(cause_faces[cause] - in_scope))
        recount.add("cause", f"{cause} design scope fraction",
                    ranking_row["design_scope_fraction"],
                    fmt_compact(scope))
        recount.add("cause", f"{cause} measured recovery fraction",
                    ranking_row["measured_recovery_fraction"],
                    fmt_compact(rate))

    # --- ranking order -----------------------------------------------------
    by_faces = sorted(cause_faces, key=lambda cause:
                      (-cause_faces[cause], cause))
    by_count = sorted(cause_counts, key=lambda cause:
                      (-cause_counts[cause], cause))
    published_order = ">".join(
        row["cause"] for row in sorted(
            dyn141_ranking.values(),
            key=lambda row: int(row["rank_by_estimated_faces"])))
    recount.add("ranking", "full cause order by estimated faces",
                published_order, ">".join(by_faces))
    recount.add("ranking", "full cause order by failed assignments",
                ">".join(by_count),
                "no-closed-shell>unfitted-faces>edge-spline-exceeded>"
                "loop-role-undecided>corner-refit-degenerate>timeout>"
                "corner-refit-shift-exceeded>unsupported-surface")
    recount.add("ranking", "top-3 order by estimated faces",
                ">".join(TOP3), ">".join(by_faces[:3]))
    recount.add("ranking", "top-3 assignments (279+130+88)", 497,
                sum(cause_counts[cause] for cause in TOP3))
    recount.add("ranking", "top-3 share of 507 pct (4dp)", "98.0276",
                fmt4(Fraction(sum(cause_counts[cause] for cause in TOP3),
                              total_failed) * 100))

    strict_pairs = [
        (first, second)
        for index, first in enumerate(by_count)
        for second in by_count[index + 1:]
        if cause_counts[first] > cause_counts[second]
    ]
    disagreed = [
        (first, second) for first, second in strict_pairs
        if cause_faces[first] < cause_faces[second]
    ]
    recount.add("ranking", "strict failed-assignment order pairs", 26,
                len(strict_pairs))
    recount.add("ranking", "pairs with equal failed counts (not ordered)", 2,
                sum(1 for index, first in enumerate(by_count)
                    for second in by_count[index + 1:]
                    if cause_counts[first] == cause_counts[second]))
    recount.add("ranking", "only strict count-order pair whose faces order "
                "is reversed",
                "timeout>corner-refit-shift-exceeded",
                ">".join(disagreed[0]) if disagreed else "")
    recount.add("ranking", "that pair's order by estimated faces",
                "corner-refit-shift-exceeded>timeout",
                ">".join(sorted(disagreed[0], key=lambda cause:
                                -cause_faces[cause])) if disagreed else "")
    recount.add("ranking_prose",
                "dyn-141 Límites ll.196-199: strict count-order pairs whose "
                "estimated-faces order agrees",
                "26/26", f"{len(strict_pairs) - len(disagreed)}/"
                f"{len(strict_pairs)}")

    # --- failed pool and residual -----------------------------------------
    pool_by_step = sum(int(wave6[step]["parts_failed"])
                       * faces_per_assignment[step] for step in wave6)
    pool_by_cause = sum(cause_faces.values(), Fraction(0))
    recount.add("pool", "failed pool, by STEP route (4dp)", "288083.4795",
                fmt4(pool_by_step))
    recount.add("pool", "failed pool, by cause route (4dp)", "288083.4795",
                fmt4(pool_by_cause))
    recount.add("pool", "dyn-141 rounded per-STEP cells sum (4dp)",
                "288083.4794",
                fmt4(sum(Fraction(row["estimated_faces_behind_failed"])
                         for row in dyn141_per_step.values())))
    recount.add("pool", "420361 missing_solid_export minus failed pool (4dp)",
                "132277.5205",
                fmt4(Fraction(420361) - pool_by_cause))

    residual = [cause for cause in by_faces if cause not in TOP3]
    recount.add("residual", "causes without a live ticket", 5, len(residual))
    recount.add("residual", "assignments in residual causes", 10,
                sum(cause_counts[cause] for cause in residual))
    recount.add("residual", "residual estimated faces (4dp)", "9665.5563",
                fmt4(sum((cause_faces[cause] for cause in residual),
                         Fraction(0))))
    recount.add("residual", "residual share of 507 pct (4dp)", "1.9724",
                fmt4(Fraction(sum(cause_counts[cause] for cause in residual),
                              total_failed) * 100))

    # --- dev comparison ----------------------------------------------------
    dev_total = sum(int(row["count"]) for row in dev_rows)
    dev_exact = sum(int(row["count"]) for row in dev_rows
                    if row["status"] == "exact_ok")
    dev_non_exact = dev_total - dev_exact
    dev_counts: Counter[str] = Counter()
    dev_statuses: dict[str, set[str]] = defaultdict(set)
    for row in dev_rows:
        if row["status"] == "exact_ok":
            continue
        dev_counts[row["primary_cause"]] += int(row["count"])
        dev_statuses[row["primary_cause"]].add(row["status"])

    recount.add("dev", "dev taxonomy parts total", 1381, dev_total)
    recount.add("dev", "dev exact_ok parts", 530, dev_exact)
    recount.add("dev", "dev non-exact denominator", 851, dev_non_exact)
    recount.add("dev", "dev exact_ok pct (4dp)", "38.3780",
                fmt4(Fraction(dev_exact, dev_total) * 100))
    recount.add("dev", "dev top-3 count", 743,
                sum(dev_counts[cause] for cause in TOP3))
    recount.add("dev", "dev top-3 share pct (4dp)", "87.3090",
                fmt4(Fraction(sum(dev_counts[cause] for cause in TOP3),
                              dev_non_exact) * 100))
    recount.add("dev", "dyn-141 dev-compare rows", 28, len(dyn141_dev))
    recount.add("dev", "dyn-141 dev-compare has no exact_ok row", True,
                all(cause != "exact_ok" for cause in dyn141_dev))

    for cause in CAUSES:
        published = dyn141_dev[cause]
        tr_share = Fraction(cause_counts[cause], total_failed)
        dev_share = Fraction(dev_counts.get(cause, 0), dev_non_exact)
        recount.add("dev", f"{cause} TR failed assignments",
                    published["tr_failed_assignments"], cause_counts[cause])
        recount.add("dev", f"{cause} dev parts",
                    published["dev_count"], dev_counts.get(cause, 0))
        recount.add("dev", f"{cause} TR share (9dp)",
                    norm(published["tr_share_of_failed"], 9), fmt9(tr_share))
        recount.add("dev", f"{cause} dev share (9dp)",
                    norm(published["dev_share_of_non_exact"], 9),
                    fmt9(dev_share))
        recount.add("dev", f"{cause} share delta pp (8dp)",
                    norm(published["share_delta_pp"], 8),
                    fmt(tr_share * 100 - dev_share * 100, 8))
        recount.add("dev", f"{cause} in dev taxonomy",
                    published["in_dev_taxonomy"],
                    int(dev_counts.get(cause, 0) > 0))
        recount.add("dev", f"{cause} dev statuses",
                    published["dev_statuses"],
                    ";".join(sorted(dev_statuses.get(cause, ()))))

    # --- ticket summaries --------------------------------------------------
    recount.add("ticket", "dyn-126 no-closed-shell sample size", 100,
                dyn126_sample)
    recount.add("ticket", "dyn-126 no-closed-shell gained exact", 6,
                dyn126_gained)
    recount.add("ticket", "dyn-126 measured rate", "6/100",
                f"{dyn126_gained}/{dyn126_sample}")
    recount.add("ticket", "no-closed-shell faces at 6/100 (4dp)",
                "11240.0235",
                fmt4(cause_faces["no-closed-shell"]
                     * ticket_rates["no-closed-shell"][0]))
    recount.add("ticket", "dyn-127 unfitted sample parts", 99,
                int(dyn127["cohort_sample_parts"]))
    recount.add("ticket", "dyn-127 unfitted gained exact", 0,
                int(dyn127["cohort_gained_exact"]))
    recount.add("ticket", "dyn-127 measured rate", "0/99",
                f"{int(dyn127['cohort_gained_exact'])}/"
                f"{int(dyn127['cohort_sample_parts'])}")
    recount.add("ticket", "dyn-127 fit_complete (intermediate, not exact)",
                4, int(dyn127["cohort_fit_complete"]))
    recount.add("ticket", "dyn-127 far-bearing parts", 82,
                int(dyn127["cohort_n_class_far_above_tolerance"]))
    recount.add("ticket", "dyn-134 sampled far parts", 82,
                int(dyn134["sampled_parts"]))
    recount.add("ticket", "dyn-134 far parts equals dyn-127 far cohort", 82,
                int(dyn134["population_far_parts"]))
    recount.add("ticket", "dyn-134 far groups", 1882,
                int(dyn134["far_groups"]))
    recount.add("ticket", "dyn-134 in-solid far groups", 1099,
                far_in_solid)
    recount.add("ticket", "dyn-134 in-solid + outside far groups", 1882,
                far_in_solid + int(dyn134["far_groups_outside_solids"]))
    recount.add("ticket", "dyn-134p2 H1 in-solid groups", 145, h1_in_solid)
    recount.add("ticket", "dyn-134p2 H1 scope groups", "145/1099",
                f"{h1_in_solid}/{far_in_solid}")
    recount.add("ticket", "dyn-134p2 H1 scope fraction (10dp)",
                "0.1319381256",
                fmt10(Fraction(h1_in_solid, far_in_solid)))
    unfitted_in_scope = cause_faces["unfitted-faces"] * Fraction(
        h1_in_solid, far_in_solid)
    recount.add("ticket", "unfitted faces in dyn-134p2 scope (4dp)",
                "6316.4399", fmt4(unfitted_in_scope))
    recount.add("ticket", "unfitted faces outside dyn-134p2 scope (4dp)",
                "41557.8182",
                fmt4(cause_faces["unfitted-faces"] - unfitted_in_scope))
    recount.add("ticket", "dyn-128 edge-spline census parts", 134,
                len(dyn128_rows))
    recount.add("ticket", "dyn-128 census refused parts", 134,
                sum(1 for row in dyn128_rows if row["status"] == "refused"))

    # --- MD-Compart and dyn-185 cross-check --------------------------------
    md_step = "MD-Compart-02A-mtu"
    recount.add("md_compart", "MD-Compart found faces", 58206,
                found_faces[md_step])
    recount.add("md_compart", "MD-Compart expanded assignments", 10,
                expanded[md_step])
    recount.add("md_compart", "MD-Compart faces/assignment (4dp)",
                "5820.6000", fmt4(faces_per_assignment[md_step]))
    recount.add("md_compart", "MD-Compart loop-role assignments", 1,
                cell_counts[(md_step, "loop-role-undecided")])
    recount.add("md_compart", "MD-Compart loop-role faces (4dp)",
                "5820.6000",
                fmt4(cell_faces[(md_step, "loop-role-undecided")]))
    recount.add("md_compart", "MD-Medio loop-role faces (4dp)", "1872.4880",
                fmt4(cell_faces[("MD-Medio-Stern",
                                 "loop-role-undecided")]))
    recount.add("md_compart", "MD-MTU loop-role faces (4dp)", "379.7989",
                fmt4(cell_faces[("MD-MTU-16V-652-MB81",
                                 "loop-role-undecided")]))
    recount.add("md_compart", "loop-role assignments", 4,
                cause_counts["loop-role-undecided"])
    recount.add("md_compart", "loop-role STEPs", 3,
                len({step for (step, cause) in cell_counts
                     if cause == "loop-role-undecided"}))
    recount.add("md_compart", "loop-role total faces (4dp)", "8072.8869",
                fmt4(cause_faces["loop-role-undecided"]))
    recount.add("md_compart", "MD-Compart share of loop-role faces pct "
                "(4dp)", "72.1006",
                fmt4(cell_faces[(md_step, "loop-role-undecided")]
                     / cause_faces["loop-role-undecided"] * 100))

    recount.add("dyn185", "dyn-185 checks rows", 109, len(dyn185))
    recount.add("dyn185", "dyn-185 MATCH rows", 108,
                sum(1 for row in dyn185 if row["result"] == "MATCH"))
    recount.add("dyn185", "dyn-185 MISMATCH rows", 1,
                sum(1 for row in dyn185 if row["result"] == "MISMATCH"))
    dyn185_mismatch = [row for row in dyn185 if row["result"] == "MISMATCH"]
    recount.add("dyn185", "dyn-185 mismatch id/category",
                "C109/md_compart_attribution",
                (f"{dyn185_mismatch[0]['check_id']}/"
                 f"{dyn185_mismatch[0]['category']}")
                if len(dyn185_mismatch) == 1 else "unexpected")
    recount.add("dyn185", "dyn-185 C109 observed equals derived MD-Compart "
                "loop-role cell (4dp)",
                dyn185_mismatch[0]["observed"] if len(dyn185_mismatch) == 1
                else "missing",
                fmt4(cell_faces[(md_step, "loop-role-undecided")]))

    recount.write(args.out)
    print("dyn-275 recount: %d checks, %d mismatches"
          % (len(recount.checks), len(recount.failures)))
    for failure in recount.failures:
        print("MISMATCH %s [%s] %s: expected %s, observed %s"
              % (failure["check_id"], failure["category"],
                 failure["description"], failure["expected"],
                 failure["observed"]))
    return 1 if recount.failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
