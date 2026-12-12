#!/usr/bin/env python3
"""dyn-685: independent recount of dyn-664's dyn-647 recount.

dyn-664 re-derived dyn-647's 291-check recount of dyn-141's TR-1700
export-gap ranking and reported 290 MATCH plus one deliberate MISMATCH
(C182, the prose of dyn-141's Límites section), with a checks CSV
byte-identical to the published one.  This script re-derives the same
observations from dyn-141's committed grid only, without reading any
dyn-664 or dyn-647 aggregate as input:

    faces_per_assignment(step) = found_faces(step) / expanded_assignments(step)
    estimated_faces(step, cause) = failed_assignments(step, cause)
                                   * faces_per_assignment(step)

The estimator is evaluated with exact ``Fraction`` arithmetic; half-up
rounding happens only when a value is formatted.  The expected side is
dyn-344's committed checks CSV (ids, categories, descriptions and expected
cells), matched by description after every observed value is derived.

Writes ``docs/evidence/data/dyn-685-dyn664-recount-checks.csv`` and exits 1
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

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
NOTE_DYN141 = ROOT / "docs" / "evidence" / "2026-12-12-dyn-141-tr1700-export-gap.md"
EXPECTED_CSV = DATA / "dyn-344-dyn275-recount-checks.csv"
OUT_CSV = DATA / "dyn-685-dyn664-recount-checks.csv"
EXPECTED_SHA256 = "936b29eff218640f976ce143e40d46566d3f8770c572305c93dea48439112303"
FIELDS = ("check_id", "category", "description", "expected", "observed", "result")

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
TOP3 = CAUSE_ORDER[:3]


# -- primitives ----------------------------------------------------------


def read_csv(name: str) -> list[dict[str, str]]:
    with (DATA / name).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def round_half_up(value: Fraction | int, places: int) -> str:
    """Exact half-up formatting (ties away from zero)."""
    number = Fraction(value)
    sign = "-" if number < 0 else ""
    scaled = abs(number) * 10**places
    whole, rest = divmod(scaled.numerator, scaled.denominator)
    if 2 * rest >= scaled.denominator:
        whole += 1
    digits = str(whole).rjust(places + 1, "0")
    if places == 0:
        return sign + digits
    return f"{sign}{digits[:-places]}.{digits[-places:]}"


def compact(value: Fraction | int) -> str:
    """Shortest exact-enough decimal: 10 places with trailing zeros cut."""
    text = round_half_up(value, 10)
    return text.rstrip("0").rstrip(".") if "." in text else text


def cause_counts(cell: str) -> Counter[str]:
    counts: Counter[str] = Counter()
    for chunk in filter(None, cell.split(";")):
        cause, _, count = chunk.rpartition(":")
        counts[cause] += int(count)
    return counts


# -- the source grid -----------------------------------------------------


@dataclass(frozen=True)
class Step:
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
    def faces_per_assignment(self) -> Fraction:
        return Fraction(self.found_faces, self.assignments)


def build_grid(tables: dict[str, list[dict[str, str]]]) -> dict[str, Step]:
    oracle: Counter[str] = Counter()
    found: Counter[str] = Counter()
    expanded: Counter[str] = Counter()
    for row in tables["catia-step-oracle-join.csv"]:
        step = row["step_file"]
        faces = int(row["n_faces"])
        oracle[step] += faces
        if row["catpart_found"] != "1":
            continue
        found[step] += faces
        stems = [stem for stem in row["catpart_stem"].split(";") if stem]
        expanded[step] += len(stems)

    grid: dict[str, Step] = {}
    for row in tables["issue83-wave6-per-step.csv"]:
        step = row["step_file"]
        grid[step] = Step(
            name=step,
            oracle_faces=oracle[step],
            wave6_oracle=int(row["oracle_faces_total"]),
            found_faces=found[step],
            assignments=expanded[step],
            wave6_parts=int(row["parts_total"]),
            exported=int(row["parts_exported"]),
            failed=int(row["parts_failed"]),
            causes=tuple(sorted(cause_counts(row["part_failure_causes"]).items())),
        )
    if set(grid) != set(oracle):
        raise SystemExit("wave-6 and oracle join disagree on the STEP set")
    return grid


# -- derivation, collected in a labelled book ----------------------------


class Checkbook:
    """Ordered label -> observed value, rejecting duplicate labels."""

    def __init__(self) -> None:
        self._values: dict[str, str] = {}

    def add(self, label: str, value: object) -> None:
        if label in self._values:
            raise SystemExit(f"duplicate check label: {label!r}")
        self._values[label] = str(value)

    def add_many(self, pairs: list[tuple[str, object]]) -> None:
        for label, value in pairs:
            self.add(label, value)

    def values(self) -> dict[str, str]:
        return dict(self._values)


def check_file_hashes(book: Checkbook) -> None:
    for name in SOURCE_CSVS + FIXTURE_CSVS:
        book.add(f"{name} sha256", sha256(DATA / name))
    book.add(f"{NOTE_DYN141.name} sha256", sha256(NOTE_DYN141))


def check_population(book: Checkbook, tables: dict[str, list[dict[str, str]]],
                     grid: dict[str, Step]) -> None:
    join_rows = tables["catia-step-oracle-join.csv"]
    summary = tables["issue83-wave6-summary.csv"]
    parts_total = sum(step.wave6_parts for step in grid.values())
    parts_exported = sum(step.exported for step in grid.values())
    parts_failed = sum(step.failed for step in grid.values())
    missing_export = next(
        int(row["wave6_count"]) for row in summary
        if row["section"] == "unmatched_reason"
        and row["key"] == "missing_solid_export")

    book.add_many([
        ("wave6 per-step rows", len(grid)),
        ("oracle-join rows", len(join_rows)),
        ("STEP sets equal (join vs wave6)", sorted(grid)),
        ("assignments (parts_total sum)", parts_total),
        ("exported assignments sum", parts_exported),
        ("failed assignments sum", parts_failed),
        ("exported+failed", parts_exported + parts_failed),
        ("exported share pct (4dp)",
         round_half_up(Fraction(parts_exported, parts_total) * 100, 4)),
        ("join expanded assignments == parts_total per STEP (mismatch count)",
         sum(1 for step in grid.values() if step.assignments != step.wave6_parts)),
        ("join oracle faces == wave6 oracle_faces_total per STEP (mismatch count)",
         sum(1 for step in grid.values() if step.oracle_faces != step.wave6_oracle)),
        ("oracle faces total", sum(step.oracle_faces for step in grid.values())),
        ("found oracle faces total", sum(step.found_faces for step in grid.values())),
        ("not-found oracle faces total",
         sum(step.oracle_faces - step.found_faces for step in grid.values())),
        ("found+not-found == oracle total",
         sum(step.oracle_faces for step in grid.values())),
        ("join expanded assignments total",
         sum(step.assignments for step in grid.values())),
        ("multi-stem join rows total",
         sum(1 for row in join_rows
             if len([stem for stem in row["catpart_stem"].split(";") if stem]) > 1)),
        ("wave6 summary part_failure total",
         sum(int(row["wave6_count"]) for row in summary
             if row["section"] == "part_failure")),
        ("missing_solid_export faces (wave6 summary)", missing_export),
    ])


def check_per_step(book: Checkbook, grid: dict[str, Step]) -> None:
    for name in sorted(grid):
        step = grid[name]
        book.add_many([
            (f"{name} expanded assignments", step.assignments),
            (f"{name} found oracle faces", step.found_faces),
            (f"{name} faces/assignment (4dp)",
             round_half_up(step.faces_per_assignment, 4)),
            (f"{name} estimated faces behind failed (4dp)",
             round_half_up(step.failed * step.faces_per_assignment, 4)),
            (f"{name} parts_exported", step.exported),
            (f"{name} parts_failed", step.failed),
        ])


def derive_cells(grid: dict[str, Step]) -> dict[tuple[str, str], tuple[int, Fraction]]:
    cells: dict[tuple[str, str], tuple[int, Fraction]] = {}
    for step in grid.values():
        for cause, count in step.causes:
            cells[(step.name, cause)] = (count, count * step.faces_per_assignment)
    return cells


def check_cells(book: Checkbook, cells: dict[tuple[str, str], tuple[int, Fraction]],
                fixtures: dict[str, list[dict[str, str]]]) -> None:
    published = fixtures["dyn-141-per-step-cause.csv"]
    empty = (0, Fraction(0))
    book.add_many([
        ("(STEP,cause) groups recomputed", len(cells)),
        ("(STEP,cause) set", sorted(cells)),
        ("(STEP,cause) count cells vs dyn-141 csv (mismatch count)",
         sum(1 for row in published
             if cells.get((row["step_file"], row["cause"]), empty)[0]
             != int(row["failed_assignments"]))),
        ("(STEP,cause) faces cells vs dyn-141 csv 4dp (mismatch count)",
         sum(1 for row in published
             if round_half_up(cells.get((row["step_file"], row["cause"]), empty)[1], 4)
             != row["estimated_oracle_faces_behind_cause"])),
    ])


def measured_scope(tables: dict[str, list[dict[str, str]]]) -> tuple[dict[str, Fraction],
                                                                    dict[str, Fraction]]:
    dyn126 = {row["population"]: row for row in tables["dyn-126-summary.csv"]}
    dyn134 = {row["metric"]: row["value"] for row in tables["dyn-134-far-summary.csv"]}
    sample = int(dyn126["cohort_no_closed_shell"]["sample_size"])
    gained = int(dyn126["cohort_no_closed_shell"]["gained_exact"])
    far_in_solid = int(dyn134["far_groups_in_solids"])
    h1_in_solid = (
        int(dyn134["subfamily_h1_decoded_confirmed_in_solid"])
        + int(dyn134["subfamily_h1_decoded_dense_confirmed_in_solid"]))

    recovery = dict.fromkeys(CAUSE_ORDER, Fraction(0))
    recovery["no-closed-shell"] = Fraction(gained, sample)
    scope = dict.fromkeys(CAUSE_ORDER, Fraction(0))
    scope.update({
        "no-closed-shell": Fraction(1),
        "unfitted-faces": Fraction(h1_in_solid, far_in_solid),
        "edge-spline-exceeded": Fraction(1),
    })
    return recovery, scope


def check_causes(book: Checkbook,
                 cells: dict[tuple[str, str], tuple[int, Fraction]],
                 tables: dict[str, list[dict[str, str]]],
                 recovery: dict[str, Fraction], scope: dict[str, Fraction]) -> None:
    failed: Counter[str] = Counter()
    faces: dict[str, Fraction] = defaultdict(Fraction)
    for (_, cause), (count, estimate) in cells.items():
        failed[cause] += count
        faces[cause] += estimate
    summary = {row["key"]: int(row["wave6_count"])
               for row in tables["issue83-wave6-summary.csv"]
               if row["section"] == "part_failure"}
    by_faces = sorted(faces, key=lambda cause: (-faces[cause], cause))
    rank = {cause: index + 1 for index, cause in enumerate(by_faces)}
    total_failed = sum(failed.values())

    book.add_many([
        ("cause set", sorted(failed)),
        ("cause counts sum", total_failed),
    ])
    for cause in CAUSE_ORDER:
        estimate = faces[cause]
        book.add_many([
            (f"{cause} failed assignments", failed[cause]),
            (f"{cause} wave6-summary part_failure count", summary.get(cause)),
            (f"{cause} estimated faces (4dp)", round_half_up(estimate, 4)),
            (f"{cause} share of failed (9dp)",
             round_half_up(Fraction(failed[cause], total_failed), 9)),
            (f"{cause} rank by estimated faces", rank[cause]),
            (f"{cause} faces at measured ticket rate (4dp)",
             round_half_up(estimate * recovery[cause], 4)),
            (f"{cause} faces in design scope (4dp)",
             round_half_up(estimate * scope[cause], 4)),
            (f"{cause} faces outside design scope (4dp)",
             round_half_up(estimate - estimate * scope[cause], 4)),
            (f"{cause} design scope fraction", compact(scope[cause])),
            (f"{cause} measured recovery fraction", compact(recovery[cause])),
        ])


def check_ranking(book: Checkbook,
                  cells: dict[tuple[str, str], tuple[int, Fraction]]) -> None:
    failed: Counter[str] = Counter()
    faces: dict[str, Fraction] = defaultdict(Fraction)
    for (_, cause), (count, estimate) in cells.items():
        failed[cause] += count
        faces[cause] += estimate

    by_count = sorted(failed, key=lambda cause: (-failed[cause], cause))
    by_faces = sorted(faces, key=lambda cause: (-faces[cause], cause))
    pairs = list(combinations(by_count, 2))
    strict = [(a, b) for a, b in pairs if failed[a] > failed[b]]
    ties = [(a, b) for a, b in pairs if failed[a] == failed[b]]
    flipped = [(a, b) for a, b in strict if faces[a] < faces[b]]
    pair = flipped[0] if flipped else None

    book.add_many([
        ("full cause order by estimated faces", ">".join(by_faces)),
        ("full cause order by failed assignments", ">".join(by_count)),
        ("top-3 order by estimated faces", ">".join(by_faces[:3])),
        ("top-3 assignments (279+130+88)", sum(failed[cause] for cause in TOP3)),
        ("top-3 share of 507 pct (4dp)",
         round_half_up(Fraction(sum(failed[cause] for cause in TOP3),
                               sum(failed.values())) * 100, 4)),
        ("strict failed-assignment order pairs", len(strict)),
        ("pairs with equal failed counts (not ordered)", len(ties)),
        ("only strict count-order pair whose faces order is reversed",
         ">".join(pair) if pair else ""),
        ("that pair's order by estimated faces",
         ">".join(sorted(pair, key=lambda cause: -faces[cause])) if pair else ""),
        ("dyn-141 Límites ll.196-199: strict count-order pairs whose "
         "estimated-faces order agrees",
         f"{len(strict) - len(flipped)}/{len(strict)}"),
    ])


def check_pool(book: Checkbook, grid: dict[str, Step],
               cells: dict[tuple[str, str], tuple[int, Fraction]],
               tables: dict[str, list[dict[str, str]]],
               fixtures: dict[str, list[dict[str, str]]]) -> None:
    by_step = sum((Fraction(step.failed) * step.faces_per_assignment
                   for step in grid.values()), Fraction(0))
    by_cause = sum((estimate for _, estimate in cells.values()), Fraction(0))
    rounded = sum((Fraction(row["estimated_faces_behind_failed"])
                   for row in fixtures["dyn-141-per-step.csv"]), Fraction(0))
    missing_export = next(
        int(row["wave6_count"]) for row in tables["issue83-wave6-summary.csv"]
        if row["section"] == "unmatched_reason"
        and row["key"] == "missing_solid_export")
    book.add_many([
        ("failed pool, by STEP route (4dp)", round_half_up(by_step, 4)),
        ("failed pool, by cause route (4dp)", round_half_up(by_cause, 4)),
        ("dyn-141 rounded per-STEP cells sum (4dp)", round_half_up(rounded, 4)),
        ("420361 missing_solid_export minus failed pool (4dp)",
         round_half_up(Fraction(missing_export) - by_cause, 4)),
    ])


def check_residual(book: Checkbook,
                   cells: dict[tuple[str, str], tuple[int, Fraction]]) -> None:
    failed: Counter[str] = Counter()
    faces: dict[str, Fraction] = defaultdict(Fraction)
    for (_, cause), (count, estimate) in cells.items():
        failed[cause] += count
        faces[cause] += estimate
    rest = [cause for cause in CAUSE_ORDER if cause not in TOP3]
    count = sum(failed[cause] for cause in rest)
    total = sum(failed.values())
    book.add_many([
        ("causes without a live ticket", len(rest)),
        ("assignments in residual causes", count),
        ("residual estimated faces (4dp)",
         round_half_up(sum((faces[cause] for cause in rest), Fraction(0)), 4)),
        ("residual share of 507 pct (4dp)",
         round_half_up(Fraction(count, total) * 100, 4)),
    ])


def check_dev(book: Checkbook, cells: dict[tuple[str, str], tuple[int, Fraction]],
              tables: dict[str, list[dict[str, str]]],
              fixtures: dict[str, list[dict[str, str]]]) -> None:
    rows = tables["dyn-125-dev-taxonomy.csv"]
    total = sum(int(row["count"]) for row in rows)
    exact = sum(int(row["count"]) for row in rows if row["status"] == "exact_ok")
    non_exact = total - exact
    dev_parts: Counter[str] = Counter()
    statuses: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        if row["status"] != "exact_ok":
            dev_parts[row["primary_cause"]] += int(row["count"])
            statuses[row["primary_cause"]].add(row["status"])
    failed: Counter[str] = Counter()
    for (_, cause), (count, _) in cells.items():
        failed[cause] += count
    total_failed = sum(failed.values())
    compare = fixtures["dyn-141-dev-compare.csv"]

    book.add_many([
        ("dev taxonomy parts total", total),
        ("dev exact_ok parts", exact),
        ("dev non-exact denominator", non_exact),
        ("dev exact_ok pct (4dp)", round_half_up(Fraction(exact, total) * 100, 4)),
        ("dev top-3 count", sum(dev_parts[cause] for cause in TOP3)),
        ("dev top-3 share pct (4dp)",
         round_half_up(Fraction(sum(dev_parts[cause] for cause in TOP3),
                               non_exact) * 100, 4)),
        ("dyn-141 dev-compare rows", len(compare)),
        ("dyn-141 dev-compare has no exact_ok row",
         all(row["cause"] != "exact_ok" for row in compare)),
    ])
    for cause in CAUSE_ORDER:
        tr_share = Fraction(failed[cause], total_failed)
        dev_share = Fraction(dev_parts.get(cause, 0), non_exact)
        book.add_many([
            (f"{cause} TR failed assignments", failed[cause]),
            (f"{cause} dev parts", dev_parts.get(cause, 0)),
            (f"{cause} TR share (9dp)", round_half_up(tr_share, 9)),
            (f"{cause} dev share (9dp)", round_half_up(dev_share, 9)),
            (f"{cause} share delta pp (8dp)",
             round_half_up(tr_share * 100 - dev_share * 100, 8)),
            (f"{cause} in dev taxonomy", int(dev_parts.get(cause, 0) > 0)),
            (f"{cause} dev statuses", ";".join(sorted(statuses.get(cause, ())))),
        ])


def check_tickets(book: Checkbook, cells: dict[tuple[str, str], tuple[int, Fraction]],
                  tables: dict[str, list[dict[str, str]]]) -> None:
    dyn126 = {row["population"]: row for row in tables["dyn-126-summary.csv"]}
    dyn127 = {row["metric"]: row["value"] for row in tables["dyn-127-run-summary.csv"]}
    dyn134 = {row["metric"]: row["value"] for row in tables["dyn-134-far-summary.csv"]}
    dyn128 = tables["dyn-128-edge-spline-parts.csv"]
    sample = int(dyn126["cohort_no_closed_shell"]["sample_size"])
    gained = int(dyn126["cohort_no_closed_shell"]["gained_exact"])
    far_in_solid = int(dyn134["far_groups_in_solids"])
    h1_in_solid = (
        int(dyn134["subfamily_h1_decoded_confirmed_in_solid"])
        + int(dyn134["subfamily_h1_decoded_dense_confirmed_in_solid"]))
    faces: dict[str, Fraction] = defaultdict(Fraction)
    for (_, cause), (_, estimate) in cells.items():
        faces[cause] += estimate
    unfitted = faces["unfitted-faces"]
    in_scope = unfitted * Fraction(h1_in_solid, far_in_solid)

    book.add_many([
        ("dyn-126 no-closed-shell sample size", sample),
        ("dyn-126 no-closed-shell gained exact", gained),
        ("dyn-126 measured rate", f"{gained}/{sample}"),
        ("no-closed-shell faces at 6/100 (4dp)",
         round_half_up(faces["no-closed-shell"] * Fraction(gained, sample), 4)),
        ("dyn-127 unfitted sample parts", dyn127["cohort_sample_parts"]),
        ("dyn-127 unfitted gained exact", dyn127["cohort_gained_exact"]),
        ("dyn-127 measured rate",
         f"{dyn127['cohort_gained_exact']}/{dyn127['cohort_sample_parts']}"),
        ("dyn-127 fit_complete (intermediate, not exact)", dyn127["cohort_fit_complete"]),
        ("dyn-127 far-bearing parts", dyn127["cohort_n_class_far_above_tolerance"]),
        ("dyn-134 sampled far parts", int(dyn134["sampled_parts"])),
        ("dyn-134 far parts equals dyn-127 far cohort",
         int(dyn134["population_far_parts"])),
        ("dyn-134 far groups", int(dyn134["far_groups"])),
        ("dyn-134 in-solid far groups", far_in_solid),
        ("dyn-134 in-solid + outside far groups",
         far_in_solid + int(dyn134["far_groups_outside_solids"])),
        ("dyn-134p2 H1 in-solid groups", h1_in_solid),
        ("dyn-134p2 H1 scope groups", f"{h1_in_solid}/{far_in_solid}"),
        ("dyn-134p2 H1 scope fraction (10dp)",
         round_half_up(Fraction(h1_in_solid, far_in_solid), 10)),
        ("unfitted faces in dyn-134p2 scope (4dp)", round_half_up(in_scope, 4)),
        ("unfitted faces outside dyn-134p2 scope (4dp)",
         round_half_up(unfitted - in_scope, 4)),
        ("dyn-128 edge-spline census parts", len(dyn128)),
        ("dyn-128 census refused parts",
         sum(1 for row in dyn128 if row["status"] == "refused")),
    ])


def check_md_compart(book: Checkbook, grid: dict[str, Step],
                     cells: dict[tuple[str, str], tuple[int, Fraction]]) -> None:
    step = grid["MD-Compart-02A-mtu"]
    assignments, estimate = cells[("MD-Compart-02A-mtu", "loop-role-undecided")]
    loop_faces = sum((value for (_, cause), (_, value) in cells.items()
                      if cause == "loop-role-undecided"), Fraction(0))
    book.add_many([
        ("MD-Compart found faces", step.found_faces),
        ("MD-Compart expanded assignments", step.assignments),
        ("MD-Compart faces/assignment (4dp)",
         round_half_up(step.faces_per_assignment, 4)),
        ("MD-Compart loop-role assignments", assignments),
        ("MD-Compart loop-role faces (4dp)", round_half_up(estimate, 4)),
        ("MD-Medio loop-role faces (4dp)",
         round_half_up(cells[("MD-Medio-Stern", "loop-role-undecided")][1], 4)),
        ("MD-MTU loop-role faces (4dp)",
         round_half_up(cells[("MD-MTU-16V-652-MB81", "loop-role-undecided")][1], 4)),
        ("loop-role assignments", sum(count for (_, cause), (count, _) in cells.items()
                                       if cause == "loop-role-undecided")),
        ("loop-role STEPs", len({name for (name, cause) in cells
                                 if cause == "loop-role-undecided"})),
        ("loop-role total faces (4dp)", round_half_up(loop_faces, 4)),
        ("MD-Compart share of loop-role faces pct (4dp)",
         round_half_up(estimate / loop_faces * 100, 4)),
    ])


def check_dyn185(book: Checkbook, cells: dict[tuple[str, str], tuple[int, Fraction]],
                 fixtures: dict[str, list[dict[str, str]]]) -> None:
    rows = fixtures["dyn-185-dyn141-recount-checks.csv"]
    bad = [row for row in rows if row["result"] != "MATCH"]
    book.add_many([
        ("dyn-185 checks rows", len(rows)),
        ("dyn-185 MATCH rows", sum(1 for row in rows if row["result"] == "MATCH")),
        ("dyn-185 MISMATCH rows", len(bad)),
        ("dyn-185 mismatch id/category",
         f"{bad[0]['check_id']}/{bad[0]['category']}" if len(bad) == 1 else "unexpected"),
        ("dyn-185 C109 observed equals derived MD-Compart loop-role cell (4dp)",
         round_half_up(cells[("MD-Compart-02A-mtu", "loop-role-undecided")][1], 4)
         if len(bad) == 1 else "missing"),
    ])


# -- assembly ------------------------------------------------------------


def derive_all() -> dict[str, str]:
    tables = {name: read_csv(name) for name in SOURCE_CSVS}
    fixtures = {name: read_csv(name) for name in FIXTURE_CSVS}
    grid = build_grid(tables)
    cells = derive_cells(grid)
    recovery, scope = measured_scope(tables)

    book = Checkbook()
    check_file_hashes(book)
    check_population(book, tables, grid)
    check_per_step(book, grid)
    check_cells(book, cells, fixtures)
    check_causes(book, cells, tables, recovery, scope)
    check_ranking(book, cells)
    check_pool(book, grid, cells, tables, fixtures)
    check_residual(book, cells)
    check_dev(book, cells, tables, fixtures)
    check_tickets(book, cells, tables)
    check_md_compart(book, grid, cells)
    check_dyn185(book, cells, fixtures)
    return book.values()


def assemble() -> list[dict[str, str]]:
    if sha256(EXPECTED_CSV) != EXPECTED_SHA256:
        raise SystemExit("expected checks CSV digest changed")
    claims = read_csv(EXPECTED_CSV.name)
    observed = derive_all()
    wanted = {claim["description"] for claim in claims}
    if wanted != set(observed):
        raise SystemExit(
            "check structure drift: "
            f"missing={sorted(wanted - set(observed))} "
            f"extra={sorted(set(observed) - wanted)}")
    return [{
        "check_id": claim["check_id"],
        "category": claim["category"],
        "description": claim["description"],
        "expected": claim["expected"],
        "observed": observed[claim["description"]],
        "result": ("MATCH" if claim["expected"] == observed[claim["description"]]
                   else "MISMATCH"),
    } for claim in claims]


def main() -> int:
    rows = assemble()
    OUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    with OUT_CSV.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)

    tally = Counter(row["result"] for row in rows)
    print(f"dyn-685 recount of dyn-664: {len(rows)} checks, {tally['MATCH']} MATCH, "
          f"{tally['MISMATCH']} MISMATCH")
    for row in rows:
        if row["result"] == "MISMATCH":
            print(f"MISMATCH {row['check_id']} [{row['category']}] "
                  f"{row['description']}: expected {row['expected']}, "
                  f"observed {row['observed']}")
    return 1 if tally["MISMATCH"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
