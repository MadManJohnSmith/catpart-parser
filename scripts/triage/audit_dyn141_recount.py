#!/usr/bin/env python3
"""Independent recount audit of dyn-141 (TR-1700 export gap).

Recomputes every dyn-141 headline from the committed source rows --
``issue83-wave6-per-step.csv`` (per-STEP exported/failed assignments and
the ``part_failure_causes`` counts), ``issue83-wave6-summary.csv``
(``part_failure`` totals) and ``catia-step-oracle-join.csv`` (found
oracle faces per STEP and expanded ``;``-separated stems) -- using exact
``Fraction`` arithmetic for the uniform within-STEP estimator
``found_faces / expanded_assignments``.  No dyn-141 aggregate cell is
used as an input to a recomputed figure; the committed dyn-141 CSVs are
read only as the *claims* under test (expected values), in the same way
the dyn-141 note's printed figures are.

Checks written to ``docs/evidence/data/dyn-185-dyn141-recount-checks.csv``.
One check is expected to MISMATCH by design: the dyn-141 prose
(lines 138-141 of the note) attributes the whole 8,072.8869 estimated
``loop-role-undecided`` faces to a single MD-Compart assignment, while
the rows give that cause 4 assignments over 3 STEPs and the single
MD-Compart assignment contributes 5,820.6000 faces.  The script exits 1
with that single mismatch listed (precedent: dyn-164).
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

WAVE6_PER_STEP = DATA / "issue83-wave6-per-step.csv"
WAVE6_SUMMARY = DATA / "issue83-wave6-summary.csv"
JOIN = DATA / "catia-step-oracle-join.csv"
DYN141_PER_STEP = DATA / "dyn-141-per-step.csv"
DYN141_PER_STEP_CAUSE = DATA / "dyn-141-per-step-cause.csv"
DYN141_RANKING = DATA / "dyn-141-cause-ranking.csv"
DYN126_SUMMARY = DATA / "dyn-126-summary.csv"
DYN134_SUMMARY = DATA / "dyn-134-far-summary.csv"

HASHES = {
    "issue83-wave6-per-step.csv":
        "e5540d96ec535afdebfe50b799e0637e55b049f16392146d15372ac1aa6ab15e",
    "issue83-wave6-summary.csv":
        "5d4d997f622e3a4798b6a1866d0d021042292a890498382ce95bf8bc4f0d6be5",
    "catia-step-oracle-join.csv":
        "63d1f4d9509753fce47ca90df7dea7c254acb33dcfca48c76a5e8d51c0286506",
    "dyn-141-per-step.csv":
        "43348b4be02f717b7eed77a3619ed8a5a4a6e514961229103c477cf089b42b38",
    "dyn-141-per-step-cause.csv":
        "0a93b1e53b70efe0248264a0865b62f83a9437822ab643e4ce00ea3aaf85b0cb",
    "dyn-141-cause-ranking.csv":
        "8ec3bb7050da92869f8c98711274c7760a5c68af0f4b4c1e88666936476d514b",
    "dyn-126-summary.csv":
        "331fb43212b727a8f7441c33fca19ddb2b8a8aed927cf57648bb144f37eb9bc3",
    "dyn-134-far-summary.csv":
        "0588749f2f042c76f8b5a190a4c238486a3304fc1e2cf1baaaac2b85961d531c",
}

# dyn-141 printed claims under test (expected side only).
CLAIMED_COUNTS = {
    "no-closed-shell": 279,
    "unfitted-faces": 130,
    "edge-spline-exceeded": 88,
    "loop-role-undecided": 4,
    "corner-refit-degenerate": 2,
    "corner-refit-shift-exceeded": 1,
    "timeout": 2,
    "unsupported-surface": 1,
}
CLAIMED_FACES = {
    "no-closed-shell": "187333.7252",
    "unfitted-faces": "47874.2581",
    "edge-spline-exceeded": "43209.9399",
    "loop-role-undecided": "8072.8869",
    "corner-refit-degenerate": "759.5978",
    "corner-refit-shift-exceeded": "379.7989",
    "timeout": "302.1818",
    "unsupported-surface": "151.0909",
}
CAUSES = list(CLAIMED_COUNTS)


def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def fmt4(value: Fraction) -> str:
    dec = Decimal(value.numerator) / Decimal(value.denominator)
    return str(dec.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP))


def pct4(value: Fraction) -> str:
    return fmt4(value * 100)


def parse_causes(cell: str) -> Counter:
    counts: Counter[str] = Counter()
    for part in cell.split(";"):
        if not part:
            continue
        cause, count = part.rsplit(":", 1)
        counts[cause] += int(count)
    return counts


class Audit:
    def __init__(self) -> None:
        self.checks: list[dict[str, str]] = []

    def add(self, category: str, description: str,
            expected: Any, observed: Any) -> None:
        self.checks.append({
            "check_id": "C%03d" % (len(self.checks) + 1),
            "category": category,
            "description": description,
            "expected": str(expected),
            "observed": str(observed),
            "result": "MATCH" if str(expected) == str(observed) else "MISMATCH",
        })

    @property
    def failures(self) -> list[dict[str, str]]:
        return [c for c in self.checks if c["result"] == "MISMATCH"]

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(
                handle,
                fieldnames=["check_id", "category", "description",
                            "expected", "observed", "result"],
            )
            writer.writeheader()
            writer.writerows(self.checks)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out", type=Path,
        default=DATA / "dyn-185-dyn141-recount-checks.csv")
    args = parser.parse_args()

    audit = Audit()

    for name, pinned in HASHES.items():
        audit.add("file_hash", f"{name} sha256", pinned,
                  hashlib.sha256((DATA / name).read_bytes()).hexdigest())

    wave6_rows = read_rows(WAVE6_PER_STEP)
    summary_rows = read_rows(WAVE6_SUMMARY)
    join_rows = read_rows(JOIN)
    dyn141_per_step = {r["step_file"]: r for r in read_rows(DYN141_PER_STEP)}
    dyn141_cells = {(r["step_file"], r["cause"]): r
                    for r in read_rows(DYN141_PER_STEP_CAUSE)}
    dyn141_ranking = {r["cause"]: r for r in read_rows(DYN141_RANKING)}
    dyn126 = {r["population"]: r for r in read_rows(DYN126_SUMMARY)}
    dyn134 = {r["metric"]: r["value"] for r in read_rows(DYN134_SUMMARY)}

    wave6 = {r["step_file"]: r for r in wave6_rows}

    # --- join aggregation, row by row --------------------------------------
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
            stems = [s for s in row["catpart_stem"].split(";") if s]
            expanded[step] += len(stems)
            multi_stem[step] += int(len(stems) > 1)
        else:
            notfound_faces[step] += faces

    audit.add("population", "wave6 per-step rows", 9, len(wave6_rows))
    audit.add("population", "oracle-join rows", 730, len(join_rows))
    audit.add("population", "STEP sets equal (join vs wave6)",
              sorted(wave6), sorted(oracle_faces))

    total_assignments = sum(int(r["parts_total"]) for r in wave6_rows)
    total_exported = sum(int(r["parts_exported"]) for r in wave6_rows)
    total_failed = sum(int(r["parts_failed"]) for r in wave6_rows)
    audit.add("population", "assignments (parts_total sum)", 710,
              total_assignments)
    audit.add("population", "exported assignments sum", 203, total_exported)
    audit.add("population", "failed assignments sum", 507, total_failed)
    audit.add("population", "exported+failed", 710,
              total_exported + total_failed)
    audit.add("population", "exported share pct (4dp)", "28.5915",
              pct4(Fraction(total_exported, total_assignments)))
    audit.add("population", "join expanded assignments == parts_total "
              "per STEP (mismatch count)", 0,
              sum(1 for s in wave6
                  if expanded[s] != int(wave6[s]["parts_total"])))
    audit.add("population", "join oracle faces == wave6 oracle_faces_total "
              "per STEP (mismatch count)", 0,
              sum(1 for s in wave6
                  if oracle_faces[s] != int(wave6[s]["oracle_faces_total"])))
    audit.add("population", "oracle faces total", 442668,
              sum(oracle_faces.values()))
    audit.add("population", "found oracle faces total", 433380,
              sum(found_faces.values()))
    audit.add("population", "not-found oracle faces total", 9288,
              sum(notfound_faces.values()))
    audit.add("population", "found+notfound == oracle total", 442668,
              sum(found_faces.values()) + sum(notfound_faces.values()))
    audit.add("population", "multi-stem join rows total", 1,
              sum(multi_stem.values()))

    # --- uniform estimator --------------------------------------------------
    faces_per_assignment = {
        step: Fraction(found_faces[step], expanded[step]) for step in wave6}

    cause_counts: Counter[str] = Counter()
    cause_faces: dict[str, Fraction] = defaultdict(Fraction)
    cell_faces: dict[tuple[str, str], Fraction] = {}
    cell_counts: dict[tuple[str, str], int] = {}
    for step in sorted(wave6):
        for cause, count in parse_causes(
                wave6[step]["part_failure_causes"]).items():
            cause_counts[cause] += count
            est = count * faces_per_assignment[step]
            cause_faces[cause] += est
            cell_faces[(step, cause)] = est
            cell_counts[(step, cause)] = count

    pool_by_step = sum(
        int(wave6[s]["parts_failed"]) * faces_per_assignment[s]
        for s in wave6)
    pool_by_cause = sum(cause_faces.values(), Fraction(0))

    for step in sorted(wave6):
        audit.add("per_step_faces_per_assignment",
                  f"{step} faces/assignment (4dp)",
                  dyn141_per_step[step]["faces_per_assignment_found_est"],
                  fmt4(faces_per_assignment[step]))
        audit.add("per_step_pool",
                  f"{step} estimated faces behind failed (4dp)",
                  dyn141_per_step[step]["estimated_faces_behind_failed"],
                  fmt4(int(wave6[step]["parts_failed"])
                       * faces_per_assignment[step]))

    audit.add("pool", "failed pool, by STEP route (4dp)", "288083.4795",
              fmt4(pool_by_step))
    audit.add("pool", "failed pool, by cause route (4dp)", "288083.4795",
              fmt4(pool_by_cause))
    # Summing the already-rounded per-STEP cells gives 288083.4794, one
    # last-digit unit below the exact pool rounded once (288083.4795):
    # per-cell rounding, not a headline discrepancy.
    audit.add("pool", "dyn-141 per-step rounded cells sum (4dp)",
              "288083.4794",
              fmt4(sum(Fraction(r["estimated_faces_behind_failed"])
                       for r in dyn141_per_step.values())))

    # --- cause counts and top-3 ---------------------------------------------
    summary_failed = {r["key"]: int(r["wave6_count"]) for r in summary_rows
                      if r["section"] == "part_failure"}
    audit.add("cause_counts", "cause set (8 causes)", sorted(CLAIMED_COUNTS),
              sorted(cause_counts))
    for cause in CAUSES:
        audit.add("cause_counts", f"{cause} failed assignments",
                  CLAIMED_COUNTS[cause], cause_counts[cause])
        audit.add("cause_counts",
                  f"{cause} wave6-summary part_failure count",
                  CLAIMED_COUNTS[cause], summary_failed.get(cause))
    audit.add("cause_counts", "cause counts sum", 507,
              sum(cause_counts.values()))

    top3 = ["no-closed-shell", "unfitted-faces", "edge-spline-exceeded"]
    top3_count = sum(cause_counts[c] for c in top3)
    audit.add("top3", "top-3 assignments (279+130+88)", 497, top3_count)
    audit.add("top3", "top-3 share of 507 pct (4dp)", "98.0276",
              pct4(Fraction(top3_count, total_failed)))
    audit.add("top3", "top-3 share of 507 pct (2dp)", "98.03",
              str((Decimal(top3_count * 100) / Decimal(total_failed)).quantize(
                  Decimal("0.01"), rounding=ROUND_HALF_UP)))
    by_count = sorted(cause_counts, key=lambda c: (-cause_counts[c], c))
    by_faces = sorted(cause_faces,
                      key=lambda c: (-cause_faces[c], c))
    audit.add("ranking", "top-3 order by count",
              "no-closed-shell>unfitted-faces>edge-spline-exceeded",
              ">".join(by_count[:3]))
    audit.add("ranking", "top-3 order by estimated faces",
              "no-closed-shell>unfitted-faces>edge-spline-exceeded",
              ">".join(by_faces[:3]))

    # --- cause magnitudes ----------------------------------------------------
    for cause in CAUSES:
        audit.add("cause_faces", f"{cause} estimated faces (4dp)",
                  CLAIMED_FACES[cause], fmt4(cause_faces[cause]))
        audit.add("cause_faces", f"{cause} dyn-141 ranking cell (4dp)",
                  CLAIMED_FACES[cause],
                  dyn141_ranking[cause]["estimated_oracle_faces_behind_cause"])

    audit.add("cells", "(STEP,cause) groups recomputed", 29, len(cell_faces))
    audit.add("cells", "(STEP,cause) count cells vs dyn-141 csv "
              "(mismatch count)", 0,
              sum(1 for k, r in dyn141_cells.items()
                  if cell_counts.get(k) != int(r["failed_assignments"])))
    audit.add("cells", "(STEP,cause) faces cells vs dyn-141 csv 4dp "
              "(mismatch count)", 0,
              sum(1 for k, r in dyn141_cells.items()
                  if fmt4(cell_faces.get(k, Fraction(0)))
                  != r["estimated_oracle_faces_behind_cause"]))

    residual = [c for c in CAUSES if c not in top3]
    audit.add("residual", "no-live-ticket causes count", 5, len(residual))
    audit.add("residual", "no-live-ticket assignments (10)", 10,
              sum(cause_counts[c] for c in residual))
    audit.add("residual", "no-live-ticket faces (4dp)", "9665.5563",
              fmt4(sum((cause_faces[c] for c in residual), Fraction(0))))
    audit.add("residual", "no-live-ticket share of 507 pct (4dp)", "1.9724",
              pct4(Fraction(10, total_failed)))

    # --- ticket-derived extrapolations printed in dyn-141 --------------------
    gained = int(dyn126["cohort_no_closed_shell"]["gained_exact"])
    sample = int(dyn126["cohort_no_closed_shell"]["sample_size"])
    audit.add("ticket_rates", "dyn-126 measured rate 6/100", "6/100",
              f"{gained}/{sample}")
    audit.add("ticket_rates",
              "no-closed-shell faces at measured rate (4dp)", "11240.0235",
              fmt4(cause_faces["no-closed-shell"] * Fraction(gained, sample)))

    h1_in_solid = (int(dyn134["subfamily_h1_decoded_confirmed_in_solid"])
                   + int(dyn134["subfamily_h1_decoded_dense_confirmed_in_solid"]))
    far_in_solid = int(dyn134["far_groups_in_solids"])
    audit.add("ticket_rates", "dyn-134p2 H1 scope groups 145/1099", "145/1099",
              f"{h1_in_solid}/{far_in_solid}")
    unfitted_in_scope = cause_faces["unfitted-faces"] * Fraction(
        h1_in_solid, far_in_solid)
    audit.add("ticket_rates", "unfitted faces in design scope (4dp)",
              "6316.4399", fmt4(unfitted_in_scope))
    audit.add("ticket_rates", "unfitted faces outside design scope (4dp)",
              "41557.8182",
              fmt4(cause_faces["unfitted-faces"] - unfitted_in_scope))

    # --- MD-Compart / loop-role-undecided attribution ------------------------
    audit.add("md_compart", "MD-Compart found faces", 58206,
              found_faces["MD-Compart-02A-mtu"])
    audit.add("md_compart", "MD-Compart expanded assignments", 10,
              expanded["MD-Compart-02A-mtu"])
    audit.add("md_compart", "MD-Compart faces/assignment (4dp)", "5820.6000",
              fmt4(faces_per_assignment["MD-Compart-02A-mtu"]))
    audit.add("md_compart", "MD-Compart loop-role-undecided assignments", 1,
              cell_counts.get(("MD-Compart-02A-mtu", "loop-role-undecided")))
    audit.add("md_compart",
              "MD-Compart loop-role-undecided faces, recomputed (4dp)",
              "5820.6000",
              fmt4(cell_faces[("MD-Compart-02A-mtu",
                               "loop-role-undecided")]))
    audit.add("md_compart",
              "MD-MTU loop-role-undecided assignments", 1,
              cell_counts.get(("MD-MTU-16V-652-MB81",
                               "loop-role-undecided")))
    audit.add("md_compart",
              "MD-MTU loop-role-undecided faces (4dp)", "379.7989",
              fmt4(cell_faces[("MD-MTU-16V-652-MB81",
                               "loop-role-undecided")]))
    audit.add("md_compart",
              "MD-Medio-Stern loop-role-undecided assignments", 2,
              cell_counts.get(("MD-Medio-Stern", "loop-role-undecided")))
    audit.add("md_compart",
              "MD-Medio-Stern loop-role-undecided faces (4dp)", "1872.4880",
              fmt4(cell_faces[("MD-Medio-Stern", "loop-role-undecided")]))
    audit.add("md_compart", "loop-role-undecided STEPs", 3,
              len({s for (s, c) in cell_counts
                   if c == "loop-role-undecided"}))
    audit.add("md_compart", "loop-role-undecided total assignments", 4,
              cause_counts["loop-role-undecided"])
    audit.add("md_compart", "loop-role-undecided total faces (4dp)",
              "8072.8869", fmt4(cause_faces["loop-role-undecided"]))
    audit.add("md_compart",
              "MD-Compart share of loop-role faces pct (4dp)", "72.1006",
              pct4(cell_faces[("MD-Compart-02A-mtu", "loop-role-undecided")]
                   / cause_faces["loop-role-undecided"]))
    # The one designed mismatch: dyn-141 note ll.138-141 reads (in
    # substance) "8,072.8869 of those faces are 1 single
    # loop-role-undecided assignment in MD-Compart".  The rows above
    # show 8,072.8869 covers 4 assignments over 3 STEPs; the single
    # MD-Compart assignment contributes 5,820.6000.
    audit.add(
        "md_compart_attribution",
        "dyn-141 prose ll.138-141: faces attributed to the single "
        "MD-Compart loop-role-undecided assignment (4dp)",
        "8072.8869",
        fmt4(cell_faces[("MD-Compart-02A-mtu", "loop-role-undecided")]))

    audit.write(args.out)
    print("dyn-141 recount audit: %d checks, %d mismatches"
          % (len(audit.checks), len(audit.failures)))
    for failure in audit.failures:
        print("MISMATCH %s [%s] %s: claimed %s, recomputed %s"
              % (failure["check_id"], failure["category"],
                 failure["description"], failure["expected"],
                 failure["observed"]))
    return 1 if audit.failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
