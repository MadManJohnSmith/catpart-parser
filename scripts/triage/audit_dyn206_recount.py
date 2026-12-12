#!/usr/bin/env python3
"""Independent recount of dyn-206 (the dyn-195 recount).

Recomputes, from the per-row committed CSVs only, every figure dyn-206
claimed for dyn-195: the dyn-131 phase-2a status rows, the phase-2a
negative-volume measurements, the dyn-125 CheckFail group, and the dyn-52
join over the dyn-186 family.  Expected values are the dyn-206 claims
(hard-coded below from its note); observed values are always summed or
pivoted here from individual rows -- no dyn-206 aggregate, and no dyn-195
check row, is used as an input total.  As a separate provenance step the
script also verifies dyn-195's committed checks CSV itself (row count,
all-MATCH, pinned sha256) and appends those three checks after the 111
dyn-206 checks (C112-C114), so C001-C111 line up 1:1 with dyn-206.

Run::

    python scripts/triage/audit_dyn206_recount.py

Writes ``docs/evidence/data/dyn-213-dyn206-recount-checks.csv``; exits
non-zero on any mismatch.  CSV only: no corpus, no OCCT, no held-out.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"

STATUS_CSV = DATA / "dyn-131-phase2a-checkfail-statuses.csv"
NEGVOL_CSV = DATA / "dyn-131-phase2a-negative-volume.csv"
DYN125_CSV = DATA / "dyn-125-dev-parts.csv"
DYN52_CSV = DATA / "topology-refusals-parts.csv"
DYN195_CHECKS = DATA / "dyn-195-dyn131p2a-recount-checks.csv"

OUT = DATA / "dyn-213-dyn206-recount-checks.csv"

PINNED_SHA256 = {
    STATUS_CSV.name: "fab77b64e52144cfd4fd34fe1447ce7c5d92b7f4634d272abff368d48522ff88",
    NEGVOL_CSV.name: "da3d44b0525bfa1b7edfc645db395840fd6ae867ca3399e9f5072917c9776ff0",
    DYN125_CSV.name: "7c843f91603817c36c7562de5edd58e02515411d29b46f9029926ce1b3da24c3",
    DYN52_CSV.name: "cde5c6b7688110399d5c7b4d08b7fd52b5c578061afef13f7059d3ca80e00a6e",
    DYN195_CHECKS.name: "9fb9e371f8db37d811d0da80fc8a8ca463ccf76f141736fb9ede44ff3cfb787e",
}

NEG_VOL_PART_PREFIX = "75756ce67e"
OUTLIER_PART = (
    "75756ce67e471aae0e02a8a640feaa8a73b709bb431a8fffd10fe468a10826b1"
)
REPRESENTATIVE_PART = (
    "04adbcb7d69e18d727eed3269f3549a8c9a1345bfa478b981d2c17a519c2fc9c"
)
DIVERGENT_PART_PREFIX = "3586266398"


def load(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


class Checks:
    def __init__(self) -> None:
        self.rows: list[dict[str, str]] = []

    def add(self, category: str, label: str, expected: Any, observed: Any) -> None:
        exp, obs = str(expected), str(observed)
        self.rows.append(
            {
                "check_id": f"C{len(self.rows) + 1:03d}",
                "category": category,
                "description": label,
                "expected": exp,
                "observed": obs,
                "result": "MATCH" if exp == obs else "MISMATCH",
            }
        )

    @property
    def mismatches(self) -> int:
        return sum(1 for r in self.rows if r["result"] == "MISMATCH")

    def dump(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        fields = ["check_id", "category", "description", "expected", "observed", "result"]
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="raise")
            writer.writeheader()
            writer.writerows(self.rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()

    chk = Checks()

    # C001-C004: the four source CSVs dyn-206 pinned.
    for name in (STATUS_CSV.name, NEGVOL_CSV.name, DYN125_CSV.name, DYN52_CSV.name):
        text = (DATA / name).read_bytes()
        chk.add("file_hash", f"{name} sha256", PINNED_SHA256[name],
                hashlib.sha256(text).hexdigest())

    statuses = load(STATUS_CSV)
    negvol = load(NEGVOL_CSV)
    dyn125_all = load(DYN125_CSV)
    dyn52_by_id = {r["sha256"]: r for r in load(DYN52_CSV)}
    by_part = {r["part_id"]: r for r in statuses}

    def total(column: str, rows: list[dict[str, str]] = statuses) -> int:
        return sum(int(r[column]) for r in rows)

    # ---- population + primary causes (C005-C026) ----
    primary_counts = Counter(r["primary_cause"] for r in statuses)
    status_vocab = Counter(r["occt_statuses"] for r in statuses)
    chk.add("population", "phase2a status rows", 12, len(statuses))
    chk.add("population", "unique part_ids", 12, len(by_part))
    chk.add("population", "validation_failed rows", 12,
            sum(r["status"] == "validation_failed" for r in statuses))
    chk.add("population", "exact_ok rows", 0,
            sum(r["status"] == "exact_ok" for r in statuses))
    chk.add("population", "primary BRepCheck_InvalidWire parts", 6,
            primary_counts["BRepCheck_InvalidWire"])
    chk.add("population", "primary BRepCheck_SelfIntersectingWire parts", 6,
            primary_counts["BRepCheck_SelfIntersectingWire"])
    chk.add("population", "primary_cause vocabulary",
            "BRepCheck_InvalidWire;BRepCheck_SelfIntersectingWire",
            ";".join(sorted(primary_counts)))
    chk.add("population", "brepcheck_source=wire-census rows", 12,
            sum(r["brepcheck_source"] == "wire-census" for r in statuses))
    chk.add("population", "rows retaining generic BRepCheck_CheckFail", 0,
            sum("BRepCheck_CheckFail" in (r["primary_cause"], r["occt_statuses"])
                for r in statuses))
    chk.add("population", "primary == first occt_statuses token rows", 12,
            sum(r["primary_cause"] == r["occt_statuses"].split(";")[0]
                for r in statuses))
    chk.add("population", "occt pure SelfIntersectingWire parts", 6,
            status_vocab["BRepCheck_SelfIntersectingWire"])
    chk.add("population", "occt pure InvalidWire parts", 2,
            status_vocab["BRepCheck_InvalidWire"])
    chk.add("population", "occt InvalidWire+SelfIntersectingWire parts", 4,
            status_vocab["BRepCheck_InvalidWire;BRepCheck_SelfIntersectingWire"])
    chk.add("rules", "rule1_ok True rows", 12,
            sum(r["rule1_ok"] == "True" for r in statuses))
    chk.add("rules", "rule2_ok False rows", 12,
            sum(r["rule2_ok"] == "False" for r in statuses))
    chk.add("rules", "rule3_ok True rows", 11,
            sum(r["rule3_ok"] == "True" for r in statuses))
    chk.add("rules", "rule3_ok False rows", 1,
            sum(r["rule3_ok"] == "False" for r in statuses))
    chk.add("rules", "sole rule3-failing part prefix", NEG_VOL_PART_PREFIX,
            ";".join(sorted(r["part_id"][:10] for r in statuses
                            if r["rule3_ok"] == "False")))
    chk.add("wires", "bad wires total (sum over 12 rows)", 242,
            total("brepcheck_bad_wires"))
    chk.add("wires", "seam edges total (sum over 12 rows)", 174,
            total("brepcheck_seam_edges"))
    chk.add("wires", "rows with bad_wires > 0", 12,
            sum(int(r["brepcheck_bad_wires"]) > 0 for r in statuses))
    chk.add("wires", "n_solids sum over 12 rows (11x1 + 1x2)", 13, total("n_solids"))

    # ---- representatives + per-row re-derivation (C027-C030) ----
    for part_id, expected in (
        (REPRESENTATIVE_PART, "66;3;1;True"),
        (OUTLIER_PART, "49;4;2;False"),
    ):
        r = by_part[part_id]
        chk.add("representative", f"{part_id[:10]} bad;seam;solids;rule3", expected,
                f"{r['brepcheck_bad_wires']};{r['brepcheck_seam_edges']};"
                f"{r['n_solids']};{r['rule3_ok']}")

    refusal_pat = re.compile(
        r"solids=(\d+) valid=(\w+) free_edges=(\d+) volume=(\S+) "
        r"statuses=\[(.*?)\] brepcheck=wire-census:bad_wires=(\d+),seam_edges=(\d+)"
    )
    refusal_hits = relerr_hits = 0
    for r in statuses:
        match = refusal_pat.search(r["refusal"])
        if match:
            listed = [t.strip().strip("'") for t in match.group(5).split(",")]
            if (
                match.group(1) == r["n_solids"]
                and match.group(4) == r["volume_mm3"]
                and listed == r["occt_statuses"].split(";")
                and int(match.group(6)) == int(r["brepcheck_bad_wires"])
                and int(match.group(7)) == int(r["brepcheck_seam_edges"])
            ):
                refusal_hits += 1
        mesh = float(r["mesh_volume_mm3"])
        recomputed = abs(float(r["volume_mm3"]) - mesh) / mesh if mesh else -1.0
        if abs(recomputed - float(r["rel_volume_err"])) < 1e-15:
            relerr_hits += 1
    chk.add("row_derivation", "refusal string matches row cells", 12, refusal_hits)
    chk.add("row_derivation", "rel_volume_err == |vol-mesh|/mesh rows", 12, relerr_hits)

    # ---- dyn-125 cross (C031-C040) ----
    group125 = [r for r in dyn125_all
                if r["status"] == "validation_failed"
                and r["primary_cause"] == "BRepCheck_CheckFail"]
    g125 = {r["sha256"]: r for r in group125}
    chk.add("dyn125_cross", "dyn-125 BRepCheck_CheckFail group rows", 12, len(group125))
    chk.add("dyn125_cross", "phase2a set == dyn-125 group set", True,
            set(by_part) == set(g125))
    chk.add("dyn125_cross", "dyn-125 group occt_statuses=CheckFail rows", 12,
            sum(r["occt_statuses"] == "BRepCheck_CheckFail" for r in group125))
    chk.add("dyn125_cross", "rule1/2/3 cells identical to dyn-125 rows", 12,
            sum(all({"True": "1", "False": "0"}[r[f"rule{i}_ok"]]
                    == g125[r["part_id"]][f"rule{i}_ok"] for i in (1, 2, 3))
                for r in statuses))
    chk.add("dyn125_cross", "matching n_solids/n_faces/mesh/maxdist rows", 12,
            sum(all(r[k] == g125[r["part_id"]][k]
                    for k in ("n_solids", "n_faces", "mesh_volume_mm3",
                              "max_vertex_dist_mm"))
                for r in statuses))
    for column, label in (
        ("volume_mm3", "identical volume_mm3 cells (sole diff: 04adbcb7d6)"),
        ("rel_volume_err", "identical rel_volume_err cells (sole diff: 04adbcb7d6)"),
    ):
        chk.add("dyn125_cross", label, 11,
                sum(r[column] == g125[r["part_id"]][column] for r in statuses))
    chk.add("dyn125_cross", "sole volume-differing part prefix", "04adbcb7d6",
            ";".join(sorted(r["part_id"][:10] for r in statuses
                            if r["volume_mm3"] != g125[r["part_id"]]["volume_mm3"])))
    chk.add("dyn125_cross", "paths under corpus/", 12,
            sum(r["local_path"].startswith("corpus/") for r in group125))
    chk.add("dyn125_cross", "paths naming heldout", 0,
            sum("heldout" in r["local_path"].lower() for r in group125))

    # ---- P2-3 negative volume: pivot the long table (C041-C089) ----
    pivot: dict[tuple[str, str], str] = {}
    pair_counts = Counter()
    scopes = Counter()
    for r in negvol:
        pivot[(r["scope"], r["metric"])] = r["value"]
        pair_counts[(r["scope"], r["metric"])] += 1
        scopes[r["scope"]] += 1
    summary = {metric: pivot[("summary", metric)] for scope, metric in pivot
               if scope == "summary"}

    chk.add("negvol", "negative-volume rows", 56, len(negvol))
    chk.add("negvol", "unique part_ids", 1, len({r["part_id"] for r in negvol}))
    chk.add("negvol", "part is the phase2a rule3-failing part", OUTLIER_PART,
            negvol[0]["part_id"])
    chk.add("negvol", "summary rows", 28, scopes["summary"])
    chk.add("negvol", "solid-0 rows", 14, scopes["solid-0"])
    chk.add("negvol", "solid-1 rows", 14, scopes["solid-1"])
    chk.add("negvol", "duplicate (scope,metric) pairs", 0,
            sum(c > 1 for c in pair_counts.values()))

    summary_claims = {
        "step_sha256": "c204166d76ce493d88fb20d981540a4321643f60de4e673f225ea0379930d13f",
        "step_bytes": "462674",
        "n_solids": "2",
        "n_shells": "2",
        "n_faces_step": "335",
        "n_faces_occt": "340",
        "is_valid": "0",
        "total_volume_mm3": "-5.983192359184385",
        "solid_volume_sum_mm3": "-6.02231632069762",
        "reversed_solid_volume_sum_mm3": "6.02231632069762",
        "total_minus_solid_sum_mm3": "0.039123961513234384",
        "per_solid_negative_count": "2",
        "has_voids": "0",
        "shared_faces": "0",
        "faces_extent_gt_10mm": "13",
        "mesh_volume_mm3": "2.260608121834364",
    }
    for metric, expected in summary_claims.items():
        chk.add("negvol_summary", f"summary {metric}", expected, summary[metric])

    solid_vol = [float(pivot[(f"solid-{i}", "volume_mm3")]) for i in (0, 1)]
    chk.add("negvol_solids", "solid-0 volume_mm3", "-2.809640138707448", repr(solid_vol[0]))
    chk.add("negvol_solids", "solid-1 volume_mm3", "-3.2126761819901715", repr(solid_vol[1]))
    for i, scope in enumerate(("solid-0", "solid-1")):
        chk.add("negvol_solids", f"{scope} reversed_volume = -volume",
                pivot[(scope, "reversed_volume_mm3")], repr(-solid_vol[i]))
    chk.add("negvol_solids", "per-solid sum recomputed == summary",
            summary["solid_volume_sum_mm3"], repr(sum(solid_vol)))
    chk.add("negvol_solids", "reversed sum recomputed == summary",
            summary["reversed_solid_volume_sum_mm3"], repr(-sum(solid_vol)))
    chk.add("negvol_solids", "total - per-solid sum recomputed == summary",
            summary["total_minus_solid_sum_mm3"],
            repr(float(summary["total_volume_mm3"]) - sum(solid_vol)))
    chk.add("negvol_solids", "negative per-solid volumes count", 2,
            sum(v < 0 for v in solid_vol))
    chk.add("negvol_solids", "shell orientations (solid-0;solid-1)",
            "TopAbs_REVERSED;TopAbs_REVERSED",
            ";".join(pivot[(f"solid-{i}", "shell_orientation")] for i in (0, 1)))
    chk.add("negvol_solids", "solid orientations (solid-0;solid-1)",
            "TopAbs_FORWARD;TopAbs_FORWARD",
            ";".join(pivot[(f"solid-{i}", "solid_orientation")] for i in (0, 1)))
    for metric, label in (
        ("n_shells", "per-solid n_shells sum == summary n_shells"),
        ("n_faces", "per-solid n_faces sum (169+171) == n_faces_occt"),
        ("faces_extent_gt_10mm", "per-solid faces>10mm sum (8+5) == summary"),
    ):
        target = "n_faces_occt" if metric == "n_faces" else metric
        chk.add("negvol_solids", label, summary[target],
                str(sum(int(pivot[(f"solid-{i}", metric)]) for i in (0, 1))))
    chk.add("negvol_solids", "per-solid is_valid (solid-0;solid-1)", "0;0",
            ";".join(pivot[(f"solid-{i}", "is_valid")] for i in (0, 1)))

    outlier = by_part[OUTLIER_PART]
    for label, expected, observed in (
        ("statuses volume == summary total_volume",
         summary["total_volume_mm3"], outlier["volume_mm3"]),
        ("statuses mesh_volume == summary mesh_volume",
         summary["mesh_volume_mm3"], outlier["mesh_volume_mm3"]),
        ("statuses n_solids == summary n_solids",
         summary["n_solids"], outlier["n_solids"]),
        ("statuses n_faces == summary n_faces_step",
         summary["n_faces_step"], outlier["n_faces"]),
    ):
        chk.add("negvol_cross", label, expected, observed)

    exact_axes = within_tol = 0
    for axis in ("xmin", "ymin", "zmin", "xmax", "ymax", "zmax"):
        per_solid = [float(pivot[(f"solid-{i}", f"bbox_{axis}")]) for i in (0, 1)]
        union = min(per_solid) if axis.endswith("min") else max(per_solid)
        step_edge = float(summary[f"step_bbox_{axis}"])
        exact_axes += step_edge == union
        within_tol += abs(step_edge - union) <= 1e-9
    chk.add("negvol_bbox", "step bbox axes exactly equal to per-solid union", 5, exact_axes)
    chk.add("negvol_bbox", "step bbox == per-solid union within 1e-9 mm (all 6 axes)",
            True, within_tol == 6)
    for metric, expected in (
        ("mesh_bbox_xmin", "-1.2312843799591064"),
        ("mesh_bbox_xmax", "1.2812716960906982"),
        ("step_bbox_xmin", "-656.8021130207189"),
        ("step_bbox_xmax", "657.1731905161804"),
        ("step_bbox_zmin", "-0.6370131041607638"),
        ("step_bbox_zmax", "912.7729861775923"),
    ):
        chk.add("negvol_bbox", metric.replace("_bbox_", " bbox "), expected, summary[metric])

    # ---- dyn-186 family and dyn-52 join (C090-C111) ----
    family = {r["sha256"] for r in group125
              if (r["rule1_ok"], r["rule2_ok"], r["rule3_ok"]) == ("1", "0", "1")}
    chk.add("dyn186_cross",
            "dyn-186 family (rule1=1,rule2=0,rule3=1 in dyn-125 group)", 11, len(family))
    chk.add("dyn186_cross", "family == phase2a 12 minus 75756ce67e", True,
            family == set(by_part) - {OUTLIER_PART})
    chk.add("dyn186_cross", "family subset of phase2a 12", True, family <= set(by_part))

    join_ids = {pid for pid in family
                if dyn52_by_id.get(pid, {}).get("sub_mechanism") == "occt-checkfail"}

    def dyn52_total(column: str, ids: set[str]) -> int:
        grouped: defaultdict[str, int] = defaultdict(int)
        for pid in ids:
            grouped[column] += int(dyn52_by_id[pid][column] or 0)
        return grouped[column]

    chk.add("dyn186_cross", "dyn-52 occt-checkfail join rows (dyn-186 claim)", 10, len(join_ids))
    chk.add("dyn186_cross", "dyn-52 join bad wires (dyn-186 claim)", 87,
            dyn52_total("deep_bad_wires", join_ids))
    chk.add("dyn186_cross", "dyn-52 join seam edges (dyn-186 claim)", 167,
            dyn52_total("deep_seam_edges", join_ids))
    chk.add("dyn186_cross", "dyn-52 join bad shells (dyn-186 claim)", 0,
            dyn52_total("deep_bad_shells", join_ids))
    chk.add("dyn186_cross", "join subset of family subset of phase2a 12", True,
            join_ids <= family <= set(by_part))
    chk.add("dyn186_cross", "sole family part outside dyn-52 join prefix", "04adbcb7d6",
            ";".join(sorted(pid[:10] for pid in family - join_ids)))
    chk.add("dyn186_cross", "04adbcb7d6 dyn-52 sub_mechanism",
            "corner-refit-shift-exceeded", dyn52_by_id[REPRESENTATIVE_PART]["sub_mechanism"])
    chk.add("dyn186_cross", "75756ce67e dyn-52 sub_mechanism (outside join)",
            "corner-refit-shift-exceeded", dyn52_by_id[OUTLIER_PART]["sub_mechanism"])

    join_statuses = [by_part[pid] for pid in sorted(join_ids)]
    non_join = set(by_part) - join_ids
    chk.add("overlap", "phase2a rows in dyn-52 join", 10, len(join_statuses))
    chk.add("overlap",
            "non-join phase2a rows (04adbcb7d6 family + 75756ce67e outlier)",
            "04adbcb7d6;75756ce67e",
            ";".join(sorted(pid[:10] for pid in non_join)))
    join_bad = total("brepcheck_bad_wires", join_statuses)
    join_seam = total("brepcheck_seam_edges", join_statuses)
    chk.add("overlap", "join-subset bad wires in phase2a vintage", 127, join_bad)
    chk.add("overlap", "join-subset seam edges in phase2a vintage", 167, join_seam)
    chk.add("overlap", "bad decomposition 127(join)+66(04ad)+49(757) == 242", 242,
            join_bad + int(by_part[REPRESENTATIVE_PART]["brepcheck_bad_wires"])
            + int(outlier["brepcheck_bad_wires"]))
    chk.add("overlap", "seam decomposition 167(join)+3(04ad)+4(757) == 174", 174,
            join_seam + int(by_part[REPRESENTATIVE_PART]["brepcheck_seam_edges"])
            + int(outlier["brepcheck_seam_edges"]))

    bad_agree = [pid for pid in join_ids
                 if int(by_part[pid]["brepcheck_bad_wires"])
                 == int(dyn52_by_id[pid]["deep_bad_wires"] or 0)]
    seam_agree = [pid for pid in join_ids
                  if int(by_part[pid]["brepcheck_seam_edges"])
                  == int(dyn52_by_id[pid]["deep_seam_edges"] or 0)]
    chk.add("overlap", "join rows bad_wires phase2a == dyn-52", 9, len(bad_agree))
    chk.add("overlap", "join rows seam_edges phase2a == dyn-52", 10, len(seam_agree))
    divergent = sorted(join_ids - set(bad_agree))
    chk.add("overlap", "sole bad-wires vintage diff part prefix", DIVERGENT_PART_PREFIX,
            ";".join(pid[:10] for pid in divergent))
    chk.add("overlap", "3586266398 bad wires phase2a;dyn-52", "70;30",
            ";".join(f"{by_part[pid]['brepcheck_bad_wires']};"
                     f"{dyn52_by_id[pid]['deep_bad_wires']}" for pid in divergent))
    chk.add("overlap", "bad delta phase2a-join minus dyn-52 join (127-87)", 40,
            join_bad - dyn52_total("deep_bad_wires", join_ids))

    # ---- dyn-195 checks CSV provenance (C112-C114, beyond dyn-206) ----
    dyn195_rows = load(DYN195_CHECKS)
    chk.add("dyn195_source", "dyn-195 checks rows", 111, len(dyn195_rows))
    chk.add("dyn195_source", "dyn-195 checks MATCH rows (expected == observed, result MATCH)",
            111,
            sum(r["result"] == "MATCH" and r["expected"] == r["observed"]
                for r in dyn195_rows))
    chk.add("dyn195_source", "dyn-195 checks sha256", PINNED_SHA256[DYN195_CHECKS.name],
            hashlib.sha256(DYN195_CHECKS.read_bytes()).hexdigest())

    chk.dump(args.out)
    print(
        "dyn-206 recount: %d parts, %d bad wires, %d seam edges, %d checks, %d mismatches"
        % (len(statuses), total("brepcheck_bad_wires"), total("brepcheck_seam_edges"),
           len(chk.rows), chk.mismatches)
    )
    for row in chk.rows:
        if row["result"] == "MISMATCH":
            print(f"MISMATCH {row['check_id']}: {row['description']} "
                  f"(expected {row['expected']}, observed {row['observed']})")
    return 1 if chk.mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
