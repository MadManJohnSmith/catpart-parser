#!/usr/bin/env python3
"""Check the dyn-38 CGMGeom triage CSVs (arithmetic + provenance).

The family is two committed CSVs derived from the runtime JSONL of
``diag_cgmgeom.py``:

* ``cgmgeom-per-part.csv`` -- one row per measured part (25
  ``curves-only`` parts of the dyn-29 empty-mesh triage plus 5 controls
  that export a mesh and carry CGMGeom): region split, dictionary decode,
  two-family record walk, numeric payload counts, quadric candidates and
  the mesh-oracle agreement;
* ``cgmgeom-grammar.csv`` -- one row per record family with its length
  law, fields, record/byte totals and status.

Everything is re-derived from the per-part rows, so no prose figure can
drift from the data:

1. the parts CSV is exactly 25 curves-only + 5 control rows, unique ids,
   each with the dictionary byte split adding up, preamble + grid-framed
   + residue == cgmgeom_bytes, the grid coverage equal to framed /
   (bytes - preamble), the exact-tiling flag equal to (residue == 0 and
   records > 0), a decodability from the fixed vocabulary that follows
   from the counts, and an agreement value that follows from the oracle
   columns (controls have a non-empty exported mesh; curves-only do not);
2. the grammar CSV is exactly the family aggregation of the per-part
   rows (records, parts, bytes and the per-tag histograms), plus the
   unframed residue row whose bytes equal the per-part residue sum.

``--summary`` prints the numbers quoted by the evidence note;
``--selftest`` pins each discriminating edge on a synthetic fixture.
"""

from __future__ import annotations

import argparse
import csv
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
PER_PART = DATA / "cgmgeom-per-part.csv"
GRAMMAR = DATA / "cgmgeom-grammar.csv"

POP_CURVES = "curves-only"
POP_CONTROL = "control"
POPULATIONS = (POP_CURVES, POP_CONTROL)
CURVES_COUNT = 25
CONTROL_COUNT = 5
SPLITS = ("dev", "tr1700")

DECODABILITY_VALUES = (
    "no-cgm-region",
    "identity-only",
    "dictionary-only",
    "numeric-no-surface",
    "geometry-signature",
)
AGREEMENT_VALUES = ("no-oracle", "not-testable", "disagreed", "agreed")

PER_PART_COLUMNS = (
    "population",
    "part_id",
    "source",
    "rel_path",
    "detected_version",
    "file_size",
    "cgmgeom_regions",
    "cgmgeom_bytes",
    "identity_ok",
    "dict_idrun32",
    "dict_idrun16",
    "dict_idrefs",
    "dict_idrun32_bytes",
    "dict_idrun16_bytes",
    "dict_framed_bytes",
    "dict_marker1",
    "grid_records",
    "grid_companion",
    "grid_companion_bytes",
    "preamble_bytes",
    "grid_framed_bytes",
    "grid_residue_bytes",
    "grid_coverage",
    "exact_tiling",
    "dict_idrun32_markers",
    "dict_idrun16_markers",
    "grid_companion_flags",
    "f64_triples_raw",
    "f64_triples_guarded",
    "f32_triples_raw",
    "f32_triples_guarded",
    "knot_runs",
    "weight_runs",
    "version_tags",
    "zlib_magic_positions",
    "zlib_streams",
    "quadric_candidates",
    "quadric_capped",
    "quadric_agreed",
    "mesh_triangles",
    "mesh_vertices",
    "mesh_face_groups",
    "cgm_faces_decoded",
    "controls_agreement",
    "decodability",
)

GRAMMAR_COLUMNS = (
    "record_kind",
    "tag",
    "length_law",
    "fields",
    "records",
    "parts",
    "bytes",
    "status",
    "detail",
)

GRAMMAR_KINDS = (
    "idrun32",
    "idrun16",
    "companion",
    "marker1-unparsed",
    "version-tag",
    "residue",
)


def _read(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or ()), list(reader)


def _int(row: dict, key: str) -> int:
    return int(row[key])


def _rate(num: int, den: int) -> str:
    return "" if den <= 0 else f"{num / den:.4f}"


def classify(row: dict) -> str:
    """Decodability of one row, from its own counts."""
    if not _int(row, "cgmgeom_regions"):
        return "no-cgm-region"
    if _int(row, "knot_runs") or _int(row, "quadric_agreed"):
        return "geometry-signature"
    if _int(row, "f64_triples_guarded"):
        return "numeric-no-surface"
    if _int(row, "dict_idrun32") or _int(row, "dict_idrun16") or _int(
        row, "grid_records"
    ):
        return "dictionary-only"
    return "identity-only"


def agreement(row: dict) -> str:
    """The oracle reading of one row, from its own counts."""
    if row["population"] != POP_CONTROL:
        return "no-oracle"
    candidates = _int(row, "quadric_candidates")
    agreed = _int(row, "quadric_agreed")
    if agreed:
        return "agreed"
    return "disagreed" if candidates else "not-testable"


def parse_histogram(text: str) -> Counter:
    out: Counter = Counter()
    for item in text.split(";"):
        if not item:
            continue
        key, value = item.split(":")
        out[int(key)] += int(value)
    return out


def format_histogram(counter: Counter) -> str:
    return ";".join(f"{key}:{counter[key]}" for key in sorted(counter))


def _merge_hist(rows: list[dict], key: str) -> Counter:
    total: Counter = Counter()
    for row in rows:
        total.update(parse_histogram(row[key]))
    return total


def check_parts(rows: list[dict[str, str]]) -> list[str]:
    """Every per-row invariant plus the population shape."""
    violations: list[str] = []
    if len({row["part_id"] for row in rows}) != len(rows):
        violations.append("duplicate part_id")
    counts = Counter(row["population"] for row in rows)
    if counts != Counter({POP_CURVES: CURVES_COUNT, POP_CONTROL: CONTROL_COUNT}):
        violations.append(f"population counts {dict(counts)}")
    return violations + check_rows(rows)


def check_rows(rows: list[dict[str, str]]) -> list[str]:
    """The per-row invariants (no population-shape assumption)."""
    violations: list[str] = []
    for row in rows:
        part = row["part_id"][:12]
        if row["population"] not in POPULATIONS:
            violations.append(f"{part}: population {row['population']}")
        if row["source"] not in SPLITS:
            violations.append(f"{part}: source {row['source']}")
        regions = _int(row, "cgmgeom_regions")
        total = _int(row, "cgmgeom_bytes")
        preamble = _int(row, "preamble_bytes")
        framed = _int(row, "grid_framed_bytes")
        residue = _int(row, "grid_residue_bytes")
        if regions < 1:
            violations.append(f"{part}: no CGMGeom region")
        if _int(row, "dict_framed_bytes") != _int(
            row, "dict_idrun32_bytes"
        ) + _int(row, "dict_idrun16_bytes"):
            violations.append(f"{part}: dictionary byte split")
        if _int(row, "dict_framed_bytes") > total:
            violations.append(f"{part}: dictionary beyond the region")
        if preamble + framed + residue != total:
            violations.append(f"{part}: preamble+{framed}+residue != {total}")
        if row["grid_coverage"] != _rate(framed, total - preamble):
            violations.append(f"{part}: grid coverage {row['grid_coverage']}")
        if _int(row, "exact_tiling") != int(residue == 0 and _int(row, "grid_records")):
            violations.append(f"{part}: exact_tiling")
        if _int(row, "grid_companion") > _int(row, "grid_records"):
            violations.append(f"{part}: companion count")
        if _int(row, "grid_companion_bytes") > framed:
            violations.append(f"{part}: companion bytes")
        if row["decodability"] not in DECODABILITY_VALUES:
            violations.append(f"{part}: decodability value")
        elif row["decodability"] != classify(row):
            violations.append(f"{part}: decodability {row['decodability']}")
        if row["controls_agreement"] not in AGREEMENT_VALUES:
            violations.append(f"{part}: agreement value")
        elif row["controls_agreement"] != agreement(row):
            violations.append(f"{part}: agreement {row['controls_agreement']}")
        if _int(row, "cgm_faces_decoded") != 0:
            violations.append(f"{part}: cgm_faces_decoded")
        if row["population"] == POP_CONTROL:
            if _int(row, "mesh_triangles") <= 0:
                violations.append(f"{part}: control without a mesh")
        elif _int(row, "mesh_triangles"):
            violations.append(f"{part}: curves-only row with a mesh")
        for key in PER_PART_COLUMNS:
            value = row[key].lstrip("-")
            if value.isdigit() and int(row[key]) < 0:
                violations.append(f"{part}: negative {key}")
    return violations


def grammar_rows(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """Re-derive ``cgmgeom-grammar.csv`` from the per-part rows."""
    out: list[dict[str, str]] = []

    def family(kind, tag, law, fields, count_key, bytes_key, hist_key, status):
        hist = _merge_hist(rows, hist_key)
        out.append(
            {
                "record_kind": kind,
                "tag": tag,
                "length_law": law,
                "fields": fields,
                "records": str(sum(_int(row, count_key) for row in rows)),
                "parts": str(sum(1 for row in rows if _int(row, count_key))),
                "bytes": str(sum(_int(row, bytes_key) for row in rows)),
                "status": status,
                "detail": format_histogram(hist) or "none",
            }
        )

    family(
        "idrun32",
        "k=0x0-0xf",
        "13 + 4*count + 2",
        "marker u32; x u32; flag u8; count u32; ids u32[]; terminator u16=0",
        "dict_idrun32",
        "dict_idrun32_bytes",
        "dict_idrun32_markers",
        "dictionary-framed",
    )
    family(
        "idrun16",
        "k=0x0-0xf",
        "11 + 4*count + 2",
        "marker u32; x u32; flag u8; count u16; ids u32[]; terminator u16=0",
        "dict_idrun16",
        "dict_idrun16_bytes",
        "dict_idrun16_markers",
        "dictionary-framed",
    )
    family(
        "companion",
        "flag=0..4",
        "31 + 4*flag",
        "marker u32=1; x u32; flag u8; 00; (flag+1) u32; count u16; ids u32[]; 00; trailer 6B",
        "grid_companion",
        "grid_companion_bytes",
        "grid_companion_flags",
        "grid-framed-not-decoded",
    )
    out.append(
        {
            "record_kind": "marker1-unparsed",
            "tag": "0x01",
            "length_law": "unknown",
            "fields": "marker u32 + opaque",
            "records": str(sum(_int(row, "dict_marker1") for row in rows)),
            "parts": str(sum(1 for row in rows if _int(row, "dict_marker1"))),
            "bytes": "",
            "status": "counted-not-decoded",
            "detail": "k=1 markers whose id-list parse failed",
        }
    )
    out.append(
        {
            "record_kind": "version-tag",
            "tag": "2-0 / 2X-0",
            "length_law": "variable",
            "fields": "version word + ASCII tag",
            "records": str(sum(_int(row, "version_tags") for row in rows)),
            "parts": str(sum(1 for row in rows if _int(row, "version_tags"))),
            "bytes": "",
            "status": "candidate",
            "detail": "B4 GE-V7 content-dependent tag family",
        }
    )
    out.append(
        {
            "record_kind": "residue",
            "tag": "none",
            "length_law": "unknown",
            "fields": "unframed bytes after the first refusal",
            "records": "",
            "parts": str(sum(1 for row in rows if _int(row, "grid_residue_bytes"))),
            "bytes": str(sum(_int(row, "grid_residue_bytes") for row in rows)),
            "status": "unframed",
            "detail": "no in-record length discriminator (CGM grid probe section 6)",
        }
    )
    return out


def check_grammar(
    rows: list[dict[str, str]], grammar: list[dict[str, str]]
) -> list[str]:
    violations: list[str] = []
    expected = grammar_rows(rows)
    if [row["record_kind"] for row in grammar] != [
        row["record_kind"] for row in expected
    ]:
        violations.append("grammar row kinds/order")
        return violations
    for got, want in zip(grammar, expected):
        for key in GRAMMAR_COLUMNS:
            if got[key] != want[key]:
                violations.append(
                    f"grammar {got['record_kind']}: {key} {got[key]!r} != {want[key]!r}"
                )
    return violations


def check_all(
    per_part: Path = PER_PART, grammar: Path = GRAMMAR
) -> dict[str, list[dict[str, str]]]:
    """Validate both CSVs; raise ``SystemExit`` with every violation."""
    fields, rows = _read(per_part)
    grammar_fields, grammar = _read(grammar)
    violations: list[str] = []
    if tuple(fields) != PER_PART_COLUMNS:
        violations.append(f"per-part header {fields}")
    if tuple(grammar_fields) != GRAMMAR_COLUMNS:
        violations.append(f"grammar header {grammar_fields}")
    violations.extend(check_parts(rows))
    violations.extend(check_grammar(rows, grammar))
    if violations:
        raise SystemExit("cgmgeom CSVs: FAIL\n" + "\n".join(violations[:40]))
    return {"parts": rows, "grammar": grammar}


def summary(data: dict[str, list[dict[str, str]]]) -> str:
    rows = data["parts"]
    curves = [row for row in rows if row["population"] == POP_CURVES]
    controls = [row for row in rows if row["population"] == POP_CONTROL]

    def total(items, key):
        return sum(int(row[key]) for row in items)

    body = total(rows, "cgmgeom_bytes") - total(rows, "preamble_bytes")
    lines = [
        f"parts {len(rows)} (curves-only {len(curves)}, control {len(controls)})",
        f"CGMGeom bytes {total(rows, 'cgmgeom_bytes')} "
        f"preamble {total(rows, 'preamble_bytes')} "
        f"grid framed {total(rows, 'grid_framed_bytes')} "
        f"residue {total(rows, 'grid_residue_bytes')} "
        f"coverage {_rate(total(rows, 'grid_framed_bytes'), body)}",
        f"dictionary framed {total(rows, 'dict_framed_bytes')} "
        f"idrefs {total(rows, 'dict_idrefs')} marker1 {total(rows, 'dict_marker1')}",
        f"exact tiling {total(rows, 'exact_tiling')}/{len(rows)} "
        f"identity ok {total(rows, 'identity_ok')}/{len(rows)}",
        f"idrun u32 {total(rows, 'dict_idrun32')} u16 {total(rows, 'dict_idrun16')} "
        f"companion {total(rows, 'grid_companion')} "
        f"version tags {total(rows, 'version_tags')}",
        f"f64 triples raw {total(rows, 'f64_triples_raw')} "
        f"guarded {total(rows, 'f64_triples_guarded')} "
        f"f32 raw {total(rows, 'f32_triples_raw')} "
        f"guarded {total(rows, 'f32_triples_guarded')} "
        f"knots {total(rows, 'knot_runs')} weights {total(rows, 'weight_runs')}",
        f"quadric candidates {total(rows, 'quadric_candidates')} "
        f"capped {total(rows, 'quadric_capped')} "
        f"agreed {total(rows, 'quadric_agreed')}",
        f"zlib magics {total(rows, 'zlib_magic_positions')} "
        f"streams {total(rows, 'zlib_streams')}",
        f"controls mesh triangles {total(controls, 'mesh_triangles')} "
        f"vertices {total(controls, 'mesh_vertices')} "
        f"face groups {total(controls, 'mesh_face_groups')}",
        f"parts gaining geometry "
        f"{sum(1 for row in curves if row['decodability'] == 'geometry-signature')}"
        f"/{len(curves)}",
    ]
    return "\n".join(lines)


def _synthetic_rows() -> list[dict[str, str]]:
    """One curves-only row and one control row that satisfy every law."""
    curves = {key: "0" for key in PER_PART_COLUMNS}
    curves.update(
        {
            "population": POP_CURVES,
            "part_id": "a" * 64,
            "source": "dev",
            "rel_path": "corpus/x.CATPart",
            "detected_version": "V5R19",
            "file_size": "1000",
            "cgmgeom_regions": "1",
            "cgmgeom_bytes": "100",
            "identity_ok": "1",
            "dict_idrun32": "1",
            "dict_idrun16": "1",
            "dict_idrefs": "7",
            "dict_idrun32_bytes": "35",
            "dict_idrun16_bytes": "27",
            "dict_framed_bytes": "62",
            "dict_marker1": "3",
            "grid_records": "3",
            "grid_companion": "1",
            "grid_companion_bytes": "31",
            "preamble_bytes": "10",
            "grid_framed_bytes": "80",
            "grid_residue_bytes": "10",
            "grid_coverage": "0.8889",
            "exact_tiling": "0",
            "dict_idrun32_markers": "2:1",
            "dict_idrun16_markers": "1:1",
            "grid_companion_flags": "0:1",
            "version_tags": "4",
            "quadric_candidates": "0",
            "quadric_agreed": "0",
            "cgm_faces_decoded": "0",
            "controls_agreement": "no-oracle",
            "decodability": "dictionary-only",
        }
    )
    control = dict(curves)
    control.update(
        {
            "population": POP_CONTROL,
            "part_id": "b" * 64,
            "mesh_triangles": "12",
            "mesh_vertices": "8",
            "mesh_face_groups": "2",
            "controls_agreement": "not-testable",
        }
    )
    return [curves, control]


def _selftest() -> None:
    rows = _synthetic_rows()
    assert not check_rows(rows), check_rows(rows)
    assert agreement(rows[0]) == "no-oracle"
    assert agreement(rows[1]) == "not-testable"
    assert classify(rows[0]) == "dictionary-only"

    bad = [dict(rows[0])]
    bad[0]["grid_framed_bytes"] = "79"
    assert any("preamble" in item for item in check_rows(bad))
    bad = [dict(rows[0])]
    bad[0]["grid_coverage"] = "0.9000"
    assert any("coverage" in item for item in check_rows(bad))
    bad = [dict(rows[0])]
    bad[0]["exact_tiling"] = "1"
    assert any("exact_tiling" in item for item in check_rows(bad))
    bad = [dict(rows[0])]
    bad[0]["dict_framed_bytes"] = "63"
    assert any("dictionary byte split" in item for item in check_rows(bad))
    bad = [dict(rows[0])]
    bad[0]["decodability"] = "geometry-signature"
    assert any("decodability" in item for item in check_rows(bad))
    bad = [dict(rows[1])]
    bad[0]["mesh_triangles"] = "0"
    assert any("without a mesh" in item for item in check_rows(bad))
    bad = [dict(rows[1])]
    bad[0]["quadric_candidates"] = "2"
    bad[0]["controls_agreement"] = "not-testable"
    assert any("agreement" in item for item in check_rows(bad))
    bad = [dict(rows[0])]
    bad[0]["file_size"] = "-1"
    assert any("negative" in item for item in check_rows(bad))

    grammar = grammar_rows(rows)
    assert [row["record_kind"] for row in grammar] == list(GRAMMAR_KINDS)
    assert not check_grammar(rows, grammar)
    assert check_grammar(rows, grammar[:-1])
    mutated = [dict(row) for row in grammar]
    index = [row["record_kind"] for row in mutated].index("idrun32")
    mutated[index]["records"] = "99"
    assert any("idrun32" in item for item in check_grammar(rows, mutated))
    counts = Counter(row["population"] for row in rows)
    assert counts[POP_CURVES] == 1 and counts[POP_CONTROL] == 1
    print("selftest ok")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--summary", action="store_true", help="print the note's figures")
    parser.add_argument("--selftest", action="store_true", help="run the built-in checks")
    parser.add_argument("--per-part", type=Path, default=PER_PART)
    parser.add_argument("--grammar", type=Path, default=GRAMMAR)
    args = parser.parse_args(argv)
    if args.selftest:
        _selftest()
        return 0
    data = check_all(args.per_part, args.grammar)
    if args.summary:
        print(summary(data))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
