"""Synthetic-fixture tests for the version-pair census and its CSV checker.

No corpus is read: the diff/classification helpers are exercised on
hand-built byte fixtures, and the checker is pinned on temporary CSV
directories (the guard must be able to fail, like the import-hygiene and
format-claims checkers).
"""

from __future__ import annotations

import importlib.util
import struct
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parents[1] / "scripts" / "triage"


def _load(name: str):
    import sys

    path = _SCRIPTS / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _meta(census, sha: str, repo: str = "repo/a", **overrides) -> object:
    values = dict(
        sha=sha,
        kind="part",
        repo=repo,
        size=1000,
        container_names=frozenset({"CATPrtCont", "CATProdCont"}),
        container_count=2,
        feature_types=(("Pad", 2, 10), ("Sketch", 1, 40)),
        feature_name_count=3,
        feature_names=(("Pad", "Pad1", 20, 4),),
        document_name="Part1.CATPart",
        header_dword8=900,
        has_trailer=True,
        detected_version="V5R19SP0HF0",
    )
    values.update(overrides)
    return census.FileMeta(**values)


def test_copy_stem_strips_copy_suffix_and_lowercases() -> None:
    census = _load("version_pair_census")
    assert census.copy_stem("TUBE (1).CATPart") == "tube.catpart"
    assert census.copy_stem("Part (12).CATProduct") == "part.catproduct"
    assert census.copy_stem("_NPart#194294.CATPart") == "_npart#194294.catpart"
    assert census.copy_stem("Plain.CATPart") == "plain.catpart"


def test_group_and_pairs_are_deterministic() -> None:
    census = _load("version_pair_census")
    rows = [
        {"kind": "part", "path": "a/TUBE (1).CATPart", "sha256": "b", "repo": "r"},
        {"kind": "part", "path": "a/TUBE.CATPart", "sha256": "a", "repo": "r"},
        {"kind": "part", "path": "a/other.CATPart", "sha256": "c", "repo": "r"},
    ]
    groups = census.build_groups(rows)
    assert list(groups) == [("part", "tube.catpart")]
    pairs = census.build_pairs(groups)
    assert [(a["sha256"], b["sha256"]) for _key, a, b in pairs] == [("a", "b")]


def test_similarity_components_and_prefers_same_repo() -> None:
    census = _load("version_pair_census")
    a = _meta(census, "a")
    b = _meta(
        census,
        "b",
        container_names=frozenset({"CATPrtCont"}),
        feature_types=(("Pad", 2, 10),),
    )
    same = census.similarity(a, b, True)
    cross = census.similarity(a, b, False)
    assert same["size_ratio"] == 1.0
    assert 0.0 < same["container_jaccard"] < 1.0
    assert 0.0 < same["feature_jaccard"] < 1.0
    assert same["similarity"] > cross["similarity"]


def test_classify_pair_all_four_classes() -> None:
    census = _load("version_pair_census")
    a = _meta(census, "a")
    b = _meta(census, "b")
    sim = census.similarity(a, b, True)
    assert census.classify_pair(a, b, sim, True, True)[0] == "identical-except-header"
    assert census.classify_pair(a, b, sim, True, False)[0] == "same-design-revision"

    far = _meta(
        census,
        "c",
        size=600,
        container_names=frozenset({"CATPrtCont", "CATProdCont", "CGMGeom"}),
        feature_types=(("Hole", 5, 1),),
    )
    sim_far = census.similarity(a, far, False)
    assert census.classify_pair(a, far, sim_far, False, False)[0] == "template-clone"

    disjoint = _meta(
        census,
        "d",
        size=100,
        container_names=frozenset(),
        feature_types=(),
        document_name="Other.CATPart",
    )
    sim_disjoint = census.similarity(a, disjoint, False)
    assert (
        census.classify_pair(a, disjoint, sim_disjoint, False, False)[0]
        == "same-name-different-design"
    )


def test_describe_change_float64_both_endians() -> None:
    census = _load("version_pair_census")
    old = struct.pack("<d", 1.5)
    new = struct.pack("<d", 2.5)
    kind, old_text, new_text = census.describe_change(old, new, "replace")
    assert kind == "float64-change"
    assert "le" in old_text and "le" in new_text

    old_be = struct.pack(">d", 3.5)
    new_be = struct.pack(">d", 4.5)
    kind, old_text, new_text = census.describe_change(old_be, new_be, "replace")
    assert kind == "float64-change"
    assert "be" in old_text and "be" in new_text


def test_describe_change_timestamp_string_counter_and_spans() -> None:
    census = _load("version_pair_census")
    old_ts = (1600000000).to_bytes(4, "little")
    new_ts = (1600000100).to_bytes(4, "little")
    assert census.describe_change(old_ts, new_ts, "replace")[0] == "timestamp-like"
    assert (
        census.describe_change(b"PartNameA", b"PartNameB", "replace")[0]
        == "string-change"
    )
    assert (
        census.describe_change(b"\x01\x00\x00\x00", b"\x02\x00\x00\x00", "replace")[0]
        == "counter-id-like"
    )
    assert census.describe_change(b"", b"abc", "insert")[0] == "insertion"
    assert census.describe_change(b"abc", b"", "delete")[0] == "deletion"


def test_merged_changes_absorbs_short_equal_gaps() -> None:
    census = _load("version_pair_census")
    import difflib

    a = b"A" * 4 + b"X" * 10 + b"B" * 20
    b = b"A" * 4 + b"Y" * 10 + b"B" * 20
    spans = census.merged_changes(difflib.SequenceMatcher(None, a, b, autojunk=False))
    assert len(spans) == 1
    tag, i1, i2, j1, j2 = spans[0]
    assert (tag, i1, i2, j1, j2) == ("replace", 4, 14, 4, 14)


def test_framed_feature_names_uses_length_byte_framing() -> None:
    census = _load("version_pair_census")
    data = b"zz" + b"\x05Pad1" + b"\x06Hello" + b"\x09Sketch.1"
    names = census.framed_feature_names(data)
    assert ("Pad", "Pad1", 3, 4) in names
    assert ("Sketch", "Sketch.1", 14, 8) in names
    assert all(name != "Hello" for _typ, name, _off, _len in names)


def test_scan_param_candidates_near_and_far_feature_names() -> None:
    census = _load("version_pair_census")
    old = bytearray(64)
    new = bytearray(64)
    struct.pack_into("<d", old, 16, 1.5)
    struct.pack_into("<d", new, 16, 2.5)
    names_near = (("Pad", "Pad1", 40, 4),)
    rows: list[list] = []
    census.scan_param_candidates(
        rows, "vp-0001", bytes(old), 0, 64, bytes(new), 0, 64, "replace",
        names_near, (),
    )
    assert any(row[6] == "float64-le" for row in rows)

    rows_far: list[list] = []
    names_far = (("Pad", "Pad1", 1000, 4),)
    census.scan_param_candidates(
        rows_far, "vp-0001", bytes(old), 0, 64, bytes(new), 0, 64, "replace",
        names_far, (),
    )
    assert rows_far == []


def test_diff_region_emits_region_and_param_rows() -> None:
    census = _load("version_pair_census")
    old = bytearray(128)
    new = bytearray(128)
    struct.pack_into("<d", old, 32, 1.5)
    struct.pack_into("<d", new, 32, 2.5)
    region_rows: list[list] = []
    param_rows: list[list] = []
    count = census.diff_region(
        region_rows, param_rows, "vp-0001", "container:CATPrtCont",
        bytes(old), 0, 128, bytes(new), 0, 128,
        (("Pad", "Pad1", 48, 4),), (),
    )
    assert count >= 1
    assert region_rows and region_rows[0][0] == "vp-0001"
    assert any(row[6] == "float64-le" for row in param_rows)


def test_anchored_changes_reports_inserted_middle() -> None:
    census = _load("version_pair_census")
    base = bytes(range(256)) * 64  # 16 KB, several chunks
    a = base
    b = base[:8192] + b"NEW-BLOCK" + base[8192:]
    spans = census.anchored_changes(a, 0, len(a), b, 0, len(b))
    assert spans
    assert any(tag in ("insert", "replace") for tag, *_rest in spans)


def test_checker_accepts_valid_dir_and_rejects_broken(tmp_path: Path) -> None:
    checker = _load("check_version_pair_csvs")
    pairs = ",".join(checker.PAIRS_HEADER) + "\n"
    pairs += (
        "vp-0001,same-design-revision,rule,a,a,sha1,sha2,10,12,"
        "0.9,0.8,0.7,0.6,Doc.CATPart,Doc.CATPart,1\n"
    )
    (tmp_path / checker.PAIRS_CSV).write_text(pairs, encoding="utf-8")
    (tmp_path / checker.REGIONS_CSV).write_text(
        ",".join(checker.REGIONS_HEADER)
        + "\nvp-0001,header,0,0,4,float64-change,1.0,2.0\n",
        encoding="utf-8",
    )
    (tmp_path / checker.PARAMS_CSV).write_text(
        ",".join(checker.PARAMS_HEADER) + "\n", encoding="utf-8"
    )
    assert checker.check_dir(tmp_path) == []

    (tmp_path / checker.REGIONS_CSV).write_text(
        ",".join(checker.REGIONS_HEADER)
        + "\nvp-0001,header,0,0,4,byte-change,aa,bb,extra\n",
        encoding="utf-8",
    )
    assert checker.check_dir(tmp_path)

    assert checker.run_selftest() == []
