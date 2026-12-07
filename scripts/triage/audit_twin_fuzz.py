#!/usr/bin/env python3
"""Differential fuzz of the Python/Rust twin pairs (dyn-47 brep audit).

Two twin pairs are compared over seeded random inputs (CI-safe synthetic
bytes only: no corpus file, no CATIA binary is read):

- ``seebody_gp``: ``catpart.geometry.seebody_gp.scan_part`` against
  ``port::geometry::seebody_gp::scan_part``;
- ``spec_tree``: ``catpart.parametric.scan_spec_tree`` against
  ``port::parametric::spec_tree::scan_spec_tree``.

Inputs start from the existing parity fixtures/generators (the compact
see-body fixture builders of ``tests/test_seebody_gp.py`` and the
committed ``port/tests/fixtures/spec_tree_parity.json`` bytes) and are
then mutated by a seeded RNG (byte flips, truncations, insertions,
splices and tail garbage), so the fuzz lands on the parsing edges the
plain fixtures never reach.

The Rust side runs through a temporary integration test written under
``port/tests/`` and removed afterwards; its per-input outcome is written
to a file (panic is an outcome, not a harness abort: every call is wrapped
in ``catch_unwind``). The comparison covers the fields both twins share
(``seebody_gp``'s Python-only face-id side channel is excluded). The
committed CSV is ``docs/evidence/data/brep-audit-twin-fuzz.csv``.

Usage::

    python scripts/triage/audit_twin_fuzz.py                 # 500 cases/pair
    python scripts/triage/audit_twin_fuzz.py --cases 50 --keep
"""

from __future__ import annotations

import argparse
import json
import os
import random
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT = REPO_ROOT / "docs" / "evidence" / "data" / "brep-audit-twin-fuzz.csv"
PARITY_FIXTURES = REPO_ROOT / "port" / "tests" / "fixtures" / "spec_tree_parity.json"
PORT_DIR = REPO_ROOT / "port"
TMP_RUST_TEST = PORT_DIR / "tests" / "audit_twin_fuzz_tmp.rs"
DEFAULT_SEED = 20261207
DEFAULT_CASES = 500
CSV_HEADER = (
    "twin,cases,divergences,seed,first_divergence_hex,first_divergence_detail"
)

SHAPES = {0: 3, 1: 0, 2: 1, 3: 2}
TETRA = [(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (0.0, 10.0, 0.0), (0.0, 0.0, 10.0)]
TETRA_TRIS = [(0, 2, 1), (0, 1, 3), (1, 2, 3), (0, 3, 2)]
SIX = [
    (0.0, 0.0, 0.0),
    (10.0, 0.0, 0.0),
    (0.0, 10.0, 0.0),
    (0.0, 0.0, 10.0),
    (10.0, 10.0, 0.0),
    (5.0, 5.0, 10.0),
]


# ---------------------------------------------------------------------------
# See-body seed generators (the tests/test_seebody_gp.py fixture builders)
# ---------------------------------------------------------------------------


def lcp_node(points, slots, count_first: bool = False) -> bytes:
    n_verts = len(points)
    assert len(slots) == n_verts
    floats: list[float] = []
    for point, slot in zip(points, slots):
        shape = SHAPES[slot]
        if shape == 3:
            floats += list(point)
        elif shape == 2:
            floats += [point[1], point[2]]
        elif shape == 1:
            floats += [point[2]]
    out = b"\x04\x04\xfd\xff"
    if count_first:
        out += b"\xff\xff\x00\xff" + struct.pack("<I", 3 * n_verts)
    else:
        out += b"\xff\xff\x02\x00"
        if 3 * n_verts <= 255:
            out += bytes([3 * n_verts])
        else:
            out += b"\xff" + struct.pack("<I", 3 * n_verts)
    out += b"\x11" * 5 + b"\xa5\xd4\x68\x53\x00"
    table = bytearray((n_verts + 3) // 4)
    for i, slot in enumerate(slots):
        table[i // 4] |= slot << (2 * (i % 4))
    out += bytes(table) + struct.pack("<I", len(floats))
    out += b"".join(struct.pack("<f", value) for value in floats)
    return out


def face_record(tris, n_verts: int, color=None, tail: bytes = b"\x00") -> bytes:
    width = 1 if n_verts <= 255 else 2
    out = b""
    if color is not None:
        r, g, b = color
        out += b"\x30\x04\x04\xff\xff" + bytes([b, g, r])
    out += b"\x51" + struct.pack("<I", 1) + b"\x02\x00\x33\x32" + b"\x22" * 40
    out += struct.pack(">H", 3) + bytes([len(tris), 0, 0]) + b"\x33" * 8
    for tri in tris:
        for vertex in tri:
            out += bytes([vertex]) if width == 1 else struct.pack(">H", vertex)
    return out + tail


def _refs(values, width: int) -> bytes:
    return b"".join(
        bytes([value]) if width == 1 else struct.pack(">H", value) for value in values
    )


def a_record(strips, fans, tris, extra: int = 0xFFFF) -> bytes:
    out = b"\x30\x04\x04\xff\xff\x10\x20\x30\x50" + struct.pack("<I", 2)
    out += struct.pack("<H", extra) + b"\x22" * 40 + b"\x00\x00"
    out += bytes([len(tris), len(strips), len(fans)]) + b"\x77\x77"
    out += _refs([v for tri in tris for v in tri], 1)
    for family in (strips, fans):
        if family:
            out += _refs([len(loop) for loop in family], 1)
            out += _refs([v for loop in family for v in loop], 1)
    return out + b"\x00"


def a51_record(strips, fans, tris) -> bytes:
    out = b"\x30\x04\x04\xff\xff\x10\x20\x30\x51" + struct.pack("<I", 3)
    out += struct.pack("<H", 0) + b"\x22" * 40 + b"\x00\x03"
    out += bytes([len(tris), len(strips), len(fans)]) + b"\x44" * 8
    out += _refs([v for tri in tris for v in tri], 1)
    for family in (strips, fans):
        if family:
            out += bytes(len(loop) for loop in family)
            out += _refs([v for loop in family for v in loop], 1)
    return out + b"\x00"


def b_record(tris, strips) -> bytes:
    out = b"\x30\x04\x04\xff\xff\x10\x20\x30\x50" + struct.pack("<I", 4)
    out += struct.pack("<H", 0xFFFF) + b"\x22" * 40 + b"\x00\x00\xff"
    out += struct.pack("<H", len(tris)) + b"\x77\x77"
    out += struct.pack("<H", len(strips)) + struct.pack("<H", 1)
    out += _refs([v for tri in tris for v in tri], 1)
    if strips:
        out += _refs([len(loop) for loop in strips], 1)
        out += _refs([v for loop in strips for v in loop], 1)
    return out + b"\x00"


def bare51_record(tris, rec_id: int = 6) -> bytes:
    out = b"\x51" + struct.pack("<I", rec_id) + b"\x02\x00\x33\x32" + b"\x22" * 40
    out += struct.pack(">H", 3) + bytes([len(tris), 0, 0]) + b"\x33" * 8
    out += _refs([v for tri in tris for v in tri], 1)
    return out + b"\x00"


def seebody_seed_pool() -> list[bytes]:
    """Every base see-body fixture family (the tests/test_seebody_gp.py
    builders); shared with the parity-fixture generator."""
    seeds = [
        lcp_node(TETRA, [0, 0, 0, 0]) + face_record(TETRA_TRIS, 4),
        lcp_node(TETRA, [0, 0, 0, 0])
        + face_record(TETRA_TRIS, 4, color=(0x30, 0x20, 0x10)),
        lcp_node(TETRA, [1, 0, 0, 0]) + face_record(TETRA_TRIS, 4),
        lcp_node(SIX, [0] * 6) + a_record([(0, 1, 2, 3), (3, 4, 5)], [(5, 0, 3)], []),
        lcp_node(SIX, [0] * 6) + a51_record([(0, 1, 2, 3), (3, 4, 5)], [(5, 0, 3)], []),
        lcp_node(SIX, [0] * 6) + b_record([(5, 0, 3)], [(0, 1, 2, 3)]),
        lcp_node(SIX, [0] * 6) + bare51_record([(1, 2, 3), (0, 2, 3)]),
        lcp_node(TETRA, [0, 0, 0, 0], count_first=True) + face_record(TETRA_TRIS, 4),
        lcp_node(TETRA, [0, 0, 0, 0])
        + b"\xb0\x04\x04\xff\xd9\x00\xff\xff"
        + bare51_record([(1, 2, 3), (0, 2, 3)]),
    ]
    many = [(float(i), float(i % 7), float(i % 3)) for i in range(300)]
    seeds.append(lcp_node(many, [i % 4 for i in range(300)]) + face_record([(0, 1, 2)], 300))
    return seeds


def seebody_seeds(rng: random.Random) -> list[bytes]:
    seeds = seebody_seed_pool()
    return [seeds[rng.randrange(len(seeds))] for _ in range(16)]


# ---------------------------------------------------------------------------
# Spec-tree seeds (the committed parity fixtures + generated records)
# ---------------------------------------------------------------------------


def framed(name: str) -> bytes:
    raw = name.encode("ascii")
    return bytes((len(raw) + 1,)) + raw


def spec_tree_seeds(rng: random.Random) -> list[bytes]:
    seeds: list[bytes] = []
    if PARITY_FIXTURES.is_file():
        document = json.loads(PARITY_FIXTURES.read_text(encoding="utf-8"))
        for fixture in document.get("fixtures", []):
            try:
                seeds.append(bytes.fromhex(fixture["hex"]))
            except ValueError:
                continue
    skeleton = bytes.fromhex("80000000e8c00701")
    seeds.append(b"\x00\x07Sketch")
    seeds.append(
        b"\xfe" + framed("EdgeFillet_Radius") + skeleton + b"\xe6" + struct.pack("<d", 2.5)
    )
    seeds.append(
        b"\xfe"
        + framed("Hole_Depth")
        + bytes.fromhex("81e9010002000401")
        + b"\xe6"
        + struct.pack("<d", 7.0)
    )
    seeds.append(framed("_RepresentedBy") + framed("Geometry"))
    return [seeds[rng.randrange(len(seeds))] for _ in range(16)] if seeds else []


# ---------------------------------------------------------------------------
# Mutations
# ---------------------------------------------------------------------------


def mutate(data: bytes, rng: random.Random) -> bytes:
    out = bytearray(data)
    for _ in range(rng.randrange(1, 4)):
        op = rng.randrange(6)
        if op == 0 and out:  # byte flip
            position = rng.randrange(len(out))
            out[position] ^= 1 << rng.randrange(8)
        elif op == 1 and out:  # interesting byte
            out[rng.randrange(len(out))] = rng.choice(
                (0x00, 0xFF, 0x51, 0x50, 0x04, 0x30, 0x20, 0xB0, 0xFE, 0xE6)
            )
        elif op == 2 and out:  # truncate
            del out[rng.randrange(len(out)):]
        elif op == 3:  # insert random bytes
            position = rng.randrange(len(out) + 1)
            out[position:position] = bytes(
                rng.randrange(256) for _ in range(rng.randrange(1, 8))
            )
        elif op == 4 and out:  # duplicate a slice
            start = rng.randrange(len(out))
            end = min(len(out), start + rng.randrange(1, 16))
            position = rng.randrange(len(out) + 1)
            out[position:position] = out[start:end]
        else:  # tail garbage
            out += bytes(rng.randrange(256) for _ in range(rng.randrange(1, 16)))
    return bytes(out)


# ---------------------------------------------------------------------------
# Python outcomes
# ---------------------------------------------------------------------------


def _bits(value: float) -> str:
    return f"{struct.unpack('<Q', struct.pack('<d', value))[0]:016x}"


def norm_seebody(scan) -> str:
    if scan is None:
        return "NONE"
    fields = [
        "OK",
        str(scan.nodes),
        str(scan.records_total),
        str(scan.records_exact_close),
        str(scan.records_accepted),
        str(scan.degenerate_filtered),
    ]
    for vertex in scan.vertices:
        fields.append("v" + ",".join(_bits(component) for component in vertex))
    for triangle in scan.triangles:
        fields.append("t" + ",".join(str(index) for index in triangle))
    for color in scan.tri_colors:
        fields.append("c" + ",".join(str(channel) for channel in color))
    return "|".join(fields)


def norm_spec(tree) -> str:
    fields = []
    for item in tree.items:
        value = "-" if item.value is None else _bits(item.value)
        fields.append(
            "|".join(
                (
                    str(item.offset),
                    item.kind,
                    item.confidence,
                    item.tag or "-",
                    value,
                    item.name.encode("utf-8").hex(),
                )
            )
        )
    return ";".join(fields)


def python_outcome(twin: str, data: bytes) -> str:
    if twin == "seebody_gp":
        from catpart.geometry import seebody_gp

        return norm_seebody(seebody_gp.scan_part(data))
    from catpart.parametric import scan_spec_tree

    return norm_spec(scan_spec_tree(data))


# ---------------------------------------------------------------------------
# Rust side
# ---------------------------------------------------------------------------

RUST_TEST = r'''//! TEMPORARY differential-fuzz driver written by
//! scripts/triage/audit_twin_fuzz.py; removed after the run.
use std::io::Write as _;

fn hex_bytes(hex: &str) -> Vec<u8> {
    assert!(hex.len() % 2 == 0);
    (0..hex.len())
        .step_by(2)
        .map(|i| u8::from_str_radix(&hex[i..i + 2], 16).unwrap())
        .collect()
}

fn seebody_outcome(data: &[u8]) -> String {
    match port::geometry::seebody_gp::scan_part(data) {
        None => "NONE".to_string(),
        Some(scan) => {
            let mut fields = vec![
                "OK".to_string(),
                scan.nodes.to_string(),
                scan.records_total.to_string(),
                scan.records_exact_close.to_string(),
                scan.records_accepted.to_string(),
                scan.degenerate_filtered.to_string(),
            ];
            for v in &scan.vertices {
                fields.push(format!("v{:016x},{:016x},{:016x}", v.0.to_bits(), v.1.to_bits(), v.2.to_bits()));
            }
            for t in &scan.triangles {
                fields.push(format!("t{},{},{}", t.0, t.1, t.2));
            }
            for c in &scan.tri_colors {
                fields.push(format!("c{},{},{}", c[0], c[1], c[2]));
            }
            fields.join("|")
        }
    }
}

fn spec_outcome(data: &[u8]) -> String {
    let document = port::parametric::spec_tree::scan_spec_tree(data).to_document();
    let mut fields = Vec::new();
    for item in &document.items {
        let value = item
            .value
            .map(|v| format!("{:016x}", v.to_bits()))
            .unwrap_or_else(|| "-".to_string());
        let name: String = item.name.bytes().map(|b| format!("{:02x}", b)).collect();
        fields.push(format!(
            "{}|{}|{}|{}|{}|{}",
            item.offset,
            item.kind.as_str(),
            item.confidence.as_str(),
            item.tag.as_deref().unwrap_or("-"),
            value,
            name
        ));
    }
    fields.join(";")
}

#[test]
fn audit_fuzz() {
    let mode = std::env::var("AUDIT_FUZZ_MODE").unwrap();
    let input = std::fs::read_to_string(std::env::var("AUDIT_FUZZ_INPUT").unwrap()).unwrap();
    let mut output = std::fs::File::create(std::env::var("AUDIT_FUZZ_OUT").unwrap()).unwrap();
    std::panic::set_hook(Box::new(|_| {}));
    for line in input.lines() {
        let data = hex_bytes(line);
        let outcome = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
            if mode == "seebody_gp" { seebody_outcome(&data) } else { spec_outcome(&data) }
        }));
        let text = match outcome {
            Ok(text) => text,
            Err(_) => "PANIC".to_string(),
        };
        writeln!(output, "{text}").unwrap();
    }
}
'''


def run_rust(twin: str, cases: list[bytes], workdir: Path) -> list[str]:
    cargo = shutil.which("cargo")
    if cargo is None:
        raise SystemExit("cargo not found: the twin comparison needs the Rust toolchain")
    input_path = workdir / f"{twin}-inputs.txt"
    output_path = workdir / f"{twin}-outputs.txt"
    input_path.write_text("".join(data.hex() + "\n" for data in cases), encoding="utf-8")
    TMP_RUST_TEST.write_text(RUST_TEST, encoding="utf-8")
    env = dict(os.environ)
    env.update(
        {
            "AUDIT_FUZZ_MODE": twin,
            "AUDIT_FUZZ_INPUT": str(input_path),
            "AUDIT_FUZZ_OUT": str(output_path),
            "CARGO_BUILD_JOBS": "2",
            "RUSTC_WRAPPER": "",
        }
    )
    try:
        proc = subprocess.run(
            [cargo, "test", "--locked", "--test", "audit_twin_fuzz_tmp", "audit_fuzz", "--", "--nocapture"],
            cwd=PORT_DIR,
            env=env,
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            raise SystemExit(
                f"cargo test failed for {twin} (exit {proc.returncode}):\n"
                f"{proc.stdout[-4000:]}\n{proc.stderr[-4000:]}"
            )
        return output_path.read_text(encoding="utf-8").splitlines()
    finally:
        TMP_RUST_TEST.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------


def _first_difference(expected: str, actual: str) -> str:
    if actual == "PANIC":
        return "Rust twin panicked where Python returned a value"
    left = expected.split("|")
    right = actual.split("|")
    for index, (mine, theirs) in enumerate(zip(left, right)):
        if mine != theirs:
            return f"field {index}: python={mine!r} rust={theirs!r}"
    return f"length: python={len(left)} rust={len(right)}"


def fuzz_pair(twin: str, cases: int, seed: int, workdir: Path) -> dict:
    rng = random.Random(seed)
    seeds = seebody_seeds(rng) if twin == "seebody_gp" else spec_tree_seeds(rng)
    inputs = [mutate(seeds[rng.randrange(len(seeds))], rng) for _ in range(cases)]
    expected = [python_outcome(twin, data) for data in inputs]
    actual = run_rust(twin, inputs, workdir)
    if len(actual) != len(inputs):
        raise SystemExit(f"{twin}: Rust produced {len(actual)} outcomes for {len(inputs)} inputs")
    divergences = [
        index for index, (mine, theirs) in enumerate(zip(expected, actual)) if mine != theirs
    ]
    first_hex = inputs[divergences[0]].hex() if divergences else ""
    first_detail = (
        f"case {divergences[0]}: {_first_difference(expected[divergences[0]], actual[divergences[0]])}"
        if divergences
        else ""
    )
    print(
        f"{twin}: {len(inputs)} cases, {len(divergences)} divergence(s)"
        + (f"; {first_detail}" if divergences else ""),
        file=sys.stderr,
    )
    return {
        "twin": twin,
        "cases": len(inputs),
        "divergences": len(divergences),
        "seed": seed,
        "first_divergence_hex": first_hex,
        "first_divergence_detail": first_detail.replace("\n", " "),
    }


def write_csv(rows: list[dict], path: Path) -> None:
    import csv

    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_HEADER.split(","))
        writer.writeheader()
        writer.writerows(rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cases", type=int, default=DEFAULT_CASES)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument(
        "--twin", choices=("seebody_gp", "spec_tree"), action="append", default=None
    )
    parser.add_argument("--keep", action="store_true", help="keep the temp inputs")
    parser.add_argument("--no-write", action="store_true", help="do not write the CSV")
    args = parser.parse_args(argv)

    twins = args.twin or ["seebody_gp", "spec_tree"]
    workdir = Path(tempfile.mkdtemp(prefix="brep-audit-fuzz-"))
    try:
        rows = [fuzz_pair(twin, args.cases, args.seed, workdir) for twin in twins]
        if not args.no_write:
            existing: list[dict] = []
            if args.out.is_file() and twins != ["seebody_gp", "spec_tree"]:
                import csv

                with args.out.open(newline="", encoding="utf-8") as handle:
                    existing = [
                        row
                        for row in csv.DictReader(handle)
                        if row.get("twin") not in twins
                    ]
            write_csv(existing + rows, args.out)
            print(f"wrote {args.out}", file=sys.stderr)
    finally:
        if args.keep:
            print(f"kept {workdir}", file=sys.stderr)
        else:
            shutil.rmtree(workdir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
