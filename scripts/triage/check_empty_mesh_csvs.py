#!/usr/bin/env python3
"""Check the dyn-29 empty-mesh triage CSVs (arithmetic + provenance).

The family is three committed CSVs derived from the runtime JSONL of
``diag_empty_mesh_parts.py``:

* ``empty-mesh-parts.csv`` -- one row per ``decoder-empty-mesh`` part of
  the dyn-28 diagnosis, with its container/record-family census and the
  byte-coverage split (known layers vs unknown);
* ``empty-mesh-classes.csv`` -- one row per structural class with the
  counts, a deterministic representative and the class aggregates;
* ``sheet-body-sample.csv`` -- the seeded 40-part sample of the
  ``sheet-body-not-solid`` population with the dyn-28 boundary metrics
  and the sheet verdict.

Everything is re-derived from the per-part rows, so no prose figure can
drift from the data:

1. the parts CSV is exactly 104 unique dev/TR-1700 rows, each with
   known + unknown == file_size, the entropy block count equal to
   ceil(file_size / 64 KiB), store markers within the store body and
   a class from the fixed vocabulary with the fixed gap verdict;
2. the classes CSV is exactly the per-class recount (counts, split,
   fraction, representative = smallest part id, gap verdict and every
   aggregate column);
3. the sheet CSV is exactly 40 unique rows whose sheet verdict follows
   from the dyn-28 boundary metrics (closed component, then planar
   loop, then open sheet) and whose component split adds up.

``--summary`` prints the numbers quoted by the evidence note;
``--selftest`` pins each discriminating edge on a synthetic fixture.
"""

from __future__ import annotations

import argparse
import csv
import statistics
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
PARTS = DATA / "empty-mesh-parts.csv"
CLASSES = DATA / "empty-mesh-classes.csv"
SHEET = DATA / "sheet-body-sample.csv"

POPULATION_SIZE = 104
SHEET_SAMPLE_SIZE = 40
SHEET_SAMPLE_SEED = 29
ENTROPY_WINDOW = 64 * 1024
SPLITS = ("dev", "tr1700")

CLASS_PRODUCT = "product-assembly-only"
CLASS_MESH = "mesh-records-undecoded"
CLASS_SEEBODY = "see-body-records-unanchored"
CLASS_CURVES = "curves-only"
CLASS_SPEC = "spec-tree-only"
CLASS_PLACEMENT = "placement-or-external-only"
CLASS_NONE = "no-geometry-markers"
CLASS_ORDER = (
    CLASS_PRODUCT,
    CLASS_MESH,
    CLASS_SEEBODY,
    CLASS_CURVES,
    CLASS_SPEC,
    CLASS_PLACEMENT,
    CLASS_NONE,
)
GAP_SUSPECT = {
    CLASS_PRODUCT: "no-gap",
    CLASS_MESH: "gap",
    CLASS_SEEBODY: "gap",
    CLASS_CURVES: "uncertain",
    CLASS_SPEC: "no-gap",
    CLASS_PLACEMENT: "no-gap",
    CLASS_NONE: "no-gap",
}
SHEET_SOLID_OPEN = "solid-with-open-faces"
SHEET_CAP_CANDIDATE = "sheet-with-planar-cap-candidates"
SHEET_OPEN = "open-sheet-no-caps"
SHEET_CLASSES = (SHEET_SOLID_OPEN, SHEET_CAP_CANDIDATE, SHEET_OPEN)

PART_COLUMNS = (
    "source",
    "part_id",
    "rel_path",
    "file_size",
    "magic",
    "detected_version",
    "kind",
    "container_table_records",
    "container_names",
    "has_stdcont",
    "has_seebody",
    "has_brepmode",
    "has_cgmgeom",
    "has_xdoclink",
    "has_product_container",
    "n_storage_blocks",
    "v5cfv2_count",
    "cb0001_count",
    "cbend_count",
    "storage_property_count",
    "n_store_spans",
    "store_body_bytes",
    "store_catalog_bytes",
    "feature_names",
    "feature_types",
    "pool_groups",
    "pool_points",
    "pool_kinds",
    "facet_candidates",
    "facet_records",
    "facet_markers",
    "curve_records",
    "surface_frames",
    "e5_frames",
    "position_records",
    "seebody_nodes",
    "seebody_records",
    "header_bytes",
    "tail_bytes",
    "container_table_bytes",
    "block_preamble_bytes",
    "catprtcont_region_bytes",
    "cgmgeom_region_bytes",
    "catprodcont_region_bytes",
    "stdcont_region_bytes",
    "seebody_region_bytes",
    "other_block_region_bytes",
    "entropy_blocks",
    "high_entropy_bytes",
    "store_interval_bytes",
    "known_bytes",
    "unknown_bytes",
    "unknown_share",
    "store_marker_bytes",
    "store_undecoded_bytes",
    "population_class",
    "structural_class",
    "gap_suspect",
)
CLASS_COLUMNS = (
    "structural_class",
    "count",
    "dev_count",
    "tr1700_count",
    "fraction_of_population",
    "representative_part_id",
    "gap_suspect",
    "gap_rationale",
    "file_size_total",
    "unknown_bytes_total",
    "unknown_share_median",
    "store_body_bytes_total",
    "catprtcont_region_bytes_total",
    "cgmgeom_region_bytes_total",
    "high_entropy_bytes_total",
    "pool_points_total",
    "facet_records_total",
    "curve_records_total",
    "seebody_records_total",
    "feature_names_total",
)
SHEET_COLUMNS = (
    "source",
    "part_id",
    "rel_path",
    "file_size",
    "sheet_class",
    "closed_components_before",
    "open_components",
    "n_components",
    "boundary_edges",
    "planar_loops",
    "nonplanar_loops",
    "n_vertices",
    "n_triangles",
    "pool_points",
    "facet_records",
    "curve_records",
    "surface_frames",
    "seebody_records",
    "feature_names",
    "has_cgmgeom",
    "unknown_share",
)
#: Per-part columns summed into the class aggregates.
CLASS_AGGREGATES = {
    "file_size_total": "file_size",
    "unknown_bytes_total": "unknown_bytes",
    "store_body_bytes_total": "store_body_bytes",
    "catprtcont_region_bytes_total": "catprtcont_region_bytes",
    "cgmgeom_region_bytes_total": "cgmgeom_region_bytes",
    "high_entropy_bytes_total": "high_entropy_bytes",
    "pool_points_total": "pool_points",
    "facet_records_total": "facet_records",
    "curve_records_total": "curve_records",
    "seebody_records_total": "seebody_records",
    "feature_names_total": "feature_names",
}


def _load(path: Path, columns: tuple[str, ...]) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if tuple(reader.fieldnames or ()) != columns:
            raise SystemExit(
                f"{path.name}: header drift\n  expected {columns}\n  got {reader.fieldnames}"
            )
        rows = list(reader)
    for row in rows:
        if None in row or any(value is None for value in row.values()):
            raise SystemExit(f"{path.name}: ragged row {row}")
    return rows


def _int(row: dict[str, str], key: str) -> int:
    try:
        value = int(row[key])
    except (KeyError, ValueError):
        raise SystemExit(f"bad integer {key}={row.get(key)!r}") from None
    if value < 0:
        raise SystemExit(f"negative {key}={value}")
    return value


def _check_hygiene(source: str, rel_path: str) -> list[str]:
    errors = []
    if source not in SPLITS:
        errors.append(f"source {source!r} is not dev/TR-1700")
    lowered = rel_path.lower()
    if "heldout" in lowered or "held-out" in lowered:
        errors.append(f"held-out path {rel_path!r}")
    return errors


def check_parts(rows: list[dict[str, str]]) -> list[str]:
    errors: list[str] = []
    if len(rows) != POPULATION_SIZE:
        errors.append(f"parts: {len(rows)} rows, expected {POPULATION_SIZE}")
    ids = [row["part_id"] for row in rows]
    if len(set(ids)) != len(ids):
        errors.append("parts: duplicate part_id")
    for row in rows:
        tag = row["part_id"][:12]
        errors += [f"{tag}: {message}" for message in _check_hygiene(row["source"], row["rel_path"])]
        size = _int(row, "file_size")
        known = _int(row, "known_bytes")
        unknown = _int(row, "unknown_bytes")
        if size <= 0 or known + unknown != size:
            errors.append(f"{tag}: known+unknown != file_size")
        share = round(unknown / size, 6) if size else 0.0
        if row["unknown_share"] != f"{share:.6f}" and row["unknown_share"] != str(share):
            errors.append(f"{tag}: unknown_share {row['unknown_share']} != {share}")
        blocks = _int(row, "entropy_blocks")
        if blocks != (size + ENTROPY_WINDOW - 1) // ENTROPY_WINDOW:
            errors.append(f"{tag}: entropy_blocks != ceil(file_size/64KiB)")
        if _int(row, "high_entropy_bytes") > size:
            errors.append(f"{tag}: high_entropy_bytes > file_size")
        body = _int(row, "store_body_bytes")
        marker = _int(row, "store_marker_bytes")
        if marker > body:
            errors.append(f"{tag}: store markers exceed the store body")
        if _int(row, "store_undecoded_bytes") != body - marker:
            errors.append(f"{tag}: store_undecoded != store_body - markers")
        region_sum = sum(
            _int(row, key)
            for key in (
                "catprtcont_region_bytes",
                "cgmgeom_region_bytes",
                "catprodcont_region_bytes",
                "stdcont_region_bytes",
                "seebody_region_bytes",
                "other_block_region_bytes",
            )
        )
        if region_sum > size:
            errors.append(f"{tag}: block regions exceed file_size")
        for key in ("has_stdcont", "has_seebody", "has_brepmode", "has_cgmgeom"):
            if row[key] not in ("0", "1"):
                errors.append(f"{tag}: {key} is not 0/1")
        if row["population_class"] != "decoder-empty-mesh":
            errors.append(f"{tag}: population_class is not decoder-empty-mesh")
        if row["structural_class"] not in CLASS_ORDER:
            errors.append(f"{tag}: unknown class {row['structural_class']}")
        elif row["gap_suspect"] != GAP_SUSPECT[row["structural_class"]]:
            errors.append(f"{tag}: gap verdict does not match the class")
    return errors


def check_classes(parts: list[dict[str, str]], rows: list[dict[str, str]]) -> list[str]:
    errors: list[str] = []
    by_class: dict[str, list[dict[str, str]]] = {}
    for row in parts:
        by_class.setdefault(row["structural_class"], []).append(row)
    expected = {
        name: members
        for name, members in by_class.items()
    }
    if len(rows) != len(expected):
        errors.append(f"classes: {len(rows)} rows, expected {len(expected)}")
    seen = set()
    for row in rows:
        name = row["structural_class"]
        seen.add(name)
        members = expected.get(name)
        if members is None:
            errors.append(f"classes: {name} has no per-part member")
            continue
        tag = name
        if _int(row, "count") != len(members):
            errors.append(f"{tag}: count != per-part recount")
        dev = sum(1 for item in members if item["source"] == "dev")
        tr = sum(1 for item in members if item["source"] == "tr1700")
        if _int(row, "dev_count") != dev or _int(row, "tr1700_count") != tr:
            errors.append(f"{tag}: split != per-part recount")
        if _int(row, "dev_count") + _int(row, "tr1700_count") != _int(row, "count"):
            errors.append(f"{tag}: dev+tr != count")
        fraction = f"{len(members) / len(parts):.6f}"
        if row["fraction_of_population"] != fraction:
            errors.append(f"{tag}: fraction != count/{len(parts)}")
        if row["gap_suspect"] != GAP_SUSPECT[name]:
            errors.append(f"{tag}: gap verdict drift")
        if row["representative_part_id"] != min(item["part_id"] for item in members):
            errors.append(f"{tag}: representative is not the smallest part id")
        for column, source in CLASS_AGGREGATES.items():
            if _int(row, column) != sum(_int(item, source) for item in members):
                errors.append(f"{tag}: {column} != per-part sum")
        values = sorted(float(item["unknown_share"]) for item in members)
        median_value = statistics.median(values)
        if abs(float(row["unknown_share_median"]) - median_value) > 5e-7:
            errors.append(f"{tag}: unknown_share_median drift")
    missing = set(expected) - seen
    if missing:
        errors.append(f"classes: missing {sorted(missing)}")
    if sum(_int(row, "count") for row in rows) != len(parts):
        errors.append("classes: counts do not sum to the population")
    order = [(-int(row["count"]), row["structural_class"]) for row in rows]
    if order != sorted(order):
        errors.append("classes: rows are not sorted by count desc then name")
    return errors


def check_sheet(rows: list[dict[str, str]]) -> list[str]:
    errors: list[str] = []
    if len(rows) != SHEET_SAMPLE_SIZE:
        errors.append(f"sheet: {len(rows)} rows, expected {SHEET_SAMPLE_SIZE}")
    ids = [row["part_id"] for row in rows]
    if len(set(ids)) != len(ids):
        errors.append("sheet: duplicate part_id")
    for row in rows:
        tag = row["part_id"][:12]
        errors += [f"{tag}: {message}" for message in _check_hygiene(row["source"], row["rel_path"])]
        closed = _int(row, "closed_components_before")
        opened = _int(row, "open_components")
        if closed + opened != _int(row, "n_components"):
            errors.append(f"{tag}: closed + open != n_components")
        if row["sheet_class"] not in SHEET_CLASSES:
            errors.append(f"{tag}: unknown sheet class")
        elif closed > 0 and row["sheet_class"] != SHEET_SOLID_OPEN:
            errors.append(f"{tag}: closed component but not solid-with-open-faces")
        elif closed == 0 and _int(row, "planar_loops") > 0 and row["sheet_class"] != SHEET_CAP_CANDIDATE:
            errors.append(f"{tag}: planar loop but not a cap candidate")
        elif closed == 0 and _int(row, "planar_loops") == 0 and row["sheet_class"] != SHEET_OPEN:
            errors.append(f"{tag}: no planar loop but not an open sheet")
        share = float(row["unknown_share"])
        if not 0.0 <= share <= 1.0:
            errors.append(f"{tag}: unknown_share outside [0,1]")
    return errors


def check_all() -> dict[str, list[dict[str, str]]]:
    parts = _load(PARTS, PART_COLUMNS)
    classes = _load(CLASSES, CLASS_COLUMNS)
    sheet = _load(SHEET, SHEET_COLUMNS)
    errors = check_parts(parts) + check_classes(parts, classes) + check_sheet(sheet)
    if errors:
        raise SystemExit("\n".join(errors))
    return {"parts": parts, "classes": classes, "sheet": sheet}


def summary(data: dict[str, list[dict[str, str]]]) -> str:
    parts = data["parts"]
    classes = data["classes"]
    sheet = data["sheet"]
    lines = [
        f"empty-mesh parts: {len(parts)} "
        f"(dev {sum(1 for row in parts if row['source'] == 'dev')}, "
        f"tr1700 {sum(1 for row in parts if row['source'] == 'tr1700')})",
        f"classes: {len(classes)}",
    ]
    for row in classes:
        lines.append(
            f"  {row['structural_class']}: {row['count']} "
            f"(dev {row['dev_count']}, tr1700 {row['tr1700_count']}) "
            f"gap={row['gap_suspect']} unknown={row['unknown_bytes_total']} "
            f"rep={row['representative_part_id']}"
        )
    gap_parts = sum(1 for row in parts if row["gap_suspect"] == "gap")
    lines.append(f"gap-suspect parts: {gap_parts}/{len(parts)}")
    lines.append(
        f"sheet sample: {len(sheet)} "
        f"(dev {sum(1 for row in sheet if row['source'] == 'dev')}, "
        f"tr1700 {sum(1 for row in sheet if row['source'] == 'tr1700')})"
    )
    for name in SHEET_CLASSES:
        lines.append(f"  {name}: {sum(1 for row in sheet if row['sheet_class'] == name)}")
    lines.append(
        "sheet closed components: "
        f"{sum(int(row['closed_components_before']) for row in sheet)}"
    )
    lines.append(
        "sheet nonplanar boundary loops: "
        f"{sum(int(row['nonplanar_loops']) for row in sheet)}"
    )
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Selftest
# ---------------------------------------------------------------------------


def _part_row(**overrides: Any) -> dict[str, str]:
    row = {column: "0" for column in PART_COLUMNS}
    row.update(
        {
            "source": "dev",
            "part_id": "a" * 64,
            "rel_path": "corpus/x/y.CATPart",
            "file_size": "65536",
            "magic": "V5_CFV2",
            "detected_version": "V5R21",
            "kind": "part",
            "container_names": "CATPrtCont",
            "has_stdcont": "1",
            "has_cgmgeom": "1",
            "n_storage_blocks": "3",
            "v5cfv2_count": "2",
            "cb0001_count": "2",
            "cbend_count": "2",
            "storage_property_count": "3",
            "n_store_spans": "1",
            "store_body_bytes": "1000",
            "store_catalog_bytes": "100",
            "entropy_blocks": "1",
            "store_interval_bytes": "1100",
            "known_bytes": "32768",
            "unknown_bytes": "32768",
            "unknown_share": "0.5",
            "store_marker_bytes": "400",
            "store_undecoded_bytes": "600",
            "population_class": "decoder-empty-mesh",
            "structural_class": CLASS_NONE,
            "gap_suspect": GAP_SUSPECT[CLASS_NONE],
        }
    )
    row.update(overrides)
    return row


def _class_row(parts: list[dict[str, str]], name: str) -> dict[str, str]:
    members = [row for row in parts if row["structural_class"] == name]
    return {
        "structural_class": name,
        "count": str(len(members)),
        "dev_count": str(sum(1 for row in members if row["source"] == "dev")),
        "tr1700_count": str(sum(1 for row in members if row["source"] == "tr1700")),
        "fraction_of_population": f"{len(members) / len(parts):.6f}",
        "representative_part_id": min(row["part_id"] for row in members),
        "gap_suspect": GAP_SUSPECT[name],
        "gap_rationale": "synthetic",
        "file_size_total": str(sum(int(row["file_size"]) for row in members)),
        "unknown_bytes_total": str(sum(int(row["unknown_bytes"]) for row in members)),
        "unknown_share_median": f"{statistics.median(float(row['unknown_share']) for row in members):.6f}",
        "store_body_bytes_total": str(sum(int(row["store_body_bytes"]) for row in members)),
        "catprtcont_region_bytes_total": str(sum(int(row["catprtcont_region_bytes"]) for row in members)),
        "cgmgeom_region_bytes_total": str(sum(int(row["cgmgeom_region_bytes"]) for row in members)),
        "high_entropy_bytes_total": str(sum(int(row["high_entropy_bytes"]) for row in members)),
        "pool_points_total": str(sum(int(row["pool_points"]) for row in members)),
        "facet_records_total": str(sum(int(row["facet_records"]) for row in members)),
        "curve_records_total": str(sum(int(row["curve_records"]) for row in members)),
        "seebody_records_total": str(sum(int(row["seebody_records"]) for row in members)),
        "feature_names_total": str(sum(int(row["feature_names"]) for row in members)),
    }


def _sheet_row(**overrides: Any) -> dict[str, str]:
    row = {column: "0" for column in SHEET_COLUMNS}
    row.update(
        {
            "source": "dev",
            "part_id": "b" * 64,
            "rel_path": "corpus/x/z.CATPart",
            "file_size": "100000",
            "sheet_class": SHEET_OPEN,
            "open_components": "1",
            "n_components": "1",
            "unknown_share": "0.5",
        }
    )
    row.update(overrides)
    return row


def _selftest() -> None:
    base = _part_row()
    # A valid single-row fixture passes every per-row law.
    single = [base]
    errors = [e for e in check_parts(single) if not e.startswith("parts: 1 rows")]
    assert errors == [], errors
    assert any("duplicate part_id" in e for e in check_parts(single * 2))
    assert any("known+unknown" in e for e in check_parts([_part_row(known_bytes="1")]))
    assert any("unknown_share" in e for e in check_parts([_part_row(unknown_share="0.4")]))
    assert any("entropy_blocks" in e for e in check_parts([_part_row(entropy_blocks="2")]))
    assert any("store markers" in e for e in check_parts([_part_row(store_marker_bytes="1001")]))
    assert any("store_undecoded" in e for e in check_parts([_part_row(store_undecoded_bytes="1")]))
    assert any("gap verdict" in e for e in check_parts([_part_row(gap_suspect="gap")]))
    assert any("held-out" in e for e in check_parts([_part_row(rel_path="heldout-v2/x.CATPart")]))
    assert any("source" in e for e in check_parts([_part_row(source="v1")]))

    parts = [base, _part_row(part_id="c" * 64, source="tr1700", unknown_share="0.5")]
    classes = [_class_row(parts, CLASS_NONE)]
    assert check_classes(parts, classes) == []
    assert any("count" in e for e in check_classes(parts, [{**classes[0], "count": "3"}]))
    assert any("split" in e for e in check_classes(parts, [{**classes[0], "dev_count": "2"}]))
    assert any("fraction" in e for e in check_classes(parts, [{**classes[0], "fraction_of_population": "0.1"}]))
    assert any("representative" in e for e in check_classes(parts, [{**classes[0], "representative_part_id": "d" * 64}]))
    assert any("gap verdict drift" in e for e in check_classes(parts, [{**classes[0], "gap_suspect": "gap"}]))
    assert any("unknown_bytes_total" in e for e in check_classes(parts, [{**classes[0], "unknown_bytes_total": "1"}]))
    assert any("sum" in e for e in check_classes(parts, []))

    sheet = [_sheet_row()]
    assert [e for e in check_sheet(sheet) if not e.startswith("sheet: 1 rows")] == [], check_sheet(sheet)
    assert any("n_components" in e for e in check_sheet([_sheet_row(open_components="2")]))
    assert any("cap candidate" in e for e in check_sheet([_sheet_row(planar_loops="1")]))
    assert any("solid-with-open-faces" in e for e in check_sheet([_sheet_row(closed_components_before="1", n_components="1")]))
    assert any("unknown sheet class" in e for e in check_sheet([_sheet_row(sheet_class="x")]))
    assert any("outside [0,1]" in e for e in check_sheet([_sheet_row(unknown_share="2")]))
    print("selftest ok")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--summary", action="store_true", help="print the note's numbers")
    mode.add_argument("--selftest", action="store_true", help="pin the checker laws")
    args = parser.parse_args(argv)
    if args.selftest:
        _selftest()
        return 0
    data = check_all()
    if args.summary:
        print(summary(data))
    else:
        print(
            f"empty-mesh CSVs ok: {len(data['parts'])} parts, "
            f"{len(data['classes'])} classes, {len(data['sheet'])} sheet-sample rows"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
