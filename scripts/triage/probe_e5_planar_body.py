#!/usr/bin/env python3
"""Recheck the narrow E5 planar-body candidate against pinned corpus controls.

The probe verifies each payload against the corpus manifest before export,
then checks the target, three already-passing controls, and one ambiguous
multi-root negative against the accepted pre-change L2 report. It writes PLY
files only into a temporary directory.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import tempfile
from pathlib import Path

from catpart.fitness.runner import L2_FAIL, L2_PASS, _score_export
from catpart.geometry import build_export, e5_planar


ROOT = Path(__file__).resolve().parents[2]
BASELINE_REPORT = ROOT / "fitness/reports/20261211T083831Z-5ec009.json"
CASES = {
    "target": "28eed7866aba",
    "accepted-cube": "aa5f5e28eedf",
    "accepted-r13-cube": "e2aea6b9298d",
    "accepted-plate": "2aa2dc84be5d",
    "cone-target-holes": "ca533c0439ef",
    "plane90-target-part2": "1968ce854d85",
    "plane-forms-target-pcb": "628888539e31",
    "arc-target-ombpart1": "50ef4e9af9a9",
    "arc-target-pn": "c98bce652d28",
    "cylinder-target": "4360727601d9",
    "cylinder-target-nut4": "d5fe542dd694",
    "pocket-target": "b6c0ff54d155",
    "pocket-target-instance": "d7e4a65dec9a",
    "stepped-target": "951e4ca2550a",
    "jack-branch-target": "3bb2303ed35f",
    "jack-frame-target": "7defbc3a9392",
    "contouring-target": "3d9e3fe61afd",
}
TARGET_WARNING = "e5-planar-body-meshed"


def _manifest_rows(path: Path) -> dict[str, dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    result = {}
    for name, prefix in CASES.items():
        matches = [row for row in rows if row["sha256"].startswith(prefix)]
        if len(matches) != 1:
            raise ValueError(f"{name}: expected one manifest row, found {len(matches)}")
        row = matches[0]
        if row["split"] != "dev" or row["kind"] != "part":
            raise ValueError(f"{name}: expected a Dev CATPart manifest row")
        result[name] = row
    return result


def run(corpus_root: Path, manifest: Path) -> list[dict]:
    baseline = json.loads(BASELINE_REPORT.read_text(encoding="utf-8"))
    baseline_by_sha = {row["sha256"]: row for row in baseline["files"]}
    manifest_by_name = _manifest_rows(manifest)
    results = []

    with tempfile.TemporaryDirectory(prefix="e5-planar-body-") as temp_dir:
        output_root = Path(temp_dir)
        for name, row in manifest_by_name.items():
            payload_path = corpus_root / row["local_path"]
            data = payload_path.read_bytes()
            digest = hashlib.sha256(data).hexdigest()
            if digest != row["sha256"] or len(data) != int(row["size_bytes"]):
                raise ValueError(f"{name}: payload bytes do not match the manifest")
            baseline_row = baseline_by_sha.get(digest)
            if baseline_row is None:
                raise ValueError(f"{name}: no row in the pinned baseline report")

            decoded = e5_planar.decode(data)
            summary = build_export(payload_path, output_root / f"{name}.ply")
            l2 = _score_export(summary)
            warning_classes = [warning["class"] for warning in summary["warnings"]]

            if name == "target":
                if (
                    decoded is None
                    or l2["status"] != L2_PASS
                    or summary["vertex_count"] != 8
                    or summary["triangle_count"] != 12
                    or TARGET_WARNING not in warning_classes
                ):
                    raise ValueError(
                        "target did not produce the measured E5 8/12 L2 pass"
                    )
                if (
                    baseline_row["l2"]["status"] != L2_FAIL
                    or baseline_row["l2"]["failed_check"] != "empty-mesh"
                ):
                    raise ValueError("target's pinned baseline is no longer empty-mesh")
            elif name == "stepped-target":
                if (
                    decoded is None
                    or l2["status"] != L2_PASS
                    or summary["vertex_count"] != 24
                    or summary["triangle_count"] != 44
                    or TARGET_WARNING not in warning_classes
                ):
                    raise ValueError(
                        "stepped target did not produce the measured 24/44 L2 pass"
                    )
                if (
                    baseline_row["l2"]["status"] != L2_FAIL
                    or baseline_row["l2"]["failed_check"] != "empty-mesh"
                ):
                    raise ValueError(
                        "stepped target's pinned baseline is no longer empty-mesh"
                    )
            elif name in ("pocket-target", "pocket-target-instance"):
                if (
                    decoded is None
                    or l2["status"] != L2_PASS
                    or summary["vertex_count"] != 120
                    or summary["triangle_count"] != 236
                    or TARGET_WARNING not in warning_classes
                ):
                    raise ValueError(f"{name} did not produce the measured pocket pass")
                if baseline_row["l2"]["status"] != L2_FAIL:
                    raise ValueError(
                        "pocket target unexpectedly passed in the baseline"
                    )
            elif name in (
                "plane-forms-target-pcb",
                "plane90-target-part2",
                "cone-target-holes",
                "arc-target-ombpart1",
                "arc-target-pn",
                "cylinder-target",
                "cylinder-target-nut4",
                "jack-branch-target",
                "jack-frame-target",
                "contouring-target",
            ):
                expected = {
                    "plane-forms-target-pcb": (252, 516),
                    "plane90-target-part2": (96, 192),
                    "cone-target-holes": (248, 492),
                    "arc-target-ombpart1": (48, 92),
                    "arc-target-pn": (192, 380),
                    "cylinder-target": (60, 120),
                    "cylinder-target-nut4": (56, 112),
                    "jack-branch-target": (340, 692),
                    "jack-frame-target": (494, 988),
                    "contouring-target": (346, 688),
                }[name]
                if (
                    decoded is None
                    or l2["status"] != L2_PASS
                    or (summary["vertex_count"], summary["triangle_count"]) != expected
                    or TARGET_WARNING not in warning_classes
                ):
                    raise ValueError(f"{name} did not produce the measured pass")
                if baseline_row["l2"]["status"] != L2_FAIL:
                    raise ValueError(
                        "cylinder target unexpectedly passed in the baseline"
                    )
            else:
                old = baseline_row["l2"]
                if old["status"] != L2_PASS or l2["status"] != L2_PASS:
                    raise ValueError(f"{name}: accepted control changed its L2 verdict")
                if summary["triangle_count"] < old["triangle_count"]:
                    raise ValueError(f"{name}: accepted control lost triangles")

            results.append(
                {
                    "case": name,
                    "sha256": digest,
                    "path": row["local_path"],
                    "decoder_emitted": decoded is not None,
                    "baseline_l2": baseline_row["l2"]["status"],
                    "current_l2": l2["status"],
                    "current_vertices": summary["vertex_count"],
                    "current_triangles": summary["triangle_count"],
                    "warning_classes": warning_classes,
                }
            )
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus-root", type=Path, required=True)
    parser.add_argument(
        "--manifest", type=Path, default=ROOT / "manifests/corpus-manifest.csv"
    )
    args = parser.parse_args()
    for result in run(args.corpus_root, args.manifest):
        print(json.dumps(result, sort_keys=True, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
