#!/usr/bin/env python3
"""Audit the dyn-141 intra-STEP proportional estimator from committed CSVs.

dyn-141 priced each failure cause with the STEP mean
``found_oracle_faces / expanded_assignments``.  That point estimate hides the
only free assumption: which products inside a STEP failed.  This builder
recomputes the cause ranking under nine declared scenarios and records which
conclusions survive:

* ``baseline_uniform`` -- the committed dyn-141 point estimate;
* ``step_rate_min`` / ``step_rate_max`` -- per STEP, price every failed
  assignment at that STEP's smallest/largest product face count (a common
  rate inside a STEP, so the within-STEP order is the count order, though
  cross-STEP weights can reorder the tail; the max rate can exceed the
  STEP's found faces and is a rate bound, not an allocation);
* ``cause_min_marginal`` / ``cause_max_marginal`` -- per cause and STEP, sum
  the ``failed_assignments`` smallest/largest product face counts.  Each bound
  is individually feasible, but the two bounds of different causes cannot be
  simultaneous because the causes partition the same failed pool;
* ``rate_measured_dyn126`` -- baseline exposure times the committed measured
  recovery rates (dyn-126 6/100 for ``no-closed-shell``, dyn-127 0/99 for
  ``unfitted-faces``, no phase-2 measurement for ``edge-spline-exceeded`` and
  no ticket for the rest);
* ``rate_measured_min_bound`` / ``rate_measured_max_bound`` -- the same
  measured rates applied to the marginal minimum/maximum exposure, so the
  only positive expected recovery is reported as an interval;
* ``rate_zero`` -- every recovery rate zero (the degenerate rate bound).

Two feasible allocation witnesses are also emitted.  They partition each
STEP's failed products into the committed cause counts using the committed
per-product face counts, and demonstrate that the face ranking is not
identified by the aggregates: one swaps the baseline #1/#2, the other moves
``loop-role-undecided`` into the top three and pushes
``edge-spline-exceeded`` out.  The witnesses are not claims about the real
mapping; they are proofs that the committed data admit those rankings.

Inputs (all committed, read-only): ``issue83-wave6-per-step.csv``,
``catia-step-oracle-join.csv``, ``dyn-141-per-step.csv``,
``dyn-141-per-step-cause.csv``, ``dyn-141-cause-ranking.csv`` and the
dyn-126/dyn-127 summaries used only to assert the inherited rates.  The
dyn-141 artifacts are never written.

The only multi-stem join row (``BW-Door-Ade``, 202 faces over
``;``-separated ``-YL``/``-YR``) is split evenly (101 faces per expanded
assignment) so the face multiset sums to the committed STEP total and has one
entry per assignment.  The split changes no global conclusion: BW-Flooding
contributes 1,673 of 433,380 found faces.

Determinism: no clock, no corpus, no OCCT.  ``--check`` rebuilds in memory
and compares committed bytes; ``--selftest`` builds twice into a temporary
directory and re-checks the invariants.
"""

from __future__ import annotations

import argparse
import csv
import io
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"

WAVE6_PER_STEP = DATA / "issue83-wave6-per-step.csv"
JOIN = DATA / "catia-step-oracle-join.csv"
DYN141_PER_STEP = DATA / "dyn-141-per-step.csv"
DYN141_PER_STEP_CAUSE = DATA / "dyn-141-per-step-cause.csv"
DYN141_RANKING = DATA / "dyn-141-cause-ranking.csv"
DYN126_SUMMARY = DATA / "dyn-126-summary.csv"
DYN127_SUMMARY = DATA / "dyn-127-run-summary.csv"

OUT_SCENARIOS = DATA / "dyn-166-scenario-ranking.csv"
OUT_PER_STEP = DATA / "dyn-166-per-step-bounds.csv"
OUT_PER_STEP_CAUSE = DATA / "dyn-166-per-step-cause-bounds.csv"
OUT_WITNESSES = DATA / "dyn-166-allocation-witnesses.csv"

SCENARIO_HEADER = [
    "scenario", "scenario_kind", "scenario_basis", "cause",
    "failed_assignments", "count_rank", "count_rank_tied", "scenario_value",
    "value_unit", "rank", "rank_tied", "share_of_scenario_total",
    "scenario_total",
]
STEP_HEADER = [
    "step_file", "assignments", "failed_assignments", "found_oracle_faces",
    "mean_faces_per_assignment", "min_assignment_faces",
    "max_assignment_faces", "uniform_failed_pool_faces",
    "min_failed_pool_faces", "max_failed_pool_faces",
    "min_rate_failed_pool_faces", "max_rate_failed_pool_faces",
    "min_over_uniform", "max_over_uniform", "multi_stem_stems",
]
STEP_CAUSE_HEADER = [
    "step_file", "cause", "failed_assignments", "baseline_uniform_faces",
    "min_bound_faces", "max_bound_faces", "baseline_rank_in_step",
    "min_rank_in_step", "max_rank_in_step", "min_over_baseline",
    "max_over_baseline",
]
WITNESS_HEADER = [
    "witness", "witness_kind", "allocation_rule", "cause",
    "failed_assignments", "faces", "rank", "rank_tied",
]

# Committed-population constants: drift means an input or the estimator moved.
TOTAL_ASSIGNMENTS = 710
TOTAL_FAILED = 507
TOTAL_FOUND_FACES = 433_380.0
BASELINE_POOL = 288_083.4795
MIN_POOL = 49_920.0
MAX_POOL = 424_794.0
MIN_RATE_POOL = 6_509.0
MAX_RATE_POOL = 2_755_248.0

TOP3 = ("no-closed-shell", "unfitted-faces", "edge-spline-exceeded")
FILL_ORDER = (
    "edge-spline-exceeded", "corner-refit-degenerate",
    "corner-refit-shift-exceeded", "timeout", "unsupported-surface",
    "loop-role-undecided",
)


def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def render(header: list[str], rows: list[dict[str, object]]) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(header)
    for row in rows:
        writer.writerow([row.get(column, "") for column in header])
    return buffer.getvalue().encode("utf-8")


def fmt(value: float) -> str:
    return f"{value:.10g}"


def fmt_faces(value: float) -> str:
    return f"{value:.4f}"


def parse_causes(cell: str) -> dict[str, int]:
    causes: dict[str, int] = {}
    for part in cell.split(";"):
        if not part:
            continue
        cause, count = part.rsplit(":", 1)
        causes[cause] = int(count)
    return causes


def metric_map(path: Path) -> dict[str, str]:
    return {row["metric"]: row["value"] for row in read_rows(path)}


def dense_ranks(values: dict[str, float]) -> dict[str, int]:
    """Dense ranks, ties by equal float value, deterministic cause order."""
    ordered = sorted(values, key=lambda cause: (-values[cause], cause))
    ranks: dict[str, int] = {}
    previous: float | None = None
    rank = 0
    for position, cause in enumerate(ordered, 1):
        if values[cause] != previous:
            rank = position
            previous = values[cause]
        ranks[cause] = rank
    return ranks


def tie_counts(ranks: dict[str, int]) -> dict[str, int]:
    counts = Counter(ranks.values())
    return {cause: counts[rank] for cause, rank in ranks.items()}


def ordinal_ranks(values: dict[str, float]) -> dict[str, int]:
    ordered = sorted(values, key=lambda cause: (-values[cause], cause))
    return {cause: position for position, cause in enumerate(ordered, 1)}


def face_multiset() -> tuple[dict[str, list[float]], dict[str, int]]:
    """Per-STEP expanded assignment face counts from the committed join."""
    faces: dict[str, list[float]] = defaultdict(list)
    multi_stem: Counter[str] = Counter()
    for row in read_rows(JOIN):
        if row["catpart_found"] != "1":
            continue
        stems = [stem for stem in row["catpart_stem"].split(";") if stem]
        if not stems:
            raise AssertionError(
                f"found join row without a stem: {row['product_name']}")
        share = int(row["n_faces"]) / len(stems)
        faces[row["step_file"]].extend([share] * len(stems))
        if len(stems) > 1:
            multi_stem[row["step_file"]] += len(stems)
    return dict(faces), dict(multi_stem)


def load_inputs() -> dict[str, object]:
    wave6 = {row["step_file"]: row for row in read_rows(WAVE6_PER_STEP)}
    per_step = {row["step_file"]: row for row in read_rows(DYN141_PER_STEP)}
    per_step_cause = read_rows(DYN141_PER_STEP_CAUSE)
    ranking = read_rows(DYN141_RANKING)
    faces, multi_stem = face_multiset()

    if set(wave6) != set(per_step) or set(wave6) != set(faces):
        raise AssertionError("STEP sets differ between wave-6, dyn-141 and join")
    if len(faces) != 9:
        raise AssertionError(f"expected 9 STEPs, got {len(faces)}")

    dyn126 = {row["population"]: row for row in read_rows(DYN126_SUMMARY)}
    cohort = dyn126["cohort_no_closed_shell"]
    measured126 = int(cohort["gained_exact"]) / int(cohort["sample_size"])
    if measured126 != 0.06:
        raise AssertionError(f"dyn-126 measured rate moved: {measured126}")
    dyn127 = metric_map(DYN127_SUMMARY)
    measured127 = (int(dyn127["cohort_gained_exact"])
                   / int(dyn127["cohort_sample_parts"]))
    if measured127 != 0.0:
        raise AssertionError(f"dyn-127 measured rate moved: {measured127}")

    return {
        "wave6": wave6,
        "per_step": per_step,
        "per_step_cause": per_step_cause,
        "ranking": ranking,
        "faces": faces,
        "multi_stem": multi_stem,
        "measured126": measured126,
        "measured127": measured127,
    }


def check_baseline(inputs: dict[str, object]) -> None:
    """Reconcile the committed dyn-141 point estimate with the raw inputs."""
    wave6 = inputs["wave6"]
    per_step = inputs["per_step"]
    faces = inputs["faces"]
    total_assignments = 0
    total_failed = 0
    total_found = 0.0
    total_pool = 0.0
    for step, source in wave6.items():
        values = sorted(faces[step])
        assignments = int(source["parts_total"])
        failed = int(source["parts_failed"])
        causes = parse_causes(source["part_failure_causes"])
        if len(values) != assignments:
            raise AssertionError(f"{step}: face multiset != assignments")
        if sum(causes.values()) != failed:
            raise AssertionError(f"{step}: causes != parts_failed")
        committed = per_step[step]
        found = float(committed["found_oracle_faces"])
        if abs(sum(values) - found) > 1e-9:
            raise AssertionError(f"{step}: found faces != dyn-141")
        pool = int(round(float(committed["estimated_faces_behind_failed"])))
        if pool != int(round(failed * found / assignments)):
            raise AssertionError(f"{step}: dyn-141 pool is not the uniform mean")
        total_assignments += assignments
        total_failed += failed
        total_found += found
        total_pool += failed * found / assignments
    if total_assignments != TOTAL_ASSIGNMENTS:
        raise AssertionError(f"assignments moved: {total_assignments}")
    if total_failed != TOTAL_FAILED:
        raise AssertionError(f"failed moved: {total_failed}")
    if abs(total_found - TOTAL_FOUND_FACES) > 1e-9:
        raise AssertionError(f"found faces moved: {total_found}")
    if abs(total_pool - BASELINE_POOL) > 1e-4:
        raise AssertionError(f"baseline pool moved: {total_pool}")

    by_cause = defaultdict(float)
    for row in inputs["per_step_cause"]:
        by_cause[row["cause"]] += float(
            row["estimated_oracle_faces_behind_cause"])
    committed = {row["cause"]: float(
        row["estimated_oracle_faces_behind_cause"])
        for row in inputs["ranking"]}
    if set(by_cause) != set(committed):
        raise AssertionError("dyn-141 ranking and per-step-cause cause sets differ")
    for cause, value in committed.items():
        if abs(by_cause[cause] - value) > 1e-3:
            raise AssertionError(f"{cause}: dyn-141 per-step sum != ranking")


def baseline_values(inputs: dict[str, object]) -> dict[str, float]:
    return {row["cause"]: float(row["estimated_oracle_faces_behind_cause"])
            for row in inputs["ranking"]}


def cause_bounds(inputs: dict[str, object]) -> dict[str, dict[str, float]]:
    """Per-cause baseline, marginal min and marginal max."""
    faces = inputs["faces"]
    wave6 = inputs["wave6"]
    baseline = baseline_values(inputs)
    low: dict[str, float] = defaultdict(float)
    high: dict[str, float] = defaultdict(float)
    for step, source in wave6.items():
        values = sorted(faces[step])
        for cause, count in parse_causes(source["part_failure_causes"]).items():
            low[cause] += sum(values[:count])
            high[cause] += sum(values[-count:])
    for cause in baseline:
        if not (low[cause] - 1e-9 <= baseline[cause] <= high[cause] + 1e-9):
            raise AssertionError(f"{cause}: baseline outside its marginal bounds")
    return {
        "baseline": baseline,
        "min": dict(low),
        "max": dict(high),
    }


def step_tables(inputs: dict[str, object]) -> tuple[
        list[dict[str, object]], list[dict[str, object]]]:
    faces = inputs["faces"]
    wave6 = inputs["wave6"]
    per_step = inputs["per_step"]
    multi_stem = inputs["multi_stem"]
    baseline_rows = {(row["step_file"], row["cause"]): row
                     for row in inputs["per_step_cause"]}
    step_rows: list[dict[str, object]] = []
    cause_rows: list[dict[str, object]] = []
    for step in sorted(wave6):
        source = wave6[step]
        values = sorted(faces[step])
        assignments = int(source["parts_total"])
        failed = int(source["parts_failed"])
        found = sum(values)
        uniform = failed * found / assignments
        min_pool = sum(values[:failed])
        max_pool = sum(values[-failed:])
        min_rate = failed * values[0]
        max_rate = failed * values[-1]
        if not (min_pool <= uniform <= max_pool):
            raise AssertionError(f"{step}: uniform pool outside allocation bounds")
        if min_rate > min_pool + 1e-9 or max_rate < max_pool - 1e-9:
            raise AssertionError(f"{step}: rate bound not outer to allocation bound")
        step_rows.append({
            "step_file": step,
            "assignments": assignments,
            "failed_assignments": failed,
            "found_oracle_faces": fmt_faces(found),
            "mean_faces_per_assignment": fmt_faces(found / assignments),
            "min_assignment_faces": fmt_faces(values[0]),
            "max_assignment_faces": fmt_faces(values[-1]),
            "uniform_failed_pool_faces": fmt_faces(uniform),
            "min_failed_pool_faces": fmt_faces(min_pool),
            "max_failed_pool_faces": fmt_faces(max_pool),
            "min_rate_failed_pool_faces": fmt_faces(min_rate),
            "max_rate_failed_pool_faces": fmt_faces(max_rate),
            "min_over_uniform": fmt(min_pool / uniform),
            "max_over_uniform": fmt(max_pool / uniform),
            "multi_stem_stems": multi_stem.get(step, 0),
        })
        causes = parse_causes(source["part_failure_causes"])
        baseline = {cause: float(
            baseline_rows[(step, cause)]["estimated_oracle_faces_behind_cause"])
            for cause in causes}
        low = {cause: sum(values[:count]) for cause, count in causes.items()}
        high = {cause: sum(values[-count:]) for cause, count in causes.items()}
        base_rank = ordinal_ranks(baseline)
        low_rank = ordinal_ranks(low)
        high_rank = ordinal_ranks(high)
        for cause in sorted(causes):
            cause_rows.append({
                "step_file": step,
                "cause": cause,
                "failed_assignments": causes[cause],
                "baseline_uniform_faces": fmt_faces(baseline[cause]),
                "min_bound_faces": fmt_faces(low[cause]),
                "max_bound_faces": fmt_faces(high[cause]),
                "baseline_rank_in_step": base_rank[cause],
                "min_rank_in_step": low_rank[cause],
                "max_rank_in_step": high_rank[cause],
                "min_over_baseline": fmt(low[cause] / baseline[cause]),
                "max_over_baseline": fmt(high[cause] / baseline[cause]),
            })
    return step_rows, cause_rows


def scenario_rows(inputs: dict[str, object]) -> list[dict[str, object]]:
    bounds = cause_bounds(inputs)
    baseline = bounds["baseline"]
    faces = inputs["faces"]
    wave6 = inputs["wave6"]
    measured126 = float(inputs["measured126"])

    step_low = {cause: 0.0 for cause in baseline}
    step_high = {cause: 0.0 for cause in baseline}
    for step, source in wave6.items():
        values = sorted(faces[step])
        for cause, count in parse_causes(source["part_failure_causes"]).items():
            step_low[cause] += count * values[0]
            step_high[cause] += count * values[-1]

    rates = {cause: 0.0 for cause in baseline}
    rates["no-closed-shell"] = measured126
    measured = {cause: baseline[cause] * rates[cause] for cause in baseline}
    measured_low = {cause: bounds["min"][cause] * rates[cause]
                    for cause in baseline}
    measured_high = {cause: bounds["max"][cause] * rates[cause]
                     for cause in baseline}
    zero = {cause: 0.0 for cause in baseline}

    scenarios: list[tuple[str, str, str, dict[str, float], str]] = [
        (
            "baseline_uniform", "point_estimate",
            "dyn-141 uniform mean: failed_assignments * found_faces/assignments",
            baseline, "estimated_oracle_faces",
        ),
        (
            "step_rate_min", "step_rate_bound",
            "per STEP, all failed assignments priced at the STEP minimum "
            "product faces; common rate inside a STEP, so within-STEP order "
            "is the count order, but cross-STEP weights can reorder the "
            "tail; not a per-cause allocation",
            step_low, "estimated_oracle_faces",
        ),
        (
            "step_rate_max", "step_rate_bound",
            "per STEP, all failed assignments priced at the STEP maximum "
            "product faces; common rate inside a STEP, but cross-STEP "
            "weights can reorder the tail and the total can exceed the "
            "found faces, not a feasible allocation",
            step_high, "estimated_oracle_faces",
        ),
        (
            "cause_min_marginal", "cause_marginal_bound",
            "per cause and STEP, sum of the failed_assignments smallest "
            "product faces; individually feasible, not simultaneous across "
            "causes",
            bounds["min"], "estimated_oracle_faces",
        ),
        (
            "cause_max_marginal", "cause_marginal_bound",
            "per cause and STEP, sum of the failed_assignments largest "
            "product faces; individually feasible, not simultaneous across "
            "causes",
            bounds["max"], "estimated_oracle_faces",
        ),
        (
            "rate_measured_dyn126", "rate_extrapolation",
            "baseline exposure * committed measured rate: dyn-126 6/100 for "
            "no-closed-shell, dyn-127 0/99 for unfitted-faces, no phase-2 "
            "measurement for edge-spline-exceeded, no ticket for the rest",
            measured, "expected_recovered_faces",
        ),
        (
            "rate_measured_min_bound", "rate_extrapolation",
            "measured dyn-126/dyn-127 rates applied to the marginal minimum "
            "exposure; the interval is marginal, not a simultaneous "
            "allocation",
            measured_low, "expected_recovered_faces",
        ),
        (
            "rate_measured_max_bound", "rate_extrapolation",
            "measured dyn-126/dyn-127 rates applied to the marginal maximum "
            "exposure; the interval is marginal, not a simultaneous "
            "allocation",
            measured_high, "expected_recovered_faces",
        ),
        (
            "rate_zero", "rate_extrapolation",
            "all recovery rates zero; every cause ties at zero expected "
            "recovery and no ranking is identified",
            zero, "expected_recovered_faces",
        ),
    ]

    counts = {row["cause"]: int(row["failed_assignments"])
              for row in inputs["ranking"]}
    count_ranks = dense_ranks({cause: float(count)
                               for cause, count in counts.items()})
    count_ties = tie_counts(count_ranks)

    rows: list[dict[str, object]] = []
    for name, kind, basis, values, unit in scenarios:
        total = sum(values.values())
        ranks = dense_ranks(values)
        ties = tie_counts(ranks)
        for cause in sorted(values, key=lambda c: (ranks[c], -values[c], c)):
            rows.append({
                "scenario": name,
                "scenario_kind": kind,
                "scenario_basis": basis,
                "cause": cause,
                "failed_assignments": counts[cause],
                "count_rank": count_ranks[cause],
                "count_rank_tied": count_ties[cause],
                "scenario_value": fmt_faces(values[cause]),
                "value_unit": unit,
                "rank": ranks[cause],
                "rank_tied": ties[cause],
                "share_of_scenario_total": (
                    fmt(values[cause] / total) if total else ""),
                "scenario_total": fmt_faces(total),
            })
    return rows


def allocate_witness(
        inputs: dict[str, object],
        picks: tuple[tuple[str, str], ...]) -> dict[str, float]:
    """Partition each STEP's failed products according to ``picks``.

    ``picks`` is an ordered list of ``(cause, "low"|"high")``.  Picked causes
    take the smallest/largest available products first; the remaining causes
    fill the smallest remaining products in ``FILL_ORDER``.  Products left
    over are the exported ones for that STEP.
    """
    faces = inputs["faces"]
    wave6 = inputs["wave6"]
    totals: dict[str, float] = defaultdict(float)
    for step, source in wave6.items():
        available = sorted(faces[step])
        counts = parse_causes(source["part_failure_causes"])

        def take(cause: str, side: str) -> float:
            count = counts.get(cause, 0)
            if not count:
                return 0.0
            if count > len(available):
                raise AssertionError(
                    f"{step}: witness asks {count} {cause} faces from "
                    f"{len(available)} available")
            if side == "high":
                chunk = available[-count:]
                del available[-count:]
            else:
                chunk = available[:count]
                del available[:count]
            return float(sum(chunk))

        for cause, side in picks:
            totals[cause] += take(cause, side)
        for cause in FILL_ORDER:
            if any(cause == picked for picked, _ in picks):
                continue
            totals[cause] += take(cause, "low")
        if len(available) != len(faces[step]) - sum(counts.values()):
            raise AssertionError(f"{step}: witness did not partition the failed pool")
    return dict(totals)


def witness_rows(inputs: dict[str, object]) -> list[dict[str, object]]:
    baseline = baseline_values(inputs)
    swap = allocate_witness(inputs, (
        ("no-closed-shell", "low"),
        ("unfitted-faces", "high"),
    ))
    loop = allocate_witness(inputs, (
        ("loop-role-undecided", "high"),
        ("no-closed-shell", "high"),
        ("unfitted-faces", "high"),
        ("edge-spline-exceeded", "low"),
    ))

    bounds = cause_bounds(inputs)
    if abs(swap["no-closed-shell"] - bounds["min"]["no-closed-shell"]) > 1e-9:
        raise AssertionError("swap witness does not hit no-closed-shell min")
    if abs(swap["unfitted-faces"] - bounds["max"]["unfitted-faces"]) > 1e-9:
        raise AssertionError("swap witness does not hit unfitted-faces max")
    if swap["unfitted-faces"] <= swap["no-closed-shell"]:
        raise AssertionError("swap witness does not invert the baseline top pair")
    if abs(loop["loop-role-undecided"]
           - bounds["max"]["loop-role-undecided"]) > 1e-9:
        raise AssertionError("loop witness does not hit loop-role max")
    if abs(loop["edge-spline-exceeded"]
           - bounds["min"]["edge-spline-exceeded"]) > 1e-9:
        raise AssertionError("loop witness does not hit edge-spline min")
    loop_rank = ordinal_ranks(loop)
    if loop_rank["loop-role-undecided"] > 3:
        raise AssertionError("loop witness does not put loop-role in the top three")
    if loop_rank["edge-spline-exceeded"] <= 3:
        raise AssertionError("loop witness does not push edge-spline out")

    witnesses = (
        (
            "baseline_uniform", "point_estimate",
            "committed dyn-141 uniform point estimate",
            baseline,
        ),
        (
            "swap_no_closed_vs_unfitted", "feasible_allocation",
            "per STEP: no-closed-shell takes the smallest failed-assignment "
            "faces, unfitted-faces the largest; remaining causes take the "
            "smallest remaining faces in fixed order",
            swap,
        ),
        (
            "loop_role_in_top3", "feasible_allocation",
            "per STEP: loop-role-undecided takes the largest faces, then "
            "no-closed-shell and unfitted-faces the largest remaining, then "
            "edge-spline-exceeded the smallest remaining; remaining causes "
            "take the smallest remaining faces in fixed order",
            loop,
        ),
    )
    rows: list[dict[str, object]] = []
    for name, kind, rule, values in witnesses:
        ranks = dense_ranks(values)
        ties = tie_counts(ranks)
        for cause in sorted(values, key=lambda c: (ranks[c], c)):
            rows.append({
                "witness": name,
                "witness_kind": kind,
                "allocation_rule": rule,
                "cause": cause,
                "failed_assignments": 0,
                "faces": fmt_faces(values[cause]),
                "rank": ranks[cause],
                "rank_tied": ties[cause],
            })
    counts = {row["cause"]: int(row["failed_assignments"])
              for row in inputs["ranking"]}
    for row in rows:
        row["failed_assignments"] = counts[row["cause"]]
    return rows


def build_tables() -> dict[Path, bytes]:
    inputs = load_inputs()
    check_baseline(inputs)
    step_rows, cause_rows = step_tables(inputs)
    scenario = scenario_rows(inputs)
    witnesses = witness_rows(inputs)

    total_min = sum(float(row["min_failed_pool_faces"]) for row in step_rows)
    total_max = sum(float(row["max_failed_pool_faces"]) for row in step_rows)
    total_min_rate = sum(
        float(row["min_rate_failed_pool_faces"]) for row in step_rows)
    total_max_rate = sum(
        float(row["max_rate_failed_pool_faces"]) for row in step_rows)
    if abs(total_min - MIN_POOL) > 1e-9:
        raise AssertionError(f"min pool moved: {total_min}")
    if abs(total_max - MAX_POOL) > 1e-9:
        raise AssertionError(f"max pool moved: {total_max}")
    if abs(total_min_rate - MIN_RATE_POOL) > 1e-9:
        raise AssertionError(f"min-rate pool moved: {total_min_rate}")
    if abs(total_max_rate - MAX_RATE_POOL) > 1e-9:
        raise AssertionError(f"max-rate pool moved: {total_max_rate}")
    if sum(int(row["assignments"]) for row in step_rows) != TOTAL_ASSIGNMENTS:
        raise AssertionError("STEP assignments moved")
    if sum(int(row["failed_assignments"]) for row in step_rows) != TOTAL_FAILED:
        raise AssertionError("STEP failed moved")

    baseline = baseline_values(inputs)
    base_rank = dense_ranks(baseline)
    if tuple(sorted(baseline, key=lambda c: (base_rank[c], c))[:3]) != TOP3:
        raise AssertionError("dyn-141 baseline top-3 moved")
    for scenario_name in ("baseline_uniform", "step_rate_min",
                          "step_rate_max", "cause_min_marginal",
                          "cause_max_marginal"):
        values = {row["cause"]: float(row["scenario_value"])
                  for row in scenario if row["scenario"] == scenario_name}
        ranks = dense_ranks(values)
        if tuple(sorted(values, key=lambda c: (ranks[c], c))[:3]) != TOP3:
            raise AssertionError(f"{scenario_name}: top-3 order moved")
    measured = {row["cause"]: float(row["scenario_value"])
                for row in scenario if row["scenario"] == "rate_measured_dyn126"}
    if abs(measured["no-closed-shell"] - 11240.0235) > 1e-4:
        raise AssertionError("measured-rate no-closed-shell value moved")
    measured_low = {row["cause"]: float(row["scenario_value"])
                    for row in scenario
                    if row["scenario"] == "rate_measured_min_bound"}
    measured_high = {row["cause"]: float(row["scenario_value"])
                     for row in scenario
                     if row["scenario"] == "rate_measured_max_bound"}
    if abs(measured_low["no-closed-shell"] - 710.7000) > 1e-4:
        raise AssertionError("measured-rate min-bound value moved")
    if abs(measured_high["no-closed-shell"] - 23649.4800) > 1e-4:
        raise AssertionError("measured-rate max-bound value moved")
    if sum(float(row["scenario_value"]) for row in scenario
           if row["scenario"] == "rate_zero") != 0.0:
        raise AssertionError("zero-rate scenario is not zero")

    return {
        OUT_SCENARIOS: render(SCENARIO_HEADER, scenario),
        OUT_PER_STEP: render(STEP_HEADER, step_rows),
        OUT_PER_STEP_CAUSE: render(STEP_CAUSE_HEADER, cause_rows),
        OUT_WITNESSES: render(WITNESS_HEADER, witnesses),
    }


def write_tables(out_dir: Path) -> dict[str, int]:
    tables = build_tables()
    counts: dict[str, int] = {}
    for path, content in tables.items():
        target = out_dir / path.name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        counts[path.name] = content.count(b"\n") - 1
    return counts


def check_tables() -> int:
    tables = build_tables()
    drift = [path.name for path, content in tables.items()
             if not path.exists() or path.read_bytes() != content]
    if drift:
        raise SystemExit(f"dyn-166 tables drift: {drift}")
    print("check ok: dyn-166 tables byte-identical to committed CSVs")
    return 0


def run_selftest() -> int:
    tables = build_tables()
    with tempfile.TemporaryDirectory(prefix="dyn166-") as tmp:
        counts = write_tables(Path(tmp))
        for path in tables:
            rebuilt = (Path(tmp) / path.name).read_bytes()
            if rebuilt != tables[path]:
                raise AssertionError(f"selftest: {path.name} not stable")
        if counts[OUT_SCENARIOS.name] != 72:
            raise AssertionError("selftest: scenario row count drift")
        if counts[OUT_PER_STEP.name] != 9:
            raise AssertionError("selftest: per-step row count drift")
        if counts[OUT_PER_STEP_CAUSE.name] != 29:
            raise AssertionError("selftest: per-step-cause row count drift")
        if counts[OUT_WITNESSES.name] != 24:
            raise AssertionError("selftest: witness row count drift")
        scenario = list(csv.DictReader(
            io.StringIO(tables[OUT_SCENARIOS].decode("utf-8"))))
        top = [row["cause"] for row in scenario
               if row["scenario"] == "baseline_uniform"
               and int(row["rank"]) == 1]
        if top != ["no-closed-shell"]:
            raise AssertionError("selftest: baseline top cause drift")
        witnesses = list(csv.DictReader(
            io.StringIO(tables[OUT_WITNESSES].decode("utf-8"))))
        swap = {row["cause"]: float(row["faces"]) for row in witnesses
                if row["witness"] == "swap_no_closed_vs_unfitted"}
        if swap["unfitted-faces"] <= swap["no-closed-shell"]:
            raise AssertionError("selftest: swap witness lost its inversion")
        loop = {row["cause"]: float(row["faces"]) for row in witnesses
                if row["witness"] == "loop_role_in_top3"}
        if loop["loop-role-undecided"] <= loop["edge-spline-exceeded"]:
            raise AssertionError("selftest: loop witness lost its inversion")
    print("selftest ok: 9 STEPs, 507 failed, 9 scenarios, 3 witnesses")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="build_dyn166_dyn141_sensitivity",
        description="Audit the dyn-141 intra-STEP proportional estimator.")
    parser.add_argument("--check", action="store_true",
                        help="rebuild in memory and compare committed bytes")
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--out-dir", type=Path, default=DATA)
    args = parser.parse_args(argv)
    if args.selftest:
        return run_selftest()
    if args.check:
        return check_tables()
    counts = write_tables(args.out_dir)
    print("dyn-166: " + ", ".join(
        f"{name}={count} rows" for name, count in sorted(counts.items())))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
