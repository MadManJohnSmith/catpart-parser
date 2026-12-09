#!/usr/bin/env python3
"""Validate the dyn-77 record-set component evidence CSVs.

Checks header width/order, cross-file consistency (component counts,
oracle match quantiles, lattice from centroids), the cohort's fixed
roles, the fidelity before/after table (nothing may change), and that no
CATIA binary or emitted STEP file is committed.  Read-only; exits 1 on
the first inconsistency.
"""
from __future__ import annotations

import csv
import math
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs/evidence/data"

COMPONENT_HEADER = [
    "catpart_stem", "component_id", "node_offset", "decode_law",
    "element_count", "vertex_count", "triangle_count", "face_id_count",
    "face_ids", "centroid_x_mm", "centroid_y_mm", "centroid_z_mm",
    "bbox_min_x_mm", "bbox_min_y_mm", "bbox_min_z_mm",
    "bbox_max_x_mm", "bbox_max_y_mm", "bbox_max_z_mm",
    "manifold", "closed", "oriented", "boundary_edge_count",
    "degenerate_triangles", "assigned_oracle_solid_eid", "match_distance_mm",
]
SUMMARY_HEADER = [
    "catpart_stem", "catpart_sha256", "catpart_bytes", "pool_group_count",
    "record_set_count", "components_exported",
    "default_export_vertex_count", "default_export_triangle_count",
    "lattice_dims", "lattice_full", "oracle_solids", "oracle_matched",
    "oracle_match_min_mm", "oracle_match_median_mm", "oracle_match_p90_mm",
    "occt_status", "occt_volume", "conclusion",
]
COHORT_HEADER = [
    "cohort_role", "label", "catpart_stem", "source_csv", "source_id",
    "occt_status", "occt_volume", "occt_volume_status", "file_available",
    "opt_in_run", "opt_in_components", "notes",
]
FIDELITY_HEADER = [
    "step_file", "metric", "before", "after", "delta", "changed",
]
PARTS = ("Nut-Z04", "Nut-Z04B", "MD-Div-nut-Midd")


class CheckError(Exception):
    pass


def _read(name: str) -> tuple[list[str], list[dict]]:
    with (DATA / name).open(newline="") as handle:
        reader = csv.DictReader(handle)
        rows = list(reader)
        return list(reader.fieldnames or ()), rows


def _require(condition, message: str) -> None:
    if not condition:
        raise CheckError(message)


def _quantile(values, q: float) -> float:
    ordered = sorted(values)
    pos = (len(ordered) - 1) * q
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(ordered) - 1)
    return ordered[lo] * (1 - (pos - lo)) + ordered[hi] * (pos - lo)


def _lattice(comps: list[dict]) -> tuple[list[int], bool]:
    """Recompute the generator's rounded-centroid lattice from detail rows."""
    centroids = [
        tuple(round(float(row[f"centroid_{axis}_mm"]), 4) for axis in "xyz")
        for row in comps
    ]
    axes = [{point[index] for point in centroids} for index in range(3)]
    dims = [len(values) for values in axes]
    full = (
        math.prod(dims) == len(centroids)
        and len(set(centroids)) == len(centroids)
    )
    if full:
        grid = {(x, y, z) for x in axes[0] for y in axes[1] for z in axes[2]}
        full = grid == set(centroids)
    return dims, full


def _check(rows: dict, headers: dict) -> None:
    _require(headers["components"] == COMPONENT_HEADER, "components header")
    _require(headers["summary"] == SUMMARY_HEADER, "summary header")
    _require(headers["cohort"] == COHORT_HEADER, "cohort header")
    _require(headers["fidelity"] == FIDELITY_HEADER, "fidelity header")

    components = rows["components"]
    _require(len(components) == 92, f"components rows: {len(components)} != 92")
    by_part: dict[str, list[dict]] = {}
    for row in components:
        by_part.setdefault(row["catpart_stem"], []).append(row)
        for key in ("manifold", "closed", "oriented"):
            _require(row[key] in ("0", "1"), f"{row['catpart_stem']} {key}")
        _require(int(row["triangle_count"]) > 0, "empty component")
        _require(
            int(row["face_id_count"]) == len(row["face_ids"].split(";")),
            "face id count does not match the id list",
        )
        _require(row["match_distance_mm"] != "", "component without oracle match")
    _require(set(by_part) == set(PARTS), "component parts")

    summary = rows["summary"]
    _require(len(summary) == 3, f"summary rows: {len(summary)}")
    for row in summary:
        stem = row["catpart_stem"]
        comps = by_part[stem]
        n = int(row["record_set_count"])
        _require(n == len(comps), f"{stem}: record_set_count != component rows")
        _require(int(row["components_exported"]) == n, f"{stem}: exported")
        _require(int(row["oracle_solids"]) == n, f"{stem}: oracle solids")
        _require(int(row["oracle_matched"]) == n, f"{stem}: oracle matched")
        _require(int(row["pool_group_count"]) == 0, f"{stem}: pool groups")
        _require(
            int(row["default_export_vertex_count"]) == int(comps[0]["vertex_count"]),
            f"{stem}: default mesh is not the first record set",
        )
        _require(
            int(row["default_export_triangle_count"]) == int(comps[0]["triangle_count"]),
            f"{stem}: default mesh triangles",
        )
        distances = [float(c["match_distance_mm"]) for c in comps]
        _require(
            row["oracle_match_min_mm"] == f"{min(distances):.4f}",
            f"{stem}: min",
        )
        _require(
            row["oracle_match_median_mm"] == f"{_quantile(distances, 0.5):.4f}",
            f"{stem}: median",
        )
        _require(
            row["oracle_match_p90_mm"] == f"{_quantile(distances, 0.9):.4f}",
            f"{stem}: p90",
        )
        _require(max(distances) <= 5.0, f"{stem}: oracle match over 5 mm")
        _require(
            row["conclusion"] == "record-sets-match-oracle-placements",
            f"{stem}: conclusion",
        )
        _require(row["occt_volume"] == "", f"{stem}: invented OCCT volume")
        dims, full = _lattice(comps)
        _require(
            row["lattice_dims"] == ";".join(map(str, dims)),
            f"{stem}: lattice dims disagree with component centroids",
        )
        _require(
            row["lattice_full"] == str(int(full)),
            f"{stem}: lattice_full disagrees with component centroids",
        )

    cohort = rows["cohort"]
    _require(len(cohort) == 5, f"cohort rows: {len(cohort)}")
    roles = [r["cohort_role"] for r in cohort]
    _require(roles.count("dyn76-record-sets") == 3, "cohort: 3 dyn-76 products")
    _require(
        roles.count("previously-exact-control") == 1, "cohort: exact control"
    )
    _require(roles.count("refused-control") == 1, "cohort: refused control")
    for row in cohort:
        _require(row["occt_volume"] == "", "cohort: invented OCCT volume")
        _require(
            row["occt_volume_status"] == "not_committed",
            "cohort: volume status must stay honest",
        )
        if row["cohort_role"] == "dyn76-record-sets":
            _require(row["opt_in_run"] == "1", "cohort: dyn-76 not run")
            _require(row["file_available"] == "1", "cohort: dyn-76 file")
            summary_row = next(
                s for s in summary if s["catpart_stem"] == row["catpart_stem"]
            )
            _require(
                row["source_id"] == f"sha256:{summary_row['catpart_sha256']}",
                f"{row['catpart_stem']}: cohort source id disagrees with summary",
            )
            expected = int(
                next(
                    s["components_exported"]
                    for s in summary
                    if s["catpart_stem"] == row["catpart_stem"]
                )
            )
            _require(
                int(row["opt_in_components"]) == expected,
                "cohort: component count",
            )
        else:
            _require(row["opt_in_run"] == "0", "cohort: control must not run")

    fidelity = rows["fidelity"]
    _require(len(fidelity) == 180, f"fidelity rows: {len(fidelity)}")
    _require(
        all(r["changed"] == "0" for r in fidelity),
        "fidelity changed: the default path must be byte-for-byte unchanged",
    )
    _require(
        all(r["before"] == r["after"] for r in fidelity),
        "fidelity before/after mismatch",
    )
    _require(
        {r["step_file"] for r in fidelity}
        == {
            "BW-Flooding-compartment-sup", "BW-section-bow", "MD-Compart-02A-mtu",
            "MD-Control-power-room", "MD-MTU-16V-652-MB81", "MD-Medio-Stern",
            "MD-swbd-panel-0A1w", "VM-vela-Mast",
            "submarine-Tr-1700-S42-vela-Mast",
        },
        "fidelity: the nine TR-1700 STEP files",
    )

    tracked = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files"],
        capture_output=True, text=True, check=True,
    ).stdout.splitlines()
    leaked = [
        path for path in tracked
        if path.lower().endswith((".catpart", ".catproduct", ".stp", ".step"))
    ]
    _require(not leaked, f"CATIA binary / STEP file tracked: {leaked[:3]}")


def _load() -> tuple[dict, dict]:
    rows = {}
    headers = {}
    for key, name in (
        ("components", "dyn77-record-set-components.csv"),
        ("summary", "dyn77-record-set-summary.csv"),
        ("cohort", "dyn77-cohort-preregistered.csv"),
        ("fidelity", "dyn77-tr1700-fidelity-before-after.csv"),
    ):
        headers[key], rows[key] = _read(name)
    return rows, headers


def selftest() -> int:
    rows, headers = _load()
    _check(rows, headers)
    tampered = dict(rows)
    tampered["fidelity"] = [dict(r) for r in rows["fidelity"]]
    tampered["fidelity"][0]["after"] = "999999"
    tampered["fidelity"][0]["changed"] = "1"
    try:
        _check(tampered, headers)
    except CheckError:
        print("selftest: tamper detected")
        return 0
    print("selftest: FAIL -- tamper not detected")
    return 1


def main() -> int:
    if "--selftest" in sys.argv:
        return selftest()
    try:
        rows, headers = _load()
        _check(rows, headers)
    except CheckError as exc:
        print(f"dyn77 CSVs: FAIL -- {exc}", file=sys.stderr)
        return 1
    print("dyn77 CSVs: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
