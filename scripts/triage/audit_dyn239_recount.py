#!/usr/bin/env python3
"""Independent recount of dyn-239 (which recounted dyn-235).

Every headline claimed by dyn-239 is re-derived row by row from the
committed dyn-131 phase-2a CSVs (checkfail statuses: one row per part;
negative-volume: one row per measurement), crossed against dyn-125
(``dyn-125-dev-parts.csv``) and dyn-52 (``topology-refusals-parts.csv``).
No aggregate published by dyn-239, dyn-235, dyn-231, dyn-225, dyn-220,
dyn-213, dyn-206 or dyn-195 is used as an input: totals are sums/pivots
over the per-part / per-measurement rows and expected values are the
claims stated in the dyn-239 note. The dyn-239, dyn-235 and dyn-231
checks CSVs are read read-only (locally if present, otherwise
``git show`` from their origin branches) only for the composition
gates and their sha256; none is ever edited.

Run::

    python scripts/triage/audit_dyn239_recount.py

Writes ``docs/evidence/data/dyn-241-dyn239-recount-checks.csv`` and exits
non-zero on any mismatch. CSV only: no corpus, no OCCT, no held-out data.
"""

from __future__ import annotations

import csv
import hashlib
import io
import math
import subprocess
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"

STATUS_ROWS = DATA / "dyn-131-phase2a-checkfail-statuses.csv"
MEASURE_ROWS = DATA / "dyn-131-phase2a-negative-volume.csv"
DYN125_ROWS = DATA / "dyn-125-dev-parts.csv"
DYN52_ROWS = DATA / "topology-refusals-parts.csv"
DYN195_CHECKS = DATA / "dyn-195-dyn131p2a-recount-checks.csv"
DYN206_CHECKS = DATA / "dyn-206-dyn195-recount-checks.csv"
DYN213_CHECKS = DATA / "dyn-213-dyn206-recount-checks.csv"
DYN220_CHECKS = DATA / "dyn-220-dyn213-recount-checks.csv"
DYN225_CHECKS = DATA / "dyn-225-dyn220-recount-checks.csv"

OUT = DATA / "dyn-241-dyn239-recount-checks.csv"

SOURCE_SHA256 = {
    STATUS_ROWS.name: "fab77b64e52144cfd4fd34fe1447ce7c5d92b7f4634d272abff368d48522ff88",
    MEASURE_ROWS.name: "da3d44b0525bfa1b7edfc645db395840fd6ae867ca3399e9f5072917c9776ff0",
    DYN125_ROWS.name: "7c843f91603817c36c7562de5edd58e02515411d29b46f9029926ce1b3da24c3",
    DYN52_ROWS.name: "cde5c6b7688110399d5c7b4d08b7fd52b5c578061afef13f7059d3ca80e00a6e",
}
DYN195_SHA256 = "9fb9e371f8db37d811d0da80fc8a8ca463ccf76f141736fb9ede44ff3cfb787e"
DYN231_SHA256 = "557ce8d24b710db9c708f4b598f16280732cc96153e6e558ee503e1e7b9e7042"
DYN235_SHA256 = "67bbbccf6689935a93412c84577be87f0951bbe10b7589cace21bd589144474f"
DYN239_SHA256 = "3361bcb0ad83a55462f8fff745ff97c049da888776cb46a5d48e8de532bdb022"

DYN231_REPO_PATH = "docs/evidence/data/dyn-231-dyn225-recount-checks.csv"
DYN231_REFS = (
    "origin/fleet/dyn-231-dyn225-recount",
    "fleet/dyn-231-dyn225-recount",
    "origin/t3/dyn-231-dyn225-recount",
    "t3/dyn-231-dyn225-recount",
)
DYN235_REPO_PATH = "docs/evidence/data/dyn-235-dyn231-recount-checks.csv"
DYN235_REFS = (
    "origin/t3/dyn-235-dyn231-recount",
    "origin/fleet/dyn-235-dyn231-recount",
    "t3/dyn-235-dyn231-recount",
)
DYN239_REPO_PATH = "docs/evidence/data/dyn-239-dyn235-recount-checks.csv"
DYN239_REFS = (
    "origin/fleet/dyn-239-dyn235-recount",
    "fleet/dyn-239-dyn235-recount",
)

NEG_PART = "75756ce67e471aae0e02a8a640feaa8a73b709bb431a8fffd10fe468a10826b1"

# Per-part table claimed by dyn-235 (prefix -> primary token, bad wires,
# seam edges, solids, rule3). Claims checked, never inputs.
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

# dyn-52 vintage deep counts for the 10 join parts, claimed by dyn-235.
DYN52_PER_PART = {
    "2b7d5e73dd": (16, 6),
    "3586266398": (30, 0),
    "5eac5773b3": (9, 21),
    "6a53ddc2d2": (3, 4),
    "998e4b3944": (4, 40),
    "9da604ebd4": (10, 18),
    "b04ed01f8a": (4, 40),
    "c0315f35c8": (1, 8),
    "c93c92f909": (3, 24),
    "e4f41b6c48": (7, 6),
}

checks: list[list[str]] = []


def add(cid: str, category: str, description: str, expected: object, observed: object) -> None:
    exp, obs = str(expected), str(observed)
    checks.append([cid, category, description, exp, obs, "MATCH" if exp == obs else "MISMATCH"])


def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def parse_checks(raw: bytes) -> list[list[str]]:
    return list(csv.reader(io.StringIO(raw.decode("utf-8"))))[1:]


def remote_bytes(local: Path, repo_path: str, refs: tuple[str, ...], label: str) -> bytes:
    if local.exists():
        return local.read_bytes()
    for ref in refs:
        res = subprocess.run(
            ["git", "show", f"{ref}:{repo_path}"],
            cwd=ROOT, capture_output=True, check=False,
        )
        if res.returncode == 0 and res.stdout:
            return res.stdout
    raise SystemExit(f"{label} checks CSV not found locally or on {refs[0]}")


def main() -> int:
    statuses = read_rows(STATUS_ROWS)
    measures = read_rows(MEASURE_ROWS)
    dyn125_all = read_rows(DYN125_ROWS)
    dyn52_all = read_rows(DYN52_ROWS)
    by_id = {r["part_id"]: r for r in statuses}
    dyn125 = {r["sha256"]: r for r in dyn125_all}
    dyn52 = {r["sha256"]: r for r in dyn52_all}

    # C001-C004: source hashes
    paths = [STATUS_ROWS, MEASURE_ROWS, DYN125_ROWS, DYN52_ROWS]
    for i, path in enumerate(paths, start=1):
        add(f"C{i:03d}", "file_hash", f"{path.name} sha256",
            SOURCE_SHA256[path.name], hashlib.sha256(path.read_bytes()).hexdigest())

    # C005-C017: population / primary causes
    primaries = [r["primary_cause"].removeprefix("BRepCheck_") for r in statuses]
    add("C005", "population", "phase2a status rows", 12, len(statuses))
    add("C006", "population", "unique part_ids", 12, len(by_id))
    add("C007", "population", "validation_failed rows", 12,
        sum(r["status"] == "validation_failed" for r in statuses))
    add("C008", "population", "exact_ok rows", 0,
        sum(r["status"] == "exact_ok" for r in statuses))
    add("C009", "population", "primary BRepCheck_InvalidWire parts", 6,
        sum(p == "InvalidWire" for p in primaries))
    add("C010", "population", "primary BRepCheck_SelfIntersectingWire parts", 6,
        sum(p == "SelfIntersectingWire" for p in primaries))
    add("C011", "population", "primary_cause vocabulary",
        "BRepCheck_InvalidWire;BRepCheck_SelfIntersectingWire",
        ";".join(sorted({r["primary_cause"] for r in statuses})))
    add("C012", "population", "brepcheck_source=wire-census rows", 12,
        sum(r["brepcheck_source"] == "wire-census" for r in statuses))
    add("C013", "population", "rows retaining generic BRepCheck_CheckFail", 0,
        sum("BRepCheck_CheckFail" in (r["primary_cause"] + r["occt_statuses"]) for r in statuses))
    add("C014", "population", "primary == first occt_statuses token rows", 12,
        sum(r["primary_cause"] == r["occt_statuses"].split(";")[0] for r in statuses))
    token_sets = [set(r["occt_statuses"].split(";")) for r in statuses]
    add("C015", "population", "occt pure SelfIntersectingWire parts", 6,
        sum(t == {"BRepCheck_SelfIntersectingWire"} for t in token_sets))
    add("C016", "population", "occt pure InvalidWire parts", 2,
        sum(t == {"BRepCheck_InvalidWire"} for t in token_sets))
    add("C017", "population", "occt InvalidWire+SelfIntersectingWire parts", 4,
        sum(t == {"BRepCheck_InvalidWire", "BRepCheck_SelfIntersectingWire"} for t in token_sets))

    # C018-C030: rules, wires, representatives, row derivations
    add("C018", "rules", "rule1_ok True rows", 12, sum(r["rule1_ok"] == "True" for r in statuses))
    add("C019", "rules", "rule2_ok False rows", 12, sum(r["rule2_ok"] == "False" for r in statuses))
    add("C020", "rules", "rule3_ok True rows", 11, sum(r["rule3_ok"] == "True" for r in statuses))
    add("C021", "rules", "rule3_ok False rows", 1, sum(r["rule3_ok"] == "False" for r in statuses))
    add("C022", "rules", "sole rule3-failing part prefix", "75756ce67e",
        ";".join(r["part_id"][:10] for r in statuses if r["rule3_ok"] == "False"))
    total_bad = sum(int(r["brepcheck_bad_wires"]) for r in statuses)
    total_seam = sum(int(r["brepcheck_seam_edges"]) for r in statuses)
    add("C023", "wires", "bad wires total (sum over 12 rows)", 242, total_bad)
    add("C024", "wires", "seam edges total (sum over 12 rows)", 174, total_seam)
    add("C025", "wires", "rows with bad_wires > 0", 12,
        sum(int(r["brepcheck_bad_wires"]) > 0 for r in statuses))
    add("C026", "wires", "n_solids sum over 12 rows (11x1 + 1x2)", 13,
        sum(int(r["n_solids"]) for r in statuses))

    def cells(prefix: str) -> str:
        r = next(x for x in statuses if x["part_id"].startswith(prefix))
        return f"{r['brepcheck_bad_wires']};{r['brepcheck_seam_edges']};{r['n_solids']};{r['rule3_ok']}"

    add("C027", "representative", "04adbcb7d6 bad;seam;solids;rule3", "66;3;1;True", cells("04adbcb7d6"))
    add("C028", "representative", "75756ce67e bad;seam;solids;rule3", "49;4;2;False", cells("75756ce67e"))

    def refusal_ok(r: dict[str, str]) -> bool:
        rebuilt = (
            f"rule2: solids={r['n_solids']} valid=False free_edges=0 "
            f"volume={r['volume_mm3']} statuses={r['occt_statuses'].split(';')} "
            f"brepcheck=wire-census:bad_wires={r['brepcheck_bad_wires']},"
            f"seam_edges={r['brepcheck_seam_edges']}"
        )
        return rebuilt == r["refusal"]

    add("C029", "row_derivation", "refusal string matches row cells", 12,
        sum(refusal_ok(r) for r in statuses))

    def rel_ok(r: dict[str, str]) -> bool:
        vol, mesh = float(r["volume_mm3"]), float(r["mesh_volume_mm3"])
        return math.isclose(abs(vol - mesh) / mesh, float(r["rel_volume_err"]),
                            rel_tol=1e-12, abs_tol=1e-18)

    add("C030", "row_derivation", "rel_volume_err == |vol-mesh|/mesh rows", 12,
        sum(rel_ok(r) for r in statuses))

    # C031-C040: dyn-125 cross
    group125 = [r for r in dyn125_all if r["primary_cause"] == "BRepCheck_CheckFail"]
    add("C031", "dyn125_cross", "dyn-125 BRepCheck_CheckFail group rows", 12, len(group125))
    add("C032", "dyn125_cross", "phase2a set == dyn-125 group set", True,
        set(by_id) == {r["sha256"] for r in group125})
    add("C033", "dyn125_cross", "dyn-125 group occt_statuses=CheckFail rows", 12,
        sum(r["occt_statuses"] == "BRepCheck_CheckFail" for r in group125))

    def rule125(r: dict[str, str]) -> tuple[str, str, str]:
        m = {"1": "True", "0": "False", "True": "True", "False": "False"}
        return (m[r["rule1_ok"]], m[r["rule2_ok"]], m[r["rule3_ok"]])

    add("C034", "dyn125_cross", "rule1/2/3 cells identical to dyn-125 rows", 12,
        sum(rule125(dyn125[pid]) == (r["rule1_ok"], r["rule2_ok"], r["rule3_ok"])
            for pid, r in by_id.items()))
    add("C035", "dyn125_cross", "matching n_solids/n_faces/mesh/maxdist rows", 12,
        sum(all(dyn125[pid][k] == r[k] for k in ("n_solids", "n_faces", "mesh_volume_mm3", "max_vertex_dist_mm"))
            for pid, r in by_id.items()))
    add("C036", "dyn125_cross", "identical volume_mm3 cells (sole diff: 04adbcb7d6)", 11,
        sum(dyn125[pid]["volume_mm3"] == r["volume_mm3"] for pid, r in by_id.items()))
    add("C037", "dyn125_cross", "identical rel_volume_err cells (sole diff: 04adbcb7d6)", 11,
        sum(dyn125[pid]["rel_volume_err"] == r["rel_volume_err"] for pid, r in by_id.items()))
    add("C038", "dyn125_cross", "sole volume-differing part prefix", "04adbcb7d6",
        ";".join(r["part_id"][:10] for pid, r in by_id.items()
                 if dyn125[pid]["volume_mm3"] != r["volume_mm3"]))
    add("C039", "dyn125_cross", "paths under corpus/", 12,
        sum(dyn125[pid]["local_path"].startswith("corpus/") for pid in by_id))
    add("C040", "dyn125_cross", "paths naming heldout", 0,
        sum("heldout" in dyn125[pid]["local_path"].lower() for pid in by_id))

    # C041-C089: negative-volume measurements
    summary = {r["metric"]: r["value"] for r in measures if r["scope"] == "summary"}
    solids: dict[str, dict[str, str]] = {}
    for r in measures:
        if r["scope"] != "summary":
            solids.setdefault(r["scope"], {})[r["metric"]] = r["value"]
    s0, s1 = solids.get("solid-0", {}), solids.get("solid-1", {})

    add("C041", "negvol", "negative-volume rows", 56, len(measures))
    add("C042", "negvol", "unique part_ids", 1, len({r["part_id"] for r in measures}))
    add("C043", "negvol", "part is the phase2a rule3-failing part", NEG_PART,
        measures[0]["part_id"] if measures else "")
    add("C044", "negvol", "summary rows", 28, sum(r["scope"] == "summary" for r in measures))
    add("C045", "negvol", "solid-0 rows", 14, sum(r["scope"] == "solid-0" for r in measures))
    add("C046", "negvol", "solid-1 rows", 14, sum(r["scope"] == "solid-1" for r in measures))
    add("C047", "negvol", "duplicate (scope,metric) pairs", 0,
        sum(n - 1 for n in Counter((r["scope"], r["metric"]) for r in measures).values() if n > 1))

    summary_claims = [
        ("C048", "step_sha256", "c204166d76ce493d88fb20d981540a4321643f60de4e673f225ea0379930d13f"),
        ("C049", "step_bytes", "462674"), ("C050", "n_solids", "2"), ("C051", "n_shells", "2"),
        ("C052", "n_faces_step", "335"), ("C053", "n_faces_occt", "340"), ("C054", "is_valid", "0"),
        ("C055", "total_volume_mm3", "-5.983192359184385"),
        ("C056", "solid_volume_sum_mm3", "-6.02231632069762"),
        ("C057", "reversed_solid_volume_sum_mm3", "6.02231632069762"),
        ("C058", "total_minus_solid_sum_mm3", "0.039123961513234384"),
        ("C059", "per_solid_negative_count", "2"), ("C060", "has_voids", "0"),
        ("C061", "shared_faces", "0"), ("C062", "faces_extent_gt_10mm", "13"),
        ("C063", "mesh_volume_mm3", "2.260608121834364"),
    ]
    for cid, metric, want in summary_claims:
        add(cid, "negvol_summary", f"summary {metric}", want, summary.get(metric, ""))

    add("C064", "negvol_solids", "solid-0 volume_mm3", "-2.809640138707448", s0.get("volume_mm3", ""))
    add("C065", "negvol_solids", "solid-1 volume_mm3", "-3.2126761819901715", s1.get("volume_mm3", ""))
    add("C066", "negvol_solids", "solid-0 reversed_volume = -volume", "2.809640138707448",
        repr(-float(s0.get("volume_mm3", "nan"))))
    add("C067", "negvol_solids", "solid-1 reversed_volume = -volume", "3.2126761819901715",
        repr(-float(s1.get("volume_mm3", "nan"))))
    solid_sum = float(s0["volume_mm3"]) + float(s1["volume_mm3"])
    add("C068", "negvol_solids", "per-solid sum recomputed == summary", "-6.02231632069762", repr(solid_sum))
    add("C069", "negvol_solids", "reversed sum recomputed == summary", "6.02231632069762",
        repr(float(s0["reversed_volume_mm3"]) + float(s1["reversed_volume_mm3"])))
    add("C070", "negvol_solids", "total - per-solid sum recomputed == summary",
        "0.039123961513234384", repr(float(summary["total_volume_mm3"]) - solid_sum))
    add("C071", "negvol_solids", "negative per-solid volumes count", 2,
        sum(float(s["volume_mm3"]) < 0 for s in (s0, s1)))
    add("C072", "negvol_solids", "shell orientations (solid-0;solid-1)",
        "TopAbs_REVERSED;TopAbs_REVERSED", f"{s0.get('shell_orientation','')};{s1.get('shell_orientation','')}")
    add("C073", "negvol_solids", "solid orientations (solid-0;solid-1)",
        "TopAbs_FORWARD;TopAbs_FORWARD", f"{s0.get('solid_orientation','')};{s1.get('solid_orientation','')}")
    add("C074", "negvol_solids", "per-solid n_shells sum == summary n_shells", 2,
        int(s0["n_shells"]) + int(s1["n_shells"]))
    add("C075", "negvol_solids", "per-solid n_faces sum (169+171) == n_faces_occt", 340,
        int(s0["n_faces"]) + int(s1["n_faces"]))
    add("C076", "negvol_solids", "per-solid faces>10mm sum (8+5) == summary", 13,
        int(s0["faces_extent_gt_10mm"]) + int(s1["faces_extent_gt_10mm"]))
    add("C077", "negvol_solids", "per-solid is_valid (solid-0;solid-1)", "0;0",
        f"{s0.get('is_valid','')};{s1.get('is_valid','')}")

    neg = by_id[NEG_PART]
    add("C078", "negvol_cross", "statuses volume == summary total_volume",
        "-5.983192359184385", neg["volume_mm3"])
    add("C079", "negvol_cross", "statuses mesh_volume == summary mesh_volume",
        "2.260608121834364", neg["mesh_volume_mm3"])
    add("C080", "negvol_cross", "statuses n_solids == summary n_solids", 2, neg["n_solids"])
    add("C081", "negvol_cross", "statuses n_faces == summary n_faces_step", 335, neg["n_faces"])

    axes = ("xmin", "ymin", "zmin", "xmax", "ymax", "zmax")
    exact_axes = 0
    within_all = True
    nonexact: list[str] = []
    for ax in axes:
        if ax.endswith("min"):
            union = min(float(s0[f"bbox_{ax}"]), float(s1[f"bbox_{ax}"]))
        else:
            union = max(float(s0[f"bbox_{ax}"]), float(s1[f"bbox_{ax}"]))
        step_val = float(summary[f"step_bbox_{ax}"])
        if step_val == union:
            exact_axes += 1
        else:
            nonexact.append(ax)
        within_all &= abs(step_val - union) <= 1e-9
    add("C082", "negvol_bbox", "step bbox axes exactly equal to per-solid union", 5, exact_axes)
    add("C083", "negvol_bbox", "step bbox == per-solid union within 1e-9 mm (all 6 axes)", True, within_all)
    for cid, metric, want in [
        ("C084", "mesh_bbox_xmin", "-1.2312843799591064"),
        ("C085", "mesh_bbox_xmax", "1.2812716960906982"),
        ("C086", "step_bbox_xmin", "-656.8021130207189"),
        ("C087", "step_bbox_xmax", "657.1731905161804"),
        ("C088", "step_bbox_zmin", "-0.6370131041607638"),
        ("C089", "step_bbox_zmax", "912.7729861775923"),
    ]:
        label = "mesh bbox " + metric.split("_")[-1] if metric.startswith("mesh_") else "step bbox " + metric.split("_")[-1]
        add(cid, "negvol_bbox", label, want, summary.get(metric, ""))

    # C090-C111: dyn-186 family / dyn-52 join / overlap
    family125 = [r for r in group125 if (r["rule1_ok"], r["rule2_ok"], r["rule3_ok"]) == ("1", "0", "1")]
    family_ids = {r["sha256"] for r in family125}
    add("C090", "dyn186_cross", "dyn-186 family (rule1=1,rule2=0,rule3=1 in dyn-125 group)", 11, len(family125))
    add("C091", "dyn186_cross", "family == phase2a 12 minus 75756ce67e", True,
        family_ids == set(by_id) - {NEG_PART})
    add("C092", "dyn186_cross", "family subset of phase2a 12", True, family_ids <= set(by_id))
    join_ids = [pid for pid in by_id if dyn52.get(pid, {}).get("sub_mechanism") == "occt-checkfail"]
    add("C093", "dyn186_cross", "dyn-52 occt-checkfail join rows (dyn-186 claim)", 10, len(join_ids))
    add("C094", "dyn186_cross", "dyn-52 join bad wires (dyn-186 claim)", 87,
        sum(int(dyn52[p]["deep_bad_wires"]) for p in join_ids))
    add("C095", "dyn186_cross", "dyn-52 join seam edges (dyn-186 claim)", 167,
        sum(int(dyn52[p]["deep_seam_edges"]) for p in join_ids))
    add("C096", "dyn186_cross", "dyn-52 join bad shells (dyn-186 claim)", 0,
        sum(int(dyn52[p]["deep_bad_shells"]) for p in join_ids))
    add("C097", "dyn186_cross", "join subset of family subset of phase2a 12", True,
        set(join_ids) <= family_ids <= set(by_id))
    add("C098", "dyn186_cross", "sole family part outside dyn-52 join prefix", "04adbcb7d6",
        ";".join(p[:10] for p in by_id if p in family_ids - set(join_ids)))
    add("C099", "dyn186_cross", "04adbcb7d6 dyn-52 sub_mechanism", "corner-refit-shift-exceeded",
        dyn52[next(p for p in by_id if p.startswith("04adbcb7d6"))]["sub_mechanism"])
    add("C100", "dyn186_cross", "75756ce67e dyn-52 sub_mechanism (outside join)",
        "corner-refit-shift-exceeded", dyn52[NEG_PART]["sub_mechanism"])

    add("C101", "overlap", "phase2a rows in dyn-52 join", 10, len(join_ids))
    add("C102", "overlap", "non-join phase2a rows (04adbcb7d6 family + 75756ce67e outlier)",
        "04adbcb7d6;75756ce67e",
        ";".join(r["part_id"][:10] for r in statuses if r["part_id"] not in set(join_ids)))
    join_bad_p2a = sum(int(by_id[p]["brepcheck_bad_wires"]) for p in join_ids)
    join_seam_p2a = sum(int(by_id[p]["brepcheck_seam_edges"]) for p in join_ids)
    add("C103", "overlap", "join-subset bad wires in phase2a vintage", 127, join_bad_p2a)
    add("C104", "overlap", "join-subset seam edges in phase2a vintage", 167, join_seam_p2a)
    bad04 = int(by_id[next(p for p in by_id if p.startswith("04adbcb7d6"))]["brepcheck_bad_wires"])
    seam04 = int(by_id[next(p for p in by_id if p.startswith("04adbcb7d6"))]["brepcheck_seam_edges"])
    add("C105", "overlap", "bad decomposition 127(join)+66(04ad)+49(757) == 242", 242,
        join_bad_p2a + bad04 + int(neg["brepcheck_bad_wires"]))
    add("C106", "overlap", "seam decomposition 167(join)+3(04ad)+4(757) == 174", 174,
        join_seam_p2a + seam04 + int(neg["brepcheck_seam_edges"]))
    add("C107", "overlap", "join rows bad_wires phase2a == dyn-52", 9,
        sum(by_id[p]["brepcheck_bad_wires"] == dyn52[p]["deep_bad_wires"] for p in join_ids))
    add("C108", "overlap", "join rows seam_edges phase2a == dyn-52", 10,
        sum(by_id[p]["brepcheck_seam_edges"] == dyn52[p]["deep_seam_edges"] for p in join_ids))
    diff_parts = [p for p in join_ids if by_id[p]["brepcheck_bad_wires"] != dyn52[p]["deep_bad_wires"]]
    add("C109", "overlap", "sole bad-wires vintage diff part prefix", "3586266398",
        ";".join(p[:10] for p in diff_parts))
    p358 = next(p for p in by_id if p.startswith("3586266398"))
    add("C110", "overlap", "3586266398 bad wires phase2a;dyn-52", "70;30",
        f"{by_id[p358]['brepcheck_bad_wires']};{dyn52[p358]['deep_bad_wires']}")
    add("C111", "overlap", "bad delta phase2a-join minus dyn-52 join (127-87)", 40,
        join_bad_p2a - sum(int(dyn52[p]["deep_bad_wires"]) for p in join_ids))

    # C112-C116: dyn-195 source rows and composition of dyn-213/dyn-220
    rows195 = parse_checks(DYN195_CHECKS.read_bytes())
    add("C112", "dyn195_source", "dyn-195 checks rows", 111, len(rows195))
    add("C113", "dyn195_source",
        "dyn-195 checks MATCH rows (expected == observed, result MATCH)", 111,
        sum(r[3] == r[4] and r[5] == "MATCH" for r in rows195))
    add("C114", "dyn195_source", "dyn-195 checks sha256", DYN195_SHA256,
        hashlib.sha256(DYN195_CHECKS.read_bytes()).hexdigest())

    lines206 = DYN206_CHECKS.read_bytes().splitlines()
    lines213 = DYN213_CHECKS.read_bytes().splitlines()
    lines220 = DYN220_CHECKS.read_bytes().splitlines()
    rows213 = parse_checks(DYN213_CHECKS.read_bytes())
    tail3 = [
        ["C112", "dyn195_source", "dyn-195 checks rows", "111", "111", "MATCH"],
        ["C113", "dyn195_source", "dyn-195 checks MATCH rows (expected == observed, result MATCH)", "111", "111", "MATCH"],
        ["C114", "dyn195_source", "dyn-195 checks sha256", DYN195_SHA256, DYN195_SHA256, "MATCH"],
    ]
    add("C115", "dyn213_composition",
        "dyn-213 checks = 114 rows (111 dyn-206 byte-identical + C112-C114 provenance)",
        "114 rows; first111==dyn206:True; tail3==provenance:True",
        f"{len(rows213)} rows; first111==dyn206:{lines213[1:112] == lines206[1:112]};"
        f" tail3==provenance:{rows213[-3:] == tail3}")
    rows220 = parse_checks(DYN220_CHECKS.read_bytes())
    add("C116", "dyn220_composition",
        "dyn-220 checks = 115 rows (first 114 == dyn-213 CSV, all MATCH)",
        "115 rows; first114==dyn213:True; allMATCH:True",
        f"{len(rows220)} rows; first114==dyn213:{lines220[1:115] == lines213[1:115]};"
        f" allMATCH:{all(r[5] == 'MATCH' for r in rows220)}")

    # C117-C128: per-part table, one row at a time
    for i, (prefix, (prim, bad, seam, sol, rule3)) in enumerate(PER_PART_TABLE.items(), start=117):
        r = next(x for x in statuses if x["part_id"].startswith(prefix))
        observed = (f"{r['primary_cause'].removeprefix('BRepCheck_')};{r['brepcheck_bad_wires']};"
                    f"{r['brepcheck_seam_edges']};{r['n_solids']};{r['rule3_ok']}")
        add(f"C{i:03d}", "per_part", f"{prefix} primary;bad;seam;solids;rule3",
            f"{prim};{bad};{seam};{sol};{rule3}", observed)

    # C129-C130: composition gate and hash of dyn-231's CSV (read-only)
    raw225 = DYN225_CHECKS.read_bytes()
    lines225 = raw225.splitlines()
    raw231 = remote_bytes(DATA / "dyn-231-dyn225-recount-checks.csv",
                          DYN231_REPO_PATH, DYN231_REFS, "dyn-231")
    rows231 = parse_checks(raw231)
    lines231 = raw231.splitlines()
    add("C129", "dyn231_composition",
        "dyn-231 checks = 140 rows (first 128 == dyn-225 CSV, all MATCH)",
        "140 rows; first128==dyn225:True; allMATCH:True",
        f"{len(rows231)} rows; first128==dyn225:{lines231[1:129] == lines225[1:129]};"
        f" allMATCH:{all(r[5] == 'MATCH' for r in rows231)}")
    add("C130", "dyn231_composition", "dyn-231 checks sha256", DYN231_SHA256,
        hashlib.sha256(raw231).hexdigest())

    # C131-C140: dyn-52 vintage per part
    for i, prefix in enumerate(DYN52_PER_PART, start=131):
        pid = next(p for p in by_id if p.startswith(prefix))
        bad_w, seam_e = DYN52_PER_PART[prefix]
        add(f"C{i:03d}", "dyn52_per_part", f"{prefix} dyn-52 bad_wires;seam_edges",
            f"{bad_w};{seam_e}", f"{dyn52[pid]['deep_bad_wires']};{dyn52[pid]['deep_seam_edges']}")

    # C141-C142: composition gate and hash of dyn-235's own CSV (read-only).
    # This recount's C001-C140 rows above are the recomputation; the gate
    # compares them, cell for cell, against dyn-235's published 140 rows.
    raw235 = remote_bytes(DATA / "dyn-235-dyn231-recount-checks.csv",
                          DYN235_REPO_PATH, DYN235_REFS, "dyn-235")
    rows235 = parse_checks(raw235)
    add("C141", "dyn235_composition",
        "dyn-235 checks = 140 rows (first 140 == recomputed C001-C140, all MATCH)",
        "140 rows; first140==recomputed:True; allMATCH:True",
        f"{len(rows235)} rows; first140==recomputed:{rows235 == checks};"
        f" allMATCH:{all(r[5] == 'MATCH' for r in rows235)}")
    add("C142", "dyn235_composition", "dyn-235 checks sha256", DYN235_SHA256,
        hashlib.sha256(raw235).hexdigest())

    # C143-C150: new decompositions (not published in aggregate by dyn-235)
    bad_by_prim: dict[str, int] = defaultdict(int)
    seam_by_prim: dict[str, int] = defaultdict(int)
    bad_by_solids: dict[str, int] = defaultdict(int)
    seam_by_solids: dict[str, int] = defaultdict(int)
    faces_by_solids: dict[str, int] = defaultdict(int)
    for r in statuses:
        bad_by_prim[r["primary_cause"]] += int(r["brepcheck_bad_wires"])
        seam_by_prim[r["primary_cause"]] += int(r["brepcheck_seam_edges"])
        bad_by_solids[r["n_solids"]] += int(r["brepcheck_bad_wires"])
        seam_by_solids[r["n_solids"]] += int(r["brepcheck_seam_edges"])
        faces_by_solids[r["n_solids"]] += int(r["n_faces"])
    inv, selfx = "BRepCheck_InvalidWire", "BRepCheck_SelfIntersectingWire"
    add("C143", "new_decomposition", "bad wires by primary Invalid;Self;total",
        "157;85;242",
        f"{bad_by_prim[inv]};{bad_by_prim[selfx]};{bad_by_prim[inv] + bad_by_prim[selfx]}")
    add("C144", "new_decomposition", "seam edges by primary Invalid;Self;total",
        "73;101;174",
        f"{seam_by_prim[inv]};{seam_by_prim[selfx]};{seam_by_prim[inv] + seam_by_prim[selfx]}")
    add("C145", "new_decomposition", "bad;seam by n_solids (1-solid;2-solid) bad1;bad2;seam1;seam2",
        "193;49;170;4",
        f"{bad_by_solids['1']};{bad_by_solids['2']};{seam_by_solids['1']};{seam_by_solids['2']}")
    add("C146", "new_decomposition", "n_faces sum total;1-solid;2-solid",
        "1642;1307;335",
        f"{faces_by_solids['1'] + faces_by_solids['2']};{faces_by_solids['1']};{faces_by_solids['2']}")
    add("C147", "new_decomposition", "sole zero-seam-edge part prefix",
        "3586266398",
        ";".join(r["part_id"][:10] for r in statuses if int(r["brepcheck_seam_edges"]) == 0))
    join_sorted = sorted(join_ids, key=lambda p: p[:10])
    add("C148", "new_decomposition",
        "dyn-52 join bad delta phase2a-dyn52 per sorted prefix; seam delta",
        "0;40;0;0;0;0;0;0;0;0|0;0;0;0;0;0;0;0;0;0",
        ";".join(str(int(by_id[p]["brepcheck_bad_wires"]) - int(dyn52[p]["deep_bad_wires"]))
                 for p in join_sorted)
        + "|"
        + ";".join(str(int(by_id[p]["brepcheck_seam_edges"]) - int(dyn52[p]["deep_seam_edges"]))
                   for p in join_sorted))
    add("C149", "new_decomposition", "sole bbox axis not exactly per-solid union",
        "xmin", ";".join(nonexact))
    pid04 = next(p for p in by_id if p.startswith("04adbcb7d6"))
    add("C150", "new_decomposition", "04adbcb7d6 volume phase2a;dyn-125",
        "1.1405553497629766;1.140415583606917",
        f"{by_id[pid04]['volume_mm3']};{dyn125[pid04]['volume_mm3']}")

    # C151-C152: composition gate and hash of dyn-239's own CSV (read-only).
    # This recount's C001-C150 rows above are the recomputation; the gate
    # compares them, cell for cell, against dyn-239's published 150 rows.
    raw239 = remote_bytes(DATA / "dyn-239-dyn235-recount-checks.csv",
                          DYN239_REPO_PATH, DYN239_REFS, "dyn-239")
    rows239 = parse_checks(raw239)
    add("C151", "dyn239_composition",
        "dyn-239 checks = 150 rows (first 150 == recomputed C001-C150, all MATCH)",
        "150 rows; first150==recomputed:True; allMATCH:True",
        f"{len(rows239)} rows; first150==recomputed:{rows239 == checks};"
        f" allMATCH:{all(r[5] == 'MATCH' for r in rows239)}")
    add("C152", "dyn239_composition", "dyn-239 checks sha256", DYN239_SHA256,
        hashlib.sha256(raw239).hexdigest())

    # C153-C160: new decompositions (not published in aggregate by dyn-239)
    faces_by_prim: dict[str, int] = defaultdict(int)
    sum_by_prim: dict[str, int] = defaultdict(int)
    for r in statuses:
        faces_by_prim[r["primary_cause"]] += int(r["n_faces"])
        sum_by_prim[r["primary_cause"]] += (
            int(r["brepcheck_bad_wires"]) + int(r["brepcheck_seam_edges"]))
    add("C153", "new_decomposition", "n_faces by primary Invalid;Self;total",
        "934;708;1642",
        f"{faces_by_prim[inv]};{faces_by_prim[selfx]};{faces_by_prim[inv] + faces_by_prim[selfx]}")
    add("C154", "new_decomposition", "bad+seam by primary Invalid;Self;total",
        "230;186;416",
        f"{sum_by_prim[inv]};{sum_by_prim[selfx]};{sum_by_prim[inv] + sum_by_prim[selfx]}")
    max_bad = max(int(r["brepcheck_bad_wires"]) for r in statuses)
    max_seam = max(int(r["brepcheck_seam_edges"]) for r in statuses)
    add("C155", "new_decomposition", "max bad part:value; max seam parts:value",
        "3586266398:70;998e4b3944:40,b04ed01f8a:40",
        ";".join(f"{r['part_id'][:10]}:{r['brepcheck_bad_wires']}"
                 for r in statuses if int(r["brepcheck_bad_wires"]) == max_bad)
        + ";"
        + ",".join(f"{r['part_id'][:10]}:{r['brepcheck_seam_edges']}"
                   for r in statuses if int(r["brepcheck_seam_edges"]) == max_seam))
    add("C156", "new_decomposition", "parts with bad_wires>=10 count;prefixes (file order)",
        "5;04adbcb7d6;2b7d5e73dd;3586266398;75756ce67e;9da604ebd4",
        f"{sum(int(r['brepcheck_bad_wires']) >= 10 for r in statuses)};"
        + ";".join(r["part_id"][:10] for r in statuses
                   if int(r["brepcheck_bad_wires"]) >= 10))
    add("C157", "new_decomposition", "parts with seam_edges>=20 count;prefixes (file order)",
        "4;5eac5773b3;998e4b3944;b04ed01f8a;c93c92f909",
        f"{sum(int(r['brepcheck_seam_edges']) >= 20 for r in statuses)};"
        + ";".join(r["part_id"][:10] for r in statuses
                   if int(r["brepcheck_seam_edges"]) >= 20))
    by_rel = sorted(statuses, key=lambda r: float(r["rel_volume_err"]), reverse=True)
    add("C158", "new_decomposition", "rel_volume_err max part:value; min part:value",
        "75756ce67e:3.646718067317807;c0315f35c8:1.0386916764387186e-05",
        f"{by_rel[0]['part_id'][:10]}:{by_rel[0]['rel_volume_err']};"
        f"{by_rel[-1]['part_id'][:10]}:{by_rel[-1]['rel_volume_err']}")
    add("C159", "new_decomposition",
        "negvol solid-0 minus solid-1 volume;faces;faces>10mm",
        "0.40303604328272336;-2;3",
        f"{repr(float(s0['volume_mm3']) - float(s1['volume_mm3']))};"
        f"{int(s0['n_faces']) - int(s1['n_faces'])};"
        f"{int(s0['faces_extent_gt_10mm']) - int(s1['faces_extent_gt_10mm'])}")
    token_counts = Counter(
        tok for r in statuses for tok in r["occt_statuses"].split(";"))
    add("C160", "new_decomposition", "occt_statuses token occurrences Invalid;Self",
        "6;10",
        f"{token_counts[inv]};{token_counts[selfx]}")

    with OUT.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["check_id", "category", "description", "expected", "observed", "result"])
        writer.writerows(checks)

    mismatches = [c for c in checks if c[5] != "MATCH"]
    print(f"dyn-239 recount: {len(statuses)} parts, {total_bad} bad wires, {total_seam} seam edges, "
          f"{len(checks)} checks, {len(mismatches)} mismatches")
    for c in mismatches:
        print("MISMATCH", c)
    return 1 if mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
