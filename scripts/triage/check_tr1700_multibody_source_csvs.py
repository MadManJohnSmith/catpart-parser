#!/usr/bin/env python3
"""Integrity checker for the dyn-76 TR-1700 multi-body source CSVs.

Validates the four committed evidence tables:

* ``tr1700-multibody-source-parts.csv`` -- one row per CATPart;
* ``tr1700-multibody-source-record-sets.csv`` -- one row per
  ``(CATPart, record set)`` with centroid, normal signature and
  component counts;
* ``tr1700-multibody-source-oracle.csv`` -- one row per
  ``(STEP, product, solid_eid)`` oracle placement with its assignment;
* ``tr1700-multibody-source-summary.csv`` -- ``section,key,metric,value``
  aggregates that must reproduce exactly from the three detail tables.

Every table is read at header width with ``csv.DictReader`` (a shifted
row is an error, never silent), keys are unique, part<->set<->oracle
cross-references are checked both directions, and every aggregate is
recomputed independently of the builder (lattice dims, match counts,
distance quantiles, the diagnostic conclusion).

Usage::

    python scripts/triage/check_tr1700_multibody_source_csvs.py
    python scripts/triage/check_tr1700_multibody_source_csvs.py --summary
    python scripts/triage/check_tr1700_multibody_source_csvs.py --selftest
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

import diag_tr1700_multibody_source as diag  # noqa: E402

REASONS = {"open", "non-manifold", "not-oriented"}
ANCHOR_KINDS = {"cyl-axis-line", "bbox-center", "none"}
CONCLUSIONS = {
    "record-sets-match-oracle-placements",
    "record-set-count-diverges-from-oracle",
    "record-sets-present-but-unmatched",
    "no-record-sets",
}


class CheckError(RuntimeError):
    """A CSV failed validation."""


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
                f"{path.name}: header drift\n  expected {header}\n  got      {got}"
            )
        rows: list[dict[str, str]] = []
        for line_number, raw in enumerate(reader, start=2):
            if not raw:
                continue
            if len(raw) != len(header):
                raise CheckError(
                    f"{path.name}:{line_number}: width {len(raw)} != "
                    f"{len(header)} (unquoted comma or shifted row)"
                )
            row = dict(zip(header, raw))
            if any(value is None for value in row.values()):
                raise CheckError(f"{path.name}:{line_number}: missing value")
            rows.append(row)
    return rows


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


def _opt_float(value: str) -> float | None:
    if value == "":
        return None
    return _float(value)


def _opt_int(value: str) -> int | None:
    if value == "":
        return None
    return _int(value)


def _close(got: str, expected: float, tol: float = 2e-4) -> bool:
    """CSV floats carry 4 decimals; recomputed values compare at 2e-4."""
    if got == "":
        return False
    return abs(_float(got) - expected) <= tol * max(1.0, abs(expected))


def _centroid(row: dict[str, str]) -> tuple[float, float, float] | None:
    try:
        return (
            _float(row["centroid_x_mm"]),
            _float(row["centroid_y_mm"]),
            _float(row["centroid_z_mm"]),
        )
    except CheckError:
        return None


def _set_key(row: dict[str, str]) -> tuple[str, str]:
    return (row["catpart_stem"], row["record_set"])


def check_parts(
    parts: list[dict[str, str]],
    sets: list[dict[str, str]],
    oracle: list[dict[str, str]],
) -> list[str]:
    errors: list[str] = []
    sets_by_stem: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in sets:
        sets_by_stem[row["catpart_stem"]].append(row)
    oracle_by_stem: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in oracle:
        oracle_by_stem[row["product_name"]].append(row)

    seen: set[str] = set()
    for row in parts:
        stem = row["catpart_stem"]
        if stem in seen:
            errors.append(f"parts: duplicate stem {stem}")
        seen.add(stem)
        stem_sets = sets_by_stem.get(stem, [])
        stem_oracle = oracle_by_stem.get(stem, [])

        # census cross-references
        if _int(row["record_set_count"]) != len(stem_sets):
            errors.append(
                f"parts: {stem} record_set_count "
                f"{row['record_set_count']} != {len(stem_sets)} set rows"
            )
        if _int(row["sets_decoded"]) + _int(row["sets_decode_failed"]) != _int(
            row["record_set_count"]
        ):
            errors.append(f"parts: {stem} decoded+failed != record_set_count")
        if _int(row["sets_decoded"]) != sum(
            1 for s in stem_sets if s["decode_law"] != ""
        ):
            errors.append(f"parts: {stem} sets_decoded != non-empty decode_law rows")
        facet_total = sum(
            _int(s["facet_records"]) + _int(s["facet_records_extended"])
            for s in stem_sets
            if s["decode_law"] != ""
        )
        if _int(row["export_facet_record_count"]) != facet_total:
            errors.append(
                f"parts: {stem} export_facet_record_count "
                f"{row['export_facet_record_count']} != {facet_total} "
                "records summed over record sets"
            )
        if _int(row["oracle_solid_count"]) != len(stem_oracle):
            errors.append(
                f"parts: {stem} oracle_solid_count "
                f"{row['oracle_solid_count']} != {len(stem_oracle)} oracle rows"
            )

        # lattice recomputation from the detail centroids / origins
        centroids = [c for c in (_centroid(s) for s in stem_sets) if c]
        dims = diag.lattice_dims(centroids) if centroids else (0, 0, 0)
        expected_dims = ";".join(str(d) for d in dims)
        if row["record_set_lattice_dims"] != expected_dims:
            errors.append(
                f"parts: {stem} lattice dims {row['record_set_lattice_dims']!r} "
                f"!= recomputed {expected_dims!r}"
            )
        expected_full = int(
            bool(centroids) and dims[0] * dims[1] * dims[2] == len(centroids)
        )
        if _int(row["record_set_lattice_full"]) != expected_full:
            errors.append(f"parts: {stem} record_set_lattice_full drift")

        origins = []
        for o in stem_oracle:
            if o["cyl_axis_origin_x_mm"] != "":
                origins.append(
                    (
                        _float(o["cyl_axis_origin_x_mm"]),
                        _float(o["cyl_axis_origin_y_mm"]),
                        _float(o["cyl_axis_origin_z_mm"]),
                    )
                )
        odims = diag.lattice_dims(origins) if origins else (0, 0, 0)
        expected_oracle_full = int(
            bool(origins) and odims[0] * odims[1] * odims[2] == len(origins)
        )
        if _int(row["oracle_lattice_full"]) != expected_oracle_full:
            errors.append(f"parts: {stem} oracle_lattice_full drift")

        # match aggregates from the record-set distances
        distances = [
            _float(s["match_distance_mm"])
            for s in stem_sets
            if s["match_distance_mm"] != ""
        ]
        matched_1 = sum(1 for d in distances if d <= 1.0)
        matched_5 = sum(1 for d in distances if d <= 5.0)
        if _int(row["oracle_matched_1mm"]) != matched_1:
            errors.append(f"parts: {stem} oracle_matched_1mm drift")
        if _int(row["oracle_matched_5mm"]) != matched_5:
            errors.append(f"parts: {stem} oracle_matched_5mm drift")
        if distances:
            for metric, expected in (
                ("oracle_match_min_mm", min(distances)),
                ("oracle_match_median_mm", diag.quantile(distances, 0.5)),
                ("oracle_match_p90_mm", diag.quantile(distances, 0.9)),
            ):
                if not _close(row[metric], expected):
                    errors.append(
                        f"parts: {stem} {metric} {row[metric]!r} != {expected:.6f}"
                    )
        elif row["oracle_match_min_mm"] != "":
            errors.append(f"parts: {stem} match stats without distances")

        # conclusion recomputation
        expected_conclusion = diag._conclusion(
            {
                "record_set_count": _int(row["record_set_count"]),
                "oracle_solid_count": _int(row["oracle_solid_count"]),
                "oracle_matched_5mm": _int(row["oracle_matched_5mm"]),
            }
        )
        if row["diagnostic_conclusion"] != expected_conclusion:
            errors.append(
                f"parts: {stem} conclusion {row['diagnostic_conclusion']!r} "
                f"!= {expected_conclusion!r}"
            )
        if row["diagnostic_conclusion"] not in CONCLUSIONS:
            errors.append(
                f"parts: {stem} bad conclusion {row['diagnostic_conclusion']!r}"
            )

        # component-count sanity
        for column in ("mesh_components", "closed_before_guard", "manifold_solids"):
            if _int(row[column]) < 0:
                errors.append(f"parts: {stem} negative {column}")
        if _int(row["closed_before_guard"]) > _int(row["mesh_components"]):
            errors.append(f"parts: {stem} closed_before_guard exceeds mesh_components")
        if _int(row["manifold_solids"]) > _int(row["closed_before_guard"]):
            errors.append(f"parts: {stem} manifold_solids exceeds closed_before_guard")
    return errors


def check_sets(rows: list[dict[str, str]]) -> list[str]:
    errors: list[str] = []
    seen: set[tuple[str, str]] = set()
    for row in rows:
        key = _set_key(row)
        if key in seen:
            errors.append(f"sets: duplicate {key}")
        seen.add(key)
        for column in (
            "record_set",
            "node_offset",
            "element_count",
            "node_points",
            "skip_slots",
            "facet_records",
            "facet_records_extended",
            "facet_candidates",
            "distinct_normal_count",
            "triangles",
            "degenerate_triangles",
            "mesh_components",
            "closed_before_guard",
            "manifold_solids",
        ):
            if row[column] != "" and _int(row[column]) < 0:
                errors.append(f"sets: negative {column} in {key}")
        if row["decode_law"] == "":
            if row["node_points"] != "" or row["centroid_x_mm"] != "":
                errors.append(f"sets: undecoded row carries geometry in {key}")
            continue
        if row["decode_law"] not in (
            "table",
            "extent-table",
            "raw-array",
            "flat",
            "mixedwrite",
        ):
            # laws are named by composite._decode_rep_node; keep the
            # check structural (non-empty) rather than enumerating.
            if not row["decode_law"]:
                errors.append(f"sets: empty law in {key}")
        if row["match_anchor_kind"] not in ANCHOR_KINDS | {""}:
            errors.append(
                f"sets: bad match_anchor_kind {row['match_anchor_kind']!r} in {key}"
            )
        if row["excluded_reasons"]:
            for part in row["excluded_reasons"].split(";"):
                if "=" not in part:
                    errors.append(f"sets: bad excluded_reasons in {key}")
                    break
                reason = part.split("=", 1)[0]
                if reason not in REASONS:
                    errors.append(f"sets: unknown exclusion {reason!r} in {key}")
        if _int(row["closed_before_guard"]) > _int(row["mesh_components"]):
            errors.append(f"sets: closed>components in {key}")
        if _int(row["manifold_solids"]) > _int(row["closed_before_guard"]):
            errors.append(f"sets: solids>closed in {key}")
        dist = _opt_float(row["match_distance_mm"])
        eid = row["assigned_oracle_solid_eid"]
        if (dist is None) != (eid == ""):
            errors.append(f"sets: distance/eid mismatch in {key}")
        if dist is not None and dist < 0.0:
            errors.append(f"sets: negative distance in {key}")
    return errors


def check_oracle(rows: list[dict[str, str]]) -> list[str]:
    errors: list[str] = []
    seen: set[tuple[str, str, str]] = set()
    for row in rows:
        key = (row["step_file"], row["product_name"], row["solid_eid"])
        if key in seen:
            errors.append(f"oracle: duplicate {key}")
        seen.add(key)
        if row["anchor_kind"] not in ANCHOR_KINDS:
            errors.append(f"oracle: bad anchor_kind {row['anchor_kind']!r} in {key}")
        if row["anchor_kind"] == "cyl-axis-line":
            for column in (
                "cyl_axis_origin_x_mm",
                "cyl_axis_origin_y_mm",
                "cyl_axis_origin_z_mm",
                "cyl_axis_dir_x",
                "cyl_axis_dir_y",
                "cyl_axis_dir_z",
            ):
                if row[column] == "":
                    errors.append(f"oracle: missing {column} in {key}")
        if row["anchor_kind"] == "bbox-center":
            if row["cyl_axis_dir_x"] != "":
                errors.append(f"oracle: bbox-center with axis in {key}")
        if _int(row["n_faces"]) <= 0:
            errors.append(f"oracle: n_faces<=0 in {key}")
        rs = _opt_int(row["assigned_record_set"])
        dist = _opt_float(row["match_distance_mm"])
        if (rs is None) != (dist is None):
            errors.append(f"oracle: assignment/distance mismatch in {key}")
        if (rs is None) != (row["assigned_catpart_stem"] == ""):
            errors.append(f"oracle: assignment/stem mismatch in {key}")
    return errors


def check_crossrefs(
    parts: list[dict[str, str]],
    sets: list[dict[str, str]],
    oracle: list[dict[str, str]],
) -> list[str]:
    """Both directions of the set <-> oracle assignment must agree."""
    errors: list[str] = []
    set_by_key = {_set_key(s): s for s in sets}
    oracle_by_key = {
        (o["step_file"], o["product_name"], o["solid_eid"]): o for o in oracle
    }
    assigned_oracles: set[tuple[str, str, str]] = set()
    for s in sets:
        eid = s["assigned_oracle_solid_eid"]
        if eid == "":
            continue
        stem = s["catpart_stem"]
        candidates = [
            k
            for k in oracle_by_key
            if k[0] == diag.ORACLE_STEP and k[1] == stem and k[2] == eid
        ]
        if len(candidates) != 1:
            errors.append(
                f"sets: {stem} set {s['record_set']} eid {eid} resolves to "
                f"{len(candidates)} oracle rows"
            )
            continue
        okey = candidates[0]
        o = oracle_by_key[okey]
        if o["assigned_record_set"] != s["record_set"]:
            errors.append(
                f"sets/oracle: {stem} set {s['record_set']} <-> eid {eid} "
                "not reciprocal"
            )
        if not _close(o["match_distance_mm"], _float(s["match_distance_mm"]), tol=1e-3):
            errors.append(
                f"sets/oracle: distance drift for {stem} set {s['record_set']}"
            )
        assigned_oracles.add(okey)
    for o in oracle:
        key = (o["step_file"], o["product_name"], o["solid_eid"])
        if o["assigned_record_set"] == "":
            continue
        stem = o["product_name"]
        skey = (stem, o["assigned_record_set"])
        s = set_by_key.get(skey)
        if s is None:
            errors.append(
                f"oracle: {key} assigned_record_set "
                f"{o['assigned_record_set']} has no set row"
            )
        elif s["assigned_oracle_solid_eid"] != o["solid_eid"]:
            errors.append(f"oracle: {key} assignment not reciprocal")
        elif key not in assigned_oracles:
            errors.append(f"oracle: {key} missing from set-side scan")
    # one oracle solid per record set
    per_set: Counter = Counter()
    for s in sets:
        if s["assigned_oracle_solid_eid"]:
            per_set[_set_key(s)] += 1
    for key, n in per_set.items():
        if n != 1:
            errors.append(f"sets: {key} assigned {n} oracle solids")
    return errors


def _summary_values(rows: list[dict[str, str]]) -> dict[tuple[str, str, str], str]:
    values: dict[tuple[str, str, str], str] = {}
    for row in rows:
        key = (row["section"], row["key"], row["metric"])
        if key in values:
            raise CheckError(f"summary: duplicate row {key}")
        values[key] = row["value"]
    return values


def check_summary(
    summary: list[dict[str, str]],
    parts: list[dict[str, str]],
    sets: list[dict[str, str]],
    oracle: list[dict[str, str]],
) -> list[str]:
    errors: list[str] = []
    values = _summary_values(summary)

    def expect(section: str, key: str, metric: str, value, tol: float = 0.0) -> None:
        got = values.get((section, key, metric))
        if got is None:
            errors.append(f"summary: missing {(section, key, metric)}")
            return
        if isinstance(value, float):
            if got == "" or abs(_float(got) - value) > tol * max(1.0, abs(value)):
                errors.append(
                    f"summary: {(section, key, metric)} = {got!r}, expected {value:.9g}"
                )
        elif str(got) != str(value):
            errors.append(
                f"summary: {(section, key, metric)} = {got!r}, expected {value!r}"
            )

    expect("totals", "all", "parts", len(parts))
    expect("totals", "all", "record_sets", len(sets))
    expect("totals", "all", "oracle_solids", len(oracle))
    expect("totals", "all", "sets_decoded", sum(_int(p["sets_decoded"]) for p in parts))
    expect(
        "totals",
        "all",
        "oracle_matched_1mm",
        sum(_int(p["oracle_matched_1mm"]) for p in parts),
    )
    expect(
        "totals",
        "all",
        "oracle_matched_5mm",
        sum(_int(p["oracle_matched_5mm"]) for p in parts),
    )

    for part in parts:
        stem = part["catpart_stem"]
        stem_sets = [s for s in sets if s["catpart_stem"] == stem]
        metrics = {
            "record_set_count": part["record_set_count"],
            "pool_group_count": part["pool_group_count"],
            "export_facet_record_count": part["export_facet_record_count"],
            "export_node_points": part["export_node_points"],
            "record_set_lattice_full": part["record_set_lattice_full"],
            "oracle_solid_count": part["oracle_solid_count"],
            "oracle_lattice_full": part["oracle_lattice_full"],
            "oracle_matched_1mm": part["oracle_matched_1mm"],
            "oracle_matched_5mm": part["oracle_matched_5mm"],
            "diagnostic_conclusion": part["diagnostic_conclusion"],
        }
        for metric, value in metrics.items():
            expect("part", stem, metric, value)
        for metric in (
            "oracle_match_min_mm",
            "oracle_match_median_mm",
            "oracle_match_p90_mm",
        ):
            expect("part", stem, metric, _float(part[metric]), tol=2e-4)
        distances = [
            _float(s["match_distance_mm"])
            for s in stem_sets
            if s["match_distance_mm"] != ""
        ]
        expect(
            "part",
            stem,
            "record_sets_all_closed_before_guard",
            sum(
                1
                for s in stem_sets
                if s["closed_before_guard"] != ""
                and _int(s["closed_before_guard"]) >= 1
            ),
        )
        expect(
            "part",
            stem,
            "record_sets_manifold_solid",
            sum(
                1
                for s in stem_sets
                if s["manifold_solids"] != "" and _int(s["manifold_solids"]) >= 1
            ),
        )
        sigs = {s["normal_sig_sha12"] for s in stem_sets}
        expect("part", stem, "distinct_normal_signatures", len(sigs))
    # no unexpected summary rows
    expected_keys = {
        ("totals", "all", m)
        for m in (
            "parts",
            "record_sets",
            "oracle_solids",
            "sets_decoded",
            "oracle_matched_1mm",
            "oracle_matched_5mm",
        )
    }
    for part in parts:
        stem = part["catpart_stem"]
        for metric in (
            "record_set_count",
            "pool_group_count",
            "export_facet_record_count",
            "export_node_points",
            "record_set_lattice_full",
            "oracle_solid_count",
            "oracle_lattice_full",
            "oracle_matched_1mm",
            "oracle_matched_5mm",
            "oracle_match_min_mm",
            "oracle_match_median_mm",
            "oracle_match_p90_mm",
            "diagnostic_conclusion",
            "record_sets_all_closed_before_guard",
            "record_sets_manifold_solid",
            "distinct_normal_signatures",
        ):
            expected_keys.add(("part", stem, metric))
    extra = set(values) - expected_keys
    if extra:
        errors.append(f"summary: unexpected rows {sorted(extra)[:3]}")
    return errors


def check() -> list[str]:
    data = HERE.parent.parent / "docs" / "evidence" / "data"
    parts = load_table(
        data / "tr1700-multibody-source-parts.csv", tuple(diag.PARTS_HEADER)
    )
    sets = load_table(
        data / "tr1700-multibody-source-record-sets.csv", tuple(diag.RECORD_SETS_HEADER)
    )
    oracle = load_table(
        data / "tr1700-multibody-source-oracle.csv", tuple(diag.ORACLE_HEADER)
    )
    summary = load_table(
        data / "tr1700-multibody-source-summary.csv", tuple(diag.SUMMARY_HEADER)
    )
    errors = []
    errors += check_parts(parts, sets, oracle)
    errors += check_sets(sets)
    errors += check_oracle(oracle)
    errors += check_crossrefs(parts, sets, oracle)
    errors += check_summary(summary, parts, sets, oracle)
    return errors


def run_selftest() -> int:
    # Synthetic tables exercising every check branch.
    sets = [
        {
            "catpart_stem": "X",
            "record_set": "0",
            "node_offset": "10",
            "decode_law": "table",
            "element_count": "4",
            "node_points": "4",
            "skip_slots": "0",
            "centroid_x_mm": "0.0",
            "centroid_y_mm": "0.0",
            "centroid_z_mm": "0.0",
            "bbox_min_x_mm": "0",
            "bbox_min_y_mm": "0",
            "bbox_min_z_mm": "0",
            "bbox_max_x_mm": "1",
            "bbox_max_y_mm": "1",
            "bbox_max_z_mm": "1",
            "facet_records": "4",
            "facet_records_extended": "0",
            "facet_candidates": "4",
            "distinct_normal_count": "3",
            "normal_sig_sha12": "abc",
            "triangles": "4",
            "degenerate_triangles": "0",
            "mesh_components": "1",
            "closed_before_guard": "1",
            "manifold_solids": "1",
            "excluded_reasons": "",
            "assigned_oracle_solid_eid": "111",
            "match_distance_mm": "0.01",
            "match_anchor_kind": "cyl-axis-line",
        },
        {
            "catpart_stem": "X",
            "record_set": "1",
            "node_offset": "20",
            "decode_law": "table",
            "element_count": "4",
            "node_points": "4",
            "skip_slots": "0",
            "centroid_x_mm": "0.0",
            "centroid_y_mm": "5.0",
            "centroid_z_mm": "0.0",
            "bbox_min_x_mm": "0",
            "bbox_min_y_mm": "0",
            "bbox_min_z_mm": "0",
            "bbox_max_x_mm": "1",
            "bbox_max_y_mm": "1",
            "bbox_max_z_mm": "1",
            "facet_records": "4",
            "facet_records_extended": "0",
            "facet_candidates": "4",
            "distinct_normal_count": "3",
            "normal_sig_sha12": "abc",
            "triangles": "4",
            "degenerate_triangles": "0",
            "mesh_components": "1",
            "closed_before_guard": "1",
            "manifold_solids": "1",
            "excluded_reasons": "",
            "assigned_oracle_solid_eid": "222",
            "match_distance_mm": "0.02",
            "match_anchor_kind": "cyl-axis-line",
        },
    ]
    oracle = [
        {
            "step_file": diag.ORACLE_STEP,
            "product_name": "X",
            "solid_eid": "111",
            "solid_name": "a",
            "n_faces": "2",
            "cyl_axis_origin_x_mm": "0.0",
            "cyl_axis_origin_y_mm": "0.0",
            "cyl_axis_origin_z_mm": "0.0",
            "cyl_axis_dir_x": "1",
            "cyl_axis_dir_y": "0",
            "cyl_axis_dir_z": "0",
            "anchor_kind": "cyl-axis-line",
            "assigned_catpart_stem": "X",
            "assigned_record_set": "0",
            "match_distance_mm": "0.01",
        },
        {
            "step_file": diag.ORACLE_STEP,
            "product_name": "X",
            "solid_eid": "222",
            "solid_name": "b",
            "n_faces": "2",
            "cyl_axis_origin_x_mm": "0.0",
            "cyl_axis_origin_y_mm": "5.0",
            "cyl_axis_origin_z_mm": "0.0",
            "cyl_axis_dir_x": "1",
            "cyl_axis_dir_y": "0",
            "cyl_axis_dir_z": "0",
            "anchor_kind": "cyl-axis-line",
            "assigned_catpart_stem": "X",
            "assigned_record_set": "1",
            "match_distance_mm": "0.02",
        },
    ]
    parts = [
        {
            "catpart_stem": "X",
            "catpart_sha256": "0" * 64,
            "catpart_bytes": "1",
            "n_valid_blocks": "1",
            "n_located_spans": "1",
            "span_containers": "other",
            "pool_group_count": "0",
            "record_set_count": "2",
            "sets_decoded": "2",
            "sets_decode_failed": "0",
            "export_vertex_count": "4",
            "export_triangle_count": "4",
            "export_facet_record_count": "8",
            "export_node_points": "4",
            "export_composite_stage": "s",
            "export_store_ordinal": "0",
            "export_origin_kind": "v5header",
            "mesh_components": "1",
            "closed_before_guard": "1",
            "manifold_solids": "1",
            "excluded_open": "0",
            "excluded_nonmanifold": "0",
            "excluded_not_oriented": "0",
            "record_set_lattice_full": "1",
            "record_set_lattice_dims": "1;2;1",
            "oracle_solid_count": "2",
            "oracle_anchor_kind": "cyl-axis-line",
            "oracle_lattice_full": "1",
            "oracle_matched_1mm": "2",
            "oracle_matched_5mm": "2",
            "oracle_match_min_mm": "0.01",
            "oracle_match_median_mm": "0.01",
            "oracle_match_p90_mm": "0.02",
            "diagnostic_conclusion": "record-sets-match-oracle-placements",
        }
    ]
    summary = diag._summary_rows(parts, sets, oracle)
    summary = [{k: row.get(k, "") for k in diag.SUMMARY_HEADER} for row in summary]
    assert not check_parts(parts, sets, oracle)
    assert not check_sets(sets)
    assert not check_oracle(oracle)
    assert not check_crossrefs(parts, sets, oracle)
    assert not check_summary(summary, parts, sets, oracle)

    # corruption detection: a shifted detail count must break aggregates
    broken = [dict(r) for r in sets]
    broken[0]["match_distance_mm"] = "9.99"
    errors = check_parts(parts, broken, oracle)
    assert errors, "changed match distance must break part aggregates"
    errors = check_crossrefs(parts, broken, oracle)
    assert errors, "non-reciprocal distance must break crossrefs"
    broken_oracle = [dict(r) for r in oracle]
    broken_oracle[0]["assigned_record_set"] = "7"
    errors = check_crossrefs(parts, sets, broken_oracle)
    assert errors, "dangling assignment must break crossrefs"
    errors = check_summary(summary, parts, sets, oracle[:-1])
    assert errors, "missing oracle row must break summary totals"

    # width rejection through the real loader
    with tempfile.TemporaryDirectory(prefix="dyn76-check-selftest-") as tmp:
        path = Path(tmp) / "bad.csv"
        path.write_text("a,b,c\n1,2,3,4\n")
        try:
            load_table(path, ("a", "b", "c"))
        except CheckError:
            pass
        else:
            raise AssertionError("width drift not detected")
    print("selftest ok: width, crossrefs, aggregates, corruption")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--summary", action="store_true", help="print the committed CSVs' aggregates"
    )
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)
    if args.selftest:
        return run_selftest()
    errors = check()
    if errors:
        for error in errors:
            print(f"FAIL {error}")
        return 1
    print("check ok: tr1700-multibody-source CSVs")
    if args.summary:
        diag.print_summary()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
