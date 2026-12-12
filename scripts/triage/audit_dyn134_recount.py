#!/usr/bin/env python3
"""Independent recount audit of the dyn-134 far-group classification."""

from __future__ import annotations

import argparse
import csv
import hashlib
import statistics
from collections import Counter
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
GROUPS = DATA / "dyn-134-far-groups.csv"
PARTS = DATA / "dyn-134-far-parts.csv"
SUMMARY = DATA / "dyn-134-far-summary.csv"
LADDER = DATA / "dyn-134-far-ladder.csv"
CENSUS = DATA / "dyn-127-unfitted-face-census.csv"

GROUPS_SHA256 = "5017fe240d452d08b30dc5bd7ef2b544afeb40909c827ae38ae548a7d42e6a09"
PARTS_SHA256 = "f56acd63d2dff9475c3068b6e77f98a963cd5fd06b2f213879719205c0bd4e08"
SUMMARY_SHA256 = "0588749f2f042c76f8b5a190a4c238486a3304fc1e2cf1baaaac2b85961d531c"
LADDER_SHA256 = "be5994308b12c4b0de6381a8ff5efabd28535d231d84017da43a56cdc9a5f443"
CENSUS_SHA256 = "3b60d35c5654a0a61590c55e05904bda8a6061b46cf0d2acf15868ff2bbdca66"

SUBFAMILIES = [
    "h1-decoded-confirmed",
    "h1-decoded-dense-confirmed",
    "h2-mixed-decoded",
    "h4-underdetermined",
    "h3-freeform-net-close",
    "h3-freeform-net-far",
    "h3-freeform-net-unavailable",
    "h3-freeform-below-net",
    "unknown-stale",
]

H1_SCOPES = [
    "confirm",
    "dense-confirm",
    "union-confirm",
    "bbox-hit-unrelated",
    "no-bbox-hit",
    "no-bytes",
    "unknown",
]

EVIDENCE_KINDS = ["probed", "census", "inferred", "unknown"]


def read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), [dict(row) for row in reader]


def pct2(count: int, total: int) -> str:
    value = (Decimal(count * 100) / Decimal(total)).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    return str(value)


class Audit:
    def __init__(self) -> None:
        self.checks: list[dict[str, str]] = []
        self.n = 0

    def add(self, category: str, description: str, expected: Any, observed: Any) -> None:
        self.n += 1
        cid = "C%03d" % self.n
        match = str(expected) == str(observed)
        self.checks.append(
            {
                "check_id": cid,
                "category": category,
                "description": description,
                "expected": str(expected),
                "observed": str(observed),
                "result": "MATCH" if match else "MISMATCH",
            }
        )

    @property
    def failures(self) -> list[dict[str, str]]:
        return [c for c in self.checks if c["result"] == "MISMATCH"]

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(
                handle,
                fieldnames=["check_id", "category", "description", "expected", "observed", "result"],
            )
            writer.writeheader()
            writer.writerows(self.checks)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--groups", type=Path, default=GROUPS)
    parser.add_argument("--parts", type=Path, default=PARTS)
    parser.add_argument("--summary", type=Path, default=SUMMARY)
    parser.add_argument("--ladder", type=Path, default=LADDER)
    parser.add_argument("--census", type=Path, default=CENSUS)
    parser.add_argument("--out", type=Path, default=DATA / "dyn-165-dyn134-recount-checks.csv")
    args = parser.parse_args()

    audit = Audit()

    _hg, groups = read_csv(args.groups)
    _hp, parts = read_csv(args.parts)
    _hs, summary_rows = read_csv(args.summary)
    _hl, ladder = read_csv(args.ladder)
    _hc, census_all = read_csv(args.census)

    summary = {row["metric"]: row["value"] for row in summary_rows}

    # file hashes
    audit.add("file_hash", "dyn-134 far-groups csv sha256", GROUPS_SHA256,
              hashlib.sha256(args.groups.read_bytes()).hexdigest())
    audit.add("file_hash", "dyn-134 far-parts csv sha256", PARTS_SHA256,
              hashlib.sha256(args.parts.read_bytes()).hexdigest())
    audit.add("file_hash", "dyn-134 far-summary csv sha256", SUMMARY_SHA256,
              hashlib.sha256(args.summary.read_bytes()).hexdigest())
    audit.add("file_hash", "dyn-134 far-ladder csv sha256", LADDER_SHA256,
              hashlib.sha256(args.ladder.read_bytes()).hexdigest())
    audit.add("file_hash", "dyn-127 unfitted census csv sha256", CENSUS_SHA256,
              hashlib.sha256(args.census.read_bytes()).hexdigest())

    # census far population
    census_far = [r for r in census_all if r["cls"] == "far-above-tolerance"]
    census_far_parts = {r["part_id"] for r in census_far}
    audit.add("population", "census far-above-tolerance rows", 1882, len(census_far))
    audit.add("population", "census far-bearing parts", 82, len(census_far_parts))
    audit.add("population", "census far rows in solids", 1099,
              sum(1 for r in census_far if r["in_solid"] == "1"))

    # dyn-134 population
    group_keys = [(r["part_id"], int(r["face_id"]), int(r["component_id"])) for r in groups]
    census_keys = {(r["part_id"], int(r["face_id"]), int(r["component_id"])) for r in census_far}
    audit.add("population", "far groups rows", 1882, len(groups))
    audit.add("population", "unique far-bearing parts in groups", 82, len({r["part_id"] for r in groups}))
    audit.add("population", "far parts rows", 82, len(parts))
    audit.add("population", "ladder rows", 24, len(ladder))
    audit.add("population", "duplicate group keys", 0,
              len(group_keys) - len(set(group_keys)))
    audit.add("population", "group keys subset of census far keys", True,
              set(group_keys) <= census_keys)
    audit.add("population", "group keys matching census far keys", 1882,
              len(set(group_keys) & census_keys))
    audit.add("population", "far groups in solids", 1099,
              sum(1 for r in groups if r["in_solid"] == "1"))
    audit.add("population", "far groups outside solids", 783,
              sum(1 for r in groups if r["in_solid"] != "1"))

    # parts set equals census far parts
    committed_parts = {r["part_id"] for r in parts}
    audit.add("population", "committed parts == census far parts", True,
              committed_parts == census_far_parts)

    # subfamily counts
    sub_counts = Counter(r["subfamily"] for r in groups)
    sub_solid = Counter(r["subfamily"] for r in groups if r["in_solid"] == "1")
    expected_sub = {
        "h1-decoded-confirmed": 137,
        "h1-decoded-dense-confirmed": 8,
        "h2-mixed-decoded": 0,
        "h4-underdetermined": 796,
        "h3-freeform-net-close": 35,
        "h3-freeform-net-far": 435,
        "h3-freeform-net-unavailable": 100,
        "h3-freeform-below-net": 371,
        "unknown-stale": 0,
    }
    expected_sub_solid = {
        "h1-decoded-confirmed": 137,
        "h1-decoded-dense-confirmed": 8,
        "h2-mixed-decoded": 0,
        "h4-underdetermined": 574,
        "h3-freeform-net-close": 32,
        "h3-freeform-net-far": 145,
        "h3-freeform-net-unavailable": 100,
        "h3-freeform-below-net": 103,
        "unknown-stale": 0,
    }
    for name in SUBFAMILIES:
        audit.add("subfamily", name + " groups", expected_sub[name], sub_counts.get(name, 0))
        audit.add("subfamily", name + " groups in solid", expected_sub_solid[name],
                  sub_solid.get(name, 0))
    audit.add("subfamily", "subfamily counts sum to group rows", len(groups),
              sum(sub_counts.values()))

    # H1 scopes
    scope_counts = Counter(r["h1_scope"] for r in groups)
    expected_scope = {
        "confirm": 137,
        "dense-confirm": 8,
        "union-confirm": 0,
        "bbox-hit-unrelated": 833,
        "no-bbox-hit": 350,
        "no-bytes": 554,
        "unknown": 0,
    }
    for name in H1_SCOPES:
        audit.add("h1_scope", name + " groups", expected_scope[name], scope_counts.get(name, 0))
    audit.add("h1_scope", "scope counts sum to group rows", len(groups),
              sum(scope_counts.values()))

    # evidence kinds
    ev_counts = Counter(r["evidence"] for r in groups)
    audit.add("evidence", "probed groups", 1312, ev_counts.get("probed", 0))
    audit.add("evidence", "census groups", 570, ev_counts.get("census", 0))
    audit.add("evidence", "inferred groups", 0, ev_counts.get("inferred", 0))
    audit.add("evidence", "unknown groups", 0, ev_counts.get("unknown", 0))

    # provenance
    prov_counts = Counter(r["provenance"] for r in groups)
    audit.add("provenance", "record-subsplit groups", 1631, prov_counts.get("record-subsplit", 0))
    audit.add("provenance", "record groups", 251, prov_counts.get("record", 0))
    audit.add("provenance", "record-merged groups", 0, prov_counts.get("record-merged", 0))
    audit.add("cohort_shape", "groups with n_components != 1", 0,
              sum(1 for r in groups if r["n_components"] != "1"))
    audit.add("cohort_shape", "groups with n_split_components != 1", 0,
              sum(1 for r in groups if r["n_split_components_15deg"] != "1"))
    audit.add("cohort_shape", "production_fitted groups", 0,
              sum(1 for r in groups if r["production_fitted"] == "1"))
    audit.add("cohort_shape", "h1 neighbor claimed groups", 5,
              sum(1 for r in groups if r["h1_neighbor_claimed"] == "1"))

    # decoded bytes
    decoded_groups = sum(1 for r in groups if r["h1_scope"] != "no-bytes")
    decoded_parts = len({r["part_id"] for r in groups if r["h1_scope"] != "no-bytes"})
    audit.add("decoded_bytes", "groups with decoded bytes", 1328, decoded_groups)
    audit.add("decoded_bytes", "parts with decoded bytes", 44, decoded_parts)

    # H4 independent of primary sub-family
    h4_flag = [r for r in groups if r["h4_underdetermined"] == "1"]
    audit.add("h4", "h4 flag groups", 820, len(h4_flag))
    audit.add("h4", "h4 flag groups in solid", 598,
              sum(1 for r in h4_flag if r["in_solid"] == "1"))
    audit.add("h4", "groups with n_points <= 11", 820,
              sum(1 for r in groups if int(r["n_points"]) <= 11))
    audit.add("h4", "groups with n_points <= 11 in solid", 598,
              sum(1 for r in groups if int(r["n_points"]) <= 11 and r["in_solid"] == "1"))
    h4_sub = [r for r in groups if r["subfamily"] == "h4-underdetermined"]
    audit.add("h4", "h4 subfamily median points", 7,
              int(statistics.median(int(r["n_points"]) for r in h4_sub)) if h4_sub else 0)

    # H3
    h3_groups = [r for r in groups if r["subfamily"].startswith("h3-")]
    audit.add("h3", "H3 groups", 941, len(h3_groups))
    audit.add("h3", "H3 groups in solid", 380,
              sum(1 for r in h3_groups if r["in_solid"] == "1"))
    audit.add("h3", "h3_net_admissible groups", 610,
              sum(1 for r in groups if r["h3_net_admissible"] == "1"))
    audit.add("h3", "h3 beyond-admissible (H3 only)", 469,
              sum(1 for r in h3_groups if r["h3_estimate_kind"] == "beyond-admissible"))
    audit.add("h3", "h3 below-net groups (12..23 vertices)", 371,
              sum(1 for r in h3_groups if r["subfamily"] == "h3-freeform-below-net"))
    nf = [r for r in groups if r["subfamily"] == "h3-freeform-net-far"]
    nf_ratios = [float(r["h3_ext_ratio"]) for r in nf if r["h3_ext_ratio"]]
    nf_poles = [float(r["h3_poles_needed_estimate"]) for r in nf if r["h3_poles_needed_estimate"]]
    audit.add("h3", "net-far median residual ratio (4dp)", "58.7202",
              "%.4f" % statistics.median(nf_ratios) if nf_ratios else "")
    audit.add("h3", "net-far median pole estimate (4dp)", "49.6313",
              "%.4f" % statistics.median(nf_poles) if nf_poles else "")

    # H1 details
    h1a = [r for r in groups if r["subfamily"] == "h1-decoded-confirmed"]
    h1a_max = [float(r["h1_best_max_mm"]) for r in h1a if r["h1_best_max_mm"]]
    audit.add("h1", "H1a groups", 137, len(h1a))
    audit.add("h1", "H1a groups in solid", 137,
              sum(1 for r in h1a if r["in_solid"] == "1"))
    audit.add("h1", "H1a worst residual mm (9dp)", "0.000791414",
              "%.9f" % max(h1a_max) if h1a_max else "")
    audit.add("h1", "H1a median residual mm (5e)", "7.32891e-07",
              "%.5e" % statistics.median(h1a_max) if h1a_max else "")
    h1b = [r for r in groups if r["subfamily"] == "h1-decoded-dense-confirmed"]
    audit.add("h1", "H1b groups", 8, len(h1b))
    audit.add("h1", "H1b groups in solid", 8,
              sum(1 for r in h1b if r["in_solid"] == "1"))
    audit.add("h1", "H2 mixed groups", 0, sub_counts.get("h2-mixed-decoded", 0))

    # parts
    audit.add("parts", "parts analysed ok", 82,
              sum(1 for r in parts if r["analysis"] == "ok"))
    audit.add("parts", "parts analysis timeout", 0,
              sum(1 for r in parts if r["analysis"] == "timeout"))
    audit.add("parts", "parts analysis error", 0,
              sum(1 for r in parts if r["analysis"] == "error"))

    # part-level cross consistency
    groups_by_part: dict[str, list[dict[str, str]]] = {}
    for r in groups:
        groups_by_part.setdefault(r["part_id"], []).append(r)
    part_group_mismatch = 0
    part_solid_mismatch = 0
    part_missing_mismatch = 0
    for r in parts:
        own = groups_by_part.get(r["part_id"], [])
        if r["analysis"] == "ok" and len(own) != int(r["n_far_groups"] or 0):
            part_group_mismatch += 1
        if sum(1 for g in own if g["in_solid"] == "1") != int(r["n_far_in_solids"] or 0):
            part_solid_mismatch += 1
        if r["analysis"] == "ok" and int(r["n_groups_missing"] or 0) != sum(
            1 for g in own if g["subfamily"] == "unknown-stale"
        ):
            part_missing_mismatch += 1
    audit.add("parts", "parts with n_far_groups mismatch", 0, part_group_mismatch)
    audit.add("parts", "parts with n_far_in_solids mismatch", 0, part_solid_mismatch)
    audit.add("parts", "parts with n_groups_missing mismatch", 0, part_missing_mismatch)

    # identity drift against census
    census_map = {
        (r["part_id"], int(r["face_id"]), int(r["component_id"])): r for r in census_far
    }
    identity_drift = 0
    for r in groups:
        cr = census_map.get((r["part_id"], int(r["face_id"]), int(r["component_id"])))
        if cr is None:
            identity_drift += 1
            continue
        for field in ("provenance", "in_solid", "n_points", "n_triangles",
                      "n_components", "n_split_components_15deg", "best_family",
                      "best_max_mm", "ext_bspline_max_mm", "ext_bspline_controls"):
            if r[field] != cr[field]:
                identity_drift += 1
                break
    audit.add("identity", "group rows with identity drift or missing census anchor", 0,
              identity_drift)

    # ladder
    exponents = [float(r["observed_exponent"]) for r in ladder if r["observed_exponent"]]
    poles = [float(r["poles_needed_observed"]) for r in ladder if r["poles_needed_observed"]]
    audit.add("ladder", "ladder groups", 24, len(ladder))
    audit.add("ladder", "ladder median exponent (8dp)", "2.20269567",
              "%.8f" % statistics.median(exponents) if exponents else "")
    audit.add("ladder", "ladder median pole estimate (7dp)", "41.5372804",
              "%.7f" % statistics.median(poles) if poles else "")

    # summary recomputation
    recomputed: dict[str, str] = {}
    recomputed["population_far_groups"] = str(len(census_far))
    recomputed["population_far_parts"] = str(len(census_far_parts))
    recomputed["population_far_in_solids"] = str(sum(1 for r in census_far if r["in_solid"] == "1"))
    recomputed["expected_sample_parts"] = str(len(parts))
    recomputed["sampled_parts"] = str(len(parts))
    recomputed["parts_analysed_ok"] = str(sum(1 for r in parts if r["analysis"] == "ok"))
    recomputed["parts_analysis_timeout"] = str(sum(1 for r in parts if r["analysis"] == "timeout"))
    recomputed["parts_analysis_error"] = str(sum(1 for r in parts if r["analysis"] == "error"))
    recomputed["far_groups"] = str(len(groups))
    recomputed["far_groups_in_solids"] = str(sum(1 for r in groups if r["in_solid"] == "1"))
    recomputed["far_groups_outside_solids"] = str(sum(1 for r in groups if r["in_solid"] != "1"))
    recomputed["groups_missing"] = str(sum(1 for r in groups if r["subfamily"] == "unknown-stale"))
    recomputed["groups_production_fitted"] = str(sum(1 for r in groups if r["production_fitted"] == "1"))
    recomputed["groups_with_decoded_bytes"] = str(decoded_groups)
    recomputed["parts_with_decoded_bytes"] = str(decoded_parts)
    recomputed["acceptance_tol_mm"] = "0.001"
    recomputed["probe_tol_mm"] = "1"
    recomputed["near_miss_factor"] = "3"
    recomputed["underdetermined_max_points"] = "11"
    recomputed["net_min_points"] = "24"
    recomputed["dense_projection"] = "24x24"
    for name in SUBFAMILIES:
        key = "subfamily_" + name.replace("-", "_")
        recomputed[key] = str(sub_counts.get(name, 0))
        recomputed[key + "_in_solid"] = str(sub_solid.get(name, 0))
    for name in H1_SCOPES:
        key = "h1_scope_" + name.replace("-", "_")
        recomputed[key] = str(scope_counts.get(name, 0))
    for name in EVIDENCE_KINDS:
        key = "evidence_" + name
        recomputed[key] = str(ev_counts.get(name, 0))
    recomputed["h1_neighbor_claimed"] = str(sum(1 for r in groups if r["h1_neighbor_claimed"] == "1"))
    recomputed["h4_underdetermined_groups"] = str(len(h4_flag))
    recomputed["h4_underdetermined_groups_in_solid"] = str(sum(1 for r in h4_flag if r["in_solid"] == "1"))
    recomputed["h3_net_admissible"] = str(sum(1 for r in groups if r["h3_net_admissible"] == "1"))
    recomputed["h3_estimate_beyond_admissible"] = str(sum(
        1 for r in h3_groups if r["h3_estimate_kind"] == "beyond-admissible"
    ))
    recomputed["ladder_groups"] = str(len(ladder))
    recomputed["ladder_exponent_median"] = "%.8f" % statistics.median(exponents) if exponents else ""
    recomputed["ladder_poles_needed_median"] = "%.7f" % statistics.median(poles) if poles else ""

    summary_mismatches = 0
    for metric, value in recomputed.items():
        if summary.get(metric) != value:
            summary_mismatches += 1
    audit.add("summary", "summary metrics recomputed (mismatch count)", 0, summary_mismatches)
    audit.add("summary", "sample_rule present", True, "sample_rule" in summary)

    audit.write(args.out)

    print(
        "dyn-134 recount audit: %d groups, %d parts, %d ladder rows, %d checks, %d mismatches"
        % (len(groups), len(parts), len(ladder), audit.n, len(audit.failures))
    )
    if audit.failures:
        for failure in audit.failures:
            print("MISMATCH %s: %s (expected %s, observed %s)"
                  % (failure["check_id"], failure["description"],
                     failure["expected"], failure["observed"]))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
