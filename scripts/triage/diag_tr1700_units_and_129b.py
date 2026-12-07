#!/usr/bin/env python3
"""Diagnose the TR-1700 unit/frame mismatch and the 129-byte non-unit records (dyn-57).

Two read-only forensic measurements of the dyn-46 ranked next steps #4 and #5
(``docs/evidence/2026-12-07-assembly-resolution.md``):

1. **TR-1700 units/frame** (``--tr1700-units``): the nine CATIA reference
   assemblies are rebuilt exactly as dyn-46 did (root product, ``flatten``,
   the committed W9 join and the matcher's Hungarian pairing), then the same
   289 paired leaves are re-scored under controlled scale/frame hypotheses --
   the production baseline, the declared STEP unit, x1e3 / x1e-3 on the
   oracle or on the composed leaf centres, a per-assembly least-squares
   scale fit, and a translation-only centroid alignment.  The STEP
   ``SI_UNIT`` / ``CONVERSION_BASED_UNIT`` length clauses of each export are
   read from the file text.  No production code is changed.

2. **129-byte records** (``--records-129b``): every ``b50327`` / ``b51327``
   record of the dev-split product documents is extracted with the same
   scanner as dyn-46 (marker + ``0x80`` separator + 15 little-endian f64) and
   classified by quaternion norm.  For the non-unit subset the ``<= 64 B``
   header/quaternion hexdump, the 15 doubles, the record framing gaps and the
   structural hypotheses (unnormalised quaternion, axis-angle, shifted field
   offset, 3-vector + scale, non-quaternion payload) are recorded.

Outputs (``docs/evidence/data/``):

- ``tr1700-units-and-129b-assemblies.csv`` -- one row per (assembly,
  hypothesis) with paired/1 mm/5 mm counts and distance percentiles;
- ``tr1700-units-and-129b-records.csv`` -- one row per 129-byte record.

Runtime scratch data (leaf caches) may go under
``~/.local/state/catpart-parser/coding-plan/runs/dyn-57/`` with ``--cache-dir``.

Run::

    ulimit -Sv 8000000
    .venv/bin/python -I scripts/triage/diag_tr1700_units_and_129b.py --tr1700-units
    .venv/bin/python -I scripts/triage/diag_tr1700_units_and_129b.py --records-129b
"""

from __future__ import annotations

import argparse
import collections
import csv
import json
import math
import re
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts" / "triage"))

import catpart.fixtures_assembly as fa  # noqa: E402
import eval_assembly_graph as eag  # noqa: E402
import p32_w9_step_oracle_join as p32  # noqa: E402
import step_oracle_fidelity as sof  # noqa: E402
from catpart.assembly import build_assembly_graph, flatten  # noqa: E402
from catpart.assembly.transforms import bbox_center  # noqa: E402

MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
DATA_DIR = ROOT / "docs" / "evidence" / "data"
DEFAULT_CORPUS = eag.DEFAULT_CORPUS
DEFAULT_W9 = eag.DEFAULT_W9
#: The nine STEP exports live next to the CATIA product directory.
DEFAULT_STEPS = DEFAULT_W9.parent
DEFAULT_JOIN = eag.DEFAULT_JOIN
DEFAULT_ORACLE = (
    Path.home()
    / ".local/state/catpart-parser/coding-plan/runs/dyn-26/oracle_solids.jsonl"
)
DEFAULT_CACHE = (
    Path.home() / ".local/state/catpart-parser/coding-plan/runs/dyn-57"
)

ASSEMBLIES_CSV = "tr1700-units-and-129b-assemblies.csv"
RECORDS_CSV = "tr1700-units-and-129b-records.csv"

ASSEMBLIES_HEADER = [
    "assembly", "hypothesis", "step_unit_clauses", "declared_unit_scale",
    "join_scale", "leaf_scale", "oracle_scale", "shift_mm", "leaves", "paired",
    "within_1mm", "within_5mm", "p10_mm", "p50_mm", "p90_mm", "note",
]
RECORDS_HEADER = [
    "marker", "document", "record_index", "offset", "oid", "prev_gap",
    "next_gap", "header_hex", "separator_ok", "tx", "ty", "tz",
    "q0", "q1", "q2", "q3", "q_norm", "q_norm2", "norm_error",
    "a_norm", "b_norm", "ab_dot", "row_frame", "quaternion_unit",
    "extra0", "extra1", "extra2", "extra3", "extra4", "extra5", "extra6",
    "extra7", "classification", "unit_windows", "hypothesis", "frame_match",
    "hexdump64",
]

HEXDUMP_BYTES = 64
UNIT_EPS = 1e-9
NEAR_UNIT_EPS = 0.01
MARKERS = (b"\xb5\x13", b"\xb5\x03")
SEPARATOR = fa.SEPARATOR_BYTE
RECORD_BYTES = 129

_SI_METRE_RE = re.compile(r"SI_UNIT\(\s*([^,)]*)\s*,\s*\.METRE\.\s*\)")
_CONV_METRE_RE = re.compile(r"CONVERSION_BASED_UNIT\(\s*'([^']*)'")
_GRC_RE = re.compile(r"GEOMETRIC_REPRESENTATION_CONTEXT\(\s*(\d+)\s*\)")

#: Hypotheses scored per assembly: (label, leaf scale factor, oracle scale
#: factor, frame mode).  ``None`` scale multiplies the production scale;
#: ``declared`` uses the STEP-declared unit scale; ``best-fit`` and
#: ``centroid-shift`` are computed from the baseline pairs.
HYPOTHESES = (
    "baseline",
    "declared-unit",
    "oracle-x1e3",
    "oracle-x1e-3",
    "leaf-x1e3",
    "leaf-x1e-3",
    "best-fit-scale",
    "centroid-shift",
)


# ---------------------------------------------------------------------------
# helpers


def _fmt(value: float | None, digits: int = 12) -> str:
    return "" if value is None else f"{value:.{digits}g}"


def _hexdump(data: bytes) -> str:
    return data[:HEXDUMP_BYTES].hex()


def _percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = fraction * (len(ordered) - 1)
    low = math.floor(position)
    high = math.ceil(position)
    if low == high:
        return ordered[low]
    weight = position - low
    return ordered[low] * (1.0 - weight) + ordered[high] * weight


def _distance(a, b) -> float:
    return math.sqrt(sum((a[i] - b[i]) ** 2 for i in range(3)))


def _norm(vec) -> float:
    return math.sqrt(sum(value * value for value in vec))


def _dot(a, b) -> float:
    return sum(x * y for x, y in zip(a, b))


def _write_csv(path: Path, header: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=header)
        writer.writeheader()
        writer.writerows(rows)


# ---------------------------------------------------------------------------
# part 1: TR-1700 units / frame


def step_unit_clauses(path: Path) -> dict:
    """Metre length clauses and representation-context count of one STEP file."""
    text = path.read_text(encoding="latin-1")
    si = sorted({f"SI_UNIT({m.group(1).strip()},.METRE.)"
                 for m in _SI_METRE_RE.finditer(text)})
    conv = sorted({f"CONVERSION_BASED_UNIT('{m.group(1).strip()}')"
                   for m in _CONV_METRE_RE.finditer(text)})
    contexts = len(_GRC_RE.findall(text))
    return {
        "si": si,
        "conversion": conv,
        "contexts": contexts,
        "clauses": "; ".join(si + conv),
        "declared": sof.declared_unit_scale(" ".join(si + conv)),
    }


def _pairing_records(leaves: list[dict], groups: dict, stems: dict) -> list[dict]:
    """Leaves with their centre and candidate solid indices (dyn-46 grouping)."""
    records = []
    for leaf in leaves:
        centre = (
            bbox_center(leaf["world_bbox"])
            if leaf["world_bbox"] is not None else None
        )
        names = set(stems.get(leaf["part_name"].lower(), set()))
        names.add(leaf["part_name"])
        candidates = sorted({
            entry[0]
            for name in names
            for entry in groups.get(name.lower(), [])
        })
        records.append({
            "leaf": leaf,
            "centre": centre,
            "candidates": candidates,
        })
    return records


def _pair_with(records: list[dict], solids_by_index: dict,
               leaf_scale: float, oracle_scale: float,
               shift) -> list[dict]:
    """Hungarian pairing of ``leaf_scale * centre + shift`` vs scaled solids.

    Mirrors :func:`eval_assembly_graph.pair_leaves` (same candidate sets, same
    padded assignment), only the cost centre transform differs.
    """
    out = [
        {**record, "status": "no-pose", "distance": None, "oracle_centre": None}
        for record in records
    ]
    by_key: dict[tuple, list[dict]] = collections.defaultdict(list)
    for record in out:
        if record["centre"] is None:
            continue
        if not record["candidates"]:
            record["status"] = "no-oracle-solid"
            continue
        by_key[tuple(record["candidates"])].append(record)
    for key in sorted(by_key):
        group = by_key[key]
        costs = []
        for record in group:
            centre = tuple(
                leaf_scale * record["centre"][i] + shift[i] for i in range(3)
            )
            row = []
            for index in key:
                bbox = solids_by_index[index][1]
                if bbox is None:
                    row.append(eag._NO_PAIR)
                    continue
                oracle = tuple(
                    (bbox[0][i] + bbox[1][i]) / 2.0 * oracle_scale
                    for i in range(3)
                )
                row.append(_distance(centre, oracle))
            costs.append(row)
        assigned = eag._assign(costs)
        for row_index, record in enumerate(group):
            column = assigned[row_index]
            if column < 0 or costs[row_index][column] >= eag._NO_PAIR:
                record["status"] = "unpaired"
                continue
            bbox = solids_by_index[key[column]][1]
            record.update({
                "status": "paired",
                "distance": costs[row_index][column],
                "oracle_centre": tuple(
                    (bbox[0][i] + bbox[1][i]) / 2.0 * oracle_scale
                    for i in range(3)
                ),
            })
    return out


def _row(assembly: str, hypothesis: str, units: dict, join_scale,
         leaf_scale: float, oracle_scale: float, shift, records: list[dict],
         note: str = "") -> dict:
    paired = [record for record in records if record["status"] == "paired"]
    distances = [record["distance"] for record in paired]
    return {
        "assembly": assembly,
        "hypothesis": hypothesis,
        "step_unit_clauses": units["clauses"],
        "declared_unit_scale": _fmt(units["declared"][0]),
        "join_scale": "" if join_scale is None else _fmt(join_scale),
        "leaf_scale": _fmt(leaf_scale),
        "oracle_scale": _fmt(oracle_scale),
        "shift_mm": _fmt(_norm(shift)),
        "leaves": len(records),
        "paired": len(paired),
        "within_1mm": sum(1 for value in distances if value <= 1.0),
        "within_5mm": sum(1 for value in distances if value <= 5.0),
        "p10_mm": _fmt(_percentile(distances, 0.10)),
        "p50_mm": _fmt(_percentile(distances, 0.50)),
        "p90_mm": _fmt(_percentile(distances, 0.90)),
        "note": note,
    }


def run_tr1700_units(args) -> int:
    solids_all = sof.load_oracle_jsonl(args.oracle)
    join_rows = list(csv.DictReader(args.join.open(newline="")))
    snapshots = sorted(args.w9_dir.rglob("*.CATProduct"))
    by_stem = {path.stem: path for path in snapshots}
    steps = [args.assembly] if args.assembly else sorted(p32.JOIN_ROOTS)
    cache_dir = args.cache_dir
    if cache_dir is not None:
        cache_dir.mkdir(parents=True, exist_ok=True)
    rows: list[dict] = []
    for step in steps:
        root = p32.JOIN_ROOTS[step]
        if root not in by_stem:
            print(f"  {step}: root product {root!r} not found", flush=True)
            continue
        cache_path = cache_dir / f"{step}.leaves.json" if cache_dir else None
        leaves = None
        if cache_path is not None and cache_path.is_file():
            leaves = json.loads(cache_path.read_text(encoding="utf-8"))
        if leaves is None:
            with eag.deadline(args.timeout):
                graph = build_assembly_graph(by_stem[root])
                leaves = flatten(graph)
            if cache_path is not None:
                cache_path.write_text(json.dumps(leaves), encoding="utf-8")
        step_solids = [solid for solid in solids_all if solid.step_file == step]
        scale, _frame = eag.assembly_frame(step, step_solids)
        groups = eag.oracle_groups(solids_all, step)
        stems = eag.join_stems(join_rows, step)
        solids_by_index = {
            index: (solid, bbox)
            for entries in groups.values()
            for index, solid, bbox in entries
        }
        units = step_unit_clauses(args.steps_dir / f"{step}.stp")
        records = _pairing_records(leaves, groups, stems)
        zero = (0.0, 0.0, 0.0)

        baseline = _pair_with(records, solids_by_index, 1.0, scale, zero)
        rows.append(_row(step, "baseline", units, p32.JOIN_SCALES.get(step),
                         1.0, scale, zero, baseline))
        declared = units["declared"][0]
        rows.append(_row(step, "declared-unit", units, p32.JOIN_SCALES.get(step),
                         1.0, declared, zero, _pair_with(
                             records, solids_by_index, 1.0, declared, zero)))
        for label, leaf_factor, oracle_factor in (
            ("oracle-x1e3", 1.0, 1e3),
            ("oracle-x1e-3", 1.0, 1e-3),
            ("leaf-x1e3", 1e3, 1.0),
            ("leaf-x1e-3", 1e-3, 1.0),
        ):
            leaf_scale = leaf_factor
            oracle_scale = scale * oracle_factor
            rows.append(_row(
                step, label, units, p32.JOIN_SCALES.get(step), leaf_scale,
                oracle_scale, zero,
                _pair_with(records, solids_by_index, leaf_scale, oracle_scale,
                           zero)))

        # Least-squares scale of the baseline pairs: leaf ~ s * oracle_raw.
        pairs = [
            (record["centre"], record["oracle_centre"])
            for record in baseline
            if record["status"] == "paired"
        ]
        numerator = sum(_dot(leaf, oracle) for leaf, oracle in pairs)
        denominator = sum(_dot(oracle, oracle) for _leaf, oracle in pairs)
        fitted = numerator / denominator if denominator else scale
        rows.append(_row(
            step, "best-fit-scale", units, p32.JOIN_SCALES.get(step), 1.0,
            fitted, zero,
            _pair_with(records, solids_by_index, 1.0, fitted, zero),
            note=f"least-squares scale {fitted:.12g}"))

        # Translation-only alignment: the mean residual of the baseline pairs.
        if pairs:
            shift = tuple(
                sum(oracle[i] - leaf[i] for leaf, oracle in pairs) / len(pairs)
                for i in range(3)
            )
        else:
            shift = zero
        rows.append(_row(
            step, "centroid-shift", units, p32.JOIN_SCALES.get(step), 1.0,
            scale, shift,
            _pair_with(records, solids_by_index, 1.0, scale, shift),
            note="shift ({:.6g}, {:.6g}, {:.6g}) mm".format(*shift)))
        print(f"  {step}: {len(leaves)} leaves, baseline paired "
              f"{sum(1 for r in baseline if r['status'] == 'paired')}", flush=True)
    _write_csv(DATA_DIR / ASSEMBLIES_CSV, ASSEMBLIES_HEADER, rows)
    print(f"tr1700-units: {len(rows)} rows -> {DATA_DIR / ASSEMBLIES_CSV}")
    return 0


# ---------------------------------------------------------------------------
# part 2: 129-byte records


def _window_norms(doubles) -> list[float]:
    return [sum(doubles[i + k] ** 2 for k in range(4)) for i in range(12)]


def _unit_windows(doubles) -> list[int]:
    return [i for i, norm2 in enumerate(_window_norms(doubles))
            if abs(norm2 - 1.0) <= UNIT_EPS]


def _cross(a, b) -> tuple:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _matrix_from_quaternion(q) -> list[tuple]:
    w, x, y, z = q
    return [
        (1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)),
        (2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)),
        (2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)),
    ]


def _close(a, b) -> bool:
    return _distance(a, b) <= 1e-6


def _frame_match(doubles, matrices: list) -> str:
    """How the (A, B, A x B) frame of a record matches a document rotation.

    Only non-identity 8d81 rotation matrices are considered (an identity
    matrix matches every permutation, so it distinguishes nothing).  The
    frame is right-handed by construction, so only the cyclic row/column
    orders can match; ``row-cycle`` is ``(R1, R2, R0)`` and ``col-identity``
    is ``(C0, C1, C2)``.
    """
    a = doubles[3:6]
    b = doubles[6:9]
    c = _cross(a, b)
    for matrix in matrices:
        if max(abs(matrix[i][j] - (1.0 if i == j else 0.0))
               for i in range(3) for j in range(3)) <= 1e-6:
            continue
        rows = list(matrix)
        cols = [tuple(matrix[j][i] for j in range(3)) for i in range(3)]
        if _close(a, rows[0]) and _close(b, rows[1]) and _close(c, rows[2]):
            return "row-identity"
        if _close(a, rows[1]) and _close(b, rows[2]) and _close(c, rows[0]):
            return "row-cycle"
        if _close(a, rows[2]) and _close(b, rows[0]) and _close(c, rows[1]):
            return "row-cycle2"
        if _close(a, cols[0]) and _close(b, cols[1]) and _close(c, cols[2]):
            return "col-identity"
        if _close(a, cols[1]) and _close(b, cols[2]) and _close(c, cols[0]):
            return "col-cycle"
        if _close(a, cols[2]) and _close(b, cols[0]) and _close(c, cols[1]):
            return "col-cycle2"
    return "none"


def _classify(doubles) -> tuple[str, str]:
    q = doubles[3:7]
    norm2 = sum(value * value for value in q)
    if not all(math.isfinite(value) for value in doubles):
        return "nonfinite", "nonfinite"
    if norm2 < 1e-12:
        return "zero", "zero"
    if abs(norm2 - 1.0) <= UNIT_EPS:
        return "unit", "quaternion-unit"
    a = doubles[3:6]
    b = doubles[6:9]
    if (abs(_norm(a) - 1.0) <= UNIT_EPS
            and abs(_norm(b) - 1.0) <= UNIT_EPS
            and abs(_dot(a, b)) <= UNIT_EPS):
        return ("near-unit" if abs(norm2 - 1.0) < NEAR_UNIT_EPS else "non-unit",
                "two-row-frame: d6 is B0, not qz")
    windows = _unit_windows(doubles)
    if windows:
        return ("near-unit" if abs(norm2 - 1.0) < NEAR_UNIT_EPS else "non-unit",
                "quaternion-window-" + ";".join(str(w) for w in windows))
    axis = doubles[3:6]
    if abs(_norm(axis) - 1.0) <= 1e-6 and abs(doubles[6]) <= 2 * math.pi + 1e-9:
        return "non-unit", "axis-angle-or-3vec-plus-w"
    return ("near-unit" if abs(norm2 - 1.0) < NEAR_UNIT_EPS else "non-unit",
            "non-quaternion")


def scan_129b(data: bytes, document: str, matrices: list) -> list[dict]:
    """Every ``b50327``/``b51327`` marker of one document, in byte order."""
    records: list[dict] = []
    index = 0
    while index <= len(data) - RECORD_BYTES:
        if data[index:index + 2] in MARKERS and data[index + 2] == 0x27:
            marker = data[index:index + 3].hex()
            separator_ok = data[index + 8] == SEPARATOR
            oid = struct.unpack_from("<I", data, index + 4)[0]
            doubles = list(struct.unpack_from("<15d", data, index + 9))
            classification, hypothesis = _classify(doubles)
            q = doubles[3:7]
            norm = _norm(q)
            a = doubles[3:6]
            b = doubles[6:9]
            a_norm = _norm(a)
            b_norm = _norm(b)
            ab_dot = _dot(a, b)
            row_frame = int(
                abs(a_norm - 1.0) <= UNIT_EPS
                and abs(b_norm - 1.0) <= UNIT_EPS
                and abs(ab_dot) <= UNIT_EPS
            )
            records.append({
                "marker": marker,
                "document": document,
                "record_index": len(records),
                "offset": index,
                "oid": oid,
                "header_hex": data[index:index + 9].hex(),
                "separator_ok": int(separator_ok),
                "doubles": doubles,
                "classification": classification,
                "unit_windows": ";".join(str(w) for w in _unit_windows(doubles)),
                "hypothesis": hypothesis,
                "a_norm": a_norm,
                "b_norm": b_norm,
                "ab_dot": ab_dot,
                "row_frame": row_frame,
                "quaternion_unit": int(abs(norm - 1.0) <= UNIT_EPS),
                "frame_match": _frame_match(doubles, matrices),
                "q_norm": norm,
                "q_norm2": sum(value * value for value in q),
                "hexdump64": (
                    _hexdump(data[index:])
                    if classification != "unit" else ""
                ),
            })
            index += RECORD_BYTES if separator_ok else 1
        else:
            index += 1
    for position, record in enumerate(records):
        end = record["offset"] + RECORD_BYTES
        record["prev_gap"] = (
            record["offset"] - (records[position - 1]["offset"] + RECORD_BYTES)
            if position else None
        )
        record["next_gap"] = (
            records[position + 1]["offset"] - end
            if position + 1 < len(records) else None
        )
    return records


def _record_row(record: dict) -> dict:
    doubles = record["doubles"]
    row = {
        "marker": record["marker"],
        "document": record["document"],
        "record_index": record["record_index"],
        "offset": record["offset"],
        "oid": record["oid"],
        "prev_gap": "" if record["prev_gap"] is None else record["prev_gap"],
        "next_gap": "" if record["next_gap"] is None else record["next_gap"],
        "header_hex": record["header_hex"],
        "separator_ok": record["separator_ok"],
        "tx": f"{doubles[0]:.17g}",
        "ty": f"{doubles[1]:.17g}",
        "tz": f"{doubles[2]:.17g}",
        "q0": f"{doubles[3]:.17g}",
        "q1": f"{doubles[4]:.17g}",
        "q2": f"{doubles[5]:.17g}",
        "q3": f"{doubles[6]:.17g}",
        "q_norm": f"{record['q_norm']:.17g}",
        "q_norm2": f"{record['q_norm2']:.17g}",
        "norm_error": f"{abs(record['q_norm'] - 1.0):.17g}",
        "a_norm": f"{record['a_norm']:.17g}",
        "b_norm": f"{record['b_norm']:.17g}",
        "ab_dot": f"{record['ab_dot']:.17g}",
        "row_frame": record["row_frame"],
        "quaternion_unit": record["quaternion_unit"],
        "classification": record["classification"],
        "unit_windows": record["unit_windows"],
        "hypothesis": record["hypothesis"],
        "frame_match": record["frame_match"],
        "hexdump64": record["hexdump64"],
    }
    for index in range(8):
        row[f"extra{index}"] = f"{doubles[7 + index]:.17g}"
    return row


def run_records_129b(args) -> int:
    rows = list(csv.DictReader(MANIFEST.open(newline="")))
    products = eag.select_dev_products(rows)
    records: list[dict] = []
    documents = 0
    for row in products:
        path = args.corpus_root / row["local_path"]
        try:
            data = path.read_bytes()
        except OSError:
            continue
        documents += 1
        matrices = [
            _matrix_from_quaternion(record["quaternion"])
            for record in fa.parse_position_matrix_records(data)
        ]
        records.extend(scan_129b(data, row["path"], matrices))
    _write_csv(DATA_DIR / RECORDS_CSV, RECORDS_HEADER,
               [_record_row(record) for record in records])
    counts = collections.Counter(record["classification"] for record in records)
    print(f"129b: {len(records)} records in {documents} documents "
          f"({dict(sorted(counts.items()))}) -> {DATA_DIR / RECORDS_CSV}")
    return 0


# ---------------------------------------------------------------------------
# CLI


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Forensics of the TR-1700 unit/frame mismatch and the 129-byte "
            "non-unit placement records."
        )
    )
    parser.add_argument("--tr1700-units", action="store_true")
    parser.add_argument("--records-129b", action="store_true")
    parser.add_argument("--timeout", type=float, default=1200.0)
    parser.add_argument("--corpus-root", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--w9-dir", type=Path, default=DEFAULT_W9)
    parser.add_argument("--steps-dir", type=Path, default=DEFAULT_STEPS)
    parser.add_argument("--oracle", type=Path, default=DEFAULT_ORACLE)
    parser.add_argument("--join", type=Path, default=DEFAULT_JOIN)
    parser.add_argument("--assembly", default="")
    parser.add_argument("--cache-dir", type=Path, default=None,
                        help="optional leaf cache directory (runtime scratch)")
    args = parser.parse_args(argv)
    if not args.tr1700_units and not args.records_129b:
        args.tr1700_units = args.records_129b = True
    status = 0
    if args.tr1700_units:
        status |= run_tr1700_units(args)
    if args.records_129b:
        status |= run_records_129b(args)
    return status


if __name__ == "__main__":
    sys.exit(main())
