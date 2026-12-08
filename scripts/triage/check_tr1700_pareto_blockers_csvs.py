#!/usr/bin/env python3
"""Integrity checker for the dyn-67 TR-1700 Pareto / mismatch CSVs.

Validates the three committed evidence tables:

* ``tr1700-pareto-blockers-parts.csv`` -- one row per ``(STEP, CATPart)``
  of the census population;
* ``tr1700-pareto-blockers-mismatches.csv`` -- one row per
  ``(STEP, CATPart, surface, reason, mechanism, frame)`` cell with face
  counts and magnitude quantiles;
* ``tr1700-pareto-blockers-summary.csv`` -- ``section,key,metric,value``
  aggregates that must reproduce exactly from the two detail tables (and
  from the already-committed wave-6 / dyn-26 verdict tables for the
  deltas and the per-STEP matched-face totals).

Every table is read at header width with ``csv.DictReader`` (a shifted row
is an error, never silent), keys are unique, and every aggregate is
recomputed independently of the builder.

Usage::

    python scripts/triage/check_tr1700_pareto_blockers_csvs.py
    python scripts/triage/check_tr1700_pareto_blockers_csvs.py --summary
    python scripts/triage/check_tr1700_pareto_blockers_csvs.py --selftest
"""

from __future__ import annotations

import argparse
import csv
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import diag_tr1700_pareto_blockers as diag  # noqa: E402

REASONS = set(diag.MISMATCH_REASONS)


class CheckError(RuntimeError):
    """A CSV failed validation."""


# ---------------------------------------------------------------------------
# Loading at header width
# ---------------------------------------------------------------------------


def load_table(path: Path, header: tuple[str, ...]) -> list[dict[str, str]]:
    """Read one CSV, refusing any row that does not have the exact width."""
    if not path.is_file():
        raise CheckError(f"missing CSV: {path}")
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.reader(handle)
        try:
            got = tuple(next(reader))
        except StopIteration as exc:
            raise CheckError(f"empty CSV: {path}") from exc
        if got != header:
            raise CheckError(
                f"{path.name}: header drift\n  expected {header}\n  got      {got}")
        rows: list[dict[str, str]] = []
        for line_number, raw in enumerate(reader, start=2):
            if not raw:
                continue
            if len(raw) != len(header):
                raise CheckError(
                    f"{path.name}:{line_number}: width {len(raw)} != "
                    f"{len(header)} (unquoted comma or shifted row)")
            row = dict(zip(header, raw))
            if any(value is None for value in row.values()):
                raise CheckError(f"{path.name}:{line_number}: missing value")
            rows.append(row)
    return rows


# ---------------------------------------------------------------------------
# Independent recomputation
# ---------------------------------------------------------------------------


def _int(value: str) -> int:
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise CheckError(f"not an integer: {value!r}") from exc


def _float(value: str) -> float:
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise CheckError(f"not a number: {value!r}") from exc


def _close(left: str, right: float) -> bool:
    if left == "":
        return False
    return abs(_float(left) - right) <= 1e-8 * max(1.0, abs(right))


def _summary_values(rows: list[dict[str, str]]) -> dict[tuple[str, str, str], str]:
    values: dict[tuple[str, str, str], str] = {}
    for row in rows:
        key = (row["section"], row["key"], row["metric"])
        if key in values:
            raise CheckError(f"summary: duplicate row {key}")
        values[key] = row["value"]
    return values


def check_parts(rows: list[dict[str, str]]) -> list[str]:
    errors: list[str] = []
    seen: set[tuple[str, str]] = set()
    for row in rows:
        key = (row["step_file"], row["catpart_stem"])
        if key in seen:
            errors.append(f"parts: duplicate {key}")
        seen.add(key)
        if row["population"] not in ("target_step", "top25_other"):
            errors.append(f"parts: bad population {row['population']!r}")
        for column in ("rank", "oracle_solids", "oracle_faces"):
            if _int(row[column]) < 0:
                errors.append(f"parts: negative {column} in {key}")
        if _int(row["oracle_faces"]) < _int(row["oracle_solids"]):
            errors.append(f"parts: fewer faces than solids in {key}")
        for column in ("boundary_edges", "rejected_groups"):
            if row.get(column) not in ("", None):
                try:
                    _int(row[column])
                except CheckError:
                    errors.append(f"parts: non-integer {column} in {key}")
    return errors


def check_mismatches(rows: list[dict[str, str]]) -> list[str]:
    errors: list[str] = []
    seen: set[tuple] = set()
    for row in rows:
        key = (row["step_file"], row["catpart_stem"], row["surface_type"],
               row["unmatched_reason"], row["mechanism"],
               row["magnitude_band"], row["frame_class"])
        if key in seen:
            errors.append(f"mismatches: duplicate {key}")
        seen.add(key)
        if row["unmatched_reason"] not in REASONS:
            errors.append(f"mismatches: bad reason {row['unmatched_reason']!r}")
        if row["mechanism"] not in ("surface_fit parameter drift",
                                    "rigid-frame pairing drift",
                                    "half-cylinder/seam"):
            errors.append(f"mismatches: bad mechanism {row['mechanism']!r}")
        if row["magnitude_band"] not in ("seam", "axial_disjoint",
                                         "near_miss", "intermediate", "far"):
            errors.append(f"mismatches: bad band {row['magnitude_band']!r}")
        if ((row["mechanism"] == "half-cylinder/seam")
                != (row["magnitude_band"] == "seam")):
            errors.append(f"mismatches: seam band/mechanism disagree in {key}")
        if row["surface_type"] != "CYLINDRICAL_SURFACE" and (
                row["mechanism"] == "half-cylinder/seam"):
            errors.append(f"mismatches: seam on a non-cylinder in {key}")
        if row["frame_class"] not in ("identity", "posed"):
            errors.append(f"mismatches: bad frame {row['frame_class']!r}")
        n = _int(row["n_faces"])
        if n <= 0:
            errors.append(f"mismatches: n_faces={n} in {key}")
        for prefix, suffix in (("angle", "_deg"), ("dist", "_mm")):
            values = [_float(row[f"{prefix}_{q}{suffix}"]) for q in
                      ("p10", "p50", "p90", "max")]
            if any(b < a for a, b in zip(values, values[1:])):
                errors.append(f"mismatches: non-monotone {prefix} quantiles in {key}")
            if min(values) < 0.0:
                errors.append(f"mismatches: negative {prefix} in {key}")
        if row["unmatched_reason"] == "angle_mismatch" and _float(
                row["angle_p50_deg"]) <= 0.0:
            errors.append(f"mismatches: angle_mismatch with zero angle in {key}")
        if row["unmatched_reason"] == "offset_or_radius_mismatch" and _float(
                row["dist_p50_mm"]) <= 0.0:
            errors.append(f"mismatches: offset mismatch with zero distance in {key}")
    return errors


def check_summary(
    summary: list[dict[str, str]],
    parts: list[dict[str, str]],
    mismatches: list[dict[str, str]],
    wave6: dict[str, dict[str, str]],
    wave6_summary: dict[tuple[str, str], dict[str, str]],
    dyn26_summary: dict[tuple[str, str], dict[str, str]],
) -> list[str]:
    errors: list[str] = []
    values = _summary_values(summary)

    def expect(section: str, key: str, metric: str, value) -> None:
        got = values.get((section, key, metric))
        if got is None:
            errors.append(f"summary: missing {(section, key, metric)}")
        elif isinstance(value, float):
            if not _close(str(got), value):
                errors.append(f"summary: {(section, key, metric)} = {got!r}, "
                              f"expected {value:.9g}")
        elif str(got) != str(value):
            errors.append(f"summary: {(section, key, metric)} = {got!r}, "
                          f"expected {value!r}")

    # -- mismatch aggregates ----------------------------------------------
    reason_faces: Counter = Counter()
    mechanism_faces: Counter = Counter()
    surface_faces: Counter = Counter()
    cell_faces: Counter = Counter()
    step_reason: Counter = Counter()
    for row in mismatches:
        n = _int(row["n_faces"])
        reason_faces[row["unmatched_reason"]] += n
        mechanism_faces[row["mechanism"]] += n
        surface_faces[row["surface_type"]] += n
        cell_faces[(row["step_file"], row["surface_type"],
                    row["unmatched_reason"], row["mechanism"],
                    row["magnitude_band"])] += n
        step_reason[(row["step_file"], row["unmatched_reason"])] += n
    for reason, count in reason_faces.items():
        expect("mismatch_reason", reason, "faces", count)
    for mechanism, count in mechanism_faces.items():
        expect("mismatch_mechanism", mechanism, "faces", count)
    for surface, count in surface_faces.items():
        expect("mismatch_surface", surface, "faces", count)
    for (step, surface, reason, mechanism, band), count in cell_faces.items():
        expect("mismatch_cell", f"{step}|{surface}|{reason}|{mechanism}|{band}",
               "faces", count)
    for (step, reason), count in step_reason.items():
        expect("mismatch_step", f"{step}|{reason}", "faces", count)

    # -- Pareto ------------------------------------------------------------
    by_step: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in parts:
        if row["population"] == "target_step":
            by_step[row["step_file"]].append(row)
    for step in sorted(by_step):
        if step not in wave6:
            errors.append(f"summary: STEP {step} not in the wave-6 verdict table")
            continue
        total = _int(wave6[step]["oracle_faces_total"])
        matched = _int(wave6[step]["faces_matched_halfcyl"])
        need = total // 2 + 1
        candidates = sorted(
            by_step[step],
            key=lambda row: (-_int(row["oracle_faces"]),
                             -_int(row["oracle_solids"]), row["catpart_stem"]))
        accumulated = matched
        chosen = 0
        for row in candidates:
            if accumulated >= need:
                break
            accumulated += _int(row["oracle_faces"])
            chosen += 1
        expect("pareto", step, "oracle_faces", total)
        expect("pareto", step, "matched_faces", matched)
        expect("pareto", step, "pct_matched", 100.0 * matched / total)
        expect("pareto", step, "faces_needed_for_50pct", need)
        expect("pareto", step, "failing_parts", len(candidates))
        expect("pareto", step, "all_failing_oracle_faces",
               sum(_int(row["oracle_faces"]) for row in candidates))
        expect("pareto", step, "max_pct_if_all_failing_fixed",
               100.0 * (matched + sum(_int(row["oracle_faces"])
                                      for row in candidates)) / total)
        expect("pareto", step, "min_parts_to_flip", chosen)
        expect("pareto", step, "projected_faces", accumulated)
        expect("pareto", step, "projected_pct", 100.0 * accumulated / total)
        expect("pareto", step, "reachable",
               int(matched + sum(_int(row["oracle_faces"])
                                 for row in candidates) > total // 2))
        for rank, row in enumerate(candidates[:max(chosen, 1)], start=1):
            expect("pareto_part", f"{step}|{rank}", row["catpart_stem"],
                   row["oracle_faces"])

    # -- part taxonomy -----------------------------------------------------
    for row in parts:
        if row["population"] == "target_step":
            expect("part_cause", f"{row['step_file']}|{row['refusal']}",
                   row["catpart_stem"], row["oracle_faces"])
    for step in sorted(by_step):
        counts = Counter(row["refusal"] for row in by_step[step])
        for cause, count in counts.items():
            expect("part_cause_count", f"{step}|{cause}", "parts", count)
    for cause, count in Counter(row["refusal"] for row in parts).items():
        expect("part_cause_count", f"all|{cause}", "parts", count)
    for name, count in Counter(row.get("shape_class") or ""
                               for row in parts).items():
        if name:
            expect("shape_class", name, "parts", count)
    for name, count in Counter(row.get("diag_source") or "none"
                               for row in parts).items():
        expect("diag_source", name, "parts", count)

    # -- deltas ------------------------------------------------------------
    for reason in sorted(REASONS):
        key = ("unmatched_reason", reason)
        now = _int(wave6_summary[key]["wave6_count"])
        before = _int(dyn26_summary[key]["count"])
        expect("delta", reason, "dyn26", before)
        expect("delta", reason, "dyn51", now)
        expect("delta", reason, "delta", now - before)
    exported = ("part", "parts_exported")
    expect("delta", "parts_exported", "dyn26",
           _int(dyn26_summary[exported]["count"]))
    expect("delta", "parts_exported", "dyn51",
           _int(wave6_summary[exported]["wave6_count"]))
    expect("delta", "parts_exported", "delta",
           _int(wave6_summary[exported]["delta_count"]))
    for step, row in wave6.items():
        unmatched = sum(_int(row[column]) for column in (
            "unmatched_plane", "unmatched_cylindrical", "unmatched_conical",
            "unmatched_spherical", "unmatched_toroidal", "unmatched_bspline",
            "unmatched_other"))
        expect("delta_step", f"{step}|unmatched_faces", "faces", unmatched)
        expect("delta_step", f"{step}|matched_halfcyl", "delta",
               _int(row["delta_faces_matched_halfcyl"]))
        expect("delta_step", f"{step}|parts_exported", "delta",
               _int(row["delta_parts_exported"]))
    return errors


# ---------------------------------------------------------------------------
# Whole-family check
# ---------------------------------------------------------------------------


def check(parts_csv: Path = diag.OUT_PARTS,
          mismatches_csv: Path = diag.OUT_MISMATCHES,
          summary_csv: Path = diag.OUT_SUMMARY,
          wave6_csv: Path = diag.WAVE6_PER_STEP,
          wave6_summary_csv: Path = diag.WAVE6_SUMMARY,
          dyn26_summary_csv: Path = diag.DYN26_SUMMARY) -> list[str]:
    parts = load_table(parts_csv, diag.PARTS_HEADER)
    mismatches = load_table(mismatches_csv, diag.MISMATCH_HEADER)
    summary = load_table(summary_csv, diag.SUMMARY_HEADER)
    wave6 = {row["step_file"]: row for row in
             csv.DictReader(wave6_csv.open(newline="", encoding="utf-8"))}
    wave6_summary = {(row["section"], row["key"]): row for row in
                     csv.DictReader(wave6_summary_csv.open(newline="",
                                                          encoding="utf-8"))}
    dyn26_summary = {(row["section"], row["key"]): row for row in
                     csv.DictReader(dyn26_summary_csv.open(newline="",
                                                          encoding="utf-8"))}
    errors: list[str] = []
    errors += check_parts(parts)
    errors += check_mismatches(mismatches)
    errors += check_summary(summary, parts, mismatches, wave6,
                            wave6_summary, dyn26_summary)
    return errors


def _summarise(parts_csv=diag.OUT_PARTS, mismatches_csv=diag.OUT_MISMATCHES,
               summary_csv=diag.OUT_SUMMARY) -> None:
    parts = load_table(parts_csv, diag.PARTS_HEADER)
    mismatches = load_table(mismatches_csv, diag.MISMATCH_HEADER)
    summary = load_table(summary_csv, diag.SUMMARY_HEADER)
    values = _summary_values(summary)
    print(f"parts rows: {len(parts)}")
    print(f"mismatch cells: {len(mismatches)} "
          f"({sum(_int(r['n_faces']) for r in mismatches)} faces)")
    for step in sorted({r["step_file"] for r in parts if r["population"] == "target_step"}):
        print(f"  {step:<42} flip={values[('pareto', step, 'min_parts_to_flip')]:>2}"
              f"  projected={values[('pareto', step, 'projected_pct')]:>10}"
              f"  reachable={values[('pareto', step, 'reachable')]}")
    for reason in sorted(REASONS):
        print(f"  {reason:<30} {values[('mismatch_reason', reason, 'faces')]:>6}"
              f"   (dyn26 {values[('delta', reason, 'dyn26')]} -> "
              f"dyn51 {values[('delta', reason, 'dyn51')]})")


# ---------------------------------------------------------------------------
# Selftest: inject corruption into copies of the committed CSVs
# ---------------------------------------------------------------------------


def _write_rows(path: Path, header: tuple[str, ...],
                rows: list[dict[str, str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(header)
        for row in rows:
            writer.writerow([row.get(column, "") for column in header])


def _expect_failure(label: str, **paths) -> None:
    try:
        errors = check(**paths)
    except CheckError as exc:
        print(f"  detected: {label}: {exc}")
        return
    if not errors:
        raise AssertionError(f"selftest: corruption not detected: {label}")
    print(f"  detected: {label}: {errors[0]}")


def run_selftest() -> int:
    parts = load_table(diag.OUT_PARTS, diag.PARTS_HEADER)
    mismatches = load_table(diag.OUT_MISMATCHES, diag.MISMATCH_HEADER)
    summary = load_table(diag.OUT_SUMMARY, diag.SUMMARY_HEADER)
    with tempfile.TemporaryDirectory(prefix="dyn67-check-") as tmp:
        root = Path(tmp)

        def write(prefix: str, header, rows) -> Path:
            path = root / f"{prefix}.csv"
            _write_rows(path, header, rows)
            return path

        clean_parts = write("parts", diag.PARTS_HEADER, parts)
        clean_mismatches = write("mismatches", diag.MISMATCH_HEADER, mismatches)
        clean_summary = write("summary", diag.SUMMARY_HEADER, summary)
        if check(parts_csv=clean_parts, mismatches_csv=clean_mismatches,
                 summary_csv=clean_summary):
            raise AssertionError("selftest: clean copies do not pass")

        # 1. shifted row (one extra column)
        shifted = root / "shifted-parts.csv"
        lines = clean_parts.read_text(encoding="utf-8").splitlines()
        lines[1] = lines[1] + ",extra"
        shifted.write_text("\n".join(lines) + "\n", encoding="utf-8")
        _expect_failure("shifted parts row", parts_csv=shifted,
                        mismatches_csv=clean_mismatches,
                        summary_csv=clean_summary)

        # 2. duplicate part row
        _expect_failure(
            "duplicate part row",
            parts_csv=write("dup-parts", diag.PARTS_HEADER, parts + parts[:1]),
            mismatches_csv=clean_mismatches, summary_csv=clean_summary)

        # 3. mismatch cell count changed: every aggregate drifts
        broken = [dict(row) for row in mismatches]
        broken[0]["n_faces"] = str(_int(broken[0]["n_faces"]) + 1)
        _expect_failure(
            "mismatch n_faces",
            parts_csv=clean_parts,
            mismatches_csv=write("broken-mismatches", diag.MISMATCH_HEADER,
                                 broken),
            summary_csv=clean_summary)

        # 4. summary aggregate changed
        broken_summary = [dict(row) for row in summary]
        for row in broken_summary:
            if (row["section"], row["metric"]) == ("pareto",
                                                   "min_parts_to_flip"):
                row["value"] = str(_int(row["value"]) + 1)
                break
        _expect_failure(
            "summary pareto flip",
            parts_csv=clean_parts, mismatches_csv=clean_mismatches,
            summary_csv=write("broken-summary", diag.SUMMARY_HEADER,
                              broken_summary))

        # 5. missing summary row
        _expect_failure(
            "missing summary row",
            parts_csv=clean_parts, mismatches_csv=clean_mismatches,
            summary_csv=write("short-summary", diag.SUMMARY_HEADER,
                              summary[1:]))
    print("selftest ok: width, duplicates, detail aggregate, summary aggregate, "
          "missing row")
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--summary", action="store_true",
                        help="print the exact aggregates")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)
    if args.selftest:
        return run_selftest()
    try:
        errors = check()
    except CheckError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    if errors:
        for error in errors:
            print(f"FAIL: {error}", file=sys.stderr)
        return 1
    if args.summary:
        _summarise()
    else:
        print("ok: TR-1700 Pareto / mismatch CSVs are width-clean and "
              "every aggregate reproduces")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
