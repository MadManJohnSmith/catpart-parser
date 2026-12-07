#!/usr/bin/env python3
"""CI-safe checker for the name-run value CSVs (dyn-44).

Validates the three committed evidence-data files without touching the
corpus:

- ``name-run-values-per-part.csv`` -- one wide row per dev part;
- ``name-run-values-candidates.csv`` -- one row per hypothesis (and the
  pooled width sweep);
- ``name-run-values-before-after.csv`` -- one row per dev part with the
  baseline and the measured (never adopted) candidate sites.

Invariants a claim in the note relies on:

- every row is a dev-split part of the manifest (no held-out sha16) and
  the per-part/before-after files cover the same parts;
- counters are non-negative integers and nest:
  ``hits + violates <= dimensional <= named <= sites``,
  ``control_hits <= control_dimensional <= control_tested``;
- ``baseline_has_params`` is exactly ``baseline_param_sites > 0`` and the
  non-camera sites never exceed the parameter sites;
- the candidate aggregates reproduce from the per-part rows (sum over the
  parts), row by row;
- the before/after file is honest about no adoption: ``adopted == 0``,
  ``after_* == before_*`` and ``candidate_hits`` is the sum of the three
  measured candidate families of the same part.

Run::

    .venv/bin/python scripts/triage/check_name_run_values_csvs.py
    .venv/bin/python scripts/triage/check_name_run_values_csvs.py --data-dir <path>
"""

from __future__ import annotations

import argparse
import csv
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA_DIR = os.path.join(ROOT, "docs", "evidence", "data")
MANIFEST = os.path.join(ROOT, "manifests", "corpus-manifest.csv")

PER_PART = "name-run-values-per-part.csv"
CANDIDATES = "name-run-values-candidates.csv"
BEFORE_AFTER = "name-run-values-before-after.csv"

PER_PART_COLUMNS = [
    "sha16",
    "path",
    "repo",
    "size",
    "detected_version",
    "tables",
    "table_entries",
    "framed_names",
    "vocab_run_hits",
    "baseline_param_sites",
    "baseline_non_camera_sites",
    "baseline_has_params",
    "ref_87_e6_sites",
    "ref_87_e6_named",
    "ref_87_e6_dimensional",
    "ref_87_e6_hits",
    "ref_87_e6_violates",
    "ref_d4_sites",
    "ref_d4_named",
    "ref_d4_dimensional",
    "ref_d4_hits",
    "ref_d4_violates",
    "ref_ea_sites",
    "ref_any_e6_window_tested",
    "ref_any_e6_window_hits",
    "fe_b35_sites",
    "fe_b35_named",
    "fe_b35_dimensional",
    "fe_b35_hits",
    "fe_b35_violates",
    "fe_b34_dimensional",
    "fe_b34_hits",
    "fe_b36_dimensional",
    "fe_b36_hits",
    "camera_sites",
    "camera_hits",
    "control_tested",
    "control_dimensional",
    "control_hits",
    "width_sweep_sites",
    "width_sweep_dimensional",
    "width_sweep_hits",
    "runtime_s",
]
CANDIDATE_COLUMNS = [
    "hypothesis",
    "width",
    "offset",
    "name_rule",
    "sites",
    "named",
    "dimensional",
    "hits",
    "violates",
    "no_bbox",
    "camera_sites",
    "camera_hits",
    "control_tested",
    "control_dimensional",
    "control_hits",
]
BEFORE_AFTER_COLUMNS = [
    "sha16",
    "before_param_sites",
    "before_non_camera_sites",
    "before_has_params",
    "fe_b35_sites",
    "fe_b35_hits",
    "ref_87_e6_sites",
    "ref_87_e6_hits",
    "ref_d4_sites",
    "ref_d4_hits",
    "candidate_hits",
    "after_param_sites",
    "after_has_params",
    "adopted",
]

#: hypothesis -> (per-part sites column, named, dimensional, hits, violates)
FAMILIES = {
    "ref-87-e6": (
        "ref_87_e6_sites",
        "ref_87_e6_named",
        "ref_87_e6_dimensional",
        "ref_87_e6_hits",
        "ref_87_e6_violates",
    ),
    "ref-d4-e8c00737-e6": (
        "ref_d4_sites",
        "ref_d4_named",
        "ref_d4_dimensional",
        "ref_d4_hits",
        "ref_d4_violates",
    ),
    "fe-id-e8c00737-e6": (
        "fe_b35_sites",
        "fe_b35_named",
        "fe_b35_dimensional",
        "fe_b35_hits",
        "fe_b35_violates",
    ),
}
#: hypotheses with a site counter only (a link or a loose window).
COUNTER_ONLY = {
    "ref-ea-u32-80": "ref_ea_sites",
}
#: the base-shift controls of the fe-id family: hypothesis -> per-part column.
BASE_CONTROLS = {
    "fe-id-e8c00737-e6-base34": "fe_b34_hits",
    "fe-id-e8c00737-e6-base36": "fe_b36_hits",
}
SWEEP = "width-sweep"
SWEEP_COLUMNS = ("width_sweep_sites", "width_sweep_dimensional", "width_sweep_hits")


def read_csv(path):
    with open(path, newline="") as fh:
        reader = csv.DictReader(fh)
        return list(reader), (reader.fieldnames or [])


def dev_sha16(manifest_path=MANIFEST):
    """The dev-split part sha16 set of the manifest (held-out never included)."""
    wanted = set()
    with open(manifest_path, newline="") as fh:
        for row in csv.DictReader(fh):
            if row["split"] == "dev" and row["kind"] == "part":
                wanted.add(row["sha256"][:16])
    return wanted


def _int(value, where, errors):
    try:
        number = int(value)
    except (TypeError, ValueError):
        errors.append(f"{where}: {value!r} is not an integer")
        return None
    if number < 0:
        errors.append(f"{where}: {number} is negative")
        return None
    return number


def _safe_int(value):
    """``int(value)`` or 0: a bad cell is already an error from :func:`_int`."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _nested(names, where, errors, values):
    """Check hits + violates <= dimensional <= named <= sites for one family."""
    sites, named, dimensional, hits, violates = (values.get(key) for key in names)
    if None in (sites, named, dimensional, hits, violates):
        return
    if not hits + violates <= dimensional <= named <= sites:
        errors.append(
            f"{where}: not nested (hits {hits} + violates {violates}, "
            f"dimensional {dimensional}, named {named}, sites {sites})"
        )


def check_name_run_values(data_dir=DATA_DIR, manifest_path=MANIFEST):
    """All errors of the three CSVs (an empty list is a pass)."""
    errors = []
    wanted = dev_sha16(manifest_path)
    part_path = os.path.join(data_dir, PER_PART)
    candidate_path = os.path.join(data_dir, CANDIDATES)
    before_path = os.path.join(data_dir, BEFORE_AFTER)
    for path in (part_path, candidate_path, before_path):
        if not os.path.exists(path):
            errors.append(f"{os.path.basename(path)}: missing")
    if errors:
        return errors

    parts, part_header = read_csv(part_path)
    candidates, candidate_header = read_csv(candidate_path)
    before_rows, before_header = read_csv(before_path)
    for name, header, expected in (
        (PER_PART, part_header, PER_PART_COLUMNS),
        (CANDIDATES, candidate_header, CANDIDATE_COLUMNS),
        (BEFORE_AFTER, before_header, BEFORE_AFTER_COLUMNS),
    ):
        if header != expected:
            errors.append(f"{name}: header {header} != {expected}")

    # per-part rows
    seen = {}
    for row in parts:
        sha = row["sha16"]
        if sha not in wanted:
            errors.append(f"{PER_PART}: {sha} is not a dev-split part of the manifest")
        if sha in seen:
            errors.append(f"{PER_PART}: duplicate {sha}")
        seen[sha] = row
        where = f"{PER_PART}: {sha}"
        counts = {}
        for column in PER_PART_COLUMNS:
            if column in ("sha16", "path", "repo", "detected_version", "runtime_s"):
                continue
            counts[column] = _int(row[column], f"{where} {column}", errors)
        params = counts.get("baseline_param_sites")
        non_camera = counts.get("baseline_non_camera_sites")
        has_params = counts.get("baseline_has_params")
        if None not in (params, non_camera, has_params):
            if has_params != int(params > 0):
                errors.append(
                    f"{where}: baseline_has_params != (baseline_param_sites > 0)"
                )
            if non_camera > params:
                errors.append(
                    f"{where}: non-camera sites {non_camera} > parameter sites {params}"
                )
        for hypothesis, names in FAMILIES.items():
            _nested(names, where, errors, counts)
        for hypothesis, column in BASE_CONTROLS.items():
            if (
                None not in (counts.get("fe_b35_sites"), counts.get(column))
                and counts[column] > counts["fe_b35_sites"]
            ):
                errors.append(f"{where}: {hypothesis} hits > fe_b35_sites")
        if None not in (
            counts.get("control_tested"),
            counts.get("control_dimensional"),
            counts.get("control_hits"),
        ):
            if (
                not counts["control_hits"]
                <= counts["control_dimensional"]
                <= counts["control_tested"]
            ):
                errors.append(f"{where}: control counters not nested")
        sweep = [counts.get(column) for column in SWEEP_COLUMNS]
        if None not in sweep and not sweep[2] <= sweep[1] <= sweep[0]:
            errors.append(f"{where}: width-sweep counters not nested")

    # candidate aggregates reproduce from the per-part rows
    expected = {}
    for hypothesis, names in FAMILIES.items():
        expected[hypothesis] = {
            key: sum(_safe_int(row[key]) for row in parts) for key in names
        }
    expected[SWEEP] = {
        key: sum(_safe_int(row[key]) for row in parts) for key in SWEEP_COLUMNS
    }
    rows_by_hypothesis = {}
    for row in candidates:
        hypothesis = row["hypothesis"]
        if hypothesis in rows_by_hypothesis:
            errors.append(f"{CANDIDATES}: duplicate hypothesis {hypothesis}")
        rows_by_hypothesis[hypothesis] = row
        where = f"{CANDIDATES}: {hypothesis}"
        values = {}
        for column in CANDIDATE_COLUMNS:
            if column in ("hypothesis", "width", "offset", "name_rule"):
                continue
            if row[column] != "":
                values[column] = _int(row[column], f"{where} {column}", errors)
        if hypothesis in FAMILIES:
            columns = FAMILIES[hypothesis]
            got = tuple(
                values.get(column)
                for column in ("sites", "named", "dimensional", "hits", "violates")
            )
            if None not in got:
                sites, named, dimensional, hits, violates = got
                if not hits + violates <= dimensional <= named <= sites:
                    errors.append(f"{where}: counters not nested")
            want = expected[hypothesis]
            for column, key in zip(
                ("sites", "named", "dimensional", "hits", "violates"), columns
            ):
                if values.get(column) != want[key]:
                    errors.append(
                        f"{where}: {column}={row[column]} != {want[key]} from the per-part rows"
                    )
        if hypothesis in BASE_CONTROLS:
            total = sum(_safe_int(row[BASE_CONTROLS[hypothesis]]) for row in parts)
            if values.get("hits") != total:
                errors.append(
                    f"{where}: hits={row['hits']} != {total} from the per-part rows"
                )
        if hypothesis in COUNTER_ONLY:
            total = sum(_safe_int(row[COUNTER_ONLY[hypothesis]]) for row in parts)
            if values.get("sites") != total:
                errors.append(
                    f"{where}: sites={row['sites']} != {total} from the per-part rows"
                )
        if hypothesis == SWEEP:
            for column, key in zip(("sites", "dimensional", "hits"), SWEEP_COLUMNS):
                if values.get(column) != expected[SWEEP][key]:
                    errors.append(
                        f"{where}: {column}={row[column]} != {expected[SWEEP][key]} from the per-part rows"
                    )
            if None not in (values.get("dimensional"), values.get("hits")):
                if values["hits"] > values["dimensional"]:
                    errors.append(f"{where}: hits > dimensional")
    for hypothesis in (
        *FAMILIES,
        *COUNTER_ONLY,
        *BASE_CONTROLS,
        SWEEP,
        "ref-any-e6-window",
    ):
        if hypothesis not in rows_by_hypothesis:
            errors.append(f"{CANDIDATES}: missing hypothesis {hypothesis}")

    # before/after honesty
    before_seen = {}
    for row in before_rows:
        sha = row["sha16"]
        if sha not in wanted:
            errors.append(
                f"{BEFORE_AFTER}: {sha} is not a dev-split part of the manifest"
            )
        if sha in before_seen:
            errors.append(f"{BEFORE_AFTER}: duplicate {sha}")
        before_seen[sha] = row
        where = f"{BEFORE_AFTER}: {sha}"
        values = {}
        for column in BEFORE_AFTER_COLUMNS:
            if column == "sha16":
                continue
            values[column] = _int(row[column], f"{where} {column}", errors)
        part = seen.get(sha)
        if part is None:
            errors.append(f"{where}: no per-part row")
            continue
        for column, source in (
            ("before_param_sites", "baseline_param_sites"),
            ("before_non_camera_sites", "baseline_non_camera_sites"),
            ("before_has_params", "baseline_has_params"),
            ("fe_b35_sites", "fe_b35_sites"),
            ("fe_b35_hits", "fe_b35_hits"),
            ("ref_87_e6_sites", "ref_87_e6_sites"),
            ("ref_87_e6_hits", "ref_87_e6_hits"),
            ("ref_d4_sites", "ref_d4_sites"),
            ("ref_d4_hits", "ref_d4_hits"),
        ):
            if values[column] != _safe_int(part[source]):
                errors.append(
                    f"{where}: {column}={row[column]} != per-part {part[source]}"
                )
        if None not in (
            values["before_param_sites"],
            values["after_param_sites"],
            values["before_has_params"],
            values["after_has_params"],
            values["adopted"],
            values["candidate_hits"],
            values["fe_b35_hits"],
            values["ref_87_e6_hits"],
            values["ref_d4_hits"],
        ):
            if values["adopted"] != 0:
                errors.append(f"{where}: adopted != 0 (no grammar was adopted)")
            if values["after_param_sites"] != values["before_param_sites"]:
                errors.append(f"{where}: after != before with no adoption")
            if values["after_has_params"] != values["before_has_params"]:
                errors.append(f"{where}: after_has_params != before_has_params")
            if values["before_has_params"] != int(values["before_param_sites"] > 0):
                errors.append(f"{where}: before_has_params != (before_param_sites > 0)")
            total = (
                values["fe_b35_hits"] + values["ref_87_e6_hits"] + values["ref_d4_hits"]
            )
            if values["candidate_hits"] != total:
                errors.append(f"{where}: candidate_hits != the three measured families")
    if set(seen) != set(before_seen):
        errors.append(f"{BEFORE_AFTER}: sha16 set differs from {PER_PART}")
    return errors


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data-dir", default=DATA_DIR)
    args = ap.parse_args(argv)
    errors = check_name_run_values(args.data_dir)
    if errors:
        for error in errors:
            print(f"name-run values CSV: FAIL {error}", file=sys.stderr)
        return 1
    print(
        "name-run values CSV: per-part, candidate aggregates and before/after consistent"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
