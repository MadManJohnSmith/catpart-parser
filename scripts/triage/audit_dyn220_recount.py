#!/usr/bin/env python3
"""Independent recount of dyn-220 (which recounted dyn-213 / dyn-206 / dyn-195).

Every headline in ``docs/evidence/2026-12-12-dyn-220-dyn213-recount.md``
(on ``origin/t3/dyn-220-dyn213-recount``, read with ``git show`` -- never
checked out or edited here) is re-derived from the committed dyn-131
phase-2a source rows: one row per part in
``dyn-131-phase2a-checkfail-statuses.csv`` and one row per measurement in
``dyn-131-phase2a-negative-volume.csv``, crossed against dyn-125
(``dyn-125-dev-parts.csv``) and dyn-52 (``topology-refusals-parts.csv``).
No aggregate published by dyn-220, dyn-213, dyn-206 or dyn-195 is an
input: totals are sums/pivots over the per-part/per-measurement rows and
the expected values are the claims stated in the dyn-220 note (and, for
the 12 per-part rows in its table, checked one row at a time here).

Run::

    python scripts/triage/audit_dyn220_recount.py

Writes ``docs/evidence/data/dyn-225-dyn220-recount-checks.csv`` and exits
non-zero on any mismatch. CSV only: no corpus, no OCCT, no held-out.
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

STATUS_ROWS = DATA / "dyn-131-phase2a-checkfail-statuses.csv"
MEASURE_ROWS = DATA / "dyn-131-phase2a-negative-volume.csv"
DYN125_ROWS = DATA / "dyn-125-dev-parts.csv"
DYN52_ROWS = DATA / "topology-refusals-parts.csv"
DYN195_CHECKS = DATA / "dyn-195-dyn131p2a-recount-checks.csv"
DYN206_CHECKS = DATA / "dyn-206-dyn195-recount-checks.csv"
DYN213_CHECKS = DATA / "dyn-213-dyn206-recount-checks.csv"

OUT = DATA / "dyn-225-dyn220-recount-checks.csv"

SOURCE_SHA256 = {
    STATUS_ROWS: "fab77b64e52144cfd4fd34fe1447ce7c5d92b7f4634d272abff368d48522ff88",
    MEASURE_ROWS: "da3d44b0525bfa1b7edfc645db395840fd6ae867ca3399e9f5072917c9776ff0",
    DYN125_ROWS: "7c843f91603817c36c7562de5edd58e02515411d29b46f9029926ce1b3da24c3",
    DYN52_ROWS: "cde5c6b7688110399d5c7b4d08b7fd52b5c578061afef13f7059d3ca80e00a6e",
}
DYN195_SHA256 = "9fb9e371f8db37d811d0da80fc8a8ca463ccf76f141736fb9ede44ff3cfb787e"

# The single rule-3-failing / negative-volume part and the family member
# dyn-52 files under a different sub-mechanism (both named in dyn-220).
NEG_PART = "75756ce67e471aae0e02a8a640feaa8a73b709bb431a8fffd10fe468a10826b1"
EXAMPLE_PART = "04adbcb7d69e18d727eed3269f3549a8c9a1345bfa478b981d2c17a519c2fc9c"

# Per-part table printed in dyn-220: prefix -> (primary, bad, seam, solids,
# rule3). Checked row by row at the end (C117--C128), not taken as input.
PER_PART_TABLE = {
    "04adbcb7d6": ("SelfIntersectingWire", 66, 3, 1, "True"),
    "2b7d5e73dd": ("InvalidWire", 16, 6, 1, "True"),
    "3586266398": ("InvalidWire", 70, 0, 1, "True"),
    "5eac5773b3": ("InvalidWire", 9, 21, 1, "True"),
    "6a53ddc2d2": ("SelfIntersectingWire", 3, 4, 1, "True"),
    "75756ce67e": ("InvalidWire", 49, 4, 2, "False"),
    "998e4b3944": ("SelfIntersectingWire", 4, 40, 1, "True"),
    "9da604ebd4": ("InvalidWire", 10, 18, 1, "True"),
    "b04ed01f8a": ("SelfIntersectingWire", 4, 40, 1, "True"),
    "c0315f35c8": ("SelfIntersectingWire", 1, 8, 1, "True"),
    "c93c92f909": ("InvalidWire", 3, 24, 1, "True"),
    "e4f41b6c48": ("SelfIntersectingWire", 7, 6, 1, "True"),
}

DYN220_CHECKS_REPO_PATH = "docs/evidence/data/dyn-220-dyn213-recount-checks.csv"
DYN220_REFS = (
    "origin/t3/dyn-220-dyn213-recount",
    "t3/dyn-220-dyn213-recount",
    "origin/fleet/dyn-220-dyn213-recount",
    "fleet/dyn-220-dyn213-recount",
)


def load(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def git_show(repo_path: str, refs: tuple[str, ...]) -> bytes | None:
    """Bytes of ``repo_path`` at the first ref that has it, else None."""
    for ref in refs:
        proc = subprocess.run(
            ["git", "-C", str(ROOT), "show", f"{ref}:{repo_path}"],
            capture_output=True,
            check=False,
        )
        if proc.returncode == 0:
            return proc.stdout
    return None


def total(rows: list[dict[str, str]], field: str) -> int:
    return sum(int(r[field]) for r in rows)


class Checks:
    def __init__(self) -> None:
        self.rows: list[dict[str, str]] = []

    def add(self, category: str, description: str, expected: Any, observed: Any) -> None:
        self.rows.append(
            {
                "check_id": f"C{len(self.rows) + 1:03d}",
                "category": category,
                "description": description,
                "expected": str(expected),
                "observed": str(observed),
                "result": "MATCH" if str(expected) == str(observed) else "MISMATCH",
            }
        )

    @property
    def failures(self) -> list[dict[str, str]]:
        return [r for r in self.rows if r["result"] != "MATCH"]

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        fields = ["check_id", "category", "description", "expected", "observed", "result"]
        with path.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=fields, extrasaction="raise")
            writer.writeheader()
            writer.writerows(self.rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()

    ck = Checks()

    # Provenance of the four source files dyn-220 anchored on.
    for path, digest in SOURCE_SHA256.items():
        ck.add("file_hash", f"{path.name} sha256", digest,
               hashlib.sha256(path.read_bytes()).hexdigest())

    statuses = load(STATUS_ROWS)
    measures = load(MEASURE_ROWS)
    dyn125 = load(DYN125_ROWS)
    dyn52 = {r["sha256"]: r for r in load(DYN52_ROWS)}
    by_part = {r["part_id"]: r for r in statuses}

    # --- the 12 phase-2a parts, counted from the rows themselves ---
    primaries = Counter(r["primary_cause"] for r in statuses)
    status_vocab = Counter(r["occt_statuses"] for r in statuses)
    ck.add("population", "phase2a status rows", 12, len(statuses))
    ck.add("population", "unique part_ids", 12, len(by_part))
    ck.add("population", "validation_failed rows", 12,
           sum(r["status"] == "validation_failed" for r in statuses))
    ck.add("population", "exact_ok rows", 0,
           sum(r["status"] == "exact_ok" for r in statuses))
    ck.add("population", "primary BRepCheck_InvalidWire parts", 6,
           primaries.get("BRepCheck_InvalidWire", 0))
    ck.add("population", "primary BRepCheck_SelfIntersectingWire parts", 6,
           primaries.get("BRepCheck_SelfIntersectingWire", 0))
    ck.add("population", "primary_cause vocabulary",
           "BRepCheck_InvalidWire;BRepCheck_SelfIntersectingWire",
           ";".join(sorted(primaries)))
    ck.add("population", "brepcheck_source=wire-census rows", 12,
           sum(r["brepcheck_source"] == "wire-census" for r in statuses))
    ck.add("population", "rows retaining generic BRepCheck_CheckFail", 0,
           sum("BRepCheck_CheckFail" in (r["primary_cause"], r["occt_statuses"])
               for r in statuses))
    ck.add("population", "primary == first occt_statuses token rows", 12,
           sum(r["primary_cause"] == r["occt_statuses"].split(";")[0]
               for r in statuses))
    ck.add("population", "occt pure SelfIntersectingWire parts", 6,
           status_vocab.get("BRepCheck_SelfIntersectingWire", 0))
    ck.add("population", "occt pure InvalidWire parts", 2,
           status_vocab.get("BRepCheck_InvalidWire", 0))
    ck.add("population", "occt InvalidWire+SelfIntersectingWire parts", 4,
           status_vocab.get(
               "BRepCheck_InvalidWire;BRepCheck_SelfIntersectingWire", 0))

    # Rule cells.
    ck.add("rules", "rule1_ok True rows", 12,
           sum(r["rule1_ok"] == "True" for r in statuses))
    ck.add("rules", "rule2_ok False rows", 12,
           sum(r["rule2_ok"] == "False" for r in statuses))
    ck.add("rules", "rule3_ok True rows", 11,
           sum(r["rule3_ok"] == "True" for r in statuses))
    ck.add("rules", "rule3_ok False rows", 1,
           sum(r["rule3_ok"] == "False" for r in statuses))
    ck.add("rules", "sole rule3-failing part prefix", "75756ce67e",
           ";".join(sorted(r["part_id"][:10] for r in statuses
                            if r["rule3_ok"] == "False")))

    # Wire / seam / solid totals as per-row sums.
    bad_wires = total(statuses, "brepcheck_bad_wires")
    seam_edges = total(statuses, "brepcheck_seam_edges")
    ck.add("wires", "bad wires total (sum over 12 rows)", 242, bad_wires)
    ck.add("wires", "seam edges total (sum over 12 rows)", 174, seam_edges)
    ck.add("wires", "rows with bad_wires > 0", 12,
           sum(int(r["brepcheck_bad_wires"]) > 0 for r in statuses))
    ck.add("wires", "n_solids sum over 12 rows (11x1 + 1x2)", 13,
           total(statuses, "n_solids"))

    def cells(part_id: str) -> str:
        r = by_part[part_id]
        return (f"{r['brepcheck_bad_wires']};{r['brepcheck_seam_edges']};"
                f"{r['n_solids']};{r['rule3_ok']}")

    ck.add("representative", "04adbcb7d6 bad;seam;solids;rule3",
           "66;3;1;True", cells(EXAMPLE_PART))
    ck.add("representative", "75756ce67e bad;seam;solids;rule3",
           "49;4;2;False", cells(NEG_PART))

    # Row-internal derivations: refusal text and rel_volume_err.
    refusal_re = re.compile(
        r"solids=(\d+) valid=(\w+) free_edges=(\d+) volume=(\S+) "
        r"statuses=\[(.*?)\] brepcheck=wire-census:bad_wires=(\d+),seam_edges=(\d+)"
    )
    refusal_rows = relerr_rows = 0
    for r in statuses:
        m = refusal_re.search(r["refusal"])
        if m:
            listed = [s.strip().strip("'") for s in m.group(5).split(",")]
            if (m.group(1) == r["n_solids"] and m.group(4) == r["volume_mm3"]
                    and listed == r["occt_statuses"].split(";")
                    and int(m.group(6)) == int(r["brepcheck_bad_wires"])
                    and int(m.group(7)) == int(r["brepcheck_seam_edges"])):
                refusal_rows += 1
        mesh = float(r["mesh_volume_mm3"])
        if mesh and abs(abs(float(r["volume_mm3"]) - mesh) / mesh
                        - float(r["rel_volume_err"])) < 1e-15:
            relerr_rows += 1
    ck.add("row_derivation", "refusal string matches row cells", 12, refusal_rows)
    ck.add("row_derivation", "rel_volume_err == |vol-mesh|/mesh rows", 12, relerr_rows)

    # --- cross against dyn-125 (no held-out rows in the group) ---
    group125 = [r for r in dyn125 if r["status"] == "validation_failed"
                and r["primary_cause"] == "BRepCheck_CheckFail"]
    g125 = {r["sha256"]: r for r in group125}
    ck.add("dyn125_cross", "dyn-125 BRepCheck_CheckFail group rows", 12, len(group125))
    ck.add("dyn125_cross", "phase2a set == dyn-125 group set", True,
           set(by_part) == set(g125))
    ck.add("dyn125_cross", "dyn-125 group occt_statuses=CheckFail rows", 12,
           sum(r["occt_statuses"] == "BRepCheck_CheckFail" for r in group125))
    rule_as_10 = {"True": "1", "False": "0"}
    ck.add("dyn125_cross", "rule1/2/3 cells identical to dyn-125 rows", 12,
           sum(all(rule_as_10[r[f"rule{i}_ok"]] == g125[r["part_id"]][f"rule{i}_ok"]
                   for i in (1, 2, 3)) for r in statuses))
    ck.add("dyn125_cross", "matching n_solids/n_faces/mesh/maxdist rows", 12,
           sum(all(r[k] == g125[r["part_id"]][k] for k in
                   ("n_solids", "n_faces", "mesh_volume_mm3", "max_vertex_dist_mm"))
               for r in statuses))
    ck.add("dyn125_cross", "identical volume_mm3 cells (sole diff: 04adbcb7d6)", 11,
           sum(r["volume_mm3"] == g125[r["part_id"]]["volume_mm3"] for r in statuses))
    ck.add("dyn125_cross", "identical rel_volume_err cells (sole diff: 04adbcb7d6)", 11,
           sum(r["rel_volume_err"] == g125[r["part_id"]]["rel_volume_err"]
               for r in statuses))
    ck.add("dyn125_cross", "sole volume-differing part prefix", "04adbcb7d6",
           ";".join(sorted(r["part_id"][:10] for r in statuses
                            if r["volume_mm3"]
                            != g125[r["part_id"]]["volume_mm3"])))
    ck.add("dyn125_cross", "paths under corpus/", 12,
           sum(r["local_path"].startswith("corpus/") for r in group125))
    ck.add("dyn125_cross", "paths naming heldout", 0,
           sum("heldout" in r["local_path"].lower() for r in group125))

    # --- negative-volume measurements (56 rows, one part) ---
    scopes = Counter(r["scope"] for r in measures)
    ck.add("negvol", "negative-volume rows", 56, len(measures))
    ck.add("negvol", "unique part_ids", 1, len({r["part_id"] for r in measures}))
    ck.add("negvol", "part is the phase2a rule3-failing part", NEG_PART,
           measures[0]["part_id"])
    ck.add("negvol", "summary rows", 28, scopes.get("summary", 0))
    ck.add("negvol", "solid-0 rows", 14, scopes.get("solid-0", 0))
    ck.add("negvol", "solid-1 rows", 14, scopes.get("solid-1", 0))
    ck.add("negvol", "duplicate (scope,metric) pairs", 0,
           sum(n > 1 for n in Counter((r["scope"], r["metric"])
                                       for r in measures).values()))
    val = {(r["scope"], r["metric"]): r["value"] for r in measures}
    # Summary claims as printed by dyn-220 (STEP identity is presence only:
    # the STEP bytes are not committed and are never opened here).
    for metric, expected in {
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
    }.items():
        ck.add("negvol_summary", f"summary {metric}", expected, val[("summary", metric)])

    v0 = float(val[("solid-0", "volume_mm3")])
    v1 = float(val[("solid-1", "volume_mm3")])
    total_vol = float(val[("summary", "total_volume_mm3")])
    ck.add("negvol_solids", "solid-0 volume_mm3", "-2.809640138707448", repr(v0))
    ck.add("negvol_solids", "solid-1 volume_mm3", "-3.2126761819901715", repr(v1))
    ck.add("negvol_solids", "solid-0 reversed_volume = -volume",
           val[("solid-0", "reversed_volume_mm3")], repr(-v0))
    ck.add("negvol_solids", "solid-1 reversed_volume = -volume",
           val[("solid-1", "reversed_volume_mm3")], repr(-v1))
    ck.add("negvol_solids", "per-solid sum recomputed == summary",
           val[("summary", "solid_volume_sum_mm3")], repr(v0 + v1))
    ck.add("negvol_solids", "reversed sum recomputed == summary",
           val[("summary", "reversed_solid_volume_sum_mm3")], repr(-(v0 + v1)))
    ck.add("negvol_solids", "total - per-solid sum recomputed == summary",
           val[("summary", "total_minus_solid_sum_mm3")], repr(total_vol - (v0 + v1)))
    ck.add("negvol_solids", "negative per-solid volumes count", 2,
           sum(v < 0 for v in (v0, v1)))
    ck.add("negvol_solids", "shell orientations (solid-0;solid-1)",
           "TopAbs_REVERSED;TopAbs_REVERSED",
           f"{val[('solid-0', 'shell_orientation')]};"
           f"{val[('solid-1', 'shell_orientation')]}")
    ck.add("negvol_solids", "solid orientations (solid-0;solid-1)",
           "TopAbs_FORWARD;TopAbs_FORWARD",
           f"{val[('solid-0', 'solid_orientation')]};"
           f"{val[('solid-1', 'solid_orientation')]}")
    ck.add("negvol_solids", "per-solid n_shells sum == summary n_shells",
           val[("summary", "n_shells")],
           int(val[("solid-0", "n_shells")]) + int(val[("solid-1", "n_shells")]))
    ck.add("negvol_solids", "per-solid n_faces sum (169+171) == n_faces_occt",
           val[("summary", "n_faces_occt")],
           int(val[("solid-0", "n_faces")]) + int(val[("solid-1", "n_faces")]))
    ck.add("negvol_solids", "per-solid faces>10mm sum (8+5) == summary",
           val[("summary", "faces_extent_gt_10mm")],
           int(val[("solid-0", "faces_extent_gt_10mm")])
           + int(val[("solid-1", "faces_extent_gt_10mm")]))
    ck.add("negvol_solids", "per-solid is_valid (solid-0;solid-1)", "0;0",
           f"{val[('solid-0', 'is_valid')]};{val[('solid-1', 'is_valid')]}")

    neg_row = by_part[NEG_PART]
    ck.add("negvol_cross", "statuses volume == summary total_volume",
           val[("summary", "total_volume_mm3")], neg_row["volume_mm3"])
    ck.add("negvol_cross", "statuses mesh_volume == summary mesh_volume",
           val[("summary", "mesh_volume_mm3")], neg_row["mesh_volume_mm3"])
    ck.add("negvol_cross", "statuses n_solids == summary n_solids",
           val[("summary", "n_solids")], neg_row["n_solids"])
    ck.add("negvol_cross", "statuses n_faces == summary n_faces_step",
           val[("summary", "n_faces_step")], neg_row["n_faces"])

    axes = ("xmin", "ymin", "zmin", "xmax", "ymax", "zmax")
    exact_axes = 0
    union_within_tol = True
    for axis in axes:
        lo = min(float(val[("solid-0", f"bbox_{axis}")]),
                 float(val[("solid-1", f"bbox_{axis}")]))
        hi = max(float(val[("solid-0", f"bbox_{axis}")]),
                 float(val[("solid-1", f"bbox_{axis}")]))
        union = lo if axis.endswith("min") else hi
        step_axis = float(val[("summary", f"step_bbox_{axis}")])
        exact_axes += step_axis == union
        union_within_tol &= abs(step_axis - union) <= 1e-9
    ck.add("negvol_bbox", "step bbox axes exactly equal to per-solid union",
           5, exact_axes)
    ck.add("negvol_bbox",
           "step bbox == per-solid union within 1e-9 mm (all 6 axes)",
           True, union_within_tol)
    for description, metric, expected in (
        ("mesh bbox xmin", "mesh_bbox_xmin", "-1.2312843799591064"),
        ("mesh bbox xmax", "mesh_bbox_xmax", "1.2812716960906982"),
        ("step bbox xmin", "step_bbox_xmin", "-656.8021130207189"),
        ("step bbox xmax", "step_bbox_xmax", "657.1731905161804"),
        ("step bbox zmin", "step_bbox_zmin", "-0.6370131041607638"),
        ("step bbox zmax", "step_bbox_zmax", "912.7729861775923"),
    ):
        ck.add("negvol_bbox", description, expected, val[("summary", metric)])

    # --- dyn-186 family and its dyn-52 join, rebuilt from dyn-125/dyn-52 ---
    family = {r["sha256"] for r in group125
              if (r["rule1_ok"], r["rule2_ok"], r["rule3_ok"]) == ("1", "0", "1")}
    join_ids = {pid for pid in family
                if dyn52.get(pid, {}).get("sub_mechanism") == "occt-checkfail"}
    join_rows = [dyn52[pid] for pid in sorted(join_ids)]
    join_bad_52 = sum(int(r["deep_bad_wires"] or 0) for r in join_rows)
    join_seam_52 = sum(int(r["deep_seam_edges"] or 0) for r in join_rows)
    ck.add("dyn186_cross",
           "dyn-186 family (rule1=1,rule2=0,rule3=1 in dyn-125 group)",
           11, len(family))
    ck.add("dyn186_cross", "family == phase2a 12 minus 75756ce67e", True,
           family == set(by_part) - {NEG_PART})
    ck.add("dyn186_cross", "family subset of phase2a 12", True,
           family <= set(by_part))
    ck.add("dyn186_cross", "dyn-52 occt-checkfail join rows (dyn-186 claim)",
           10, len(join_rows))
    ck.add("dyn186_cross", "dyn-52 join bad wires (dyn-186 claim)", 87, join_bad_52)
    ck.add("dyn186_cross", "dyn-52 join seam edges (dyn-186 claim)", 167, join_seam_52)
    ck.add("dyn186_cross", "dyn-52 join bad shells (dyn-186 claim)", 0,
           sum(int(r["deep_bad_shells"] or 0) for r in join_rows))
    ck.add("dyn186_cross", "join subset of family subset of phase2a 12", True,
           join_ids <= family <= set(by_part))
    ck.add("dyn186_cross", "sole family part outside dyn-52 join prefix",
           "04adbcb7d6",
           ";".join(sorted(pid[:10] for pid in family - join_ids)))
    ck.add("dyn186_cross", "04adbcb7d6 dyn-52 sub_mechanism",
           "corner-refit-shift-exceeded", dyn52[EXAMPLE_PART]["sub_mechanism"])
    ck.add("dyn186_cross", "75756ce67e dyn-52 sub_mechanism (outside join)",
           "corner-refit-shift-exceeded", dyn52[NEG_PART]["sub_mechanism"])

    join_statuses = [by_part[pid] for pid in sorted(join_ids)]
    outside_ids = set(by_part) - join_ids
    join_bad_p2a = total(join_statuses, "brepcheck_bad_wires")
    join_seam_p2a = total(join_statuses, "brepcheck_seam_edges")
    ck.add("overlap", "phase2a rows in dyn-52 join", 10, len(join_statuses))
    ck.add("overlap",
           "non-join phase2a rows (04adbcb7d6 family + 75756ce67e outlier)",
           "04adbcb7d6;75756ce67e",
           ";".join(sorted(pid[:10] for pid in outside_ids)))
    ck.add("overlap", "join-subset bad wires in phase2a vintage", 127, join_bad_p2a)
    ck.add("overlap", "join-subset seam edges in phase2a vintage", 167, join_seam_p2a)
    ck.add("overlap", "bad decomposition 127(join)+66(04ad)+49(757) == 242", 242,
           join_bad_p2a + int(by_part[EXAMPLE_PART]["brepcheck_bad_wires"])
           + int(neg_row["brepcheck_bad_wires"]))
    ck.add("overlap", "seam decomposition 167(join)+3(04ad)+4(757) == 174", 174,
           join_seam_p2a + int(by_part[EXAMPLE_PART]["brepcheck_seam_edges"])
           + int(neg_row["brepcheck_seam_edges"]))
    bad_agree = {pid for pid in join_ids
                 if int(by_part[pid]["brepcheck_bad_wires"])
                 == int(dyn52[pid]["deep_bad_wires"] or 0)}
    seam_agree = {pid for pid in join_ids
                  if int(by_part[pid]["brepcheck_seam_edges"])
                  == int(dyn52[pid]["deep_seam_edges"] or 0)}
    ck.add("overlap", "join rows bad_wires phase2a == dyn-52", 9, len(bad_agree))
    ck.add("overlap", "join rows seam_edges phase2a == dyn-52", 10, len(seam_agree))
    bad_diff = sorted(join_ids - bad_agree)
    ck.add("overlap", "sole bad-wires vintage diff part prefix", "3586266398",
           ";".join(pid[:10] for pid in bad_diff))
    if bad_diff:
        pid = bad_diff[0]
        ck.add("overlap", "3586266398 bad wires phase2a;dyn-52", "70;30",
               f"{by_part[pid]['brepcheck_bad_wires']};"
               f"{dyn52[pid]['deep_bad_wires']}")
    else:  # keep the check count stable; the mismatch above already flags it
        ck.add("overlap", "3586266398 bad wires phase2a;dyn-52", "70;30", "absent")
    ck.add("overlap", "bad delta phase2a-join minus dyn-52 join (127-87)", 40,
           join_bad_p2a - join_bad_52)

    # --- dyn-195 provenance rows (dyn-213's C112--C114, dyn-220's C112--C114) ---
    dyn195 = load(DYN195_CHECKS)
    ck.add("dyn195_source", "dyn-195 checks rows", 111, len(dyn195))
    ck.add("dyn195_source",
           "dyn-195 checks MATCH rows (expected == observed, result MATCH)", 111,
           sum(r["result"] == "MATCH" and r["expected"] == r["observed"]
               for r in dyn195))
    ck.add("dyn195_source", "dyn-195 checks sha256", DYN195_SHA256,
           hashlib.sha256(DYN195_CHECKS.read_bytes()).hexdigest())

    # Gate reproducing dyn-220's C115: dyn-213's CSV (114 rows) is the 111
    # dyn-206 rows byte-identical plus the 3 dyn-195 provenance rows.
    d213_lines = DYN213_CHECKS.read_text(encoding="utf-8").splitlines()
    d206_lines = DYN206_CHECKS.read_text(encoding="utf-8").splitlines()
    tail = d213_lines[112:]
    tail_ok = ([line.split(",")[0] for line in tail] == ["C112", "C113", "C114"]
               and all(line.split(",")[-1] == "MATCH" for line in tail))
    ck.add("dyn213_composition",
           "dyn-213 checks = 114 rows (111 dyn-206 byte-identical "
           "+ C112-C114 provenance)",
           "114 rows; first111==dyn206:True; tail3==provenance:True",
           f"{len(d213_lines) - 1} rows; "
           f"first111==dyn206:{d213_lines[1:112] == d206_lines[1:112]}; "
           f"tail3==provenance:{tail_ok}")

    # New gate on dyn-220's own CSV, read from its branch (not edited here):
    # 115 rows, all MATCH, first 114 byte-identical to dyn-213's CSV.
    raw220 = git_show(DYN220_CHECKS_REPO_PATH, DYN220_REFS)
    if raw220 is None:
        composition220 = "unavailable"
        all_match220 = False
    else:
        lines220 = raw220.decode("utf-8").splitlines()
        rows220 = list(csv.DictReader(lines220))
        all_match220 = (len(rows220) == 115
                        and all(r["result"] == "MATCH" for r in rows220))
        composition220 = (
            f"{len(lines220) - 1} rows; "
            f"first114==dyn213:{lines220[:115] == d213_lines}; "
            f"allMATCH:{all_match220}"
        )
    ck.add("dyn220_composition",
           "dyn-220 checks = 115 rows (first 114 == dyn-213 CSV, all MATCH)",
           "115 rows; first114==dyn213:True; allMATCH:True", composition220)

    # --- dyn-220's per-part table, one check per printed row ---
    for prefix in sorted(PER_PART_TABLE):
        want_primary, want_bad, want_seam, want_solids, want_rule3 = (
            PER_PART_TABLE[prefix])
        full = next(pid for pid in by_part if pid.startswith(prefix))
        r = by_part[full]
        observed = (
            f"{r['primary_cause'].removeprefix('BRepCheck_')};"
            f"{r['brepcheck_bad_wires']};{r['brepcheck_seam_edges']};"
            f"{r['n_solids']};{r['rule3_ok']}"
        )
        expected = f"{want_primary};{want_bad};{want_seam};{want_solids};{want_rule3}"
        ck.add("per_part", f"{prefix} primary;bad;seam;solids;rule3",
               expected, observed)

    ck.write(args.out)
    print(
        "dyn-220 recount: %d parts, %d bad wires, %d seam edges, "
        "%d checks, %d mismatches"
        % (len(statuses), bad_wires, seam_edges, len(ck.rows), len(ck.failures))
    )
    for failure in ck.failures:
        print("MISMATCH %s: %s (expected %s, observed %s)"
              % (failure["check_id"], failure["description"],
                 failure["expected"], failure["observed"]))
    return 1 if ck.failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
