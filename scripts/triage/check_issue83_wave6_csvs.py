#!/usr/bin/env python3
"""Mechanical check of the dyn-51 wave-6 Issue #83 comparison CSVs (CI-safe).

``build_issue83_wave6_csvs.py`` writes three committed CSVs and the evidence
note quotes them.  This checker re-derives every aggregate from the rows
themselves (and from the committed dyn-26 verdict CSVs, which are only ever
read), so no prose figure can drift from the data:

* ``issue83-wave6-per-step.csv`` -- post-cp-08c per-STEP verdict columns plus
  the dyn-26/delta/movement comparison columns;
* ``issue83-wave6-summary.csv`` -- ``section,key,wave6_count,wave6_fraction,
  dyn26_count,dyn26_fraction,delta_count``;
* ``issue83-wave6-vs-dyn26.csv`` -- ``scope,key,metric,wave6,dyn26,delta``.

Enforced:

1. **Composability** -- every file parses at the exact imported header width
   with clean fields and unique keys.
2. **Per-STEP arithmetic** -- the dyn-26 columns equal the committed dyn-26
   verdict row; each delta is ``wave - dyn26``; ``movement`` follows the
   half-cylinder delta; and the whole verdict contract of the base columns
   (percentages, flags at the >50 threshold, nested solids, parts
   arithmetic, cause cell, unmatched surface sum) still holds.
3. **Summary consistency** -- every wave6 count is re-derived from the STEP
   rows, every dyn26 count/fraction is the committed dyn-26 summary cell,
   every delta is the difference, and the reason / surface x reason
   taxonomies cross-sum.
4. **vs-dyn26** -- one row per expected ``(scope, key, metric)`` and each
   ``wave6``/``dyn26``/``delta`` re-derived from the STEP and summary cells.

``--selftest`` builds a valid synthetic fixture with two different 9-STEP
runs, then corrupts it one defect at a time and requires each corruption to
be caught.  ``--summary`` prints every table figure of the committed CSVs.
"""

from __future__ import annotations

import argparse
import csv
import io
import shutil
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
DATA = ROOT / "docs" / "evidence" / "data"
sys.path.insert(0, str(HERE))

import build_issue83_wave6_csvs as b  # noqa: E402
import issue83_verdict as v  # noqa: E402

PER_STEP = DATA / "issue83-wave6-per-step.csv"
SUMMARY = DATA / "issue83-wave6-summary.csv"
VS = DATA / "issue83-wave6-vs-dyn26.csv"
DYN26_PER_STEP = b.DYN26_PER_STEP
DYN26_SUMMARY = b.DYN26_SUMMARY

PER_STEP_HEADER = b.WAVE6_PER_STEP_HEADER
SUMMARY_HEADER = b.WAVE6_SUMMARY_HEADER
VS_HEADER = b.VS_DYN26_HEADER
SURFACE_COLUMNS = v.SURFACE_COLUMNS
UNMATCHED_REASONS = v.UNMATCHED_REASONS
ISSUE83_THRESHOLD = v.ISSUE83_THRESHOLD
ISSUE83_NEED = v.ISSUE83_NEED
STEP_METRICS = b.STEP_METRICS
STEP_INT_METRICS = b.STEP_INT_METRICS
VERDICT_VS_KEYS = b.VERDICT_VS_KEYS
UPPER_BOUND_KEYS = b.UPPER_BOUND_KEYS

PCT_TOL = 1e-6
FRACTION_TOL = 1e-6
NUM_TOL = 1e-6

BASE_INT_COLUMNS = tuple(
    column
    for column in v.PER_STEP_HEADER
    if column not in ("step_file", "pct_faces_strict", "pct_faces_halfcyl",
                      "part_failure_causes")
)
EXTRA_INT_COLUMNS = (
    "dyn26_faces_matched_strict",
    "dyn26_faces_matched_halfcyl",
    "dyn26_parts_exported",
    "dyn26_parts_failed",
)
EXTRA_SIGNED_COLUMNS = (
    "delta_faces_matched_strict",
    "delta_faces_matched_halfcyl",
    "delta_parts_exported",
    "delta_parts_failed",
)
EXTRA_FLOAT_COLUMNS = ("dyn26_pct_faces_halfcyl", "delta_pct_faces_halfcyl")


# ---------------------------------------------------------------------------
# Loading helpers
# ---------------------------------------------------------------------------


def load_rows(path: Path, header: list[str]) -> tuple[list[dict[str, str]],
                                                      list[str]]:
    """Parse one CSV at the exact header width; return rows and failures."""
    failures: list[str] = []
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        return [], [f"{path.name}: cannot read ({exc})"]
    table = list(csv.reader(io.StringIO(text)))
    if not table:
        return [], [f"{path.name}: empty"]
    if table[0] != header:
        missing = [name for name in header if name not in table[0]]
        extra = [name for name in table[0] if name not in header]
        return [], [f"{path.name}: header differs (missing={missing}, "
                    f"extra={extra})"]
    rows: list[dict[str, str]] = []
    for line_number, row in enumerate(table[1:], start=2):
        if len(row) != len(header):
            failures.append(f"{path.name}: row {line_number} has {len(row)} "
                            f"fields, header has {len(header)}")
            continue
        if any(field != field.strip() for field in row):
            failures.append(f"{path.name}: row {line_number} has a field with "
                            "stray whitespace")
            continue
        rows.append(dict(zip(header, row)))
    return rows, failures


def _int(row: dict, column: str, where: str, failures: list[str],
         signed: bool = False) -> int | None:
    try:
        value = int(row[column])
    except (KeyError, ValueError):
        failures.append(f"{where}: {column} is not an integer "
                        f"({row.get(column)!r})")
        return None
    if value < 0 and not signed:
        failures.append(f"{where}: {column} is negative ({value})")
        return None
    return value


def _float(row: dict, column: str, where: str,
           failures: list[str]) -> float | None:
    try:
        value = float(row[column])
    except (KeyError, ValueError):
        failures.append(f"{where}: {column} is not a number "
                        f"({row.get(column)!r})")
        return None
    if value != value or value in (float("inf"), float("-inf")):
        failures.append(f"{where}: {column} is not finite ({row[column]!r})")
        return None
    return value


def _close(got: float, expected: float, tol: float = PCT_TOL) -> bool:
    return abs(got - expected) <= tol * max(1.0, abs(expected))


def _num(row: dict[str, str], column: str) -> int | float:
    return float(row[column]) if column.startswith("pct_") else int(row[column])


# ---------------------------------------------------------------------------
# Per-step CSV
# ---------------------------------------------------------------------------


def check_per_step(rows: list[dict[str, str]], dyn26_rows: list[dict[str, str]],
                   failures: list[str]) -> list[dict[str, object]]:
    """Validate the STEP rows; return them normalised to numbers."""
    if not rows:
        failures.append("issue83-wave6-per-step.csv: no STEP rows")
        return []
    dyn26_by_step = {row["step_file"]: row for row in dyn26_rows}
    seen: set[str] = set()
    normalised: list[dict[str, object]] = []
    for row in rows:
        step = row.get("step_file", "")
        where = f"per-step[{step or '?'}]"
        if not step:
            failures.append(f"{where}: empty step_file")
            continue
        if step in seen:
            failures.append(f"{where}: duplicate step_file")
        seen.add(step)
        if step not in dyn26_by_step:
            failures.append(f"{where}: no dyn-26 row for this STEP")
            continue
        before = dyn26_by_step[step]
        nums: dict[str, object] = {"step_file": step}
        ok = True
        for column in BASE_INT_COLUMNS:
            value = _int(row, column, where, failures)
            if value is None:
                ok = False
            nums[column] = value
        for column in EXTRA_INT_COLUMNS:
            value = _int(row, column, where, failures)
            if value is None:
                ok = False
            nums[column] = value
        for column in EXTRA_SIGNED_COLUMNS:
            value = _int(row, column, where, failures, signed=True)
            if value is None:
                ok = False
            nums[column] = value
        for column in ("pct_faces_strict", "pct_faces_halfcyl",
                       *EXTRA_FLOAT_COLUMNS):
            value = _float(row, column, where, failures)
            if value is None:
                ok = False
            nums[column] = value
        if not ok:
            continue

        # -- base verdict contract (same as the dyn-26 checker) --
        total = nums["oracle_faces_total"]
        strict = nums["faces_matched_strict"]
        half = nums["faces_matched_halfcyl"]
        if not (strict <= half <= total):
            failures.append(f"{where}: need matched_strict <= matched_halfcyl "
                            f"<= oracle_faces_total, got {strict}/{half}/{total}")
        for name, matched in (("strict", strict), ("halfcyl", half)):
            pct = nums[f"pct_faces_{name}"]
            expected = 100.0 * matched / total if total else 0.0
            if not _close(pct, expected):
                failures.append(f"{where}: pct_faces_{name}={pct} but "
                                f"100*{matched}/{total}={expected:.9g}")
            if nums[f"issue83_step_{name}"] != int(pct > ISSUE83_THRESHOLD):
                failures.append(f"{where}: issue83_step_{name} flag disagrees "
                                f"with pct={pct} (threshold {ISSUE83_THRESHOLD})")
        if not (nums["solids_complete_strict"] <= nums["solids_complete_equiv"]
                <= nums["solids_paired"] <= nums["oracle_solids"]):
            failures.append(f"{where}: solid counters do not nest")
        if nums["parts_total"] != nums["parts_exported"] + nums["parts_failed"]:
            failures.append(f"{where}: parts_total != parts_exported + "
                            "parts_failed")
        try:
            causes = v.parse_cause_cell(row["part_failure_causes"])
        except ValueError as exc:
            failures.append(f"{where}: bad part_failure_causes ({exc})")
        else:
            if sum(causes.values()) != nums["parts_failed"]:
                failures.append(f"{where}: failure causes sum to "
                                f"{sum(causes.values())}, want parts_failed="
                                f"{nums['parts_failed']}")
        surfaces = sum(nums[column] for column in SURFACE_COLUMNS.values())
        if surfaces != total - half:
            failures.append(f"{where}: unmatched surface columns sum to "
                            f"{surfaces}, want oracle_faces_total - "
                            f"matched_halfcyl = {total - half}")

        # -- comparison columns against the committed dyn-26 row --
        for column in EXTRA_INT_COLUMNS:
            base = column[len("dyn26_"):]
            if nums[column] != int(before[base]):
                failures.append(f"{where}: {column}={nums[column]} but dyn-26 "
                                f"{base}={before[base]}")
        dyn_pct = float(before["pct_faces_halfcyl"])
        if not _close(nums["dyn26_pct_faces_halfcyl"], dyn_pct):
            failures.append(f"{where}: dyn26_pct_faces_halfcyl="
                            f"{nums['dyn26_pct_faces_halfcyl']} but dyn-26 "
                            f"{dyn_pct}")
        for delta_column, base in (
            ("delta_faces_matched_strict", "faces_matched_strict"),
            ("delta_faces_matched_halfcyl", "faces_matched_halfcyl"),
            ("delta_parts_exported", "parts_exported"),
            ("delta_parts_failed", "parts_failed"),
        ):
            expected = nums[base] - nums[f"dyn26_{base}"]
            if nums[delta_column] != expected:
                failures.append(f"{where}: {delta_column}="
                                f"{nums[delta_column]}, want {expected}")
        expected_pct = nums["pct_faces_halfcyl"] - dyn_pct
        if not _close(nums["delta_pct_faces_halfcyl"], expected_pct):
            failures.append(f"{where}: delta_pct_faces_halfcyl="
                            f"{nums['delta_pct_faces_halfcyl']}, want "
                            f"{expected_pct:.9g}")
        if row["movement"] != b.movement(int(nums["delta_faces_matched_halfcyl"])):
            failures.append(f"{where}: movement={row['movement']!r} does not "
                            "follow the half-cylinder delta")
        nums["part_failure_causes"] = row["part_failure_causes"]
        nums["movement"] = row["movement"]
        normalised.append(nums)
    return normalised


# ---------------------------------------------------------------------------
# Summary CSV
# ---------------------------------------------------------------------------


def _summary_map(rows: list[dict[str, str]],
                 failures: list[str]) -> dict[tuple[str, str], dict[str, str]]:
    out: dict[tuple[str, str], dict[str, str]] = {}
    for index, row in enumerate(rows, start=2):
        key = (row.get("section", ""), row.get("key", ""))
        if not key[0] or not key[1]:
            failures.append(f"summary row {index}: empty section/key")
            continue
        if key in out:
            failures.append(f"summary: duplicate key {key}")
        out[key] = row
    return out


def check_summary(rows: list[dict[str, str]], dyn26_rows: list[dict[str, str]],
                  per_step: list[dict[str, object]],
                  failures: list[str]) -> None:
    stored = _summary_map(rows, failures)
    before = {(row["section"], row["key"]): row for row in dyn26_rows}
    if not per_step:
        failures.append("summary: cannot check without STEP rows")
        return
    total_faces = sum(int(row["oracle_faces_total"]) for row in per_step)
    strict = sum(int(row["faces_matched_strict"]) for row in per_step)
    half = sum(int(row["faces_matched_halfcyl"]) for row in per_step)
    unmatched_total = total_faces - half
    over_strict = sum(int(row["issue83_step_strict"]) for row in per_step)
    over_half = sum(int(row["issue83_step_halfcyl"]) for row in per_step)

    for key, row in stored.items():
        try:
            if int(row["delta_count"]) != int(row["wave6_count"]) - int(
                    row["dyn26_count"]):
                failures.append(f"summary: {key} delta_count != wave6_count - "
                                "dyn26_count")
        except ValueError:
            failures.append(f"summary: {key} has a non-integer count")

    def count(section: str, key: str, expected: int) -> int | None:
        row = stored.get((section, key))
        if row is None:
            failures.append(f"summary: missing {section}/{key}")
            return None
        got = int(row["wave6_count"])
        if got != expected:
            failures.append(f"summary: {section}/{key} wave6_count={got}, "
                            f"want {expected}")
        return got

    def dyn26_count(section: str, key: str) -> None:
        row = stored.get((section, key))
        if row is None:
            return
        source = before.get((section, key))
        expected = int(source["count"]) if source else 0
        got = int(row["dyn26_count"])
        if got != expected:
            failures.append(f"summary: {section}/{key} dyn26_count={got}, "
                            f"want {expected}")
        expected_fraction = source["fraction"] if source else ""
        if row["dyn26_fraction"] != expected_fraction:
            failures.append(f"summary: {section}/{key} dyn26_fraction="
                            f"{row['dyn26_fraction']!r}, want "
                            f"{expected_fraction!r}")

    def fraction(section: str, key: str, denominator: int) -> None:
        row = stored.get((section, key))
        if row is None or not row["wave6_fraction"]:
            return
        got = float(row["wave6_fraction"])
        expected = int(row["wave6_count"]) / denominator if denominator else 0.0
        if not _close(got, expected, FRACTION_TOL):
            failures.append(f"summary: {section}/{key} wave6_fraction={got}, "
                            f"want {expected:.9g}")

    for key, expected in (
        ("steps_evaluated", len(per_step)),
        ("steps_over_50_strict", over_strict),
        ("steps_over_50_halfcyl", over_half),
        ("issue83_strict", int(over_strict >= ISSUE83_NEED)),
        ("issue83_halfcyl", int(over_half >= ISSUE83_NEED)),
    ):
        count("verdict", key, expected)
        dyn26_count("verdict", key)

    for key, expected in (
        ("oracle_total", total_faces),
        ("matched_strict", strict),
        ("matched_halfcyl", half),
        ("unmatched_total", unmatched_total),
    ):
        count("faces", key, expected)
        dyn26_count("faces", key)

    surface_seen: dict[str, int] = {}
    for entity, column in SURFACE_COLUMNS.items():
        expected = sum(int(row[column]) for row in per_step)
        got = count("unmatched_surface", entity, expected)
        if got is not None:
            surface_seen[entity] = got
            fraction("unmatched_surface", entity, total_faces)
        dyn26_count("unmatched_surface", entity)

    reason_seen: dict[str, int] = {}
    for reason in UNMATCHED_REASONS:
        row = stored.get(("unmatched_reason", reason))
        if row is None:
            failures.append(f"summary: missing unmatched_reason/{reason}")
            continue
        reason_seen[reason] = int(row["wave6_count"])
        fraction("unmatched_reason", reason, unmatched_total)
        dyn26_count("unmatched_reason", reason)
    if sum(reason_seen.values()) != unmatched_total:
        failures.append(f"summary: unmatched reasons sum to "
                        f"{sum(reason_seen.values())}, want {unmatched_total}")

    surface_reason: dict[str, int] = defaultdict(int)
    reason_by_pair: dict[str, int] = defaultdict(int)
    for entity in v.SURFACE_ORDER:
        for reason in UNMATCHED_REASONS:
            key = f"{entity}|{reason}"
            row = stored.get(("unmatched_surface_reason", key))
            if row is None:
                failures.append(f"summary: missing unmatched_surface_reason/"
                                f"{key}")
                continue
            got = int(row["wave6_count"])
            surface_reason[entity] += got
            reason_by_pair[reason] += got
            fraction("unmatched_surface_reason", key, unmatched_total)
            dyn26_count("unmatched_surface_reason", key)
    for entity, got in surface_reason.items():
        if entity in surface_seen and got != surface_seen[entity]:
            failures.append(f"summary: surface_reason rows for {entity} sum to "
                            f"{got}, want {surface_seen[entity]}")
    for reason, got in reason_by_pair.items():
        if reason in reason_seen and got != reason_seen[reason]:
            failures.append(f"summary: surface_reason rows for {reason} sum to "
                            f"{got}, want {reason_seen[reason]}")

    parts_total = sum(int(row["parts_total"]) for row in per_step)
    parts_exported = sum(int(row["parts_exported"]) for row in per_step)
    parts_failed = sum(int(row["parts_failed"]) for row in per_step)
    for key, expected in (("parts_total", parts_total),
                          ("parts_exported", parts_exported),
                          ("parts_failed", parts_failed)):
        count("part", key, expected)
        dyn26_count("part", key)

    failures_by_cause: Counter = Counter()
    for row in per_step:
        failures_by_cause.update(
            v.parse_cause_cell(str(row["part_failure_causes"])))
    stored_causes = {key for section, key in stored if section == "part_failure"}
    for cause in sorted(set(failures_by_cause) | stored_causes):
        count("part_failure", cause, failures_by_cause.get(cause, 0))
        dyn26_count("part_failure", cause)

    def over_50(extra: dict[str, int]) -> int:
        result = 0
        for row in per_step:
            total = int(row["oracle_faces_total"])
            matched = int(row["faces_matched_halfcyl"]) + extra.get(
                str(row["step_file"]), 0)
            if (100.0 * matched / total if total else 0.0) > ISSUE83_THRESHOLD:
                result += 1
        return result

    bspline = {str(row["step_file"]): int(row["unmatched_bspline"])
               for row in per_step}
    conic = {str(row["step_file"]): sum(int(row[column]) for column in (
        "unmatched_conical", "unmatched_spherical", "unmatched_toroidal"))
        for row in per_step}
    both = {step: bspline[step] + conic[step] for step in bspline}
    for key, expected in (
        ("unmatched_bspline_faces", sum(bspline.values())),
        ("unmatched_conic_faces", sum(conic.values())),
        ("steps_over_50_if_bspline_supported", over_50(bspline)),
        ("steps_over_50_if_conic_supported", over_50(conic)),
        ("steps_over_50_if_bspline_and_conic_supported", over_50(both)),
    ):
        count("upper_bound", key, expected)
        dyn26_count("upper_bound", key)


# ---------------------------------------------------------------------------
# vs-dyn26 CSV
# ---------------------------------------------------------------------------


def _expected_vs(
    per_step: list[dict[str, object]],
    dyn26_per_step: list[dict[str, str]],
    summary: dict[tuple[str, str], dict[str, str]],
    dyn26_summary: dict[tuple[str, str], dict[str, str]],
) -> dict[tuple[str, str, str], tuple[int | float, int | float]]:
    """The ``(scope, key, metric) -> (wave6, dyn26)`` the CSV must hold."""
    expected: dict[tuple[str, str, str], tuple[int | float, int | float]] = {}
    dyn26_by_step = {row["step_file"]: row for row in dyn26_per_step}
    for row in per_step:
        step = str(row["step_file"])
        for metric in STEP_METRICS:
            expected[("STEP", step, metric)] = (
                _num(row, metric), _num(dyn26_by_step[step], metric))

    for metric in STEP_METRICS:
        if metric in STEP_INT_METRICS:
            w = sum(int(row[metric]) for row in per_step)
            d = sum(int(row[metric]) for row in dyn26_per_step)
        else:
            w_faces = sum(int(row["oracle_faces_total"]) for row in per_step)
            d_faces = sum(int(row["oracle_faces_total"]) for row in dyn26_per_step)
            w = (100.0 * sum(int(row["faces_matched_halfcyl"])
                             for row in per_step) / w_faces if w_faces else 0.0)
            d = (100.0 * sum(int(row["faces_matched_halfcyl"])
                             for row in dyn26_per_step) / d_faces
                 if d_faces else 0.0)
        expected[("TOTAL", "all_steps", metric)] = (w, d)

    def summary_value(store: dict[tuple[str, str], dict[str, str]],
                      section: str, key: str, column: str) -> int:
        row = store.get((section, key))
        return int(row[column]) if row else 0

    for key in VERDICT_VS_KEYS:
        expected[("VERDICT", key, "count")] = (
            summary_value(summary, "verdict", key, "wave6_count"),
            summary_value(dyn26_summary, "verdict", key, "count"))

    for section, scope, keys in (
        ("part_failure", "PART_FAILURE", None),
        ("unmatched_reason", "UNMATCHED_REASON", list(UNMATCHED_REASONS)),
        ("unmatched_surface", "UNMATCHED_SURFACE", list(v.SURFACE_ORDER)),
        ("upper_bound", "UPPER_BOUND", list(UPPER_BOUND_KEYS)),
    ):
        if keys is None:
            keys = sorted({key for sect, key in summary if sect == section}
                          | {key for sect, key in dyn26_summary
                             if sect == section})
        for key in keys:
            expected[(scope, key, "count")] = (
                summary_value(summary, section, key, "wave6_count"),
                summary_value(dyn26_summary, section, key, "count"))
    return expected


def check_vs(rows: list[dict[str, str]], per_step: list[dict[str, object]],
             dyn26_per_step: list[dict[str, str]],
             summary: dict[tuple[str, str], dict[str, str]],
             dyn26_summary: dict[tuple[str, str], dict[str, str]],
             failures: list[str]) -> None:
    stored: dict[tuple[str, str, str], dict[str, str]] = {}
    for row in rows:
        key = (row["scope"], row["key"], row["metric"])
        if key in stored:
            failures.append(f"vs-dyn26: duplicate key {key}")
        stored[key] = row
    expected = _expected_vs(per_step, dyn26_per_step, summary, dyn26_summary)
    for key, (wave6, dyn26) in expected.items():
        row = stored.get(key)
        if row is None:
            failures.append(f"vs-dyn26{key}: missing row")
            continue
        for column, want in (("wave6", wave6), ("dyn26", dyn26),
                             ("delta", wave6 - dyn26)):
            try:
                got = float(row[column])
            except ValueError:
                failures.append(f"vs-dyn26{key}: {column} is not a number "
                                f"({row[column]!r})")
                continue
            if not _close(got, float(want), NUM_TOL):
                failures.append(f"vs-dyn26{key}: {column}={row[column]}, "
                                f"want {want}")
    for key in stored:
        if key not in expected:
            failures.append(f"vs-dyn26{key}: unexpected row")


# ---------------------------------------------------------------------------
# File-level entry points
# ---------------------------------------------------------------------------


def check_files(per_step_path: Path, summary_path: Path, vs_path: Path,
                dyn26_per_step_path: Path,
                dyn26_summary_path: Path) -> list[str]:
    failures: list[str] = []
    per_step_rows, per_step_failures = load_rows(per_step_path, PER_STEP_HEADER)
    failures.extend(per_step_failures)
    summary_rows, summary_failures = load_rows(summary_path, SUMMARY_HEADER)
    failures.extend(summary_failures)
    vs_rows, vs_failures = load_rows(vs_path, VS_HEADER)
    failures.extend(vs_failures)
    dyn26_step_rows, dyn26_step_failures = load_rows(
        dyn26_per_step_path, v.PER_STEP_HEADER)
    failures.extend(dyn26_step_failures)
    dyn26_sum_rows, dyn26_sum_failures = load_rows(
        dyn26_summary_path, v.SUMMARY_HEADER)
    failures.extend(dyn26_sum_failures)
    if dyn26_step_failures or dyn26_sum_failures:
        return failures
    per_step = check_per_step(per_step_rows, dyn26_step_rows, failures)
    if not summary_failures:
        check_summary(summary_rows, dyn26_sum_rows, per_step, failures)
    dyn26_summary = {(row["section"], row["key"]): row
                     for row in dyn26_sum_rows}
    summary = {(row["section"], row["key"]): row for row in summary_rows}
    if not vs_failures:
        check_vs(vs_rows, per_step, dyn26_step_rows, summary, dyn26_summary,
                 failures)
    return failures


def check_committed() -> list[str]:
    return check_files(PER_STEP, SUMMARY, VS, DYN26_PER_STEP, DYN26_SUMMARY)


# ---------------------------------------------------------------------------
# Selftest: valid fixture, then one corruption per defect class
# ---------------------------------------------------------------------------


def _write_fixture(directory: Path, wave6: tuple[list[dict], list],
                   dyn26: tuple[list[dict], list]) -> dict[str, Path]:
    directory.mkdir(parents=True, exist_ok=True)
    wave6_rows, wave6_unmatched = wave6
    dyn26_rows, dyn26_unmatched = dyn26
    paths = {
        "per_step": directory / "wave6-per-step.csv",
        "summary": directory / "wave6-summary.csv",
        "vs": directory / "wave6-vs.csv",
        "dyn26_per_step": directory / "dyn26-per-step.csv",
        "dyn26_summary": directory / "dyn26-summary.csv",
    }
    v.write_per_step_csv(paths["dyn26_per_step"], dyn26_rows)
    v.write_summary_csv(paths["dyn26_summary"],
                        v.build_summary(dyn26_rows, dyn26_unmatched))
    # The runtime CSVs are the wave-6 source.
    v.write_per_step_csv(directory / "runtime-per-step.csv", wave6_rows)
    v.write_summary_csv(directory / "runtime-summary.csv",
                        v.build_summary(wave6_rows, wave6_unmatched))
    b.build_from_runtime(
        directory / "runtime-per-step.csv",
        directory / "runtime-summary.csv",
        paths["dyn26_per_step"], paths["dyn26_summary"],
        paths["per_step"], paths["summary"], paths["vs"])
    return paths


def _check_paths(paths: dict[str, Path]) -> list[str]:
    return check_files(paths["per_step"], paths["summary"], paths["vs"],
                       paths["dyn26_per_step"], paths["dyn26_summary"])


def _expect_failure(name: str, paths: dict[str, Path],
                    failures: list[str], needle: str) -> None:
    found = _check_paths(paths)
    if not found:
        failures.append(f"selftest: corruption {name!r} was not caught")
    elif not any(needle in failure for failure in found):
        failures.append(f"selftest: corruption {name!r} caught without "
                        f"{needle!r} in {found}")


def _rewrite(path: Path, header: list[str], rows: list[dict]) -> None:
    b.write_csv(path, header, rows)


def run_selftest() -> list[str]:
    failures: list[str] = []
    wave6 = b._fixture([60] * 5 + [40] * 4)
    dyn26 = b._fixture([45] * 9, refusal="unfitted-faces")
    with tempfile.TemporaryDirectory(prefix="issue83-wave6-check-") as tmp:
        base = Path(tmp) / "valid"
        paths = _write_fixture(base, wave6, dyn26)
        found = _check_paths(paths)
        if found:
            failures.append(f"selftest: valid fixture rejected: {found}")

        def corrupt(name: str, filename: str, header: list[str],
                    mutate, needle: str) -> None:
            directory = Path(tmp) / name
            shutil.copytree(base, directory)
            target = directory / paths[filename].name
            rows = b.read_csv_rows(target)
            mutate(rows)
            _rewrite(target, header, rows)
            local = {key: directory / path.name for key, path in paths.items()}
            _expect_failure(name, local, failures, needle)

        def pct_drift(rows: list[dict]) -> None:
            rows[0]["pct_faces_halfcyl"] = str(
                float(rows[0]["pct_faces_halfcyl"]) + 1.0)

        def delta_drift(rows: list[dict]) -> None:
            rows[0]["delta_faces_matched_halfcyl"] = str(
                int(rows[0]["delta_faces_matched_halfcyl"]) + 1)

        def movement_drift(rows: list[dict]) -> None:
            rows[0]["movement"] = "unchanged"

        def dyn26_column_drift(rows: list[dict]) -> None:
            rows[0]["dyn26_faces_matched_halfcyl"] = str(
                int(rows[0]["dyn26_faces_matched_halfcyl"]) + 1)

        def unmatched_gap(rows: list[dict]) -> None:
            rows[2]["unmatched_plane"] = str(int(rows[2]["unmatched_plane"]) + 1)

        def parts_gap(rows: list[dict]) -> None:
            rows[1]["parts_total"] = str(int(rows[1]["parts_total"]) + 1)

        def cause_gap(rows: list[dict]) -> None:
            rows[3]["part_failure_causes"] += ";extra-cause:1"

        corrupt("pct", "per_step", PER_STEP_HEADER, pct_drift,
                "pct_faces_halfcyl")
        corrupt("delta", "per_step", PER_STEP_HEADER, delta_drift,
                "delta_faces_matched_halfcyl")
        corrupt("movement", "per_step", PER_STEP_HEADER, movement_drift,
                "movement=")
        corrupt("dyn26-column", "per_step", PER_STEP_HEADER,
                dyn26_column_drift, "dyn26_faces_matched_halfcyl")
        corrupt("unmatched", "per_step", PER_STEP_HEADER, unmatched_gap,
                "unmatched surface columns")
        corrupt("parts", "per_step", PER_STEP_HEADER, parts_gap, "parts_total")
        corrupt("causes", "per_step", PER_STEP_HEADER, cause_gap,
                "failure causes sum")

        def summary_count_drift(rows: list[dict]) -> None:
            for row in rows:
                if (row["section"], row["key"]) == ("verdict",
                                                   "steps_over_50_halfcyl"):
                    row["wave6_count"] = str(int(row["wave6_count"]) - 1)

        def summary_dyn26_drift(rows: list[dict]) -> None:
            for row in rows:
                if (row["section"], row["key"]) == ("faces", "matched_halfcyl"):
                    row["dyn26_count"] = str(int(row["dyn26_count"]) + 1)

        def summary_delta_drift(rows: list[dict]) -> None:
            rows[0]["delta_count"] = str(int(rows[0]["delta_count"]) + 1)

        corrupt("summary-count", "summary", SUMMARY_HEADER,
                summary_count_drift, "wave6_count")
        corrupt("summary-dyn26", "summary", SUMMARY_HEADER,
                summary_dyn26_drift, "dyn26_count")
        corrupt("summary-delta", "summary", SUMMARY_HEADER,
                summary_delta_drift, "delta_count")

        def vs_delta_drift(rows: list[dict]) -> None:
            rows[0]["delta"] = str(float(rows[0]["delta"]) + 1.0)

        def vs_drop_row(rows: list[dict]) -> None:
            rows.pop()

        corrupt("vs-delta", "vs", VS_HEADER, vs_delta_drift, "delta=")
        corrupt("vs-missing", "vs", VS_HEADER, vs_drop_row, "missing row")
    return failures


# ---------------------------------------------------------------------------
# --summary: print every table figure
# ---------------------------------------------------------------------------


def print_summary() -> int:
    per_step = b.read_csv_rows(PER_STEP)
    summary = b.read_csv_rows(SUMMARY)
    vs = b.read_csv_rows(VS)
    print("per-step (wave6 vs dyn-26)")
    print(f"{'STEP':<34}{'faces':>8}{'strict':>8}{'half':>8}{'pct':>9}"
          f"{'d26_half':>10}{'delta':>8}{'move':>11}"
          f"{'parts':>8}{'d26_parts':>11}")
    for row in per_step:
        print(f"{row['step_file']:<34}{row['oracle_faces_total']:>8}"
              f"{row['faces_matched_strict']:>8}"
              f"{row['faces_matched_halfcyl']:>8}"
              f"{float(row['pct_faces_halfcyl']):>9.4f}"
              f"{row['dyn26_faces_matched_halfcyl']:>10}"
              f"{row['delta_faces_matched_halfcyl']:>8}"
              f"{row['movement']:>11}"
              f"{row['parts_exported']:>4}/{row['parts_total']:<3}"
              f"{row['dyn26_parts_exported']:>11}")
    print()
    print("summary (section/key: wave6 vs dyn-26, delta)")
    for row in summary:
        print(f"{row['section'] + '/' + row['key']:<52}"
              f"{row['wave6_count']:>10}{row['dyn26_count']:>10}"
              f"{row['delta_count']:>8}")
    print()
    print("vs-dyn26 (scope/key/metric: wave6 vs dyn-26, delta)")
    for row in vs:
        print(f"{row['scope'] + '/' + row['key'] + '/' + row['metric']:<58}"
              f"{row['wave6']:>18}{row['dyn26']:>18}{row['delta']:>16}")
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="check_issue83_wave6_csvs",
        description="Arithmetic/taxonomy check for the dyn-51 Issue #83 "
                    "wave-6 comparison CSVs.")
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--summary", action="store_true")
    args = parser.parse_args(argv)
    if args.selftest:
        failures = run_selftest()
        if failures:
            for failure in failures:
                print(f"selftest FAIL: {failure}")
            return 1
        print("selftest ok: valid fixture accepted, every corruption caught")
        return 0
    found = check_committed()
    if found:
        for failure in found:
            print(f"FAIL: {failure}")
        return 1
    print("ok: issue83 wave-6 CSVs are internally consistent")
    if args.summary:
        print_summary()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
