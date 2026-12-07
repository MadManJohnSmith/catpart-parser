#!/usr/bin/env python3
"""CI-safe checker for the dyn-33 constraint-targets evidence CSVs.

Validates the three ``constraint-targets-*.csv`` files committed under
``docs/evidence/data/`` (see ``scripts/triage/constraint_targets.py``):

- ``per-constraint.csv`` -- one row per constraint occurrence: types,
  operand ids, resolution verdicts, integer fields, unique (sha16, pool
  index), and only dev-split shas (the committed manifest is read; the
  held-out split is rejected);
- ``hypotheses.csv`` -- the hypothesis names are the declared set, every
  rate reproduces from its counts (``hits / tested``,
  ``control_hits / control_tested``), and ``hits <= tested``;
- ``offset-diagnosis.csv`` -- exactly one row per Offset constraint of the
  per-constraint file, the same placement-distance count, and a verdict /
  diagnosis from the declared vocabulary.

The checker is corpus-free (the manifest is the only input) and exits
non-zero with one line per violation.  ``tests/test_constraint_targets.py``
exercises every rule on synthetic rows.
"""

from __future__ import annotations

import argparse
import csv
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MANIFEST = os.path.join(ROOT, "manifests", "corpus-manifest.csv")
DATA_DIR = os.path.join(ROOT, "docs", "evidence", "data")

PER_CONSTRAINT = "constraint-targets-per-constraint.csv"
HYPOTHESES = "constraint-targets-hypotheses.csv"
OFFSET = "constraint-targets-offset-diagnosis.csv"

PER_CONSTRAINT_FIELDS = [
    "sha16", "path", "constraint_name", "constraint_type", "pool_index",
    "pool_items", "paths_before", "operand1_id", "operand1_doc",
    "operand1_shape", "operand1_lead", "operand2_id", "operand2_doc",
    "operand2_shape", "operand2_lead", "operands_same_doc", "record_refs",
    "geom_refs", "geom_names", "instance_refs", "instance_names", "e8_ids",
    "e9_ids", "ap_windows", "e6_value", "placement_distances",
    "distinct_translations", "distinct_rotations", "resolution",
]
HYPOTHESIS_FIELDS = [
    "hypothesis", "tested", "hits", "control_tested", "control_hits",
    "control_kind", "rate", "control_rate", "label",
]
OFFSET_FIELDS = [
    "sha16", "path", "offset_name", "pool_index", "record_refs",
    "paths_before", "operand1_doc", "operand1_shape", "operand2_doc",
    "operand2_shape", "e6_value", "n_placement_distances", "nearest_distance",
    "rel_error", "verdict", "diagnosis",
]

RESOLUTIONS = {"instance-pair", "geometry-only", "none"}
VERDICTS = {
    "e6-matches-distance",
    "f64-matches-distance",
    "no-match",
    "no-distance-signal",
    "no-numeric-payload",
}
DIAGNOSES = {
    "value-confirmed",
    "value-not-a-distance",
    "identity-placements",
    "operand-unresolved",
    "no-numeric-payload",
}
LABELS = {"confirmed", "candidate", "negative"}

#: The declared hypothesis set of the probe.
HYPOTHESIS_NAMES = {
    "operand-paths-precede-constraint",
    "constraint-record-references-geometry-element",
    "constraint-record-references-two-instances",
    "geometry-element-refs-near-constraint-refs",
    "e8-e9-u16-is-pool-index",
    "e8-e9-u16-is-instance-name-index",
    "geometry-path-names-instance",
    "ap-window-lies-inside-mz-id",
    "operand-paths-share-document",
}

ID_RE_CHARS = set("ABCDEFGHIJKLMNOP")


def is_sha16(value):
    return (
        len(value) == 16
        and all(ch in "0123456789abcdef" for ch in value)
    )


def is_int(value, minimum=0):
    try:
        return int(value) >= minimum
    except (TypeError, ValueError):
        return False


def dev_shas(manifest=MANIFEST):
    """The dev-split shas of the corpus manifest (held-out is never accepted)."""
    out = set()
    with open(manifest, newline="") as fh:
        for row in csv.DictReader(fh):
            if row["split"] == "dev":
                out.add(row["sha256"][:16])
    return out


def check_header(errors, name, fields, expected):
    if fields != expected:
        errors.append(f"{name}: header mismatch (got {fields})")


def check_per_constraint(rows, sha_set):
    errors = []
    seen = set()
    for number, row in enumerate(rows, 2):
        where = f"{PER_CONSTRAINT}:{number}"
        sha = row.get("sha16", "")
        if not is_sha16(sha):
            errors.append(f"{where}: sha16 not 16 lowercase hex: {sha!r}")
        elif sha not in sha_set:
            errors.append(f"{where}: sha16 {sha} is not a dev-split manifest row")
        if not row.get("constraint_name"):
            errors.append(f"{where}: empty constraint_name")
        if not row.get("constraint_type"):
            errors.append(f"{where}: empty constraint_type")
        for field in (
            "pool_index", "pool_items", "paths_before", "record_refs",
            "geom_refs", "instance_refs", "ap_windows", "placement_distances",
            "distinct_translations", "distinct_rotations",
        ):
            if not is_int(row.get(field)):
                errors.append(f"{where}: {field} is not a non-negative integer")
        if is_int(row.get("paths_before")) and int(row["paths_before"]) > 2:
            errors.append(f"{where}: paths_before exceeds the measured cap of 2")
        if is_int(row.get("pool_items")) and int(row.get("pool_items")) == 0:
            errors.append(f"{where}: pool_items is zero")
        same = row.get("operands_same_doc", "")
        if same not in ("", "yes", "no"):
            errors.append(f"{where}: operands_same_doc must be yes/no/empty")
        doc1 = row.get("operand1_doc", "")
        doc2 = row.get("operand2_doc", "")
        if same == "yes" and not (doc1 and doc2 and doc1 == doc2):
            errors.append(f"{where}: operands_same_doc=yes but documents differ")
        if same == "no" and not (doc1 and doc2 and doc1 != doc2):
            errors.append(f"{where}: operands_same_doc=no but documents agree")
        if same == "" and doc1 and doc2:
            errors.append(f"{where}: both operand documents present without a verdict")
        if same and not (doc1 and doc2):
            errors.append(f"{where}: verdict without two operand documents")
        if is_int(row.get("paths_before")):
            paths = int(row["paths_before"])
            if paths >= 1 and not row.get("operand1_id"):
                errors.append(f"{where}: paths_before>=1 but operand1_id is empty")
            if paths >= 2 and not row.get("operand2_id"):
                errors.append(f"{where}: paths_before>=2 but operand2_id is empty")
        for field in ("operand1_id", "operand2_id"):
            value = row.get(field, "")
            if value and not is_int(value):
                errors.append(f"{where}: {field} is not a pool index")
        for field in ("e8_ids", "e9_ids"):
            for token in filter(None, row.get(field, "").split(",")):
                if not (token.startswith("0x") and len(token) == 6):
                    errors.append(f"{where}: {field} token malformed: {token!r}")
        if row.get("resolution") not in RESOLUTIONS:
            errors.append(f"{where}: resolution {row.get('resolution')!r} not declared")
        key = (sha, row.get("pool_index"))
        if key in seen:
            errors.append(f"{where}: duplicate (sha16, pool_index) {key}")
        seen.add(key)
    return errors


def check_hypotheses(rows):
    errors = []
    seen = set()
    for number, row in enumerate(rows, 2):
        where = f"{HYPOTHESES}:{number}"
        name = row.get("hypothesis", "")
        if name not in HYPOTHESIS_NAMES:
            errors.append(f"{where}: undeclared hypothesis {name!r}")
        if name in seen:
            errors.append(f"{where}: duplicate hypothesis {name!r}")
        seen.add(name)
        if row.get("label") not in LABELS:
            errors.append(f"{where}: label {row.get('label')!r} not declared")
        for field in ("tested", "hits", "control_tested", "control_hits"):
            if not is_int(row.get(field)):
                errors.append(f"{where}: {field} is not a non-negative integer")
        if all(is_int(row.get(f)) for f in ("tested", "hits")):
            tested, hits = int(row["tested"]), int(row["hits"])
            if hits > tested:
                errors.append(f"{where}: hits {hits} exceed tested {tested}")
            expected = f"{hits / tested:.6f}" if tested else ""
            if row.get("rate", "") != expected:
                errors.append(
                    f"{where}: rate {row.get('rate')!r} != hits/tested {expected!r}"
                )
        if all(is_int(row.get(f)) for f in ("control_tested", "control_hits")):
            tested = int(row["control_tested"])
            hits = int(row["control_hits"])
            if hits > tested:
                errors.append(f"{where}: control hits exceed control tested")
            expected = f"{hits / tested:.6f}" if tested else ""
            if row.get("control_rate", "") != expected:
                errors.append(
                    f"{where}: control_rate {row.get('control_rate')!r} != "
                    f"control_hits/control_tested {expected!r}"
                )
    missing = HYPOTHESIS_NAMES - seen
    if missing:
        errors.append(f"{HYPOTHESES}: missing hypotheses {sorted(missing)}")
    return errors


def check_offset(rows, per_constraint):
    errors = []
    offset_keys = {
        (row["sha16"], row["pool_index"]): row
        for row in per_constraint
        if row.get("constraint_type") == "offset"
    }
    seen = set()
    for number, row in enumerate(rows, 2):
        where = f"{OFFSET}:{number}"
        key = (row.get("sha16"), row.get("pool_index"))
        if key in seen:
            errors.append(f"{where}: duplicate offset row {key}")
        seen.add(key)
        if key not in offset_keys:
            errors.append(f"{where}: no Offset row in per-constraint for {key}")
            continue
        source = offset_keys[key]
        if row.get("n_placement_distances") != source.get("placement_distances"):
            errors.append(
                f"{where}: placement-distance count differs from per-constraint"
            )
        if row.get("verdict") not in VERDICTS:
            errors.append(f"{where}: verdict {row.get('verdict')!r} not declared")
        if row.get("diagnosis") not in DIAGNOSES:
            errors.append(f"{where}: diagnosis {row.get('diagnosis')!r} not declared")
        if row.get("verdict") in ("e6-matches-distance", "f64-matches-distance") and not row.get(
            "nearest_distance"
        ):
            errors.append(f"{where}: matching verdict without nearest_distance")
        if row.get("verdict") == "no-match" and not row.get("e6_value"):
            errors.append(f"{where}: no-match verdict without an e6 value")
    missing = set(offset_keys) - seen
    if missing:
        errors.append(f"{OFFSET}: missing Offset rows {sorted(missing)}")
    return errors


def read_csv(path):
    with open(path, newline="") as fh:
        reader = csv.DictReader(fh)
        return reader.fieldnames or [], list(reader)


def check_dir(data_dir=DATA_DIR, manifest=MANIFEST):
    errors = []
    sha_set = dev_shas(manifest)

    fields, rows = read_csv(os.path.join(data_dir, PER_CONSTRAINT))
    check_header(errors, PER_CONSTRAINT, fields, PER_CONSTRAINT_FIELDS)
    errors.extend(check_per_constraint(rows, sha_set))

    fields, hypotheses = read_csv(os.path.join(data_dir, HYPOTHESES))
    check_header(errors, HYPOTHESES, fields, HYPOTHESIS_FIELDS)
    errors.extend(check_hypotheses(hypotheses))

    fields, offsets = read_csv(os.path.join(data_dir, OFFSET))
    check_header(errors, OFFSET, fields, OFFSET_FIELDS)
    errors.extend(check_offset(offsets, rows))
    return errors


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data-dir", default=DATA_DIR)
    args = ap.parse_args(argv)
    errors = check_dir(args.data_dir)
    if errors:
        for error in errors:
            print(f"FAIL {error}", file=sys.stderr)
        return 1
    print("constraint-targets CSVs: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
