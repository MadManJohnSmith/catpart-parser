#!/usr/bin/env python3
"""Build the dyn-141 TR-1700 export-gap tables from committed CSVs only.

Wave 6 exported 203 of 710 CATPart assignments across the 9 TR-1700 STEPs;
420,361 of 428,570 unmatched oracle faces (98.0845603%) are
``missing_solid_export``.  This builder recomputes, per STEP and per failure
cause, where that exported population is lost, and ranks causes by the
oracle faces behind them against the live dev tickets.

Inputs (all committed, read-only):

* ``issue83-wave6-per-step.csv`` / ``issue83-wave6-summary.csv`` -- wave-6
  exported/failed assignments and the per-STEP failure-cause counts;
* ``catia-step-oracle-join.csv`` -- oracle solids/faces per STEP and product,
  split into found (assignable) and not-found join rows;
* ``dyn-125-dev-taxonomy.csv`` -- the same causes on the 1,381-part dev run;
* ``dyn-126-summary.csv`` -- measured dyn-126 gains (6 of a 100-part sample);
* ``dyn-127-run-summary.csv`` -- measured dyn-127 gains (0 exact of 99,
  4 fit-complete intermediates);
* ``dyn-128-edge-spline-parts.csv`` -- the 134-part dyn-128 phase-1 census
  cohort (phase 2 is designed in the note, not yet measured);
* ``dyn-134-far-summary.csv`` -- dyn-134 phase-1 H1 scope cells.

Outputs (committed, ``docs/evidence/data/dyn-141-*.csv``):

* ``dyn-141-per-step.csv`` -- one row per STEP: join rows, expanded
  assignments, oracle faces (join reconciled against wave 6), exported
  assignments and the estimated faces behind the failed pool;
* ``dyn-141-per-step-cause.csv`` -- one row per (STEP, cause);
* ``dyn-141-cause-ranking.csv`` -- one row per TR-1700 failure cause ranked
  by estimated oracle faces, with the live-ticket coverage fraction;
* ``dyn-141-dev-compare.csv`` -- TR-1700 vs dev failure-cause shares.

Faces behind a cause are *estimated, not measured per part*: no committed
CSV joins a wave-6 part failure to its CATPart stem, so within each STEP
the estimate allocates that STEP's found oracle faces evenly over its
expanded assignments (``found_oracle_faces / expanded_assignments``) and
multiplies by the cause count.  The builder asserts the join reconciles
with wave 6 (assignments and oracle faces per STEP) and that the cause
counts sum to the wave-6 failures, so the estimate's only free assumption
is the within-STEP even allocation, stated in every basis column.

Determinism: no clock, no corpus, no OCCT.  ``--check`` rebuilds in memory
and compares the committed bytes; ``--selftest`` builds twice into a
temporary directory and compares bytes.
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
WAVE6_SUMMARY = DATA / "issue83-wave6-summary.csv"
JOIN = DATA / "catia-step-oracle-join.csv"
DEV_TAXONOMY = DATA / "dyn-125-dev-taxonomy.csv"
DYN126_SUMMARY = DATA / "dyn-126-summary.csv"
DYN127_SUMMARY = DATA / "dyn-127-run-summary.csv"
DYN128_PARTS = DATA / "dyn-128-edge-spline-parts.csv"
DYN134_SUMMARY = DATA / "dyn-134-far-summary.csv"

OUT_PER_STEP = DATA / "dyn-141-per-step.csv"
OUT_PER_STEP_CAUSE = DATA / "dyn-141-per-step-cause.csv"
OUT_RANKING = DATA / "dyn-141-cause-ranking.csv"
OUT_DEV_COMPARE = DATA / "dyn-141-dev-compare.csv"

PER_STEP_HEADER = [
    "step_file", "join_rows", "join_found_rows", "join_notfound_rows",
    "multi_stem_rows", "assignments_join_expanded", "assignments_wave6",
    "distinct_catpart_stems", "oracle_solids_join", "oracle_faces_join",
    "oracle_faces_wave6", "found_oracle_faces", "notfound_oracle_faces",
    "faces_per_assignment_found_est", "parts_exported", "parts_failed",
    "exported_fraction", "faces_matched_halfcyl", "unmatched_faces_wave6",
    "estimated_faces_behind_failed",
]
PER_STEP_CAUSE_HEADER = [
    "step_file", "cause", "failed_assignments", "share_of_step_failed",
    "share_of_step_assignments", "faces_per_assignment_found_est",
    "estimated_oracle_faces_behind_cause", "step_oracle_faces",
    "step_unmatched_faces",
]
RANKING_HEADER = [
    "rank_by_estimated_faces", "cause", "failed_assignments",
    "share_of_failed", "estimated_oracle_faces_behind_cause", "live_ticket",
    "ticket_status", "measured_recovery_fraction",
    "measured_recovery_basis", "design_scope_fraction",
    "design_scope_basis", "estimated_faces_at_measured_rate",
    "estimated_faces_in_design_scope", "estimated_faces_outside_design_scope",
]
DEV_COMPARE_HEADER = [
    "cause", "tr_failed_assignments", "tr_share_of_failed", "dev_count",
    "dev_statuses", "dev_share_of_non_exact", "share_delta_pp",
    "in_tr_taxonomy", "in_dev_taxonomy",
]

UNMATCHED_COLUMNS = (
    "unmatched_plane", "unmatched_cylindrical", "unmatched_conical",
    "unmatched_spherical", "unmatched_toroidal", "unmatched_bspline",
    "unmatched_other",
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


def build_tables() -> dict[Path, bytes]:
    wave6 = {row["step_file"]: row for row in read_rows(WAVE6_PER_STEP)}
    summary = {(row["section"], row["key"]): row
               for row in read_rows(WAVE6_SUMMARY)}
    join_rows = read_rows(JOIN)

    join_by_step: dict[str, Counter] = defaultdict(Counter)
    stems_by_step: dict[str, set[str]] = defaultdict(set)
    for row in join_rows:
        step = row["step_file"]
        agg = join_by_step[step]
        agg["rows"] += 1
        agg["solids"] += int(row["n_solids"])
        agg["faces"] += int(row["n_faces"])
        if row["catpart_found"] == "1":
            agg["found_rows"] += 1
            agg["found_faces"] += int(row["n_faces"])
            stems = [stem for stem in row["catpart_stem"].split(";") if stem]
            agg["assignments"] += len(stems)
            agg["multi_stem_rows"] += int(len(stems) > 1)
            stems_by_step[step].update(stems)
        else:
            agg["notfound_rows"] += 1
            agg["notfound_faces"] += int(row["n_faces"])
    if set(join_by_step) != set(wave6):
        raise AssertionError("join STEP set differs from wave-6 per-step")

    per_step: list[dict[str, object]] = []
    per_step_cause: list[dict[str, object]] = []
    cause_counts: Counter[str] = Counter()
    cause_faces: Counter[str] = Counter()
    for step in sorted(wave6):
        agg = join_by_step[step]
        row = wave6[step]
        assignments = int(row["parts_total"])
        if agg["assignments"] != assignments:
            raise AssertionError(
                f"{step}: join assignments {agg['assignments']} "
                f"!= wave6 parts_total {assignments}")
        if agg["faces"] != int(row["oracle_faces_total"]):
            raise AssertionError(f"{step}: join faces != wave6 oracle faces")
        unmatched = sum(int(row[col]) for col in UNMATCHED_COLUMNS)
        if unmatched != int(row["oracle_faces_total"]) - int(
                row["faces_matched_halfcyl"]):
            raise AssertionError(f"{step}: unmatched cells do not sum")
        exported = int(row["parts_exported"])
        failed = int(row["parts_failed"])
        if exported + failed != assignments:
            raise AssertionError(f"{step}: exported+failed != assignments")
        faces_per_assignment = agg["found_faces"] / assignments
        causes = parse_causes(row["part_failure_causes"])
        if failed and sum(causes.values()) != failed:
            raise AssertionError(f"{step}: cause counts != parts_failed")
        per_step.append({
            "step_file": step,
            "join_rows": agg["rows"],
            "join_found_rows": agg["found_rows"],
            "join_notfound_rows": agg["notfound_rows"],
            "multi_stem_rows": agg["multi_stem_rows"],
            "assignments_join_expanded": agg["assignments"],
            "assignments_wave6": assignments,
            "distinct_catpart_stems": len(stems_by_step[step]),
            "oracle_solids_join": agg["solids"],
            "oracle_faces_join": agg["faces"],
            "oracle_faces_wave6": int(row["oracle_faces_total"]),
            "found_oracle_faces": agg["found_faces"],
            "notfound_oracle_faces": agg["notfound_faces"],
            "faces_per_assignment_found_est": fmt_faces(faces_per_assignment),
            "parts_exported": exported,
            "parts_failed": failed,
            "exported_fraction": fmt(exported / assignments),
            "faces_matched_halfcyl": int(row["faces_matched_halfcyl"]),
            "unmatched_faces_wave6": unmatched,
            "estimated_faces_behind_failed": fmt_faces(
                failed * faces_per_assignment),
        })
        for cause in sorted(causes):
            count = causes[cause]
            estimated = count * faces_per_assignment
            cause_counts[cause] += count
            cause_faces[cause] += estimated
            per_step_cause.append({
                "step_file": step,
                "cause": cause,
                "failed_assignments": count,
                "share_of_step_failed": fmt(count / failed) if failed else "0",
                "share_of_step_assignments": fmt(count / assignments),
                "faces_per_assignment_found_est": fmt_faces(
                    faces_per_assignment),
                "estimated_oracle_faces_behind_cause": fmt_faces(estimated),
                "step_oracle_faces": int(row["oracle_faces_total"]),
                "step_unmatched_faces": unmatched,
            })

    total_failed = sum(int(row["parts_failed"]) for row in wave6.values())
    summary_failed = {
        key: int(row["wave6_count"])
        for (section, key), row in summary.items()
        if section == "part_failure"
    }
    if dict(cause_counts) != summary_failed:
        raise AssertionError(
            f"cause totals {dict(cause_counts)} != wave6 summary "
            f"{summary_failed}")
    if total_failed != 507 or sum(cause_counts.values()) != total_failed:
        raise AssertionError("TR-1700 failed population drift")

    tickets = ticket_coverage()
    ranking: list[dict[str, object]] = []
    ordered = sorted(cause_faces, key=lambda c: (-cause_faces[c], c))
    for rank, cause in enumerate(ordered, start=1):
        info = tickets[cause]
        estimated = cause_faces[cause]
        ranking.append({
            "rank_by_estimated_faces": rank,
            "cause": cause,
            "failed_assignments": cause_counts[cause],
            "share_of_failed": fmt(cause_counts[cause] / total_failed),
            "estimated_oracle_faces_behind_cause": fmt_faces(estimated),
            "live_ticket": info["ticket"],
            "ticket_status": info["status"],
            "measured_recovery_fraction": fmt(info["measured"]),
            "measured_recovery_basis": info["measured_basis"],
            "design_scope_fraction": fmt(info["scope"]),
            "design_scope_basis": info["scope_basis"],
            "estimated_faces_at_measured_rate": fmt_faces(
                estimated * info["measured"]),
            "estimated_faces_in_design_scope": fmt_faces(
                estimated * info["scope"]),
            "estimated_faces_outside_design_scope": fmt_faces(
                estimated * (1.0 - info["scope"])),
        })

    dev_compare = dev_rows(cause_counts, total_failed)
    return {
        OUT_PER_STEP: render(PER_STEP_HEADER, per_step),
        OUT_PER_STEP_CAUSE: render(PER_STEP_CAUSE_HEADER, per_step_cause),
        OUT_RANKING: render(RANKING_HEADER, ranking),
        OUT_DEV_COMPARE: render(DEV_COMPARE_HEADER, dev_compare),
    }


def ticket_coverage() -> dict[str, dict[str, object]]:
    """Live-ticket coverage per cause, read from the committed summaries."""
    dyn126 = {row["population"]: row for row in read_rows(DYN126_SUMMARY)}
    cohort126 = dyn126["cohort_no_closed_shell"]
    gained126 = int(cohort126["gained_exact"])
    sample126 = int(cohort126["sample_size"])

    dyn127 = metric_map(DYN127_SUMMARY)
    gained127 = int(dyn127["cohort_gained_exact"])
    sample127 = int(dyn127["cohort_sample_parts"])
    fit127 = int(dyn127["cohort_fit_complete"])

    dyn134 = metric_map(DYN134_SUMMARY)
    h1_in_solid = (int(dyn134["subfamily_h1_decoded_confirmed_in_solid"])
                   + int(dyn134["subfamily_h1_decoded_dense_confirmed_in_solid"]))
    far_in_solid = int(dyn134["far_groups_in_solids"])
    h1_scope = h1_in_solid / far_in_solid

    dyn128_parts = len(read_rows(DYN128_PARTS))

    no_ticket: dict[str, object] = {
        "ticket": "none",
        "status": "no_live_ticket",
        "measured": 0.0,
        "measured_basis": "no dyn-126/127/128/134 ticket targets this cause",
        "scope": 0.0,
        "scope_basis": "outside every live ticket scope by construction",
    }
    tickets: dict[str, dict[str, object]] = {
        "no-closed-shell": {
            "ticket": "dyn-126",
            "status": "measured_sample",
            "measured": gained126 / sample126,
            "measured_basis": (
                f"dyn-126-summary cohort_no_closed_shell gained_exact "
                f"{gained126}/{sample126}; dev sample rate, not a TR-1700 "
                f"rerun"),
            "scope": 1.0,
            "scope_basis": "dyn-126 targets the whole no-closed-shell cause",
        },
        "unfitted-faces": {
            "ticket": "dyn-127/dyn-134p2",
            "status": "measured_phase1_phase2_designed",
            "measured": gained127 / sample127,
            "measured_basis": (
                f"dyn-127-run-summary cohort_gained_exact {gained127}/"
                f"{sample127} exact (fit_complete {fit127}/{sample127} is "
                f"an intermediate, not exact_ok); dyn-134 phase 1 claims "
                f"no exact_ok"),
            "scope": h1_scope,
            "scope_basis": (
                f"dyn-134p2 H1 scope: ({h1_in_solid} h1/h1-dense in-solid "
                f"far groups)/{far_in_solid} in-solid far groups from "
                f"dyn-134-far-summary; group share inside the far subset "
                f"of the dyn-127 unfitted sample"),
        },
        "edge-spline-exceeded": {
            "ticket": "dyn-128p2",
            "status": "phase2_designed_not_measured",
            "measured": 0.0,
            "measured_basis": (
                f"dyn-128 phase 1 is a census of {dyn128_parts} parts; "
                f"no phase-2 exact run committed, so measured gains are 0 "
                f"by absence of measurement, not by a measured negative"),
            "scope": 1.0,
            "scope_basis": (
                "dyn-128 phase-2 design D1-D4 addresses all four census "
                "failure classes of this cause"),
        },
    }
    causes = (
        "loop-role-undecided", "timeout", "corner-refit-degenerate",
        "corner-refit-shift-exceeded", "unsupported-surface",
    )
    for cause in causes:
        tickets[cause] = dict(no_ticket)
    tickets["corner-refit-shift-exceeded"]["ticket"] = (
        "none (dyn-131 dev diagnosis only)")
    tickets["timeout"]["ticket"] = "none (dyn-131 dev diagnosis only)"
    return tickets


def dev_rows(cause_counts: Counter[str],
             total_failed: int) -> list[dict[str, object]]:
    taxonomy = read_rows(DEV_TAXONOMY)
    dev_counts: Counter[str] = Counter()
    dev_statuses: dict[str, set[str]] = defaultdict(set)
    dev_total = 0
    dev_non_exact = 0
    for row in taxonomy:
        count = int(row["count"])
        dev_total += count
        dev_counts[row["primary_cause"]] += count
        dev_statuses[row["primary_cause"]].add(row["status"])
        if row["primary_cause"] != "exact_ok":
            dev_non_exact += count
    if dev_total != 1381 or dev_non_exact != 851:
        raise AssertionError(
            f"dev taxonomy totals drift: total {dev_total}, "
            f"non-exact {dev_non_exact}")
    failure_causes = (set(cause_counts) | set(dev_counts)) - {"exact_ok"}
    causes = sorted(failure_causes,
                    key=lambda c: (-cause_counts.get(c, 0),
                                   -dev_counts.get(c, 0), c))
    rows: list[dict[str, object]] = []
    for cause in causes:
        tr = cause_counts.get(cause, 0)
        dev = dev_counts.get(cause, 0)
        tr_share = tr / total_failed if total_failed else 0.0
        dev_share = dev / dev_non_exact if dev_non_exact else 0.0
        rows.append({
            "cause": cause,
            "tr_failed_assignments": tr,
            "tr_share_of_failed": fmt(tr_share),
            "dev_count": dev,
            "dev_statuses": ";".join(sorted(dev_statuses.get(cause, ()))),
            "dev_share_of_non_exact": fmt(dev_share),
            "share_delta_pp": fmt((tr_share - dev_share) * 100.0),
            "in_tr_taxonomy": int(cause in cause_counts),
            "in_dev_taxonomy": int(cause in dev_counts),
        })
    return rows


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
        raise SystemExit(f"dyn-141 tables drift: {drift}")
    print("check ok: dyn-141 tables byte-identical to committed CSVs")
    return 0


def run_selftest() -> int:
    tables = build_tables()
    with tempfile.TemporaryDirectory(prefix="dyn141-") as tmp:
        counts = write_tables(Path(tmp))
        for path in tables:
            rebuilt = (Path(tmp) / path.name).read_bytes()
            if rebuilt != tables[path]:
                raise AssertionError(f"selftest: {path.name} not stable")
        if counts[OUT_PER_STEP.name] != 9:
            raise AssertionError("selftest: per-step row count drift")
        ranking = list(csv.DictReader(
            io.StringIO(tables[OUT_RANKING].decode("utf-8"))))
        if ranking[0]["cause"] != "no-closed-shell":
            raise AssertionError("selftest: top cause drift")
        if sum(int(row["failed_assignments"]) for row in ranking) != 507:
            raise AssertionError("selftest: ranking failed total drift")
    print("selftest ok: 9 STEPs, 507 failed assignments, ranking stable")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="build_dyn141_export_gap",
        description="Recompute the dyn-141 TR-1700 export-gap tables.")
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
    print("dyn-141: " + ", ".join(
        f"{name}={count} rows" for name, count in sorted(counts.items())))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
