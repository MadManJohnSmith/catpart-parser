#!/usr/bin/env python3
"""dyn-647: independent recount of dyn-590's recount of dyn-506.

dyn-506 re-derived the TR-1700 export-gap ranking of dyn-141 from its eight
committed source CSVs and published 291 checks: 290 MATCH plus one deliberate
MISMATCH (C182, the prose of dyn-141's Límites section).  This script recounts
dyn-590 without taking any dyn-590 aggregate as input.  Every observed value
is recomputed here from the same eight dyn-141 source CSVs under dyn-141's
uniform intra-STEP estimator:

    faces_per_assignment(step) = found_faces(step) / expanded_assignments(step)
    estimated_faces(step, cause) = failed_assignments(step, cause)
                                   * faces_per_assignment(step)

All arithmetic is exact (``Fraction``).  The half-up rounding to 4/9/10
decimals is implemented with integer division and applied only while
formatting.

The comparison side is dyn-344's committed checks CSV (the digest published
for dyn-275/dyn-344/dyn-483/dyn-506/dyn-590): it supplies check ids,
categories, descriptions and the ``expected`` cells, never an input to a
derived figure.  Checks are accumulated in a ledger keyed by description and
matched to that file at the end; the order of the published file cannot
influence the derivation.  Orders are compared pairwise with
``itertools.combinations``: every pair of causes with strictly different
failure counts must keep the same order by estimated faces, while count ties
impose none.

The only file written is
``docs/evidence/data/dyn-647-dyn590-recount-checks.csv``.  Exit 1 by design
while C182 is the sole mismatch.  CSV-only, local and light: no corpus, OCCT,
STEP, runtime JSONL or held-out v2 data is read.
"""

from __future__ import annotations

import csv
import hashlib
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from fractions import Fraction
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
CLAIM_CSV = DATA / "dyn-344-dyn275-recount-checks.csv"
OUT_CSV = DATA / "dyn-647-dyn590-recount-checks.csv"
DYN141_NOTE = ROOT / "docs" / "evidence" / "2026-12-12-dyn-141-tr1700-export-gap.md"
CLAIM_SHA256 = (
    "936b29eff218640f976ce143e40d46566d3f8770c572305c93dea48439112303"
)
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
FIXTURE_FILES = (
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


def read_csv(name: str) -> list[dict[str, str]]:
    with (DATA / name).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def half_up(value: Fraction, places: int) -> str:
    """Exact half-up (away from zero on ties), only used for formatting."""
    if value < 0:
        return "-" + half_up(-value, places)
    scaled = value * (10 ** places)
    whole, remainder = divmod(scaled.numerator, scaled.denominator)
    if 2 * remainder >= scaled.denominator:
        whole += 1
    digits = str(whole).rjust(places + 1, "0")
    if places == 0:
        return digits
    return f"{digits[:-places]}.{digits[-places:]}"


def compact(value: Fraction) -> str:
    text = half_up(value, 10)
    return text.rstrip("0").rstrip(".") if "." in text else text


def cause_counter(cell: str) -> Counter[str]:
    counts: Counter[str] = Counter()
    for chunk in filter(None, cell.split(";")):
        cause, count = chunk.rsplit(":", 1)
        counts[cause] += int(count)
    return counts


@dataclass
class Ledger:
    entries: list[tuple[str, str]] = field(default_factory=list)

    def record(self, label: str, value: object) -> None:
        self.entries.append((label, str(value)))

    def to_map(self) -> dict[str, str]:
        mapping: dict[str, str] = {}
        for label, value in self.entries:
            if label in mapping:
                raise SystemExit(f"duplicate check label: {label!r}")
            mapping[label] = value
        return mapping


class Recount:
    """Derives every observed cell from the source rows, section by section."""

    def __init__(self) -> None:
        self.ledger = Ledger()
        self._load()
        self._hashes()
        self._population()
        self._per_step()
        self._cells()
        self._causes()
        self._ranking()
        self._pool()
        self._dev()
        self._tickets()
        self._md_compart()
        self._dyn185()

    # -- loading ---------------------------------------------------------

    def _load(self) -> None:
        self.wave6 = {row["step_file"]: row
                      for row in read_csv(SOURCE_FILES[0])}
        self.summary = read_csv(SOURCE_FILES[1])
        self.join = read_csv(SOURCE_FILES[2])
        self.dev = read_csv(SOURCE_FILES[3])
        self.dyn126 = {row["population"]: row
                       for row in read_csv(SOURCE_FILES[4])}
        self.dyn127 = {row["metric"]: row["value"]
                       for row in read_csv(SOURCE_FILES[5])}
        self.dyn128 = read_csv(SOURCE_FILES[6])
        self.dyn134 = {row["metric"]: row["value"]
                       for row in read_csv(SOURCE_FILES[7])}
        self.fixtures = {name: read_csv(name) for name in FIXTURE_FILES}

    # -- file hashes -----------------------------------------------------

    def _hashes(self) -> None:
        for name in SOURCE_FILES + FIXTURE_FILES:
            self.ledger.record(f"{name} sha256", sha256_file(DATA / name))
        self.ledger.record(f"{DYN141_NOTE.name} sha256",
                           sha256_file(DYN141_NOTE))

    # -- populations -----------------------------------------------------

    def _population(self) -> None:
        self.summary_causes = {
            row["key"]: int(row["wave6_count"])
            for row in self.summary if row["section"] == "part_failure"
        }
        self.missing_export = next(
            int(row["wave6_count"]) for row in self.summary
            if row["section"] == "unmatched_reason"
            and row["key"] == "missing_solid_export")

        self.oracle_faces: Counter[str] = Counter()
        self.found_faces: Counter[str] = Counter()
        self.unfound_faces: Counter[str] = Counter()
        self.expanded: Counter[str] = Counter()
        multi_stem = 0
        for row in self.join:
            step = row["step_file"]
            faces = int(row["n_faces"])
            self.oracle_faces[step] += faces
            if row["catpart_found"] != "1":
                self.unfound_faces[step] += faces
                continue
            self.found_faces[step] += faces
            stems = [stem for stem in row["catpart_stem"].split(";") if stem]
            self.expanded[step] += len(stems)
            multi_stem += len(stems) > 1

        join_steps = set(self.oracle_faces)
        if join_steps != set(self.wave6):
            raise SystemExit("STEP sets differ between oracle join and wave-6")
        self.parts_total = sum(int(row["parts_total"])
                               for row in self.wave6.values())
        self.parts_exported = sum(int(row["parts_exported"])
                                  for row in self.wave6.values())
        self.parts_failed = sum(int(row["parts_failed"])
                                for row in self.wave6.values())

        self.ledger.record("wave6 per-step rows", len(self.wave6))
        self.ledger.record("oracle-join rows", len(self.join))
        self.ledger.record("STEP sets equal (join vs wave6)", sorted(join_steps))
        self.ledger.record("assignments (parts_total sum)", self.parts_total)
        self.ledger.record("exported assignments sum", self.parts_exported)
        self.ledger.record("failed assignments sum", self.parts_failed)
        self.ledger.record("exported+failed",
                           self.parts_exported + self.parts_failed)
        self.ledger.record(
            "exported share pct (4dp)",
            half_up(Fraction(self.parts_exported, self.parts_total) * 100, 4))
        self.ledger.record(
            "join expanded assignments == parts_total per STEP "
            "(mismatch count)",
            sum(1 for step, row in self.wave6.items()
                if self.expanded[step] != int(row["parts_total"])))
        self.ledger.record(
            "join oracle faces == wave6 oracle_faces_total per STEP "
            "(mismatch count)",
            sum(1 for step, row in self.wave6.items()
                if self.oracle_faces[step] != int(row["oracle_faces_total"])))
        self.ledger.record("oracle faces total", sum(self.oracle_faces.values()))
        self.ledger.record("found oracle faces total",
                           sum(self.found_faces.values()))
        self.ledger.record("not-found oracle faces total",
                           sum(self.unfound_faces.values()))
        self.ledger.record(
            "found+not-found == oracle total",
            sum(self.found_faces.values()) + sum(self.unfound_faces.values()))
        self.ledger.record("join expanded assignments total",
                           sum(self.expanded.values()))
        self.ledger.record("multi-stem join rows total", multi_stem)
        self.ledger.record("wave6 summary part_failure total",
                           sum(self.summary_causes.values()))
        self.ledger.record("missing_solid_export faces (wave6 summary)",
                           self.missing_export)

    # -- per STEP --------------------------------------------------------

    def _per_step(self) -> None:
        self.faces_per_assignment = {
            step: Fraction(self.found_faces[step], self.expanded[step])
            for step in self.wave6
        }
        for step in sorted(self.wave6):
            row = self.wave6[step]
            per = self.faces_per_assignment[step]
            self.ledger.record(f"{step} expanded assignments", self.expanded[step])
            self.ledger.record(f"{step} found oracle faces",
                               self.found_faces[step])
            self.ledger.record(f"{step} faces/assignment (4dp)",
                               half_up(per, 4))
            self.ledger.record(
                f"{step} estimated faces behind failed (4dp)",
                half_up(int(row["parts_failed"]) * per, 4))
            self.ledger.record(f"{step} parts_exported",
                               int(row["parts_exported"]))
            self.ledger.record(f"{step} parts_failed",
                               int(row["parts_failed"]))

    # -- (STEP, cause) cells --------------------------------------------

    def _cells(self) -> None:
        self.cell_assignments: dict[tuple[str, str], int] = {}
        self.cell_faces: dict[tuple[str, str], Fraction] = {}
        for step in sorted(self.wave6):
            per = self.faces_per_assignment[step]
            for cause, count in cause_counter(
                    self.wave6[step]["part_failure_causes"]).items():
                self.cell_assignments[(step, cause)] = count
                self.cell_faces[(step, cause)] = count * per

        self.cause_assignments: Counter[str] = Counter()
        self.cause_faces: dict[str, Fraction] = defaultdict(Fraction)
        for (step, cause), count in self.cell_assignments.items():
            self.cause_assignments[cause] += count
            self.cause_faces[cause] += self.cell_faces[(step, cause)]

        self.ledger.record("cause set", sorted(self.cause_assignments))
        self.ledger.record("cause counts sum",
                           sum(self.cause_assignments.values()))
        self.ledger.record("(STEP,cause) groups recomputed",
                           len(self.cell_faces))
        self.ledger.record("(STEP,cause) set", sorted(self.cell_faces))

        dyn141_cells = {(row["step_file"], row["cause"]): row
                        for row in self.fixtures["dyn-141-per-step-cause.csv"]}
        self.ledger.record(
            "(STEP,cause) count cells vs dyn-141 csv (mismatch count)",
            sum(1 for key, row in dyn141_cells.items()
                if self.cell_assignments.get(key)
                != int(row["failed_assignments"])))
        self.ledger.record(
            "(STEP,cause) faces cells vs dyn-141 csv 4dp (mismatch count)",
            sum(1 for key, row in dyn141_cells.items()
                if half_up(self.cell_faces.get(key, Fraction(0)), 4)
                != row["estimated_oracle_faces_behind_cause"]))

        self.faces_order = sorted(
            self.cause_faces, key=lambda cause: (-self.cause_faces[cause], cause))
        self.face_rank = {cause: index + 1
                          for index, cause in enumerate(self.faces_order)}

    # -- per cause -------------------------------------------------------

    def _causes(self) -> None:
        dyn126_sample = int(self.dyn126["cohort_no_closed_shell"]["sample_size"])
        dyn126_gained = int(self.dyn126["cohort_no_closed_shell"]["gained_exact"])
        far_in_solid = int(self.dyn134["far_groups_in_solids"])
        h1_in_solid = (
            int(self.dyn134["subfamily_h1_decoded_confirmed_in_solid"])
            + int(self.dyn134["subfamily_h1_decoded_dense_confirmed_in_solid"]))

        recovery = {cause: Fraction(0) for cause in CAUSES}
        recovery["no-closed-shell"] = Fraction(dyn126_gained, dyn126_sample)
        scope = {cause: Fraction(0) for cause in CAUSES}
        scope.update({
            "no-closed-shell": Fraction(1),
            "unfitted-faces": Fraction(h1_in_solid, far_in_solid),
            "edge-spline-exceeded": Fraction(1),
        })

        checks = (
            ("failed assignments", lambda c: self.cause_assignments[c]),
            ("wave6-summary part_failure count",
             lambda c: self.summary_causes.get(c)),
            ("estimated faces (4dp)", lambda c: half_up(self.cause_faces[c], 4)),
            ("share of failed (9dp)",
             lambda c: half_up(
                 Fraction(self.cause_assignments[c], self.parts_failed), 9)),
            ("rank by estimated faces", lambda c: self.face_rank[c]),
            ("faces at measured ticket rate (4dp)",
             lambda c: half_up(self.cause_faces[c] * recovery[c], 4)),
            ("faces in design scope (4dp)",
             lambda c: half_up(self.cause_faces[c] * scope[c], 4)),
            ("faces outside design scope (4dp)",
             lambda c: half_up(
                 self.cause_faces[c] - self.cause_faces[c] * scope[c], 4)),
            ("design scope fraction", lambda c: compact(scope[c])),
            ("measured recovery fraction", lambda c: compact(recovery[c])),
        )
        for cause in CAUSES:
            for suffix, value_of in checks:
                self.ledger.record(f"{cause} {suffix}", value_of(cause))

    # -- ranking and the deliberate prose mismatch -----------------------

    def _ranking(self) -> None:
        count_order = sorted(
            self.cause_assignments,
            key=lambda cause: (-self.cause_assignments[cause], cause))
        pairs = list(combinations(count_order, 2))
        strict = [(first, second) for first, second in pairs
                  if self.cause_assignments[first]
                  > self.cause_assignments[second]]
        ties = [(first, second) for first, second in pairs
                if self.cause_assignments[first]
                == self.cause_assignments[second]]
        reversed_pairs = [(first, second) for first, second in strict
                          if self.cause_faces[first] < self.cause_faces[second]]
        reversed_pair = reversed_pairs[0] if reversed_pairs else None

        self.ledger.record("full cause order by estimated faces",
                           ">".join(self.faces_order))
        self.ledger.record("full cause order by failed assignments",
                           ">".join(count_order))
        self.ledger.record("top-3 order by estimated faces",
                           ">".join(self.faces_order[:3]))
        self.ledger.record(
            "top-3 assignments (279+130+88)",
            sum(self.cause_assignments[cause] for cause in TOP3))
        self.ledger.record(
            "top-3 share of 507 pct (4dp)",
            half_up(Fraction(
                sum(self.cause_assignments[cause] for cause in TOP3),
                self.parts_failed) * 100, 4))
        self.ledger.record("strict failed-assignment order pairs", len(strict))
        self.ledger.record("pairs with equal failed counts (not ordered)",
                           len(ties))
        self.ledger.record(
            "only strict count-order pair whose faces order is reversed",
            ">".join(reversed_pair) if reversed_pair else "")
        self.ledger.record(
            "that pair's order by estimated faces",
            ">".join(sorted(reversed_pair,
                            key=lambda cause: -self.cause_faces[cause]))
            if reversed_pair else "")
        self.ledger.record(
            "dyn-141 Límites ll.196-199: strict count-order pairs whose "
            "estimated-faces order agrees",
            f"{len(strict) - len(reversed_pairs)}/{len(strict)}")

    # -- failed pool -----------------------------------------------------

    def _pool(self) -> None:
        pool_by_step = sum(
            (Fraction(int(row["parts_failed"]))
             * self.faces_per_assignment[step]
             for step, row in self.wave6.items()), Fraction(0))
        pool_by_cause = sum(self.cause_faces.values(), Fraction(0))
        self.ledger.record("failed pool, by STEP route (4dp)",
                           half_up(pool_by_step, 4))
        self.ledger.record("failed pool, by cause route (4dp)",
                           half_up(pool_by_cause, 4))
        self.ledger.record(
            "dyn-141 rounded per-STEP cells sum (4dp)",
            half_up(sum(
                (Fraction(row["estimated_faces_behind_failed"])
                 for row in self.fixtures["dyn-141-per-step.csv"]),
                Fraction(0)), 4))
        self.ledger.record(
            "420361 missing_solid_export minus failed pool (4dp)",
            half_up(Fraction(self.missing_export) - pool_by_cause, 4))

        residual = [cause for cause in self.faces_order if cause not in TOP3]
        residual_assignments = sum(self.cause_assignments[cause]
                                   for cause in residual)
        self.ledger.record("causes without a live ticket", len(residual))
        self.ledger.record("assignments in residual causes",
                           residual_assignments)
        self.ledger.record(
            "residual estimated faces (4dp)",
            half_up(sum((self.cause_faces[cause] for cause in residual),
                        Fraction(0)), 4))
        self.ledger.record(
            "residual share of 507 pct (4dp)",
            half_up(Fraction(residual_assignments, self.parts_failed) * 100, 4))

    # -- dev comparison --------------------------------------------------

    def _dev(self) -> None:
        dev_total = sum(int(row["count"]) for row in self.dev)
        dev_exact = sum(int(row["count"]) for row in self.dev
                        if row["status"] == "exact_ok")
        dev_non_exact = dev_total - dev_exact
        dev_count: Counter[str] = Counter()
        dev_statuses: dict[str, set[str]] = defaultdict(set)
        for row in self.dev:
            if row["status"] == "exact_ok":
                continue
            dev_count[row["primary_cause"]] += int(row["count"])
            dev_statuses[row["primary_cause"]].add(row["status"])

        self.ledger.record("dev taxonomy parts total", dev_total)
        self.ledger.record("dev exact_ok parts", dev_exact)
        self.ledger.record("dev non-exact denominator", dev_non_exact)
        self.ledger.record("dev exact_ok pct (4dp)",
                           half_up(Fraction(dev_exact, dev_total) * 100, 4))
        self.ledger.record("dev top-3 count",
                           sum(dev_count[cause] for cause in TOP3))
        self.ledger.record(
            "dev top-3 share pct (4dp)",
            half_up(Fraction(sum(dev_count[cause] for cause in TOP3),
                             dev_non_exact) * 100, 4))
        dyn141_dev = self.fixtures["dyn-141-dev-compare.csv"]
        self.ledger.record("dyn-141 dev-compare rows", len(dyn141_dev))
        self.ledger.record("dyn-141 dev-compare has no exact_ok row",
                           all(row["cause"] != "exact_ok"
                               for row in dyn141_dev))

        for cause in CAUSES:
            tr_share = Fraction(self.cause_assignments[cause],
                                self.parts_failed)
            dev_share = Fraction(dev_count.get(cause, 0), dev_non_exact)
            self.ledger.record(f"{cause} TR failed assignments",
                               self.cause_assignments[cause])
            self.ledger.record(f"{cause} dev parts", dev_count.get(cause, 0))
            self.ledger.record(f"{cause} TR share (9dp)",
                               half_up(tr_share, 9))
            self.ledger.record(f"{cause} dev share (9dp)",
                               half_up(dev_share, 9))
            self.ledger.record(
                f"{cause} share delta pp (8dp)",
                half_up(tr_share * 100 - dev_share * 100, 8))
            self.ledger.record(f"{cause} in dev taxonomy",
                               int(dev_count.get(cause, 0) > 0))
            self.ledger.record(
                f"{cause} dev statuses",
                ";".join(sorted(dev_statuses.get(cause, ()))))

    # -- ticket rates ----------------------------------------------------

    def _tickets(self) -> None:
        dyn126_sample = int(self.dyn126["cohort_no_closed_shell"]["sample_size"])
        dyn126_gained = int(self.dyn126["cohort_no_closed_shell"]["gained_exact"])
        far_in_solid = int(self.dyn134["far_groups_in_solids"])
        h1_in_solid = (
            int(self.dyn134["subfamily_h1_decoded_confirmed_in_solid"])
            + int(self.dyn134["subfamily_h1_decoded_dense_confirmed_in_solid"]))

        self.ledger.record("dyn-126 no-closed-shell sample size", dyn126_sample)
        self.ledger.record("dyn-126 no-closed-shell gained exact", dyn126_gained)
        self.ledger.record("dyn-126 measured rate",
                           f"{dyn126_gained}/{dyn126_sample}")
        self.ledger.record(
            "no-closed-shell faces at 6/100 (4dp)",
            half_up(self.cause_faces["no-closed-shell"]
                    * Fraction(dyn126_gained, dyn126_sample), 4))
        self.ledger.record("dyn-127 unfitted sample parts",
                           self.dyn127["cohort_sample_parts"])
        self.ledger.record("dyn-127 unfitted gained exact",
                           self.dyn127["cohort_gained_exact"])
        self.ledger.record(
            "dyn-127 measured rate",
            f"{self.dyn127['cohort_gained_exact']}/"
            f"{self.dyn127['cohort_sample_parts']}")
        self.ledger.record("dyn-127 fit_complete (intermediate, not exact)",
                           self.dyn127["cohort_fit_complete"])
        self.ledger.record("dyn-127 far-bearing parts",
                           self.dyn127["cohort_n_class_far_above_tolerance"])
        self.ledger.record("dyn-134 sampled far parts",
                           int(self.dyn134["sampled_parts"]))
        self.ledger.record("dyn-134 far parts equals dyn-127 far cohort",
                           int(self.dyn134["population_far_parts"]))
        self.ledger.record("dyn-134 far groups",
                           int(self.dyn134["far_groups"]))
        self.ledger.record("dyn-134 in-solid far groups", far_in_solid)
        self.ledger.record(
            "dyn-134 in-solid + outside far groups",
            far_in_solid + int(self.dyn134["far_groups_outside_solids"]))
        self.ledger.record("dyn-134p2 H1 in-solid groups", h1_in_solid)
        self.ledger.record("dyn-134p2 H1 scope groups",
                           f"{h1_in_solid}/{far_in_solid}")
        self.ledger.record(
            "dyn-134p2 H1 scope fraction (10dp)",
            half_up(Fraction(h1_in_solid, far_in_solid), 10))
        unfitted_in_scope = (self.cause_faces["unfitted-faces"]
                             * Fraction(h1_in_solid, far_in_solid))
        self.ledger.record("unfitted faces in dyn-134p2 scope (4dp)",
                           half_up(unfitted_in_scope, 4))
        self.ledger.record(
            "unfitted faces outside dyn-134p2 scope (4dp)",
            half_up(self.cause_faces["unfitted-faces"] - unfitted_in_scope, 4))
        self.ledger.record("dyn-128 edge-spline census parts", len(self.dyn128))
        self.ledger.record(
            "dyn-128 census refused parts",
            sum(1 for row in self.dyn128 if row["status"] == "refused"))

    # -- MD-Compart attribution -----------------------------------------

    def _md_compart(self) -> None:
        step = "MD-Compart-02A-mtu"
        cell = (step, "loop-role-undecided")
        loop_faces = self.cause_faces["loop-role-undecided"]
        self.ledger.record("MD-Compart found faces", self.found_faces[step])
        self.ledger.record("MD-Compart expanded assignments",
                           self.expanded[step])
        self.ledger.record("MD-Compart faces/assignment (4dp)",
                           half_up(self.faces_per_assignment[step], 4))
        self.ledger.record("MD-Compart loop-role assignments",
                           self.cell_assignments[cell])
        self.ledger.record("MD-Compart loop-role faces (4dp)",
                           half_up(self.cell_faces[cell], 4))
        self.ledger.record(
            "MD-Medio loop-role faces (4dp)",
            half_up(self.cell_faces[("MD-Medio-Stern", "loop-role-undecided")],
                    4))
        self.ledger.record(
            "MD-MTU loop-role faces (4dp)",
            half_up(self.cell_faces[("MD-MTU-16V-652-MB81",
                                     "loop-role-undecided")], 4))
        self.ledger.record("loop-role assignments",
                           self.cause_assignments["loop-role-undecided"])
        self.ledger.record(
            "loop-role STEPs",
            len({step_name for (step_name, cause) in self.cell_assignments
                 if cause == "loop-role-undecided"}))
        self.ledger.record("loop-role total faces (4dp)",
                           half_up(loop_faces, 4))
        self.ledger.record(
            "MD-Compart share of loop-role faces pct (4dp)",
            half_up(self.cell_faces[cell] / loop_faces * 100, 4))
        self.md_compart_cell = half_up(self.cell_faces[cell], 4)

    # -- dyn-185 cross-check --------------------------------------------

    def _dyn185(self) -> None:
        dyn185 = self.fixtures["dyn-185-dyn141-recount-checks.csv"]
        bad = [row for row in dyn185 if row["result"] != "MATCH"]
        self.ledger.record("dyn-185 checks rows", len(dyn185))
        self.ledger.record("dyn-185 MATCH rows",
                           sum(1 for row in dyn185
                               if row["result"] == "MATCH"))
        self.ledger.record("dyn-185 MISMATCH rows", len(bad))
        self.ledger.record(
            "dyn-185 mismatch id/category",
            f"{bad[0]['check_id']}/{bad[0]['category']}"
            if len(bad) == 1 else "unexpected")
        self.ledger.record(
            "dyn-185 C109 observed equals derived MD-Compart loop-role cell "
            "(4dp)",
            self.md_compart_cell if len(bad) == 1 else "missing")

    # -- assembly --------------------------------------------------------

    def assemble(self) -> list[dict[str, str]]:
        if sha256_file(CLAIM_CSV) != CLAIM_SHA256:
            raise SystemExit("published claim CSV digest changed")
        claims = read_csv(CLAIM_CSV.name)
        derived = self.ledger.to_map()
        descriptions = {claim["description"] for claim in claims}
        if descriptions != set(derived):
            missing = sorted(descriptions - set(derived))
            extra = sorted(set(derived) - descriptions)
            raise SystemExit(f"structure drift: missing {missing}, "
                             f"extra {extra}")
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
    result = Recount().assemble()
    OUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    with OUT_CSV.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(result)

    tally = Counter(row["result"] for row in result)
    print(f"dyn-647 recount: {len(result)} checks, {tally['MATCH']} MATCH, "
          f"{tally['MISMATCH']} MISMATCH")
    for row in result:
        if row["result"] == "MISMATCH":
            print(f"MISMATCH {row['check_id']} [{row['category']}] "
                  f"{row['description']}: expected {row['expected']}, "
                  f"observed {row['observed']}")
    return 1 if tally["MISMATCH"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
