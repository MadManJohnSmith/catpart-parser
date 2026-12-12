#!/usr/bin/env python3
"""dyn-710: independent recount of dyn-685's recount of dyn-664.

dyn-685 re-derived dyn-141's TR-1700 export-gap recount and reported 291
checks: 290 MATCH plus one deliberate MISMATCH (C182, the prose of dyn-141's
Limites section), with a checks CSV byte-identical (sha256 936b29ef...) to
the published one.  This script re-derives the same observations from
dyn-141's committed grid only, without reading any dyn-685, dyn-664 or
dyn-647 aggregate as input:

    step_unit_cost(step) = found_faces(step) / expanded_assignments(step)
    cell_faces(step, cause) = failed_assignments(step, cause)
                              * step_unit_cost(step)

All arithmetic is exact ``Fraction``; a value is rounded half-up (ties away
from zero) only when it is formatted.  The expected side is dyn-344's
committed checks CSV, which supplies ids, categories, descriptions and
expected cells and is digest-checked before use.

The layout is a pure derivation object (``Derivation``) feeding generator
sections registered by decorator; ``collect`` folds the sections into one
label -> observed mapping, rejecting duplicate labels.

Writes ``docs/evidence/data/dyn-710-dyn685-recount-checks.csv`` and exits 1
by design while C182 is the only mismatch.  CSV-only and local: no corpus,
OCCT, STEP, runtime JSONL or held-out v2 data is touched.
"""

from __future__ import annotations

import csv
import hashlib
from collections import Counter, defaultdict
from dataclasses import dataclass
from fractions import Fraction
from itertools import combinations
from pathlib import Path
from typing import Callable, Iterable

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "docs" / "evidence"
DATA = EVIDENCE / "data"
NOTE_DYN141 = EVIDENCE / "2026-12-12-dyn-141-tr1700-export-gap.md"
CLAIMS_CSV = DATA / "dyn-344-dyn275-recount-checks.csv"
OUTPUT_CSV = DATA / "dyn-710-dyn685-recount-checks.csv"
CLAIMS_SHA256 = "936b29eff218640f976ce143e40d46566d3f8770c572305c93dea48439112303"
CSV_COLUMNS = ("check_id", "category", "description", "expected", "observed", "result")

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
FIXTURE_FILES = (
    "dyn-141-per-step.csv",
    "dyn-141-per-step-cause.csv",
    "dyn-141-cause-ranking.csv",
    "dyn-141-dev-compare.csv",
    "dyn-185-dyn141-recount-checks.csv",
)
CAUSE_ORDER = (
    "no-closed-shell",
    "unfitted-faces",
    "edge-spline-exceeded",
    "loop-role-undecided",
    "corner-refit-degenerate",
    "corner-refit-shift-exceeded",
    "timeout",
    "unsupported-surface",
)
LIVE_CAUSES = CAUSE_ORDER[:3]


# -- IO ------------------------------------------------------------------


def load_table(name: str) -> list[dict[str, str]]:
    with (DATA / name).open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def file_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# -- exact decimal formatting -------------------------------------------


def _half_up_units(value: Fraction | int, places: int) -> tuple[int, str]:
    """Scale by 10**places and round half-up (ties away from zero)."""
    number = Fraction(value)
    sign = "-" if number < 0 else ""
    number = abs(number)
    whole, rest = divmod(number.numerator * 10**places, number.denominator)
    if 2 * rest >= number.denominator:
        whole += 1
    return whole, sign


def fixed(value: Fraction | int, places: int) -> str:
    """Half-up decimal with exactly ``places`` digits."""
    units, sign = _half_up_units(value, places)
    if places == 0:
        return f"{sign}{units}"
    scale = 10**places
    return f"{sign}{units // scale}.{units % scale:0{places}d}"


def trimmed(value: Fraction | int) -> str:
    """Half-up at 10 places, then trailing zeros removed."""
    text = fixed(value, 10)
    return text.rstrip("0").rstrip(".") if "." in text else text


# -- source grid ---------------------------------------------------------


def split_causes(cell: str) -> Counter[str]:
    tally: Counter[str] = Counter()
    for entry in filter(None, cell.split(";")):
        cause, _, count = entry.rpartition(":")
        tally[cause] += int(count)
    return tally


def summary_counts(tables: dict[str, list[dict[str, str]]],
                   section: str) -> dict[str, int]:
    return {row["key"]: int(row["wave6_count"])
            for row in tables["issue83-wave6-summary.csv"]
            if row["section"] == section}


@dataclass(frozen=True)
class StepFacts:
    name: str
    oracle_faces: int
    wave6_oracle: int
    found_faces: int
    assignments: int
    wave6_parts: int
    exported: int
    failed: int
    causes: tuple[tuple[str, int], ...]

    @property
    def unit_cost(self) -> Fraction:
        return Fraction(self.found_faces, self.assignments)


class Grid:
    """Per-STEP tallies, joined from the oracle join and the wave-6 rows."""

    def __init__(self, tables: dict[str, list[dict[str, str]]]) -> None:
        self.join_rows = tables["catia-step-oracle-join.csv"]
        oracle: Counter[str] = Counter()
        found: Counter[str] = Counter()
        expanded: Counter[str] = Counter()
        for row in self.join_rows:
            step = row["step_file"]
            faces = int(row["n_faces"])
            oracle[step] += faces
            if row["catpart_found"] != "1":
                continue
            found[step] += faces
            expanded[step] += sum(1 for stem in row["catpart_stem"].split(";") if stem)

        self.steps: dict[str, StepFacts] = {}
        for row in tables["issue83-wave6-per-step.csv"]:
            step = row["step_file"]
            self.steps[step] = StepFacts(
                name=step,
                oracle_faces=oracle[step],
                wave6_oracle=int(row["oracle_faces_total"]),
                found_faces=found[step],
                assignments=expanded[step],
                wave6_parts=int(row["parts_total"]),
                exported=int(row["parts_exported"]),
                failed=int(row["parts_failed"]),
                causes=tuple(sorted(split_causes(row["part_failure_causes"]).items())),
            )
        if set(self.steps) != set(oracle):
            raise SystemExit("wave-6 and oracle join disagree on the STEP set")


def recovery_and_scope(
        tables: dict[str, list[dict[str, str]]],
) -> tuple[dict[str, Fraction], dict[str, Fraction]]:
    dyn126 = {row["population"]: row for row in tables["dyn-126-summary.csv"]}
    dyn134 = {row["metric"]: row["value"] for row in tables["dyn-134-far-summary.csv"]}
    sample = int(dyn126["cohort_no_closed_shell"]["sample_size"])
    gained = int(dyn126["cohort_no_closed_shell"]["gained_exact"])
    in_solid = int(dyn134["far_groups_in_solids"])
    h1 = (int(dyn134["subfamily_h1_decoded_confirmed_in_solid"])
          + int(dyn134["subfamily_h1_decoded_dense_confirmed_in_solid"]))

    recovery = dict.fromkeys(CAUSE_ORDER, Fraction(0))
    recovery["no-closed-shell"] = Fraction(gained, sample)
    scope = dict.fromkeys(CAUSE_ORDER, Fraction(0))
    scope.update({
        "no-closed-shell": Fraction(1),
        "unfitted-faces": Fraction(h1, in_solid),
        "edge-spline-exceeded": Fraction(1),
    })
    return recovery, scope


class Derivation:
    """Every quantity the checks need, computed once from the source rows."""

    def __init__(self, tables: dict[str, list[dict[str, str]]],
                 fixtures: dict[str, list[dict[str, str]]]) -> None:
        self.tables = tables
        self.fixtures = fixtures
        self.grid = Grid(tables)
        self.cells: dict[tuple[str, str], tuple[int, Fraction]] = {
            (step.name, cause): (count, count * step.unit_cost)
            for step in self.grid.steps.values()
            for cause, count in step.causes
        }
        self.failed: Counter[str] = Counter()
        self.faces: dict[str, Fraction] = defaultdict(Fraction)
        for (_, cause), (count, estimate) in self.cells.items():
            self.failed[cause] += count
            self.faces[cause] += estimate
        self.failed_total = sum(self.failed.values())
        self.by_faces = sorted(self.faces, key=lambda cause: (-self.faces[cause], cause))
        self.by_failed = sorted(self.failed, key=lambda cause: (-self.failed[cause], cause))
        self.rank = {cause: index + 1 for index, cause in enumerate(self.by_faces)}
        self.recovery, self.scope = recovery_and_scope(tables)


# -- check sections ------------------------------------------------------

SECTIONS: list[Callable[[Derivation], Iterable[tuple[str, object]]]] = []


def section(fn: Callable[[Derivation], Iterable[tuple[str, object]]],
            ) -> Callable[[Derivation], Iterable[tuple[str, object]]]:
    SECTIONS.append(fn)
    return fn


@section
def digests(derivation: Derivation) -> Iterable[tuple[str, object]]:
    for name in SOURCE_FILES + FIXTURE_FILES:
        yield f"{name} sha256", file_digest(DATA / name)
    yield f"{NOTE_DYN141.name} sha256", file_digest(NOTE_DYN141)


@section
def population(derivation: Derivation) -> Iterable[tuple[str, object]]:
    steps = derivation.grid.steps
    join_rows = derivation.grid.join_rows
    parts_total = sum(step.wave6_parts for step in steps.values())
    exported = sum(step.exported for step in steps.values())
    failed = sum(step.failed for step in steps.values())
    oracle_total = sum(step.oracle_faces for step in steps.values())
    found_total = sum(step.found_faces for step in steps.values())
    missing_export = summary_counts(derivation.tables, "unmatched_reason")["missing_solid_export"]
    yield "wave6 per-step rows", len(steps)
    yield "oracle-join rows", len(join_rows)
    yield "STEP sets equal (join vs wave6)", sorted(steps)
    yield "assignments (parts_total sum)", parts_total
    yield "exported assignments sum", exported
    yield "failed assignments sum", failed
    yield "exported+failed", exported + failed
    yield "exported share pct (4dp)", fixed(Fraction(exported, parts_total) * 100, 4)
    yield ("join expanded assignments == parts_total per STEP (mismatch count)",
           sum(1 for step in steps.values() if step.assignments != step.wave6_parts))
    yield ("join oracle faces == wave6 oracle_faces_total per STEP (mismatch count)",
           sum(1 for step in steps.values() if step.oracle_faces != step.wave6_oracle))
    yield "oracle faces total", oracle_total
    yield "found oracle faces total", found_total
    yield "not-found oracle faces total", oracle_total - found_total
    yield "found+not-found == oracle total", found_total + (oracle_total - found_total)
    yield "join expanded assignments total", sum(step.assignments for step in steps.values())
    yield "multi-stem join rows total", sum(
        1 for row in join_rows
        if sum(1 for stem in row["catpart_stem"].split(";") if stem) > 1)
    yield "wave6 summary part_failure total", sum(
        summary_counts(derivation.tables, "part_failure").values())
    yield "missing_solid_export faces (wave6 summary)", missing_export


@section
def per_step(derivation: Derivation) -> Iterable[tuple[str, object]]:
    for name in sorted(derivation.grid.steps):
        step = derivation.grid.steps[name]
        yield f"{name} expanded assignments", step.assignments
        yield f"{name} found oracle faces", step.found_faces
        yield f"{name} faces/assignment (4dp)", fixed(step.unit_cost, 4)
        yield f"{name} estimated faces behind failed (4dp)", fixed(step.failed * step.unit_cost, 4)
        yield f"{name} parts_exported", step.exported
        yield f"{name} parts_failed", step.failed


@section
def cell_checks(derivation: Derivation) -> Iterable[tuple[str, object]]:
    published = derivation.fixtures["dyn-141-per-step-cause.csv"]
    empty = (0, Fraction(0))
    yield "(STEP,cause) groups recomputed", len(derivation.cells)
    yield "(STEP,cause) set", sorted(derivation.cells)
    yield ("(STEP,cause) count cells vs dyn-141 csv (mismatch count)",
           sum(1 for row in published
               if derivation.cells.get((row["step_file"], row["cause"]), empty)[0]
               != int(row["failed_assignments"])))
    yield ("(STEP,cause) faces cells vs dyn-141 csv 4dp (mismatch count)",
           sum(1 for row in published
               if fixed(derivation.cells.get((row["step_file"], row["cause"]), empty)[1], 4)
               != row["estimated_oracle_faces_behind_cause"]))


@section
def causes(derivation: Derivation) -> Iterable[tuple[str, object]]:
    summary = summary_counts(derivation.tables, "part_failure")
    yield "cause set", sorted(derivation.failed)
    yield "cause counts sum", derivation.failed_total
    for cause in CAUSE_ORDER:
        estimate = derivation.faces[cause]
        scope = derivation.scope[cause]
        yield f"{cause} failed assignments", derivation.failed[cause]
        yield f"{cause} wave6-summary part_failure count", summary.get(cause)
        yield f"{cause} estimated faces (4dp)", fixed(estimate, 4)
        yield f"{cause} share of failed (9dp)", fixed(Fraction(derivation.failed[cause],
                                                             derivation.failed_total), 9)
        yield f"{cause} rank by estimated faces", derivation.rank[cause]
        yield f"{cause} faces at measured ticket rate (4dp)", fixed(estimate * derivation.recovery[cause], 4)
        yield f"{cause} faces in design scope (4dp)", fixed(estimate * scope, 4)
        yield f"{cause} faces outside design scope (4dp)", fixed(estimate - estimate * scope, 4)
        yield f"{cause} design scope fraction", trimmed(scope)
        yield f"{cause} measured recovery fraction", trimmed(derivation.recovery[cause])


@section
def ranking(derivation: Derivation) -> Iterable[tuple[str, object]]:
    pairs = list(combinations(derivation.by_failed, 2))
    strict = [(a, b) for a, b in pairs if derivation.failed[a] > derivation.failed[b]]
    ties = [(a, b) for a, b in pairs if derivation.failed[a] == derivation.failed[b]]
    flipped = [(a, b) for a, b in strict if derivation.faces[a] < derivation.faces[b]]
    pair = flipped[0] if flipped else None
    top3 = sum(derivation.failed[cause] for cause in LIVE_CAUSES)
    yield "full cause order by estimated faces", ">".join(derivation.by_faces)
    yield "full cause order by failed assignments", ">".join(derivation.by_failed)
    yield "top-3 order by estimated faces", ">".join(derivation.by_faces[:3])
    yield "top-3 assignments (279+130+88)", top3
    yield "top-3 share of 507 pct (4dp)", fixed(Fraction(top3, derivation.failed_total) * 100, 4)
    yield "strict failed-assignment order pairs", len(strict)
    yield "pairs with equal failed counts (not ordered)", len(ties)
    yield ("only strict count-order pair whose faces order is reversed",
           ">".join(pair) if pair else "")
    yield ("that pair's order by estimated faces",
           ">".join(sorted(pair, key=lambda cause: -derivation.faces[cause])) if pair else "")
    yield ("dyn-141 Límites ll.196-199: strict count-order pairs whose "
           "estimated-faces order agrees",
           f"{len(strict) - len(flipped)}/{len(strict)}")


@section
def pool(derivation: Derivation) -> Iterable[tuple[str, object]]:
    by_step = sum((Fraction(step.failed) * step.unit_cost
                   for step in derivation.grid.steps.values()), Fraction(0))
    by_cause = sum(derivation.faces.values(), Fraction(0))
    rounded = sum((Fraction(row["estimated_faces_behind_failed"])
                   for row in derivation.fixtures["dyn-141-per-step.csv"]), Fraction(0))
    missing = summary_counts(derivation.tables, "unmatched_reason")["missing_solid_export"]
    yield "failed pool, by STEP route (4dp)", fixed(by_step, 4)
    yield "failed pool, by cause route (4dp)", fixed(by_cause, 4)
    yield "dyn-141 rounded per-STEP cells sum (4dp)", fixed(rounded, 4)
    yield "420361 missing_solid_export minus failed pool (4dp)", fixed(Fraction(missing) - by_cause, 4)


@section
def residual(derivation: Derivation) -> Iterable[tuple[str, object]]:
    rest = [cause for cause in CAUSE_ORDER if cause not in LIVE_CAUSES]
    count = sum(derivation.failed[cause] for cause in rest)
    faces = sum((derivation.faces[cause] for cause in rest), Fraction(0))
    yield "causes without a live ticket", len(rest)
    yield "assignments in residual causes", count
    yield "residual estimated faces (4dp)", fixed(faces, 4)
    yield "residual share of 507 pct (4dp)", fixed(Fraction(count, derivation.failed_total) * 100, 4)


@section
def dev(derivation: Derivation) -> Iterable[tuple[str, object]]:
    rows = derivation.tables["dyn-125-dev-taxonomy.csv"]
    total = sum(int(row["count"]) for row in rows)
    exact = sum(int(row["count"]) for row in rows if row["status"] == "exact_ok")
    non_exact = total - exact
    parts: Counter[str] = Counter()
    statuses: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        if row["status"] == "exact_ok":
            continue
        parts[row["primary_cause"]] += int(row["count"])
        statuses[row["primary_cause"]].add(row["status"])
    top3 = sum(parts[cause] for cause in LIVE_CAUSES)
    compare = derivation.fixtures["dyn-141-dev-compare.csv"]
    yield "dev taxonomy parts total", total
    yield "dev exact_ok parts", exact
    yield "dev non-exact denominator", non_exact
    yield "dev exact_ok pct (4dp)", fixed(Fraction(exact, total) * 100, 4)
    yield "dev top-3 count", top3
    yield "dev top-3 share pct (4dp)", fixed(Fraction(top3, non_exact) * 100, 4)
    yield "dyn-141 dev-compare rows", len(compare)
    yield "dyn-141 dev-compare has no exact_ok row", all(row["cause"] != "exact_ok" for row in compare)
    for cause in CAUSE_ORDER:
        tr_share = Fraction(derivation.failed[cause], derivation.failed_total)
        dev_share = Fraction(parts.get(cause, 0), non_exact)
        yield f"{cause} TR failed assignments", derivation.failed[cause]
        yield f"{cause} dev parts", parts.get(cause, 0)
        yield f"{cause} TR share (9dp)", fixed(tr_share, 9)
        yield f"{cause} dev share (9dp)", fixed(dev_share, 9)
        yield f"{cause} share delta pp (8dp)", fixed(tr_share * 100 - dev_share * 100, 8)
        yield f"{cause} in dev taxonomy", int(parts.get(cause, 0) > 0)
        yield f"{cause} dev statuses", ";".join(sorted(statuses.get(cause, ())))


@section
def tickets(derivation: Derivation) -> Iterable[tuple[str, object]]:
    dyn126 = {row["population"]: row for row in derivation.tables["dyn-126-summary.csv"]}
    dyn127 = {row["metric"]: row["value"] for row in derivation.tables["dyn-127-run-summary.csv"]}
    dyn134 = {row["metric"]: row["value"] for row in derivation.tables["dyn-134-far-summary.csv"]}
    census = derivation.tables["dyn-128-edge-spline-parts.csv"]
    sample = int(dyn126["cohort_no_closed_shell"]["sample_size"])
    gained = int(dyn126["cohort_no_closed_shell"]["gained_exact"])
    far_in_solid = int(dyn134["far_groups_in_solids"])
    h1 = (int(dyn134["subfamily_h1_decoded_confirmed_in_solid"])
          + int(dyn134["subfamily_h1_decoded_dense_confirmed_in_solid"]))
    unfitted = derivation.faces["unfitted-faces"]
    in_scope = unfitted * Fraction(h1, far_in_solid)
    yield "dyn-126 no-closed-shell sample size", sample
    yield "dyn-126 no-closed-shell gained exact", gained
    yield "dyn-126 measured rate", f"{gained}/{sample}"
    yield "no-closed-shell faces at 6/100 (4dp)", fixed(derivation.faces["no-closed-shell"] * Fraction(gained, sample), 4)
    yield "dyn-127 unfitted sample parts", dyn127["cohort_sample_parts"]
    yield "dyn-127 unfitted gained exact", dyn127["cohort_gained_exact"]
    yield "dyn-127 measured rate", f"{dyn127['cohort_gained_exact']}/{dyn127['cohort_sample_parts']}"
    yield "dyn-127 fit_complete (intermediate, not exact)", dyn127["cohort_fit_complete"]
    yield "dyn-127 far-bearing parts", dyn127["cohort_n_class_far_above_tolerance"]
    yield "dyn-134 sampled far parts", int(dyn134["sampled_parts"])
    yield "dyn-134 far parts equals dyn-127 far cohort", int(dyn134["population_far_parts"])
    yield "dyn-134 far groups", int(dyn134["far_groups"])
    yield "dyn-134 in-solid far groups", far_in_solid
    yield "dyn-134 in-solid + outside far groups", far_in_solid + int(dyn134["far_groups_outside_solids"])
    yield "dyn-134p2 H1 in-solid groups", h1
    yield "dyn-134p2 H1 scope groups", f"{h1}/{far_in_solid}"
    yield "dyn-134p2 H1 scope fraction (10dp)", fixed(Fraction(h1, far_in_solid), 10)
    yield "unfitted faces in dyn-134p2 scope (4dp)", fixed(in_scope, 4)
    yield "unfitted faces outside dyn-134p2 scope (4dp)", fixed(unfitted - in_scope, 4)
    yield "dyn-128 edge-spline census parts", len(census)
    yield "dyn-128 census refused parts", sum(1 for row in census if row["status"] == "refused")


@section
def md_compart(derivation: Derivation) -> Iterable[tuple[str, object]]:
    step = derivation.grid.steps["MD-Compart-02A-mtu"]
    count, estimate = derivation.cells[("MD-Compart-02A-mtu", "loop-role-undecided")]
    loop_faces = sum((value for (_, cause), (_, value) in derivation.cells.items()
                      if cause == "loop-role-undecided"), Fraction(0))
    yield "MD-Compart found faces", step.found_faces
    yield "MD-Compart expanded assignments", step.assignments
    yield "MD-Compart faces/assignment (4dp)", fixed(step.unit_cost, 4)
    yield "MD-Compart loop-role assignments", count
    yield "MD-Compart loop-role faces (4dp)", fixed(estimate, 4)
    yield "MD-Medio loop-role faces (4dp)", fixed(derivation.cells[("MD-Medio-Stern", "loop-role-undecided")][1], 4)
    yield "MD-MTU loop-role faces (4dp)", fixed(derivation.cells[("MD-MTU-16V-652-MB81", "loop-role-undecided")][1], 4)
    yield "loop-role assignments", sum(count for (_, cause), (count, _) in derivation.cells.items()
                                       if cause == "loop-role-undecided")
    yield "loop-role STEPs", len({name for (name, cause) in derivation.cells
                                  if cause == "loop-role-undecided"})
    yield "loop-role total faces (4dp)", fixed(loop_faces, 4)
    yield "MD-Compart share of loop-role faces pct (4dp)", fixed(estimate / loop_faces * 100, 4)


@section
def dyn185(derivation: Derivation) -> Iterable[tuple[str, object]]:
    rows = derivation.fixtures["dyn-185-dyn141-recount-checks.csv"]
    bad = [row for row in rows if row["result"] != "MATCH"]
    yield "dyn-185 checks rows", len(rows)
    yield "dyn-185 MATCH rows", sum(1 for row in rows if row["result"] == "MATCH")
    yield "dyn-185 MISMATCH rows", len(bad)
    yield "dyn-185 mismatch id/category", f"{bad[0]['check_id']}/{bad[0]['category']}" if len(bad) == 1 else "unexpected"
    yield ("dyn-185 C109 observed equals derived MD-Compart loop-role cell (4dp)",
           fixed(derivation.cells[("MD-Compart-02A-mtu", "loop-role-undecided")][1], 4)
           if len(bad) == 1 else "missing")


def collect(derivation: Derivation) -> dict[str, str]:
    observed: dict[str, str] = {}
    for produce in SECTIONS:
        for label, value in produce(derivation):
            if label in observed:
                raise SystemExit(f"duplicate check label: {label!r}")
            observed[label] = str(value)
    return observed


def assemble() -> list[dict[str, str]]:
    if file_digest(CLAIMS_CSV) != CLAIMS_SHA256:
        raise SystemExit("expected checks CSV digest changed")
    claims = load_table(CLAIMS_CSV.name)
    tables = {name: load_table(name) for name in SOURCE_FILES}
    fixtures = {name: load_table(name) for name in FIXTURE_FILES}
    observed = collect(Derivation(tables, fixtures))
    declared = {row["description"] for row in claims}
    if declared != set(observed):
        raise SystemExit(
            "check structure drift: "
            f"missing={sorted(declared - set(observed))} "
            f"extra={sorted(set(observed) - declared)}")
    return [{
        "check_id": row["check_id"],
        "category": row["category"],
        "description": row["description"],
        "expected": row["expected"],
        "observed": observed[row["description"]],
        "result": "MATCH" if row["expected"] == observed[row["description"]] else "MISMATCH",
    } for row in claims]


def main() -> int:
    rows = assemble()
    OUTPUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    with OUTPUT_CSV.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=CSV_COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)

    tally = Counter(row["result"] for row in rows)
    print(f"dyn-710 recount of dyn-685: {len(rows)} checks, {tally['MATCH']} MATCH, "
          f"{tally['MISMATCH']} MISMATCH")
    for row in rows:
        if row["result"] == "MISMATCH":
            print(f"MISMATCH {row['check_id']} [{row['category']}] "
                  f"{row['description']}: expected {row['expected']}, "
                  f"observed {row['observed']}")
    return 1 if tally["MISMATCH"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
