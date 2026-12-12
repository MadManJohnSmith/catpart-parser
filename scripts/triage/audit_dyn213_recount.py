#!/usr/bin/env python3
"""Independent recount of dyn-213 (which recounted dyn-206 / dyn-195).

Every headline of ``docs/evidence/2026-12-12-dyn-213-dyn206-recount.md`` is
re-derived row by row from the two committed dyn-131 phase-2a CSVs
(``dyn-131-phase2a-checkfail-statuses.csv``, one row per part, and
``dyn-131-phase2a-negative-volume.csv``, one row per measurement), crossed
against dyn-125 (``dyn-125-dev-parts.csv``) and dyn-52
(``topology-refusals-parts.csv``) and finally against the dyn-195 check CSV.
No aggregate from dyn-213, dyn-206 or dyn-195 is used as an input: every
total below is a sum/pivot over the per-part or per-measurement rows, and
the expected values are the claims made by dyn-213's note.  The dyn-213
check CSV is only read at the end, to gate its composition (114 rows = the
111 dyn-206 rows byte-identical + 3 dyn-195 provenance rows).

Run::

    python scripts/triage/audit_dyn213_recount.py

Writes ``docs/evidence/data/dyn-220-dyn213-recount-checks.csv`` and exits
non-zero on any mismatch.  CSV only: no corpus, no OCCT, no held-out.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import re
import subprocess
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"

STATUSES = DATA / "dyn-131-phase2a-checkfail-statuses.csv"
NEGVOL = DATA / "dyn-131-phase2a-negative-volume.csv"
DYN125_PARTS = DATA / "dyn-125-dev-parts.csv"
DYN52_PARTS = DATA / "topology-refusals-parts.csv"
DYN195_CHECKS = DATA / "dyn-195-dyn131p2a-recount-checks.csv"
DYN206_CHECKS = DATA / "dyn-206-dyn195-recount-checks.csv"

#: dyn-213's checks live on its branch until PR #281 merges.
DYN213_CHECKS_PATH = "docs/evidence/data/dyn-213-dyn206-recount-checks.csv"
DYN213_REFS = (
    "origin/fleet/dyn-213-dyn206-recount",
    "fleet/dyn-213-dyn206-recount",
    "origin/t3/dyn-213-dyn206-recount",
    "t3/dyn-213-dyn206-recount",
)

OUT = DATA / "dyn-220-dyn213-recount-checks.csv"

HASHES = {
    STATUSES: "fab77b64e52144cfd4fd34fe1447ce7c5d92b7f4634d272abff368d48522ff88",
    NEGVOL: "da3d44b0525bfa1b7edfc645db395840fd6ae867ca3399e9f5072917c9776ff0",
    DYN125_PARTS: "7c843f91603817c36c7562de5edd58e02515411d29b46f9029926ce1b3da24c3",
    DYN52_PARTS: "cde5c6b7688110399d5c7b4d08b7fd52b5c578061afef13f7059d3ca80e00a6e",
}

NEG_PART = (
    "75756ce67e471aae0e02a8a640feaa8a73b709bb431a8fffd10fe468a10826b1"
)
AD_PART = "04adbcb7d69e18d727eed3269f3549a8c9a1345bfa478b981d2c17a519c2fc9c"

#: dyn-186 claims for the dyn-52 join over the 11-part family.
DYN186_JOIN_ROWS = 10
DYN186_JOIN_BAD_WIRES = 87
DYN186_JOIN_SEAM_EDGES = 167

DYN195_HASH = "9fb9e371f8db37d811d0da80fc8a8ca463ccf76f141736fb9ede44ff3cfb787e"


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def read_dyn213_checks() -> bytes | None:
    """Read dyn-213's check CSV from its branch without checking it out."""
    for ref in DYN213_REFS:
        proc = subprocess.run(
            ["git", "-C", str(ROOT), "show", f"{ref}:{DYN213_CHECKS_PATH}"],
            capture_output=True,
            check=False,
        )
        if proc.returncode == 0:
            return proc.stdout
    return None


class Audit:
    def __init__(self) -> None:
        self.checks: list[dict[str, str]] = []

    def add(self, category: str, description: str, expected: Any, observed: Any) -> None:
        self.checks.append(
            {
                "check_id": "C%03d" % (len(self.checks) + 1),
                "category": category,
                "description": description,
                "expected": str(expected),
                "observed": str(observed),
                "result": "MATCH" if str(expected) == str(observed) else "MISMATCH",
            }
        )

    @property
    def failures(self) -> list[dict[str, str]]:
        return [c for c in self.checks if c["result"] == "MISMATCH"]

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        header = ["check_id", "category", "description", "expected", "observed", "result"]
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=header, extrasaction="raise")
            writer.writeheader()
            writer.writerows(self.checks)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()

    audit = Audit()

    for path, digest in HASHES.items():
        audit.add("file_hash", f"{path.name} sha256", digest,
                  hashlib.sha256(path.read_bytes()).hexdigest())

    statuses = read_csv(STATUSES)
    negvol = read_csv(NEGVOL)
    dyn125 = read_csv(DYN125_PARTS)
    dyn52 = {row["sha256"]: row for row in read_csv(DYN52_PARTS)}
    by_id = {row["part_id"]: row for row in statuses}

    # ---- P2-1 population ----
    audit.add("population", "phase2a status rows", 12, len(statuses))
    audit.add("population", "unique part_ids", 12, len(by_id))
    audit.add("population", "validation_failed rows", 12,
              sum(1 for r in statuses if r["status"] == "validation_failed"))
    audit.add("population", "exact_ok rows", 0,
              sum(1 for r in statuses if r["status"] == "exact_ok"))
    primary = Counter(r["primary_cause"] for r in statuses)
    audit.add("population", "primary BRepCheck_InvalidWire parts", 6,
              primary.get("BRepCheck_InvalidWire", 0))
    audit.add("population", "primary BRepCheck_SelfIntersectingWire parts", 6,
              primary.get("BRepCheck_SelfIntersectingWire", 0))
    audit.add("population", "primary_cause vocabulary",
              "BRepCheck_InvalidWire;BRepCheck_SelfIntersectingWire",
              ";".join(sorted(primary)))
    audit.add("population", "brepcheck_source=wire-census rows", 12,
              sum(1 for r in statuses if r["brepcheck_source"] == "wire-census"))
    audit.add("population", "rows retaining generic BRepCheck_CheckFail", 0,
              sum(1 for r in statuses
                  if "BRepCheck_CheckFail" in (r["primary_cause"], r["occt_statuses"])))
    audit.add("population", "primary == first occt_statuses token rows", 12,
              sum(1 for r in statuses
                  if r["primary_cause"] == r["occt_statuses"].split(";")[0]))
    occt = Counter(r["occt_statuses"] for r in statuses)
    audit.add("population", "occt pure SelfIntersectingWire parts", 6,
              occt.get("BRepCheck_SelfIntersectingWire", 0))
    audit.add("population", "occt pure InvalidWire parts", 2,
              occt.get("BRepCheck_InvalidWire", 0))
    audit.add("population", "occt InvalidWire+SelfIntersectingWire parts", 4,
              occt.get("BRepCheck_InvalidWire;BRepCheck_SelfIntersectingWire", 0))

    # ---- rule cells ----
    audit.add("rules", "rule1_ok True rows", 12,
              sum(1 for r in statuses if r["rule1_ok"] == "True"))
    audit.add("rules", "rule2_ok False rows", 12,
              sum(1 for r in statuses if r["rule2_ok"] == "False"))
    audit.add("rules", "rule3_ok True rows", 11,
              sum(1 for r in statuses if r["rule3_ok"] == "True"))
    audit.add("rules", "rule3_ok False rows", 1,
              sum(1 for r in statuses if r["rule3_ok"] == "False"))
    audit.add("rules", "sole rule3-failing part prefix", "75756ce67e",
              ";".join(sorted(r["part_id"][:10] for r in statuses
                               if r["rule3_ok"] == "False")))

    # ---- wire / seam totals, summed per part ----
    bad_total = sum(int(r["brepcheck_bad_wires"]) for r in statuses)
    seam_total = sum(int(r["brepcheck_seam_edges"]) for r in statuses)
    audit.add("wires", "bad wires total (sum over 12 rows)", 242, bad_total)
    audit.add("wires", "seam edges total (sum over 12 rows)", 174, seam_total)
    audit.add("wires", "rows with bad_wires > 0", 12,
              sum(1 for r in statuses if int(r["brepcheck_bad_wires"]) > 0))
    audit.add("wires", "n_solids sum over 12 rows (11x1 + 1x2)", 13,
              sum(int(r["n_solids"]) for r in statuses))

    rep1 = by_id[AD_PART]
    rep2 = by_id[NEG_PART]
    audit.add("representative", "04adbcb7d6 bad;seam;solids;rule3", "66;3;1;True",
              f"{rep1['brepcheck_bad_wires']};{rep1['brepcheck_seam_edges']};"
              f"{rep1['n_solids']};{rep1['rule3_ok']}")
    audit.add("representative", "75756ce67e bad;seam;solids;rule3", "49;4;2;False",
              f"{rep2['brepcheck_bad_wires']};{rep2['brepcheck_seam_edges']};"
              f"{rep2['n_solids']};{rep2['rule3_ok']}")

    # ---- refusal string and rel_volume_err re-derived per row ----
    refusal_re = re.compile(
        r"solids=(\d+) valid=(\w+) free_edges=(\d+) volume=(\S+) "
        r"statuses=\[(.*?)\] brepcheck=wire-census:bad_wires=(\d+),seam_edges=(\d+)"
    )
    refusal_ok = 0
    rel_ok = 0
    for r in statuses:
        m = refusal_re.search(r["refusal"])
        listed = [s.strip().strip("'") for s in m.group(5).split(",")] if m else []
        if (m
                and m.group(1) == r["n_solids"]
                and m.group(4) == r["volume_mm3"]
                and listed == r["occt_statuses"].split(";")
                and int(m.group(6)) == int(r["brepcheck_bad_wires"])
                and int(m.group(7)) == int(r["brepcheck_seam_edges"])):
            refusal_ok += 1
        vol = float(r["volume_mm3"])
        mesh = float(r["mesh_volume_mm3"])
        if mesh and abs(abs(vol - mesh) / mesh - float(r["rel_volume_err"])) < 1e-15:
            rel_ok += 1
    audit.add("row_derivation", "refusal string matches row cells", 12, refusal_ok)
    audit.add("row_derivation", "rel_volume_err == |vol-mesh|/mesh rows", 12, rel_ok)

    # ---- dyn-125 cross (no held-out) ----
    group125 = [r for r in dyn125
                if r["status"] == "validation_failed"
                and r["primary_cause"] == "BRepCheck_CheckFail"]
    g125 = {r["sha256"]: r for r in group125}
    audit.add("dyn125_cross", "dyn-125 BRepCheck_CheckFail group rows", 12, len(group125))
    audit.add("dyn125_cross", "phase2a set == dyn-125 group set", True,
              set(by_id) == set(g125))
    audit.add("dyn125_cross", "dyn-125 group occt_statuses=CheckFail rows", 12,
              sum(1 for r in group125 if r["occt_statuses"] == "BRepCheck_CheckFail"))
    rule_map = {"True": "1", "False": "0"}
    audit.add("dyn125_cross", "rule1/2/3 cells identical to dyn-125 rows", 12,
              sum(1 for r in statuses
                  if all(rule_map[r[f"rule{i}_ok"]] == g125[r["part_id"]][f"rule{i}_ok"]
                         for i in (1, 2, 3))))
    audit.add("dyn125_cross", "matching n_solids/n_faces/mesh/maxdist rows", 12,
              sum(1 for r in statuses
                  if all(r[k] == g125[r["part_id"]][k]
                         for k in ("n_solids", "n_faces", "mesh_volume_mm3",
                                   "max_vertex_dist_mm"))))
    audit.add("dyn125_cross", "identical volume_mm3 cells (sole diff: 04adbcb7d6)", 11,
              sum(1 for r in statuses
                  if r["volume_mm3"] == g125[r["part_id"]]["volume_mm3"]))
    audit.add("dyn125_cross", "identical rel_volume_err cells (sole diff: 04adbcb7d6)", 11,
              sum(1 for r in statuses
                  if r["rel_volume_err"] == g125[r["part_id"]]["rel_volume_err"]))
    audit.add("dyn125_cross", "sole volume-differing part prefix", "04adbcb7d6",
              ";".join(sorted(r["part_id"][:10] for r in statuses
                               if r["volume_mm3"] != g125[r["part_id"]]["volume_mm3"])))
    audit.add("dyn125_cross", "paths under corpus/", 12,
              sum(1 for r in group125 if r["local_path"].startswith("corpus/")))
    audit.add("dyn125_cross", "paths naming heldout", 0,
              sum(1 for r in group125 if "heldout" in r["local_path"].lower()))

    # ---- P2-3 negative volume ----
    audit.add("negvol", "negative-volume rows", 56, len(negvol))
    audit.add("negvol", "unique part_ids", 1, len({r["part_id"] for r in negvol}))
    audit.add("negvol", "part is the phase2a rule3-failing part", NEG_PART,
              negvol[0]["part_id"])
    scopes = Counter(r["scope"] for r in negvol)
    audit.add("negvol", "summary rows", 28, scopes.get("summary", 0))
    audit.add("negvol", "solid-0 rows", 14, scopes.get("solid-0", 0))
    audit.add("negvol", "solid-1 rows", 14, scopes.get("solid-1", 0))
    audit.add("negvol", "duplicate (scope,metric) pairs", 0,
              sum(1 for c in Counter((r["scope"], r["metric"]) for r in negvol).values()
                  if c > 1))
    val = {(r["scope"], r["metric"]): r["value"] for r in negvol}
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
        audit.add("negvol_summary", f"summary {metric}", expected, val[("summary", metric)])

    v0 = float(val[("solid-0", "volume_mm3")])
    v1 = float(val[("solid-1", "volume_mm3")])
    audit.add("negvol_solids", "solid-0 volume_mm3", "-2.809640138707448", repr(v0))
    audit.add("negvol_solids", "solid-1 volume_mm3", "-3.2126761819901715", repr(v1))
    audit.add("negvol_solids", "solid-0 reversed_volume = -volume",
              val[("solid-0", "reversed_volume_mm3")], repr(-v0))
    audit.add("negvol_solids", "solid-1 reversed_volume = -volume",
              val[("solid-1", "reversed_volume_mm3")], repr(-v1))
    audit.add("negvol_solids", "per-solid sum recomputed == summary",
              val[("summary", "solid_volume_sum_mm3")], repr(v0 + v1))
    audit.add("negvol_solids", "reversed sum recomputed == summary",
              val[("summary", "reversed_solid_volume_sum_mm3")], repr(-(v0 + v1)))
    audit.add("negvol_solids", "total - per-solid sum recomputed == summary",
              val[("summary", "total_minus_solid_sum_mm3")],
              repr(float(val[("summary", "total_volume_mm3")]) - (v0 + v1)))
    audit.add("negvol_solids", "negative per-solid volumes count", 2,
              sum(1 for v in (v0, v1) if v < 0))
    audit.add("negvol_solids", "shell orientations (solid-0;solid-1)",
              "TopAbs_REVERSED;TopAbs_REVERSED",
              f"{val[('solid-0', 'shell_orientation')]};"
              f"{val[('solid-1', 'shell_orientation')]}")
    audit.add("negvol_solids", "solid orientations (solid-0;solid-1)",
              "TopAbs_FORWARD;TopAbs_FORWARD",
              f"{val[('solid-0', 'solid_orientation')]};"
              f"{val[('solid-1', 'solid_orientation')]}")
    audit.add("negvol_solids", "per-solid n_shells sum == summary n_shells",
              val[("summary", "n_shells")],
              str(int(val[("solid-0", "n_shells")]) + int(val[("solid-1", "n_shells")])))
    audit.add("negvol_solids", "per-solid n_faces sum (169+171) == n_faces_occt",
              val[("summary", "n_faces_occt")],
              str(int(val[("solid-0", "n_faces")]) + int(val[("solid-1", "n_faces")])))
    audit.add("negvol_solids", "per-solid faces>10mm sum (8+5) == summary",
              val[("summary", "faces_extent_gt_10mm")],
              str(int(val[("solid-0", "faces_extent_gt_10mm")])
                  + int(val[("solid-1", "faces_extent_gt_10mm")])))
    audit.add("negvol_solids", "per-solid is_valid (solid-0;solid-1)", "0;0",
              f"{val[('solid-0', 'is_valid')]};{val[('solid-1', 'is_valid')]}")

    audit.add("negvol_cross", "statuses volume == summary total_volume",
              val[("summary", "total_volume_mm3")], rep2["volume_mm3"])
    audit.add("negvol_cross", "statuses mesh_volume == summary mesh_volume",
              val[("summary", "mesh_volume_mm3")], rep2["mesh_volume_mm3"])
    audit.add("negvol_cross", "statuses n_solids == summary n_solids",
              val[("summary", "n_solids")], rep2["n_solids"])
    audit.add("negvol_cross", "statuses n_faces == summary n_faces_step",
              val[("summary", "n_faces_step")], rep2["n_faces"])

    axes = ("xmin", "ymin", "zmin", "xmax", "ymax", "zmax")
    exact_axes = 0
    union_ok = True
    for axis in axes:
        s0 = float(val[("solid-0", f"bbox_{axis}")])
        s1 = float(val[("solid-1", f"bbox_{axis}")])
        summary = float(val[("summary", f"step_bbox_{axis}")])
        union = min(s0, s1) if axis.endswith("min") else max(s0, s1)
        if summary == union:
            exact_axes += 1
        if abs(summary - union) > 1e-9:
            union_ok = False
    audit.add("negvol_bbox", "step bbox axes exactly equal to per-solid union", 5, exact_axes)
    audit.add("negvol_bbox", "step bbox == per-solid union within 1e-9 mm (all 6 axes)",
              True, union_ok)
    for desc, metric, expected in (
        ("mesh bbox xmin", "mesh_bbox_xmin", "-1.2312843799591064"),
        ("mesh bbox xmax", "mesh_bbox_xmax", "1.2812716960906982"),
        ("step bbox xmin", "step_bbox_xmin", "-656.8021130207189"),
        ("step bbox xmax", "step_bbox_xmax", "657.1731905161804"),
        ("step bbox zmin", "step_bbox_zmin", "-0.6370131041607638"),
        ("step bbox zmax", "step_bbox_zmax", "912.7729861775923"),
    ):
        audit.add("negvol_bbox", desc, expected, val[("summary", metric)])

    # ---- dyn-186 family and dyn-52 join ----
    family = {r["sha256"] for r in group125
              if r["rule1_ok"] == "1" and r["rule2_ok"] == "0" and r["rule3_ok"] == "1"}
    audit.add("dyn186_cross", "dyn-186 family (rule1=1,rule2=0,rule3=1 in dyn-125 group)",
              11, len(family))
    audit.add("dyn186_cross", "family == phase2a 12 minus 75756ce67e", True,
              family == set(by_id) - {NEG_PART})
    audit.add("dyn186_cross", "family subset of phase2a 12", True, family <= set(by_id))

    join_ids = {pid for pid in family
                if dyn52.get(pid, {}).get("sub_mechanism") == "occt-checkfail"}
    join_rows = [dyn52[pid] for pid in sorted(join_ids)]
    join_bad = sum(int(r["deep_bad_wires"] or 0) for r in join_rows)
    join_seam = sum(int(r["deep_seam_edges"] or 0) for r in join_rows)
    audit.add("dyn186_cross", "dyn-52 occt-checkfail join rows (dyn-186 claim)",
              DYN186_JOIN_ROWS, len(join_rows))
    audit.add("dyn186_cross", "dyn-52 join bad wires (dyn-186 claim)",
              DYN186_JOIN_BAD_WIRES, join_bad)
    audit.add("dyn186_cross", "dyn-52 join seam edges (dyn-186 claim)",
              DYN186_JOIN_SEAM_EDGES, join_seam)
    audit.add("dyn186_cross", "dyn-52 join bad shells (dyn-186 claim)", 0,
              sum(int(r["deep_bad_shells"] or 0) for r in join_rows))
    audit.add("dyn186_cross", "join subset of family subset of phase2a 12", True,
              join_ids <= family <= set(by_id))
    audit.add("dyn186_cross", "sole family part outside dyn-52 join prefix", "04adbcb7d6",
              ";".join(sorted(pid[:10] for pid in family - join_ids)))
    audit.add("dyn186_cross", "04adbcb7d6 dyn-52 sub_mechanism",
              "corner-refit-shift-exceeded", dyn52[AD_PART]["sub_mechanism"])
    audit.add("dyn186_cross", "75756ce67e dyn-52 sub_mechanism (outside join)",
              "corner-refit-shift-exceeded", dyn52[NEG_PART]["sub_mechanism"])

    join_statuses = [by_id[pid] for pid in sorted(join_ids)]
    non_join_ids = set(by_id) - join_ids
    join_bad_p2a = sum(int(r["brepcheck_bad_wires"]) for r in join_statuses)
    join_seam_p2a = sum(int(r["brepcheck_seam_edges"]) for r in join_statuses)
    audit.add("overlap", "phase2a rows in dyn-52 join", 10, len(join_statuses))
    audit.add("overlap", "non-join phase2a rows (04adbcb7d6 family + 75756ce67e outlier)",
              "04adbcb7d6;75756ce67e",
              ";".join(sorted(pid[:10] for pid in non_join_ids)))
    audit.add("overlap", "join-subset bad wires in phase2a vintage", 127, join_bad_p2a)
    audit.add("overlap", "join-subset seam edges in phase2a vintage", 167, join_seam_p2a)
    audit.add("overlap", "bad decomposition 127(join)+66(04ad)+49(757) == 242", 242,
              join_bad_p2a + int(rep1["brepcheck_bad_wires"])
              + int(rep2["brepcheck_bad_wires"]))
    audit.add("overlap", "seam decomposition 167(join)+3(04ad)+4(757) == 174", 174,
              join_seam_p2a + int(rep1["brepcheck_seam_edges"])
              + int(rep2["brepcheck_seam_edges"]))

    bad_match = [pid for pid in sorted(join_ids)
                 if int(by_id[pid]["brepcheck_bad_wires"])
                 == int(dyn52[pid]["deep_bad_wires"] or 0)]
    seam_match = [pid for pid in sorted(join_ids)
                  if int(by_id[pid]["brepcheck_seam_edges"])
                  == int(dyn52[pid]["deep_seam_edges"] or 0)]
    audit.add("overlap", "join rows bad_wires phase2a == dyn-52", 9, len(bad_match))
    audit.add("overlap", "join rows seam_edges phase2a == dyn-52", 10, len(seam_match))
    bad_diff = sorted(join_ids - set(bad_match))
    audit.add("overlap", "sole bad-wires vintage diff part prefix", "3586266398",
              ";".join(pid[:10] for pid in bad_diff))
    if bad_diff:
        pid = bad_diff[0]
        audit.add("overlap", "3586266398 bad wires phase2a;dyn-52", "70;30",
                  f"{by_id[pid]['brepcheck_bad_wires']};{dyn52[pid]['deep_bad_wires']}")
    audit.add("overlap", "bad delta phase2a-join minus dyn-52 join (127-87)", 40,
              join_bad_p2a - DYN186_JOIN_BAD_WIRES)

    # ---- dyn-195 provenance (the 3 checks dyn-213 adds to the 111) ----
    dyn195 = read_csv(DYN195_CHECKS)
    audit.add("dyn195_source", "dyn-195 checks rows", 111, len(dyn195))
    audit.add("dyn195_source",
              "dyn-195 checks MATCH rows (expected == observed, result MATCH)", 111,
              sum(1 for r in dyn195
                  if r["result"] == "MATCH" and r["expected"] == r["observed"]))
    audit.add("dyn195_source", "dyn-195 checks sha256", DYN195_HASH,
              hashlib.sha256(DYN195_CHECKS.read_bytes()).hexdigest())

    # ---- gate: dyn-213's CSV is exactly 111 dyn-206 rows + 3 provenance rows ----
    dyn213_raw = read_dyn213_checks()
    dyn206_lines = DYN206_CHECKS.read_text(encoding="utf-8").splitlines()
    composition = "unavailable"
    if dyn213_raw is not None:
        dyn213_lines = dyn213_raw.decode("utf-8").splitlines()
        head = dyn213_lines[1:112]
        tail = dyn213_lines[112:]
        tail_ids = [line.split(",")[0] for line in tail]
        tail_ok = tail_ids == ["C112", "C113", "C114"] and all(
            line.split(",")[-1] == "MATCH" for line in tail
        )
        composition = (
            f"{len(dyn213_lines) - 1} rows; "
            f"first111==dyn206:{head == dyn206_lines[1:112]}; "
            f"tail3==provenance:{tail_ok}"
        )
    audit.add("dyn213_composition",
              "dyn-213 checks = 114 rows (111 dyn-206 byte-identical + C112-C114 provenance)",
              "114 rows; first111==dyn206:True; tail3==provenance:True", composition)

    audit.write(args.out)
    print(
        "dyn-213 recount: %d parts, %d bad wires, %d seam edges, "
        "%d checks, %d mismatches"
        % (len(statuses), bad_total, seam_total, len(audit.checks), len(audit.failures))
    )
    if audit.failures:
        for failure in audit.failures:
            print(
                "MISMATCH %s: %s (expected %s, observed %s)"
                % (failure["check_id"], failure["description"],
                   failure["expected"], failure["observed"])
            )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
