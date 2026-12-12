#!/usr/bin/env python3
"""dyn-664: crosscheck of dyn-647's dyn-590 recount, from dyn-141's sources.

dyn-647 recounted dyn-590's 291-check recount of dyn-141's TR-1700
export-gap ranking and published 290 MATCH plus one deliberate MISMATCH
(C182, the prose of dyn-141's Límites section).  This script derives the
same observed cells again, independently: it reads only dyn-141's eight
committed source CSVs (plus dyn-141's own published fixtures and the
dyn-185 checks for cross-checks), applies dyn-141's declared uniform
intra-STEP estimator with exact ``Fraction`` arithmetic, and compares the
result against dyn-344's committed checks CSV as the *expected* side.  No
dyn-647 aggregate is read as input.

    faces_per_assignment(step) = found_faces(step) / expanded_assignments(step)
    estimated_faces(step, cause) = failed_assignments(step, cause)
                                   * faces_per_assignment(step)

Half-up rounding (4/9/10 decimals) is exact integer division and happens
only when a value is formatted.  Checks are collected as ``(label, value)``
pairs by a list of independent section functions over one immutable
``Facts`` snapshot; the expected file only supplies ids, categories,
descriptions and expected cells, matched by description at the very end.

Writes ``docs/evidence/data/dyn-664-dyn647-recount-checks.csv`` and exits 1
by design while C182 is the only mismatch.  CSV-only and local: no corpus,
OCCT, STEP, runtime JSONL or held-out v2 data is touched.
"""

from __future__ import annotations

import csv
import hashlib
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from fractions import Fraction
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
DYN141_NOTE = ROOT / "docs" / "evidence" / "2026-12-12-dyn-141-tr1700-export-gap.md"
EXPECTED_CSV = DATA / "dyn-344-dyn275-recount-checks.csv"
OUT_CSV = DATA / "dyn-664-dyn647-recount-checks.csv"
EXPECTED_SHA256 = (
    "936b29eff218640f976ce143e40d46566d3f8770c572305c93dea48439112303"
)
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
FIXTURES = (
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


def table(name: str) -> list[dict[str, str]]:
    with (DATA / name).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fixed(value: Fraction | int, places: int) -> str:
    """Exact half-up (away from zero on ties); formatting only."""
    fraction = Fraction(value)
    sign = "-" if fraction < 0 else ""
    scaled = abs(fraction) * 10 ** places
    whole, remainder = divmod(scaled.numerator, scaled.denominator)
    if 2 * remainder >= scaled.denominator:
        whole += 1
    digits = str(whole).rjust(places + 1, "0")
    if not places:
        return sign + digits
    return f"{sign}{digits[:-places]}.{digits[-places:]}"


def shortest(value: Fraction) -> str:
    text = fixed(value, 10)
    return text.rstrip("0").rstrip(".") if "." in text else text


def split_causes(cell: str) -> Counter[str]:
    counts: Counter[str] = Counter()
    for chunk in filter(None, cell.split(";")):
        cause, _, count = chunk.rpartition(":")
        counts[cause] += int(count)
    return counts


@dataclass(frozen=True)
class StepGrid:
    """One STEP of the estimator: oracle faces, assignments and failures."""

    step: str
    oracle_faces: int
    wave6_oracle: int
    found_faces: int
    assignments: int
    wave6_total: int
    exported: int
    failed: int
    causes: tuple[tuple[str, int], ...]

    @property
    def per_assignment(self) -> Fraction:
        return Fraction(self.found_faces, self.assignments)


@dataclass(frozen=True)
class Facts:
    """Single immutable snapshot every check section reads from."""

    tables: dict[str, list[dict[str, str]]]
    fixtures: dict[str, list[dict[str, str]]]
    grid: dict[str, StepGrid]
    cells: dict[tuple[str, str], tuple[int, Fraction]]
    failed_by_cause: Counter[str]
    faces_by_cause: dict[str, Fraction]
    faces_order: tuple[str, ...]
    count_order: tuple[str, ...]
    face_rank: dict[str, int]
    summary_failures: dict[str, int]
    missing_export: int
    parts_total: int
    parts_exported: int
    parts_failed: int
    recovery: dict[str, Fraction]
    scope: dict[str, Fraction]


def build_facts() -> Facts:
    tables = {name: table(name) for name in SOURCES}
    fixtures = {name: table(name) for name in FIXTURES}
    wave6_rows = tables["issue83-wave6-per-step.csv"]
    join_rows = tables["catia-step-oracle-join.csv"]

    oracle: Counter[str] = Counter()
    found: Counter[str] = Counter()
    expanded: Counter[str] = Counter()
    multi_stem = 0
    for row in join_rows:
        step = row["step_file"]
        faces = int(row["n_faces"])
        oracle[step] += faces
        if row["catpart_found"] != "1":
            continue
        found[step] += faces
        stems = [stem for stem in row["catpart_stem"].split(";") if stem]
        expanded[step] += len(stems)
        multi_stem += len(stems) > 1

    grid: dict[str, StepGrid] = {}
    for row in wave6_rows:
        step = row["step_file"]
        grid[step] = StepGrid(
            step=step,
            oracle_faces=oracle[step],
            wave6_oracle=int(row["oracle_faces_total"]),
            found_faces=found[step],
            assignments=expanded[step],
            wave6_total=int(row["parts_total"]),
            exported=int(row["parts_exported"]),
            failed=int(row["parts_failed"]),
            causes=tuple(sorted(split_causes(row["part_failure_causes"]).items())),
        )
    if set(oracle) != set(grid):
        raise SystemExit("oracle-join and wave-6 disagree on the STEP set")

    cells: dict[tuple[str, str], tuple[int, Fraction]] = {}
    for step, entry in grid.items():
        for cause, count in entry.causes:
            cells[(step, cause)] = (count, count * entry.per_assignment)

    failed_by_cause: Counter[str] = Counter()
    faces_by_cause: dict[str, Fraction] = defaultdict(Fraction)
    for (_, cause), (count, faces) in cells.items():
        failed_by_cause[cause] += count
        faces_by_cause[cause] += faces

    faces_order = tuple(sorted(faces_by_cause,
                               key=lambda cause: (-faces_by_cause[cause], cause)))
    count_order = tuple(sorted(failed_by_cause,
                               key=lambda cause: (-failed_by_cause[cause], cause)))
    face_rank = {cause: index + 1 for index, cause in enumerate(faces_order)}

    summary = tables["issue83-wave6-summary.csv"]
    summary_failures = {row["key"]: int(row["wave6_count"])
                        for row in summary if row["section"] == "part_failure"}
    missing_export = next(
        int(row["wave6_count"]) for row in summary
        if row["section"] == "unmatched_reason"
        and row["key"] == "missing_solid_export")

    dyn126 = {row["population"]: row for row in tables["dyn-126-summary.csv"]}
    dyn134 = {row["metric"]: row["value"]
              for row in tables["dyn-134-far-summary.csv"]}
    sample = int(dyn126["cohort_no_closed_shell"]["sample_size"])
    gained = int(dyn126["cohort_no_closed_shell"]["gained_exact"])
    far_in_solid = int(dyn134["far_groups_in_solids"])
    h1_in_solid = (
        int(dyn134["subfamily_h1_decoded_confirmed_in_solid"])
        + int(dyn134["subfamily_h1_decoded_dense_confirmed_in_solid"]))

    recovery = dict.fromkeys(CAUSES, Fraction(0))
    recovery["no-closed-shell"] = Fraction(gained, sample)
    scope = dict.fromkeys(CAUSES, Fraction(0))
    scope.update({
        "no-closed-shell": Fraction(1),
        "unfitted-faces": Fraction(h1_in_solid, far_in_solid),
        "edge-spline-exceeded": Fraction(1),
    })

    return Facts(
        tables=tables,
        fixtures=fixtures,
        grid=grid,
        cells=cells,
        failed_by_cause=failed_by_cause,
        faces_by_cause=faces_by_cause,
        faces_order=faces_order,
        count_order=count_order,
        face_rank=face_rank,
        summary_failures=summary_failures,
        missing_export=missing_export,
        parts_total=sum(entry.wave6_total for entry in grid.values()),
        parts_exported=sum(entry.exported for entry in grid.values()),
        parts_failed=sum(entry.failed for entry in grid.values()),
        recovery=recovery,
        scope=scope,
    )


# -- check sections ------------------------------------------------------
# Each section is a pure generator over Facts; SECTIONS fixes their order.


def hashes(facts: Facts) -> Iterable[tuple[str, object]]:
    for name in SOURCES + FIXTURES:
        yield f"{name} sha256", digest(DATA / name)
    yield f"{DYN141_NOTE.name} sha256", digest(DYN141_NOTE)


def population(facts: Facts) -> Iterable[tuple[str, object]]:
    grid = facts.grid
    yield "wave6 per-step rows", len(grid)
    yield "oracle-join rows", len(facts.tables["catia-step-oracle-join.csv"])
    yield "STEP sets equal (join vs wave6)", sorted(grid)
    yield "assignments (parts_total sum)", facts.parts_total
    yield "exported assignments sum", facts.parts_exported
    yield "failed assignments sum", facts.parts_failed
    yield "exported+failed", facts.parts_exported + facts.parts_failed
    yield ("exported share pct (4dp)",
           fixed(Fraction(facts.parts_exported, facts.parts_total) * 100, 4))
    yield ("join expanded assignments == parts_total per STEP (mismatch count)",
           sum(1 for entry in grid.values()
               if entry.assignments != entry.wave6_total))
    yield ("join oracle faces == wave6 oracle_faces_total per STEP (mismatch count)",
           sum(1 for entry in grid.values()
               if entry.oracle_faces != entry.wave6_oracle))
    yield "oracle faces total", sum(entry.oracle_faces for entry in grid.values())
    yield "found oracle faces total", sum(entry.found_faces for entry in grid.values())
    yield ("not-found oracle faces total",
           sum(entry.oracle_faces - entry.found_faces for entry in grid.values()))
    yield ("found+not-found == oracle total",
           sum(entry.oracle_faces for entry in grid.values()))
    yield "join expanded assignments total", sum(entry.assignments for entry in grid.values())
    multi_stem = sum(
        1 for row in facts.tables["catia-step-oracle-join.csv"]
        if len([stem for stem in row["catpart_stem"].split(";") if stem]) > 1)
    yield "multi-stem join rows total", multi_stem
    yield "wave6 summary part_failure total", sum(facts.summary_failures.values())
    yield "missing_solid_export faces (wave6 summary)", facts.missing_export


def per_step(facts: Facts) -> Iterable[tuple[str, object]]:
    for step in sorted(facts.grid):
        entry = facts.grid[step]
        yield f"{step} expanded assignments", entry.assignments
        yield f"{step} found oracle faces", entry.found_faces
        yield f"{step} faces/assignment (4dp)", fixed(entry.per_assignment, 4)
        yield (f"{step} estimated faces behind failed (4dp)",
               fixed(entry.failed * entry.per_assignment, 4))
        yield f"{step} parts_exported", entry.exported
        yield f"{step} parts_failed", entry.failed


def cells(facts: Facts) -> Iterable[tuple[str, object]]:
    yield "cause set", sorted(facts.failed_by_cause)
    yield "cause counts sum", sum(facts.failed_by_cause.values())
    yield "(STEP,cause) groups recomputed", len(facts.cells)
    yield "(STEP,cause) set", sorted(facts.cells)
    published = facts.fixtures["dyn-141-per-step-cause.csv"]
    yield ("(STEP,cause) count cells vs dyn-141 csv (mismatch count)",
           sum(1 for row in published
               if facts.cells.get((row["step_file"], row["cause"]), (0, Fraction(0)))[0]
               != int(row["failed_assignments"])))
    yield ("(STEP,cause) faces cells vs dyn-141 csv 4dp (mismatch count)",
           sum(1 for row in published
               if fixed(facts.cells.get(
                   (row["step_file"], row["cause"]), (0, Fraction(0)))[1], 4)
               != row["estimated_oracle_faces_behind_cause"]))


def causes(facts: Facts) -> Iterable[tuple[str, object]]:
    for cause in CAUSES:
        faces = facts.faces_by_cause[cause]
        yield f"{cause} failed assignments", facts.failed_by_cause[cause]
        yield f"{cause} wave6-summary part_failure count", facts.summary_failures.get(cause)
        yield f"{cause} estimated faces (4dp)", fixed(faces, 4)
        yield (f"{cause} share of failed (9dp)",
               fixed(Fraction(facts.failed_by_cause[cause], facts.parts_failed), 9))
        yield f"{cause} rank by estimated faces", facts.face_rank[cause]
        yield (f"{cause} faces at measured ticket rate (4dp)",
               fixed(faces * facts.recovery[cause], 4))
        yield f"{cause} faces in design scope (4dp)", fixed(faces * facts.scope[cause], 4)
        yield (f"{cause} faces outside design scope (4dp)",
               fixed(faces - faces * facts.scope[cause], 4))
        yield f"{cause} design scope fraction", shortest(facts.scope[cause])
        yield f"{cause} measured recovery fraction", shortest(facts.recovery[cause])


def ranking(facts: Facts) -> Iterable[tuple[str, object]]:
    pairs = list(combinations(facts.count_order, 2))
    strict = [(first, second) for first, second in pairs
              if facts.failed_by_cause[first] > facts.failed_by_cause[second]]
    ties = [(first, second) for first, second in pairs
            if facts.failed_by_cause[first] == facts.failed_by_cause[second]]
    reversed_pairs = [(first, second) for first, second in strict
                      if facts.faces_by_cause[first] < facts.faces_by_cause[second]]
    reversed_pair = reversed_pairs[0] if reversed_pairs else None

    yield "full cause order by estimated faces", ">".join(facts.faces_order)
    yield "full cause order by failed assignments", ">".join(facts.count_order)
    yield "top-3 order by estimated faces", ">".join(facts.faces_order[:3])
    yield ("top-3 assignments (279+130+88)",
           sum(facts.failed_by_cause[cause] for cause in TOP3))
    yield ("top-3 share of 507 pct (4dp)",
           fixed(Fraction(sum(facts.failed_by_cause[cause] for cause in TOP3),
                         facts.parts_failed) * 100, 4))
    yield "strict failed-assignment order pairs", len(strict)
    yield "pairs with equal failed counts (not ordered)", len(ties)
    yield ("only strict count-order pair whose faces order is reversed",
           ">".join(reversed_pair) if reversed_pair else "")
    yield ("that pair's order by estimated faces",
           ">".join(sorted(reversed_pair,
                           key=lambda cause: -facts.faces_by_cause[cause]))
           if reversed_pair else "")
    yield ("dyn-141 Límites ll.196-199: strict count-order pairs whose "
           "estimated-faces order agrees",
           f"{len(strict) - len(reversed_pairs)}/{len(strict)}")


def pool(facts: Facts) -> Iterable[tuple[str, object]]:
    by_step = sum((Fraction(entry.failed) * entry.per_assignment
                   for entry in facts.grid.values()), Fraction(0))
    by_cause = sum(facts.faces_by_cause.values(), Fraction(0))
    rounded = sum((Fraction(row["estimated_faces_behind_failed"])
                   for row in facts.fixtures["dyn-141-per-step.csv"]), Fraction(0))
    yield "failed pool, by STEP route (4dp)", fixed(by_step, 4)
    yield "failed pool, by cause route (4dp)", fixed(by_cause, 4)
    yield "dyn-141 rounded per-STEP cells sum (4dp)", fixed(rounded, 4)
    yield ("420361 missing_solid_export minus failed pool (4dp)",
           fixed(Fraction(facts.missing_export) - by_cause, 4))


def residual(facts: Facts) -> Iterable[tuple[str, object]]:
    rest = [cause for cause in facts.faces_order if cause not in TOP3]
    count = sum(facts.failed_by_cause[cause] for cause in rest)
    faces = sum((facts.faces_by_cause[cause] for cause in rest), Fraction(0))
    yield "causes without a live ticket", len(rest)
    yield "assignments in residual causes", count
    yield "residual estimated faces (4dp)", fixed(faces, 4)
    yield ("residual share of 507 pct (4dp)",
           fixed(Fraction(count, facts.parts_failed) * 100, 4))


def dev(facts: Facts) -> Iterable[tuple[str, object]]:
    rows = facts.tables["dyn-125-dev-taxonomy.csv"]
    total = sum(int(row["count"]) for row in rows)
    exact_ok = sum(int(row["count"]) for row in rows if row["status"] == "exact_ok")
    non_exact = total - exact_ok
    by_cause: Counter[str] = Counter()
    statuses: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        if row["status"] == "exact_ok":
            continue
        by_cause[row["primary_cause"]] += int(row["count"])
        statuses[row["primary_cause"]].add(row["status"])

    yield "dev taxonomy parts total", total
    yield "dev exact_ok parts", exact_ok
    yield "dev non-exact denominator", non_exact
    yield "dev exact_ok pct (4dp)", fixed(Fraction(exact_ok, total) * 100, 4)
    yield "dev top-3 count", sum(by_cause[cause] for cause in TOP3)
    yield ("dev top-3 share pct (4dp)",
           fixed(Fraction(sum(by_cause[cause] for cause in TOP3), non_exact) * 100, 4))
    compare = facts.fixtures["dyn-141-dev-compare.csv"]
    yield "dyn-141 dev-compare rows", len(compare)
    yield ("dyn-141 dev-compare has no exact_ok row",
           all(row["cause"] != "exact_ok" for row in compare))

    for cause in CAUSES:
        tr_share = Fraction(facts.failed_by_cause[cause], facts.parts_failed)
        dev_share = Fraction(by_cause.get(cause, 0), non_exact)
        yield f"{cause} TR failed assignments", facts.failed_by_cause[cause]
        yield f"{cause} dev parts", by_cause.get(cause, 0)
        yield f"{cause} TR share (9dp)", fixed(tr_share, 9)
        yield f"{cause} dev share (9dp)", fixed(dev_share, 9)
        yield (f"{cause} share delta pp (8dp)",
               fixed(tr_share * 100 - dev_share * 100, 8))
        yield f"{cause} in dev taxonomy", int(by_cause.get(cause, 0) > 0)
        yield f"{cause} dev statuses", ";".join(sorted(statuses.get(cause, ())))


def tickets(facts: Facts) -> Iterable[tuple[str, object]]:
    dyn126 = {row["population"]: row for row in facts.tables["dyn-126-summary.csv"]}
    dyn127 = {row["metric"]: row["value"] for row in facts.tables["dyn-127-run-summary.csv"]}
    dyn128 = facts.tables["dyn-128-edge-spline-parts.csv"]
    dyn134 = {row["metric"]: row["value"] for row in facts.tables["dyn-134-far-summary.csv"]}
    sample = int(dyn126["cohort_no_closed_shell"]["sample_size"])
    gained = int(dyn126["cohort_no_closed_shell"]["gained_exact"])
    far_in_solid = int(dyn134["far_groups_in_solids"])
    h1_in_solid = (
        int(dyn134["subfamily_h1_decoded_confirmed_in_solid"])
        + int(dyn134["subfamily_h1_decoded_dense_confirmed_in_solid"]))

    yield "dyn-126 no-closed-shell sample size", sample
    yield "dyn-126 no-closed-shell gained exact", gained
    yield "dyn-126 measured rate", f"{gained}/{sample}"
    yield ("no-closed-shell faces at 6/100 (4dp)",
           fixed(facts.faces_by_cause["no-closed-shell"]
                 * Fraction(gained, sample), 4))
    yield "dyn-127 unfitted sample parts", dyn127["cohort_sample_parts"]
    yield "dyn-127 unfitted gained exact", dyn127["cohort_gained_exact"]
    yield ("dyn-127 measured rate",
           f"{dyn127['cohort_gained_exact']}/{dyn127['cohort_sample_parts']}")
    yield "dyn-127 fit_complete (intermediate, not exact)", dyn127["cohort_fit_complete"]
    yield "dyn-127 far-bearing parts", dyn127["cohort_n_class_far_above_tolerance"]
    yield "dyn-134 sampled far parts", int(dyn134["sampled_parts"])
    yield ("dyn-134 far parts equals dyn-127 far cohort",
           int(dyn134["population_far_parts"]))
    yield "dyn-134 far groups", int(dyn134["far_groups"])
    yield "dyn-134 in-solid far groups", far_in_solid
    yield ("dyn-134 in-solid + outside far groups",
           far_in_solid + int(dyn134["far_groups_outside_solids"]))
    yield "dyn-134p2 H1 in-solid groups", h1_in_solid
    yield "dyn-134p2 H1 scope groups", f"{h1_in_solid}/{far_in_solid}"
    yield ("dyn-134p2 H1 scope fraction (10dp)",
           fixed(Fraction(h1_in_solid, far_in_solid), 10))
    unfitted = facts.faces_by_cause["unfitted-faces"]
    in_scope = unfitted * Fraction(h1_in_solid, far_in_solid)
    yield "unfitted faces in dyn-134p2 scope (4dp)", fixed(in_scope, 4)
    yield "unfitted faces outside dyn-134p2 scope (4dp)", fixed(unfitted - in_scope, 4)
    yield "dyn-128 edge-spline census parts", len(dyn128)
    yield "dyn-128 census refused parts", sum(1 for row in dyn128 if row["status"] == "refused")


def md_compart(facts: Facts) -> Iterable[tuple[str, object]]:
    step = "MD-Compart-02A-mtu"
    entry = facts.grid[step]
    assignments, faces = facts.cells[(step, "loop-role-undecided")]
    loop_faces = facts.faces_by_cause["loop-role-undecided"]
    yield "MD-Compart found faces", entry.found_faces
    yield "MD-Compart expanded assignments", entry.assignments
    yield "MD-Compart faces/assignment (4dp)", fixed(entry.per_assignment, 4)
    yield "MD-Compart loop-role assignments", assignments
    yield "MD-Compart loop-role faces (4dp)", fixed(faces, 4)
    yield ("MD-Medio loop-role faces (4dp)",
           fixed(facts.cells[("MD-Medio-Stern", "loop-role-undecided")][1], 4))
    yield ("MD-MTU loop-role faces (4dp)",
           fixed(facts.cells[("MD-MTU-16V-652-MB81", "loop-role-undecided")][1], 4))
    yield "loop-role assignments", facts.failed_by_cause["loop-role-undecided"]
    yield ("loop-role STEPs",
           len({name for (name, cause) in facts.cells if cause == "loop-role-undecided"}))
    yield "loop-role total faces (4dp)", fixed(loop_faces, 4)
    yield "MD-Compart share of loop-role faces pct (4dp)", fixed(faces / loop_faces * 100, 4)


def dyn185(facts: Facts) -> Iterable[tuple[str, object]]:
    rows = facts.fixtures["dyn-185-dyn141-recount-checks.csv"]
    bad = [row for row in rows if row["result"] != "MATCH"]
    yield "dyn-185 checks rows", len(rows)
    yield "dyn-185 MATCH rows", sum(1 for row in rows if row["result"] == "MATCH")
    yield "dyn-185 MISMATCH rows", len(bad)
    yield ("dyn-185 mismatch id/category",
           f"{bad[0]['check_id']}/{bad[0]['category']}" if len(bad) == 1 else "unexpected")
    yield ("dyn-185 C109 observed equals derived MD-Compart loop-role cell (4dp)",
           fixed(facts.cells[("MD-Compart-02A-mtu", "loop-role-undecided")][1], 4)
           if len(bad) == 1 else "missing")


SECTIONS = (hashes, population, per_step, cells, causes, ranking, pool,
            residual, dev, tickets, md_compart, dyn185)


def collect(facts: Facts) -> dict[str, str]:
    derived: dict[str, str] = {}
    for section in SECTIONS:
        for label, value in section(facts):
            if label in derived:
                raise SystemExit(f"duplicate check label: {label!r}")
            derived[label] = str(value)
    return derived


def assemble(facts: Facts) -> list[dict[str, str]]:
    if digest(EXPECTED_CSV) != EXPECTED_SHA256:
        raise SystemExit("expected checks CSV digest changed")
    claims = table(EXPECTED_CSV.name)
    derived = collect(facts)
    wanted = {claim["description"] for claim in claims}
    if wanted != set(derived):
        raise SystemExit(
            "check structure drift: "
            f"missing={sorted(wanted - set(derived))} "
            f"extra={sorted(set(derived) - wanted)}")
    return [{
        "check_id": claim["check_id"],
        "category": claim["category"],
        "description": claim["description"],
        "expected": claim["expected"],
        "observed": derived[claim["description"]],
        "result": ("MATCH" if claim["expected"] == derived[claim["description"]]
                   else "MISMATCH"),
    } for claim in claims]


def main() -> int:
    rows = assemble(build_facts())
    OUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    with OUT_CSV.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)

    tally = Counter(row["result"] for row in rows)
    print(f"dyn-664 crosscheck: {len(rows)} checks, {tally['MATCH']} MATCH, "
          f"{tally['MISMATCH']} MISMATCH")
    for row in rows:
        if row["result"] == "MISMATCH":
            print(f"MISMATCH {row['check_id']} [{row['category']}] "
                  f"{row['description']}: expected {row['expected']}, "
                  f"observed {row['observed']}")
    return 1 if tally["MISMATCH"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
