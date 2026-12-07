#!/usr/bin/env python3
"""Regenerate ``port/tests/fixtures/spec_tree_parity.json``.

The parity data for the Rust twin of ``scan_spec_tree`` (dyn-25): a list of
synthetic byte fixtures with the Python reference decoder's expected
output, so the Rust decoder and the Python decoder can be compared over
the SAME bytes without either side owning the answer.

Why a generated JSON file and not committed binaries: the fixtures are
synthetic byte strings (no CATIA file, no corpus read), and the JSON is
reviewable in the diff and readable from both test suites -- the Rust
integration test embeds it with ``include_str!``, the Python pin test
re-runs this generator and requires the committed file byte-identical
(the ``gen_wasm_fixture_data.py`` convention: regenerate, never hand-edit).

The fixture families mirror the corpus-free Python tests
(``tests/test_spec_tree.py``) plus the layout/id patterns the spec-tree
probes pin (``tests/test_spec_tree_graph.py``): dictionary-layout names,
interleaved-layout names, f64 little-endian parameter values, ``e8``/``e9``
u16 ids, ``32 <u32>`` name-dictionary references, and truncated/garbage
input (fail-closed).

Usage::

    python scripts/triage/gen_spec_tree_parity_fixtures.py            # write in place
    python scripts/triage/gen_spec_tree_parity_fixtures.py --out PATH # write elsewhere
"""

from __future__ import annotations

import argparse
import json
import struct
from pathlib import Path

from catpart.parametric import scan_spec_tree

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT = REPO_ROOT / "port" / "tests" / "fixtures" / "spec_tree_parity.json"

#: The dominant measured prefix (dyn-14 V-02): 80 <u16> <enum> 00 e8 <u8> 07 01.
SKELETON = bytes.fromhex("80000000e8c00701")
#: The second measured skeleton family: 81 e9 <u16> <u16> 04 01.
SKELETON_E9 = bytes.fromhex("81e9010002000401")


def framed(name: str) -> bytes:
    """The framing law: length byte ``len(name) + 1`` then the name."""
    raw = name.encode("ascii")
    return bytes((len(raw) + 1,)) + raw


def framed_bytes(payload: bytes) -> bytes:
    """The framing law over raw bytes (a UTF-8 name or a malformed run)."""
    return bytes((len(payload) + 1,)) + payload


def value_record(value: float, prefix: bytes = SKELETON) -> bytes:
    return prefix + b"\xe6" + struct.pack("<d", value)


def parameter(name: str, value: float, prefix: bytes = SKELETON) -> bytes:
    return b"\xfe" + framed(name) + value_record(value, prefix)


def lcg_bytes(size: int, seed: int = 41) -> bytes:
    """Deterministic pseudo-random bytes (no corpus, no ``random`` state)."""
    state = seed
    out = bytearray()
    for _ in range(size):
        state = (state * 1103515245 + 12345) & 0x7FFFFFFF
        out.append((state >> 16) & 0xFF)
    return bytes(out)


ROBUST = (
    b"\x00\x07Sketch"
    + parameter("EdgeFillet_Radius", 2.5)
    + b"\x09Geometry"
    + parameter("Hole_Diameter", 5.0)
)

#: (name, note, bytes). Every fixture is synthetic; none is a CATIA file.
FIXTURES: list[tuple[str, str, bytes]] = [
    (
        "feature_sketch",
        "00 then a framed Sketch: feature, confirmed, offset 2",
        b"\x00\x07Sketch",
    ),
    (
        "feature_instance_suffix",
        "Sketch.1 matches the feature vocabulary with an instance suffix",
        b"\x09Sketch.1",
    ),
    (
        "unknown_name",
        "a framed non-vocabulary name: unknown, candidate, null value",
        b"\x09Geometry",
    ),
    (
        "attribute_name",
        "a leading-underscore name is an attribute family: unknown",
        framed("_RepresentedBy"),
    ),
    (
        "class_name",
        "a capitalized alphanumeric name is a class family: unknown",
        framed("CATPart"),
    ),
    (
        "parameter_edge_fillet_radius",
        "fe-marked name + skeleton + e6 f64le: parameter, value 2.5",
        parameter("EdgeFillet_Radius", 2.5),
    ),
    (
        "parameter_second_skeleton_family",
        "the 81 e9 <u16> <u16> 04 01 family also carries an e6 value",
        parameter("Hole_Depth", 7.0, SKELETON_E9),
    ),
    (
        "implausible_values_keep_names",
        "0.0, 1e30 and -1e-12 are outside the envelope: names kept, no value",
        parameter("Hole_Depth", 0.0)
        + parameter("Hole_Depth", 1e30)
        + parameter("Hole_Depth", -1e-12),
    ),
    (
        "big_endian_value_rejected",
        "2.5 big-endian reads as a denormal little-endian: no value",
        b"\xfe"
        + framed("Hole_Depth")
        + SKELETON
        + b"\xe6"
        + struct.pack(">d", 2.5),
    ),
    (
        "value_must_precede_next_name",
        "the e6 sits after the next framed name: the value is not taken",
        b"\xfe"
        + framed("Hole_Depth")
        + framed("Geometry")
        + b"\xe6"
        + struct.pack("<d", 3.0),
    ),
    (
        "value_window_bounded",
        "an e6 32 bytes after the name is outside the window",
        b"\xfe" + framed("Hole_Depth") + b"\x00" * 32 + b"\xe6" + struct.pack("<d", 3.0),
    ),
    (
        "no_fe_marker_not_parameter",
        "a plausible e6 value without the fe marker stays unknown",
        framed("Hole_Depth") + value_record(3.0),
    ),
    (
        "second_e6_tag_wins",
        "the first e6 payload is implausible, the second is 3.0",
        b"\xfe"
        + framed("Hole_Depth")
        + b"\xe6"
        + struct.pack("<d", 0.0)
        + b"\xe6"
        + struct.pack("<d", 3.0),
    ),
    (
        "truncated_value_payload",
        "an e6 with fewer than 8 payload bytes is skipped, never a panic",
        b"\xfe" + framed("Hole_Depth") + b"\xe6\x01\x02\x03",
    ),
    (
        "fe_marked_short_name",
        "an fe-marked name shorter than 4 bytes is not a parameter",
        b"\xfe" + framed("Ab1") + value_record(3.0),
    ),
    (
        "robust_mixed",
        "the Python robustness fixture: feature + 2 parameters + unknown",
        ROBUST,
    ),
    (
        "dictionary_layout_names",
        "names packed adjacently (the table layout classifier's anchor)",
        b"\x07Sketch\x06Pad.1\x09Sketch.1\x0bEdgeFillet",
    ),
    (
        "interleaved_layout_names",
        "names separated by 40 non-name bytes (the interleaved anchor)",
        b"\x07Sketch" + b"\x00" * 40 + b"\x06Pad.1",
    ),
    (
        "dictionary_reference_32_u32",
        "32 <u32le> name-dictionary references between names: names frame",
        b"\x07Sketch\x32"
        + (5).to_bytes(4, "little")
        + b"\x06Pad.1\x32"
        + (99).to_bytes(4, "little"),
    ),
    (
        "e8_e9_id_tokens",
        "80 <u16> <u16>, e8 <u16> 01 and e9 <u16> 04 01 id tokens: no names",
        bytes.fromhex("8034300000e8e0070180d14a837c") + bytes.fromhex("81e9010002000401"),
    ),
    (
        "parameter_with_e8_id",
        "parameter value behind an e8 class-id record",
        b"\xfe"
        + framed("Hole_Depth")
        + bytes.fromhex("8034300000e8e00701")
        + b"\xe6"
        + struct.pack("<d", 4.0),
    ),
    (
        "parameter_with_e9_id",
        "parameter value behind an e9 family record",
        b"\xfe"
        + framed("Hole_Depth")
        + SKELETON_E9
        + b"\xe6"
        + struct.pack("<d", 4.0),
    ),
    (
        "name_charset_boundaries",
        "dots, dashes, underscores and digits are all name bytes",
        framed("Part-1.2_A"),
    ),
    (
        "max_length_name",
        "a 39-byte name (length byte 40) is accepted",
        b"\x28" + b"A" * 39,
    ),
    (
        "too_short_run",
        "a 2-byte run promises length 3 (< 4): rejected",
        b"\x03AB",
    ),
    (
        "long_run_chunked",
        "a 70-byte run with a 71 promise: the regex chunks, nothing frames",
        b"\x47" + b"A" * 70,
    ),
    (
        "run_at_buffer_start",
        "a run at offset 0 has no room for its length byte: rejected",
        b"Sketch",
    ),
    (
        "truncated_prefix",
        "the robustness fixture cut mid-parameter: fewer items, no panic",
        ROBUST[:10],
    ),
    (
        "garbage_bytes",
        "deterministic pseudo-random bytes: fail-closed, order preserved",
        lcg_bytes(200),
    ),
    (
        "empty_input",
        "no bytes: an empty tree",
        b"",
    ),
    # ------------------------------------------------------------------
    # widened framing (F-03, dyn-42): space, parentheses and UTF-8 names
    (
        "widened_space_name",
        "a space name in a name-table chain frames: Shape 1",
        b"\x08Shape 1\x06_Name",
    ),
    (
        "widened_non_ascii_name",
        "a UTF-8 name (Pi\u00e8ce1) frames beside its table neighbour",
        b"\x08Pi\xc3\xa8ce1\x0b_ViewsList",
    ),
    (
        "widened_parenthesised_name",
        "a parenthesised name (Face_generated(BCP1)) frames",
        b"\x15Face_generated(BCP1)\x08_Shapes",
    ),
    (
        "widened_mixed_charset",
        "space + parentheses + digits in one name: SP02_BETA_TUBE (1)",
        b"\x13SP02_BETA_TUBE (1)\x0c_Connectors",
    ),
    (
        "widened_constraint_name",
        "an assembly constraint name with a space: Surface contact.1",
        b"\x12Surface contact.1\x0d_ToConnector",
    ),
    (
        "widened_parameter_with_space",
        "an fe-marked space name + skeleton + e6 f64le: parameter 2.5",
        b"\xfe\x0cHole Depth1" + SKELETON + b"\xe6" + struct.pack("<d", 2.5),
    ),
    (
        "widened_rejected_no_neighbour",
        "the length law holds but the run has no name-table neighbour",
        b"\x08Shape 1",
    ),
    (
        "widened_rejected_invalid_utf8",
        "a high-byte run that is not UTF-8 is never a name",
        b"\x08A\xff\xffB1\x06_Name",
    ),
    (
        "widened_rejected_short_core",
        "fewer than four identifier bytes: binary float payload, not a name",
        b"\x07A\xc3\xa9\xc3\xa9B\x06_Name",
    ),
    (
        "widened_rejected_leading_space",
        "a name never starts with a space",
        b"\x09 Shape 1\x06_Name",
    ),
    (
        "widened_rejected_overlap",
        "an identifier frame keeps its exact item: the widened run is skipped",
        b"\x22A " + b"B" * 31 + b"\x06_Name",
    ),
    (
        "widened_rejected_identifier_continuation",
        "a name prefix inside a longer identifier run is never framed",
        b"\x08Shape 1" + b"C" * 70,
    ),
    (
        "widened_rejected_unbalanced_paren",
        "a bracketed name must balance: an unclosed ( is not a name",
        b"\x14Face_generated(BCP1\x08_Shapes",
    ),
    (
        "widened_nested_balanced_paren",
        "balanced nesting is a name: A(B(C)D)E",
        b"\x0aA(B(C)D)E\x06_Name",
    ),
]


def build_document() -> dict:
    fixtures = []
    for name, note, data in FIXTURES:
        fixtures.append(
            {
                "name": name,
                "note": note,
                "hex": data.hex(),
                "expected": scan_spec_tree(data).to_dict(),
            }
        )
    return {
        "schema_version": 1,
        "generator": "scripts/triage/gen_spec_tree_parity_fixtures.py",
        "decoder": "catpart.parametric.scan_spec_tree",
        "note": (
            "Synthetic byte fixtures shared by the Python pin test and the "
            "Rust parity test of the spec-tree twin. Regenerate, never "
            "hand-edit."
        ),
        "fixtures": fixtures,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    document = build_document()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {args.out} ({len(document['fixtures'])} fixtures)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
