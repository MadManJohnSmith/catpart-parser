#!/usr/bin/env python3
"""Independent recount of dyn-260 (which recounted dyn-256, dyn-254, ...).

All 220 claims of dyn-260 are re-derived from the committed per-part /
per-measurement source rows: dyn-131 phase-2a statuses and
negative-volume measurements, crossed against dyn-125 dev parts and
dyn-52 topology refusals. No aggregate published by dyn-260 (or any
earlier recount in the chain) is an input; expected values below are
the dyn-260 claims being audited, observed values are fresh sums,
pivots, joins and recomputations over the source rows. The dyn-231,
dyn-235, dyn-239, dyn-241, dyn-244, dyn-247, dyn-250, dyn-254,
dyn-256 and dyn-260 checks CSVs are read read-only (locally if
present, else ``git show`` from their origin branches) only for
composition gates and hashes; none is edited.

Run::

    python scripts/triage/audit_dyn260_recount.py

Writes ``docs/evidence/data/dyn-263-dyn260-recount-checks.csv`` and
exits non-zero on any mismatch. CSV only: no corpus, no OCCT, no
held-out data.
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

STATUS = DATA / "dyn-131-phase2a-checkfail-statuses.csv"
MEASURE = DATA / "dyn-131-phase2a-negative-volume.csv"
DEV125 = DATA / "dyn-125-dev-parts.csv"
REFUSALS52 = DATA / "topology-refusals-parts.csv"
LEGACY = {
    195: DATA / "dyn-195-dyn131p2a-recount-checks.csv",
    206: DATA / "dyn-206-dyn195-recount-checks.csv",
    213: DATA / "dyn-213-dyn206-recount-checks.csv",
    220: DATA / "dyn-220-dyn213-recount-checks.csv",
    225: DATA / "dyn-225-dyn220-recount-checks.csv",
}
OUT = DATA / "dyn-263-dyn260-recount-checks.csv"

# Hashes anchored from the sources / earlier recount notes (claims).
SOURCE_HASH = {
    STATUS.name: "fab77b64e52144cfd4fd34fe1447ce7c5d92b7f4634d272abff368d48522ff88",
    MEASURE.name: "da3d44b0525bfa1b7edfc645db395840fd6ae867ca3399e9f5072917c9776ff0",
    DEV125.name: "7c843f91603817c36c7562de5edd58e02515411d29b46f9029926ce1b3da24c3",
    REFUSALS52.name: "cde5c6b7688110399d5c7b4d08b7fd52b5c578061afef13f7059d3ca80e00a6e",
}
HASH195 = "9fb9e371f8db37d811d0da80fc8a8ca463ccf76f141736fb9ede44ff3cfb787e"
NEG_PART = "75756ce67e471aae0e02a8a640feaa8a73b709bb431a8fffd10fe468a10826b1"
REMOTE_CHAIN = {
    # ticket -> (repo path, accepted refs, claimed sha256 of that CSV)
    231: ("docs/evidence/data/dyn-231-dyn225-recount-checks.csv",
          ("origin/fleet/dyn-231-dyn225-recount", "origin/t3/dyn-231-dyn225-recount",
           "fleet/dyn-231-dyn225-recount", "t3/dyn-231-dyn225-recount", "origin/main"),
          "557ce8d24b710db9c708f4b598f16280732cc96153e6e558ee503e1e7b9e7042"),
    235: ("docs/evidence/data/dyn-235-dyn231-recount-checks.csv",
          ("origin/t3/dyn-235-dyn231-recount", "origin/fleet/dyn-235-dyn231-recount",
           "t3/dyn-235-dyn231-recount", "fleet/dyn-235-dyn231-recount", "origin/main"),
          "67bbbccf6689935a93412c84577be87f0951bbe10b7589cace21bd589144474f"),
    239: ("docs/evidence/data/dyn-239-dyn235-recount-checks.csv",
          ("origin/fleet/dyn-239-dyn235-recount", "fleet/dyn-239-dyn235-recount",
           "origin/main"),
          "3361bcb0ad83a55462f8fff745ff97c049da888776cb46a5d48e8de532bdb022"),
    241: ("docs/evidence/data/dyn-241-dyn239-recount-checks.csv",
          ("origin/fleet/dyn-241-dyn239-recount", "fleet/dyn-241-dyn239-recount",
           "origin/main"),
          "3ffe6e2e6d0ecdc2ff8ded60c1ec69f660a3bb87932db1fe1f574eebd4a7fb92"),
    244: ("docs/evidence/data/dyn-244-dyn241-recount-checks.csv",
          ("origin/fleet/dyn-244-dyn241-recount", "fleet/dyn-244-dyn241-recount",
           "origin/t3/dyn-244-dyn241-recount", "t3/dyn-244-dyn241-recount",
           "origin/main"),
          "3e112275a18f9e6121274b40514877caa12317c3f85a1647c82ceb49240cf5d4"),
    247: ("docs/evidence/data/dyn-247-dyn244-recount-checks.csv",
          ("origin/fleet/dyn-247-dyn244-recount", "fleet/dyn-247-dyn244-recount",
           "origin/t3/dyn-247-dyn244-recount", "t3/dyn-247-dyn244-recount",
           "origin/main"),
          "9432e8b831ab2907794df22bfe8f94b1d3a1cc390764da5b44473c13a058bf70"),
    250: ("docs/evidence/data/dyn-250-dyn247-recount-checks.csv",
          ("origin/fleet/dyn-250-dyn247-recount", "fleet/dyn-250-dyn247-recount",
           "origin/t3/dyn-250-dyn247-recount", "t3/dyn-250-dyn247-recount",
           "origin/main"),
          "266008ec0f8c1cc452dacdf9f16c1616ee74d7bee1b1a1a56130e1739146bf71"),
    254: ("docs/evidence/data/dyn-254-dyn250-recount-checks.csv",
          ("origin/fleet/dyn-254-dyn250-recount", "fleet/dyn-254-dyn250-recount",
           "origin/t3/dyn-254-dyn250-recount", "t3/dyn-254-dyn250-recount",
           "origin/main"),
          "d1ffda04fa4eb92b78bcc4bceb230b0173f932dc3d822f26e17897ac6424210e"),
    256: ("docs/evidence/data/dyn-256-dyn254-recount-checks.csv",
          ("origin/fleet/dyn-256-dyn254-recount", "fleet/dyn-256-dyn254-recount",
           "origin/t3/dyn-256-dyn254-recount", "t3/dyn-256-dyn254-recount",
           "origin/main"),
          "59a795fae9df1f06878ac25fcca6869998026d40886de698eeb8bc28bdfac460"),
    260: ("docs/evidence/data/dyn-260-dyn256-recount-checks.csv",
          ("origin/fleet/dyn-260-dyn256-recount", "fleet/dyn-260-dyn256-recount",
           "origin/t3/dyn-260-dyn256-recount", "t3/dyn-260-dyn256-recount",
           "origin/main"),
          "de7285662c609496476f95b3459cb42d7b1711f663cc4627f8e9dfce8beb6763"),
}

# Claim tables from dyn-256/dyn-254 (checked against source rows, never summed into).
PER_PART_CLAIM = [
    ("04adbcb7d6", "SelfIntersectingWire", 66, 3, 1, "True"),
    ("2b7d5e73dd", "InvalidWire", 16, 6, 1, "True"),
    ("3586266398", "InvalidWire", 70, 0, 1, "True"),
    ("5eac5773b3", "InvalidWire", 9, 21, 1, "True"),
    ("6a53ddc2d2", "SelfIntersectingWire", 3, 4, 1, "True"),
    ("75756ce67e", "InvalidWire", 49, 4, 2, "False"),
    ("998e4b3944", "SelfIntersectingWire", 4, 40, 1, "True"),
    ("9da604ebd4", "InvalidWire", 10, 18, 1, "True"),
    ("b04ed01f8a", "SelfIntersectingWire", 4, 40, 1, "True"),
    ("c0315f35c8", "SelfIntersectingWire", 1, 8, 1, "True"),
    ("c93c92f909", "InvalidWire", 3, 24, 1, "True"),
    ("e4f41b6c48", "SelfIntersectingWire", 7, 6, 1, "True"),
]
DYN52_CLAIM = [
    ("2b7d5e73dd", 16, 6), ("3586266398", 30, 0), ("5eac5773b3", 9, 21),
    ("6a53ddc2d2", 3, 4), ("998e4b3944", 4, 40), ("9da604ebd4", 10, 18),
    ("b04ed01f8a", 4, 40), ("c0315f35c8", 1, 8), ("c93c92f909", 3, 24),
    ("e4f41b6c48", 7, 6),
]

rows: list[list[str]] = []


def emit(cid, category, description, expected, observed):
    exp, obs = str(expected), str(observed)
    rows.append([cid, category, description, exp, obs,
                 "MATCH" if exp == obs else "MISMATCH"])


def load(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def parsed(raw: bytes) -> list[list[str]]:
    return list(csv.reader(io.StringIO(raw.decode("utf-8"))))[1:]


def remote_csv(ticket: int) -> bytes:
    repo_path, refs, _claimed = REMOTE_CHAIN[ticket]
    local = ROOT / repo_path
    if local.exists():
        return local.read_bytes()
    for ref in refs:
        got = subprocess.run(["git", "show", f"{ref}:{repo_path}"],
                             cwd=ROOT, capture_output=True, check=False)
        if got.returncode == 0 and got.stdout:
            return got.stdout
    raise SystemExit(f"dyn-{ticket} checks CSV not found locally or on {refs[0]}")


def by_prefix(table, prefix):
    return next(r for r in table if r["part_id"].startswith(prefix))


def main() -> int:
    status = load(STATUS)
    measure = load(MEASURE)
    dev_all = load(DEV125)
    ref_all = load(REFUSALS52)
    by_id = {r["part_id"]: r for r in status}
    dev = {r["sha256"]: r for r in dev_all}
    ref52 = {r["sha256"]: r for r in ref_all}
    inv = "BRepCheck_InvalidWire"
    slf = "BRepCheck_SelfIntersectingWire"

    # C001-C004 source file hashes
    for n, path in enumerate((STATUS, MEASURE, DEV125, REFUSALS52), start=1):
        emit(f"C{n:03d}", "file_hash", f"{path.name} sha256",
             SOURCE_HASH[path.name], digest(path.read_bytes()))

    # C005-C017 population and primary-cause vocabulary
    short = [r["primary_cause"].removeprefix("BRepCheck_") for r in status]
    emit("C005", "population", "phase2a status rows", 12, len(status))
    emit("C006", "population", "unique part_ids", 12, len(by_id))
    emit("C007", "population", "validation_failed rows", 12,
         sum(r["status"] == "validation_failed" for r in status))
    emit("C008", "population", "exact_ok rows", 0,
         sum(r["status"] == "exact_ok" for r in status))
    emit("C009", "population", "primary BRepCheck_InvalidWire parts", 6,
         sum(p == "InvalidWire" for p in short))
    emit("C010", "population", "primary BRepCheck_SelfIntersectingWire parts", 6,
         sum(p == "SelfIntersectingWire" for p in short))
    emit("C011", "population", "primary_cause vocabulary",
         "BRepCheck_InvalidWire;BRepCheck_SelfIntersectingWire",
         ";".join(sorted({r["primary_cause"] for r in status})))
    emit("C012", "population", "brepcheck_source=wire-census rows", 12,
         sum(r["brepcheck_source"] == "wire-census" for r in status))
    emit("C013", "population", "rows retaining generic BRepCheck_CheckFail", 0,
         sum("BRepCheck_CheckFail" in r["primary_cause"] + r["occt_statuses"]
             for r in status))
    emit("C014", "population", "primary == first occt_statuses token rows", 12,
         sum(r["primary_cause"] == r["occt_statuses"].split(";")[0] for r in status))
    token_sets = [set(r["occt_statuses"].split(";")) for r in status]
    emit("C015", "population", "occt pure SelfIntersectingWire parts", 6,
         sum(t == {slf} for t in token_sets))
    emit("C016", "population", "occt pure InvalidWire parts", 2,
         sum(t == {inv} for t in token_sets))
    emit("C017", "population", "occt InvalidWire+SelfIntersectingWire parts", 4,
         sum(t == {inv, slf} for t in token_sets))

    # C018-C030 rules, wire totals, representatives, per-row derivations
    emit("C018", "rules", "rule1_ok True rows", 12,
         sum(r["rule1_ok"] == "True" for r in status))
    emit("C019", "rules", "rule2_ok False rows", 12,
         sum(r["rule2_ok"] == "False" for r in status))
    emit("C020", "rules", "rule3_ok True rows", 11,
         sum(r["rule3_ok"] == "True" for r in status))
    emit("C021", "rules", "rule3_ok False rows", 1,
         sum(r["rule3_ok"] == "False" for r in status))
    emit("C022", "rules", "sole rule3-failing part prefix", "75756ce67e",
         ";".join(r["part_id"][:10] for r in status if r["rule3_ok"] == "False"))
    total_bad = sum(int(r["brepcheck_bad_wires"]) for r in status)
    total_seam = sum(int(r["brepcheck_seam_edges"]) for r in status)
    emit("C023", "wires", "bad wires total (sum over 12 rows)", 242, total_bad)
    emit("C024", "wires", "seam edges total (sum over 12 rows)", 174, total_seam)
    emit("C025", "wires", "rows with bad_wires > 0", 12,
         sum(int(r["brepcheck_bad_wires"]) > 0 for r in status))
    emit("C026", "wires", "n_solids sum over 12 rows (11x1 + 1x2)", 13,
         sum(int(r["n_solids"]) for r in status))

    def rep(prefix):
        r = by_prefix(status, prefix)
        return ";".join((r["brepcheck_bad_wires"], r["brepcheck_seam_edges"],
                         r["n_solids"], r["rule3_ok"]))

    emit("C027", "representative", "04adbcb7d6 bad;seam;solids;rule3",
         "66;3;1;True", rep("04adbcb7d6"))
    emit("C028", "representative", "75756ce67e bad;seam;solids;rule3",
         "49;4;2;False", rep("75756ce67e"))

    def refusal_rebuilt(r):
        return (
            f"rule2: solids={r['n_solids']} valid=False free_edges=0 "
            f"volume={r['volume_mm3']} statuses={r['occt_statuses'].split(';')} "
            f"brepcheck=wire-census:bad_wires={r['brepcheck_bad_wires']},"
            f"seam_edges={r['brepcheck_seam_edges']}"
        )

    emit("C029", "row_derivation", "refusal string matches row cells", 12,
         sum(refusal_rebuilt(r) == r["refusal"] for r in status))

    def rel_rebuilt(r):
        vol, mesh = float(r["volume_mm3"]), float(r["mesh_volume_mm3"])
        return math.isclose(abs(vol - mesh) / mesh, float(r["rel_volume_err"]),
                            rel_tol=1e-12, abs_tol=1e-18)

    emit("C030", "row_derivation", "rel_volume_err == |vol-mesh|/mesh rows", 12,
         sum(rel_rebuilt(r) for r in status))

    # C031-C040 dyn-125 cross-check
    group = [r for r in dev_all if r["primary_cause"] == "BRepCheck_CheckFail"]
    emit("C031", "dyn125_cross", "dyn-125 BRepCheck_CheckFail group rows", 12, len(group))
    emit("C032", "dyn125_cross", "phase2a set == dyn-125 group set", True,
         set(by_id) == {r["sha256"] for r in group})
    emit("C033", "dyn125_cross", "dyn-125 group occt_statuses=CheckFail rows", 12,
         sum(r["occt_statuses"] == "BRepCheck_CheckFail" for r in group))
    flag = {"1": "True", "0": "False", "True": "True", "False": "False"}

    def dev_rules(r):
        return (flag[r["rule1_ok"]], flag[r["rule2_ok"]], flag[r["rule3_ok"]])

    emit("C034", "dyn125_cross", "rule1/2/3 cells identical to dyn-125 rows", 12,
         sum(dev_rules(dev[pid]) == (r["rule1_ok"], r["rule2_ok"], r["rule3_ok"])
             for pid, r in by_id.items()))
    emit("C035", "dyn125_cross", "matching n_solids/n_faces/mesh/maxdist rows", 12,
         sum(all(dev[pid][k] == r[k] for k in
                 ("n_solids", "n_faces", "mesh_volume_mm3", "max_vertex_dist_mm"))
             for pid, r in by_id.items()))
    emit("C036", "dyn125_cross",
         "identical volume_mm3 cells (sole diff: 04adbcb7d6)", 11,
         sum(dev[pid]["volume_mm3"] == r["volume_mm3"] for pid, r in by_id.items()))
    emit("C037", "dyn125_cross",
         "identical rel_volume_err cells (sole diff: 04adbcb7d6)", 11,
         sum(dev[pid]["rel_volume_err"] == r["rel_volume_err"]
             for pid, r in by_id.items()))
    emit("C038", "dyn125_cross", "sole volume-differing part prefix", "04adbcb7d6",
         ";".join(r["part_id"][:10] for pid, r in by_id.items()
                  if dev[pid]["volume_mm3"] != r["volume_mm3"]))
    emit("C039", "dyn125_cross", "paths under corpus/", 12,
         sum(dev[pid]["local_path"].startswith("corpus/") for pid in by_id))
    emit("C040", "dyn125_cross", "paths naming heldout", 0,
         sum("heldout" in dev[pid]["local_path"].lower() for pid in by_id))

    # C041-C089 negative-volume measurements for the rule3-failing part
    summary = {r["metric"]: r["value"] for r in measure if r["scope"] == "summary"}
    per_solid = {}
    for r in measure:
        if r["scope"] != "summary":
            per_solid.setdefault(r["scope"], {})[r["metric"]] = r["value"]
    s0, s1 = per_solid.get("solid-0", {}), per_solid.get("solid-1", {})
    emit("C041", "negvol", "negative-volume rows", 56, len(measure))
    emit("C042", "negvol", "unique part_ids", 1, len({r["part_id"] for r in measure}))
    emit("C043", "negvol", "part is the phase2a rule3-failing part", NEG_PART,
         measure[0]["part_id"] if measure else "")
    emit("C044", "negvol", "summary rows", 28,
         sum(r["scope"] == "summary" for r in measure))
    emit("C045", "negvol", "solid-0 rows", 14,
         sum(r["scope"] == "solid-0" for r in measure))
    emit("C046", "negvol", "solid-1 rows", 14,
         sum(r["scope"] == "solid-1" for r in measure))
    emit("C047", "negvol", "duplicate (scope,metric) pairs", 0,
         sum(n - 1 for n in Counter((r["scope"], r["metric"])
                                     for r in measure).values() if n > 1))
    for cid, metric, want in [
        ("C048", "step_sha256", "c204166d76ce493d88fb20d981540a4321643f60de4e673f225ea0379930d13f"),
        ("C049", "step_bytes", "462674"), ("C050", "n_solids", "2"),
        ("C051", "n_shells", "2"), ("C052", "n_faces_step", "335"),
        ("C053", "n_faces_occt", "340"), ("C054", "is_valid", "0"),
        ("C055", "total_volume_mm3", "-5.983192359184385"),
        ("C056", "solid_volume_sum_mm3", "-6.02231632069762"),
        ("C057", "reversed_solid_volume_sum_mm3", "6.02231632069762"),
        ("C058", "total_minus_solid_sum_mm3", "0.039123961513234384"),
        ("C059", "per_solid_negative_count", "2"), ("C060", "has_voids", "0"),
        ("C061", "shared_faces", "0"), ("C062", "faces_extent_gt_10mm", "13"),
        ("C063", "mesh_volume_mm3", "2.260608121834364"),
    ]:
        emit(cid, "negvol_summary", f"summary {metric}", want, summary.get(metric, ""))
    emit("C064", "negvol_solids", "solid-0 volume_mm3",
         "-2.809640138707448", s0.get("volume_mm3", ""))
    emit("C065", "negvol_solids", "solid-1 volume_mm3",
         "-3.2126761819901715", s1.get("volume_mm3", ""))
    emit("C066", "negvol_solids", "solid-0 reversed_volume = -volume",
         "2.809640138707448", repr(-float(s0.get("volume_mm3", "nan"))))
    emit("C067", "negvol_solids", "solid-1 reversed_volume = -volume",
         "3.2126761819901715", repr(-float(s1.get("volume_mm3", "nan"))))
    solid_sum = float(s0["volume_mm3"]) + float(s1["volume_mm3"])
    emit("C068", "negvol_solids", "per-solid sum recomputed == summary",
         "-6.02231632069762", repr(solid_sum))
    emit("C069", "negvol_solids", "reversed sum recomputed == summary",
         "6.02231632069762",
         repr(float(s0["reversed_volume_mm3"]) + float(s1["reversed_volume_mm3"])))
    emit("C070", "negvol_solids", "total - per-solid sum recomputed == summary",
         "0.039123961513234384", repr(float(summary["total_volume_mm3"]) - solid_sum))
    emit("C071", "negvol_solids", "negative per-solid volumes count", 2,
         sum(float(s["volume_mm3"]) < 0 for s in (s0, s1)))
    emit("C072", "negvol_solids", "shell orientations (solid-0;solid-1)",
         "TopAbs_REVERSED;TopAbs_REVERSED",
         f"{s0.get('shell_orientation','')};{s1.get('shell_orientation','')}")
    emit("C073", "negvol_solids", "solid orientations (solid-0;solid-1)",
         "TopAbs_FORWARD;TopAbs_FORWARD",
         f"{s0.get('solid_orientation','')};{s1.get('solid_orientation','')}")
    emit("C074", "negvol_solids", "per-solid n_shells sum == summary n_shells", 2,
         int(s0["n_shells"]) + int(s1["n_shells"]))
    emit("C075", "negvol_solids", "per-solid n_faces sum (169+171) == n_faces_occt", 340,
         int(s0["n_faces"]) + int(s1["n_faces"]))
    emit("C076", "negvol_solids", "per-solid faces>10mm sum (8+5) == summary", 13,
         int(s0["faces_extent_gt_10mm"]) + int(s1["faces_extent_gt_10mm"]))
    emit("C077", "negvol_solids", "per-solid is_valid (solid-0;solid-1)", "0;0",
         f"{s0.get('is_valid','')};{s1.get('is_valid','')}")
    neg = by_id[NEG_PART]
    emit("C078", "negvol_cross", "statuses volume == summary total_volume",
         "-5.983192359184385", neg["volume_mm3"])
    emit("C079", "negvol_cross", "statuses mesh_volume == summary mesh_volume",
         "2.260608121834364", neg["mesh_volume_mm3"])
    emit("C080", "negvol_cross", "statuses n_solids == summary n_solids", 2, neg["n_solids"])
    emit("C081", "negvol_cross", "statuses n_faces == summary n_faces_step", 335, neg["n_faces"])
    exact_axes, within_all, nonexact = 0, True, []
    for ax in ("xmin", "ymin", "zmin", "xmax", "ymax", "zmax"):
        pool = (float(s0[f"bbox_{ax}"]), float(s1[f"bbox_{ax}"]))
        union = min(pool) if ax.endswith("min") else max(pool)
        step_val = float(summary[f"step_bbox_{ax}"])
        if step_val == union:
            exact_axes += 1
        else:
            nonexact.append(ax)
        within_all &= abs(step_val - union) <= 1e-9
    emit("C082", "negvol_bbox", "step bbox axes exactly equal to per-solid union", 5, exact_axes)
    emit("C083", "negvol_bbox",
         "step bbox == per-solid union within 1e-9 mm (all 6 axes)", True, within_all)
    for cid, metric, want in [
        ("C084", "mesh_bbox_xmin", "-1.2312843799591064"),
        ("C085", "mesh_bbox_xmax", "1.2812716960906982"),
        ("C086", "step_bbox_xmin", "-656.8021130207189"),
        ("C087", "step_bbox_xmax", "657.1731905161804"),
        ("C088", "step_bbox_zmin", "-0.6370131041607638"),
        ("C089", "step_bbox_zmax", "912.7729861775923"),
    ]:
        kind = "mesh" if metric.startswith("mesh_") else "step"
        emit(cid, "negvol_bbox", f"{kind} bbox {metric.split('_')[-1]}",
             want, summary.get(metric, ""))

    # C090-C111 dyn-186 family, dyn-52 join, overlap arithmetic
    family = [r for r in group if (r["rule1_ok"], r["rule2_ok"], r["rule3_ok"]) == ("1", "0", "1")]
    family_ids = {r["sha256"] for r in family}
    emit("C090", "dyn186_cross",
         "dyn-186 family (rule1=1,rule2=0,rule3=1 in dyn-125 group)", 11, len(family))
    emit("C091", "dyn186_cross", "family == phase2a 12 minus 75756ce67e", True,
         family_ids == set(by_id) - {NEG_PART})
    emit("C092", "dyn186_cross", "family subset of phase2a 12", True,
         family_ids <= set(by_id))
    join_ids = [pid for pid in by_id
                if ref52.get(pid, {}).get("sub_mechanism") == "occt-checkfail"]
    emit("C093", "dyn186_cross", "dyn-52 occt-checkfail join rows (dyn-186 claim)",
         10, len(join_ids))
    emit("C094", "dyn186_cross", "dyn-52 join bad wires (dyn-186 claim)", 87,
         sum(int(ref52[p]["deep_bad_wires"]) for p in join_ids))
    emit("C095", "dyn186_cross", "dyn-52 join seam edges (dyn-186 claim)", 167,
         sum(int(ref52[p]["deep_seam_edges"]) for p in join_ids))
    emit("C096", "dyn186_cross", "dyn-52 join bad shells (dyn-186 claim)", 0,
         sum(int(ref52[p]["deep_bad_shells"]) for p in join_ids))
    emit("C097", "dyn186_cross", "join subset of family subset of phase2a 12", True,
         set(join_ids) <= family_ids <= set(by_id))
    emit("C098", "dyn186_cross", "sole family part outside dyn-52 join prefix", "04adbcb7d6",
         ";".join(p[:10] for p in by_id if p in family_ids - set(join_ids)))
    pid04 = next(p for p in by_id if p.startswith("04adbcb7d6"))
    emit("C099", "dyn186_cross", "04adbcb7d6 dyn-52 sub_mechanism",
         "corner-refit-shift-exceeded", ref52[pid04]["sub_mechanism"])
    emit("C100", "dyn186_cross", "75756ce67e dyn-52 sub_mechanism (outside join)",
         "corner-refit-shift-exceeded", ref52[NEG_PART]["sub_mechanism"])
    emit("C101", "overlap", "phase2a rows in dyn-52 join", 10, len(join_ids))
    emit("C102", "overlap",
         "non-join phase2a rows (04adbcb7d6 family + 75756ce67e outlier)",
         "04adbcb7d6;75756ce67e",
         ";".join(r["part_id"][:10] for r in status if r["part_id"] not in set(join_ids)))
    join_bad = sum(int(by_id[p]["brepcheck_bad_wires"]) for p in join_ids)
    join_seam = sum(int(by_id[p]["brepcheck_seam_edges"]) for p in join_ids)
    emit("C103", "overlap", "join-subset bad wires in phase2a vintage", 127, join_bad)
    emit("C104", "overlap", "join-subset seam edges in phase2a vintage", 167, join_seam)
    emit("C105", "overlap", "bad decomposition 127(join)+66(04ad)+49(757) == 242", 242,
         join_bad + int(by_id[pid04]["brepcheck_bad_wires"])
         + int(neg["brepcheck_bad_wires"]))
    emit("C106", "overlap", "seam decomposition 167(join)+3(04ad)+4(757) == 174", 174,
         join_seam + int(by_id[pid04]["brepcheck_seam_edges"])
         + int(neg["brepcheck_seam_edges"]))
    emit("C107", "overlap", "join rows bad_wires phase2a == dyn-52", 9,
         sum(by_id[p]["brepcheck_bad_wires"] == ref52[p]["deep_bad_wires"] for p in join_ids))
    emit("C108", "overlap", "join rows seam_edges phase2a == dyn-52", 10,
         sum(by_id[p]["brepcheck_seam_edges"] == ref52[p]["deep_seam_edges"] for p in join_ids))
    diff = [p for p in join_ids
            if by_id[p]["brepcheck_bad_wires"] != ref52[p]["deep_bad_wires"]]
    emit("C109", "overlap", "sole bad-wires vintage diff part prefix", "3586266398",
         ";".join(p[:10] for p in diff))
    pid358 = next(p for p in by_id if p.startswith("3586266398"))
    emit("C110", "overlap", "3586266398 bad wires phase2a;dyn-52", "70;30",
         f"{by_id[pid358]['brepcheck_bad_wires']};{ref52[pid358]['deep_bad_wires']}")
    emit("C111", "overlap", "bad delta phase2a-join minus dyn-52 join (127-87)", 40,
         join_bad - sum(int(ref52[p]["deep_bad_wires"]) for p in join_ids))

    # C112-C116 dyn-195 source and dyn-213/dyn-220 composition (local CSVs)
    raw195 = LEGACY[195].read_bytes()
    rows195 = parsed(raw195)
    allmatch195 = sum(r[3] == r[4] and r[5] == "MATCH" for r in rows195)
    emit("C112", "dyn195_source", "dyn-195 checks rows", 111, len(rows195))
    emit("C113", "dyn195_source",
         "dyn-195 checks MATCH rows (expected == observed, result MATCH)",
         111, allmatch195)
    emit("C114", "dyn195_source", "dyn-195 checks sha256", HASH195, digest(raw195))
    lines = {k: v.read_bytes().splitlines() for k, v in LEGACY.items()}
    rows213 = parsed(LEGACY[213].read_bytes())
    emit("C115", "dyn213_composition",
         "dyn-213 checks = 114 rows (111 dyn-206 byte-identical + C112-C114 provenance)",
         "114 rows; first111==dyn206:True; tail3==provenance:True",
         f"{len(rows213)} rows; first111==dyn206:{lines[213][1:112] == lines[206][1:112]};"
         f" tail3==provenance:{rows213[-3:] == rows[111:114]}")
    rows220 = parsed(LEGACY[220].read_bytes())
    emit("C116", "dyn220_composition",
         "dyn-220 checks = 115 rows (first 114 == dyn-213 CSV, all MATCH)",
         "115 rows; first114==dyn213:True; allMATCH:True",
         f"{len(rows220)} rows; first114==dyn213:{lines[220][1:115] == lines[213][1:115]};"
         f" allMATCH:{all(r[5] == 'MATCH' for r in rows220)}")

    # C117-C128 per-part claim table
    for i, (prefix, prim, bad, seam, sol, rule3) in enumerate(PER_PART_CLAIM, start=117):
        r = by_prefix(status, prefix)
        observed = ";".join((r["primary_cause"].removeprefix("BRepCheck_"),
                              r["brepcheck_bad_wires"], r["brepcheck_seam_edges"],
                              r["n_solids"], r["rule3_ok"]))
        emit(f"C{i:03d}", "per_part", f"{prefix} primary;bad;seam;solids;rule3",
             f"{prim};{bad};{seam};{sol};{rule3}", observed)

    # C129-C130 dyn-231 gate (remote, read-only)
    raw231 = remote_csv(231)
    rows231 = parsed(raw231)
    emit("C129", "dyn231_composition",
         "dyn-231 checks = 140 rows (first 128 == dyn-225 CSV, all MATCH)",
         "140 rows; first128==dyn225:True; allMATCH:True",
         f"{len(rows231)} rows; first128==dyn225:"
         f"{raw231.splitlines()[1:129] == lines[225][1:129]};"
         f" allMATCH:{all(r[5] == 'MATCH' for r in rows231)}")
    emit("C130", "dyn231_composition", "dyn-231 checks sha256",
         REMOTE_CHAIN[231][2], digest(raw231))

    # C131-C140 dyn-52 vintage per part
    for i, (prefix, bad_w, seam_e) in enumerate(DYN52_CLAIM, start=131):
        pid = next(p for p in by_id if p.startswith(prefix))
        emit(f"C{i:03d}", "dyn52_per_part", f"{prefix} dyn-52 bad_wires;seam_edges",
             f"{bad_w};{seam_e}",
             f"{ref52[pid]['deep_bad_wires']};{ref52[pid]['deep_seam_edges']}")

    # C141-C142 dyn-235 gate against this recount's C001-C140
    raw235 = remote_csv(235)
    rows235 = parsed(raw235)
    emit("C141", "dyn235_composition",
         "dyn-235 checks = 140 rows (first 140 == recomputed C001-C140, all MATCH)",
         "140 rows; first140==recomputed:True; allMATCH:True",
         f"{len(rows235)} rows; first140==recomputed:{rows235 == rows};"
         f" allMATCH:{all(r[5] == 'MATCH' for r in rows235)}")
    emit("C142", "dyn235_composition", "dyn-235 checks sha256",
         REMOTE_CHAIN[235][2], digest(raw235))

    # C143-C150 decompositions first published by dyn-235
    bad_prim, seam_prim = defaultdict(int), defaultdict(int)
    bad_sol, seam_sol, faces_sol = defaultdict(int), defaultdict(int), defaultdict(int)
    for r in status:
        bad_prim[r["primary_cause"]] += int(r["brepcheck_bad_wires"])
        seam_prim[r["primary_cause"]] += int(r["brepcheck_seam_edges"])
        bad_sol[r["n_solids"]] += int(r["brepcheck_bad_wires"])
        seam_sol[r["n_solids"]] += int(r["brepcheck_seam_edges"])
        faces_sol[r["n_solids"]] += int(r["n_faces"])
    emit("C143", "new_decomposition", "bad wires by primary Invalid;Self;total",
         "157;85;242", f"{bad_prim[inv]};{bad_prim[slf]};{bad_prim[inv] + bad_prim[slf]}")
    emit("C144", "new_decomposition", "seam edges by primary Invalid;Self;total",
         "73;101;174", f"{seam_prim[inv]};{seam_prim[slf]};{seam_prim[inv] + seam_prim[slf]}")
    emit("C145", "new_decomposition",
         "bad;seam by n_solids (1-solid;2-solid) bad1;bad2;seam1;seam2",
         "193;49;170;4",
         f"{bad_sol['1']};{bad_sol['2']};{seam_sol['1']};{seam_sol['2']}")
    emit("C146", "new_decomposition", "n_faces sum total;1-solid;2-solid",
         "1642;1307;335",
         f"{faces_sol['1'] + faces_sol['2']};{faces_sol['1']};{faces_sol['2']}")
    emit("C147", "new_decomposition", "sole zero-seam-edge part prefix", "3586266398",
         ";".join(r["part_id"][:10] for r in status if int(r["brepcheck_seam_edges"]) == 0))
    join_sorted = sorted(join_ids, key=lambda p: p[:10])
    emit("C148", "new_decomposition",
         "dyn-52 join bad delta phase2a-dyn52 per sorted prefix; seam delta",
         "0;40;0;0;0;0;0;0;0;0|0;0;0;0;0;0;0;0;0;0",
         ";".join(str(int(by_id[p]["brepcheck_bad_wires"]) - int(ref52[p]["deep_bad_wires"]))
                  for p in join_sorted)
         + "|" + ";".join(str(int(by_id[p]["brepcheck_seam_edges"]) - int(ref52[p]["deep_seam_edges"]))
                           for p in join_sorted))
    emit("C149", "new_decomposition", "sole bbox axis not exactly per-solid union",
         "xmin", ";".join(nonexact))
    emit("C150", "new_decomposition", "04adbcb7d6 volume phase2a;dyn-125",
         "1.1405553497629766;1.140415583606917",
         f"{by_id[pid04]['volume_mm3']};{dev[pid04]['volume_mm3']}")

    # C151-C152 dyn-239 gate against this recount's C001-C150
    raw239 = remote_csv(239)
    rows239 = parsed(raw239)
    emit("C151", "dyn239_composition",
         "dyn-239 checks = 150 rows (first 150 == recomputed C001-C150, all MATCH)",
         "150 rows; first150==recomputed:True; allMATCH:True",
         f"{len(rows239)} rows; first150==recomputed:{rows239 == rows};"
         f" allMATCH:{all(r[5] == 'MATCH' for r in rows239)}")
    emit("C152", "dyn239_composition", "dyn-239 checks sha256",
         REMOTE_CHAIN[239][2], digest(raw239))

    # C153-C160 decompositions first published by dyn-241
    faces_prim, sum_prim = defaultdict(int), defaultdict(int)
    for r in status:
        faces_prim[r["primary_cause"]] += int(r["n_faces"])
        sum_prim[r["primary_cause"]] += int(r["brepcheck_bad_wires"]) + int(r["brepcheck_seam_edges"])
    emit("C153", "new_decomposition", "n_faces by primary Invalid;Self;total",
         "934;708;1642",
         f"{faces_prim[inv]};{faces_prim[slf]};{faces_prim[inv] + faces_prim[slf]}")
    emit("C154", "new_decomposition", "bad+seam by primary Invalid;Self;total",
         "230;186;416",
         f"{sum_prim[inv]};{sum_prim[slf]};{sum_prim[inv] + sum_prim[slf]}")
    max_bad = max(int(r["brepcheck_bad_wires"]) for r in status)
    max_seam = max(int(r["brepcheck_seam_edges"]) for r in status)
    emit("C155", "new_decomposition", "max bad part:value; max seam parts:value",
         "3586266398:70;998e4b3944:40,b04ed01f8a:40",
         ";".join(f"{r['part_id'][:10]}:{r['brepcheck_bad_wires']}"
                  for r in status if int(r["brepcheck_bad_wires"]) == max_bad)
         + ";" + ",".join(f"{r['part_id'][:10]}:{r['brepcheck_seam_edges']}"
                           for r in status if int(r["brepcheck_seam_edges"]) == max_seam))
    emit("C156", "new_decomposition",
         "parts with bad_wires>=10 count;prefixes (file order)",
         "5;04adbcb7d6;2b7d5e73dd;3586266398;75756ce67e;9da604ebd4",
         f"{sum(int(r['brepcheck_bad_wires']) >= 10 for r in status)};"
         + ";".join(r["part_id"][:10] for r in status if int(r["brepcheck_bad_wires"]) >= 10))
    emit("C157", "new_decomposition",
         "parts with seam_edges>=20 count;prefixes (file order)",
         "4;5eac5773b3;998e4b3944;b04ed01f8a;c93c92f909",
         f"{sum(int(r['brepcheck_seam_edges']) >= 20 for r in status)};"
         + ";".join(r["part_id"][:10] for r in status if int(r["brepcheck_seam_edges"]) >= 20))
    by_rel_desc = sorted(status, key=lambda r: float(r["rel_volume_err"]), reverse=True)
    emit("C158", "new_decomposition", "rel_volume_err max part:value; min part:value",
         "75756ce67e:3.646718067317807;c0315f35c8:1.0386916764387186e-05",
         f"{by_rel_desc[0]['part_id'][:10]}:{by_rel_desc[0]['rel_volume_err']};"
         f"{by_rel_desc[-1]['part_id'][:10]}:{by_rel_desc[-1]['rel_volume_err']}")
    emit("C159", "new_decomposition",
         "negvol solid-0 minus solid-1 volume;faces;faces>10mm",
         "0.40303604328272336;-2;3",
         f"{repr(float(s0['volume_mm3']) - float(s1['volume_mm3']))};"
         f"{int(s0['n_faces']) - int(s1['n_faces'])};"
         f"{int(s0['faces_extent_gt_10mm']) - int(s1['faces_extent_gt_10mm'])}")
    token_counts = Counter(tok for r in status for tok in r["occt_statuses"].split(";"))
    emit("C160", "new_decomposition", "occt_statuses token occurrences Invalid;Self",
         "6;10", f"{token_counts[inv]};{token_counts[slf]}")

    # C161-C162 dyn-241 gate against this recount's C001-C160
    raw241 = remote_csv(241)
    rows241 = parsed(raw241)
    emit("C161", "dyn241_composition",
         "dyn-241 checks = 160 rows (first 160 == recomputed C001-C160, all MATCH)",
         "160 rows; first160==recomputed:True; allMATCH:True",
         f"{len(rows241)} rows; first160==recomputed:{rows241 == rows};"
         f" allMATCH:{all(r[5] == 'MATCH' for r in rows241)}")
    emit("C162", "dyn241_composition", "dyn-241 checks sha256",
         REMOTE_CHAIN[241][2], digest(raw241))

    # C163-C170 new decompositions (not published in aggregate by dyn-241)
    sum_sol = defaultdict(int)
    for r in status:
        sum_sol[r["n_solids"]] += int(r["brepcheck_bad_wires"]) + int(r["brepcheck_seam_edges"])
    emit("C163", "new_decomposition", "bad+seam by n_solids 1-solid;2-solid;total",
         "363;53;416", f"{sum_sol['1']};{sum_sol['2']};{sum_sol['1'] + sum_sol['2']}")
    face_max = max(status, key=lambda r: int(r["n_faces"]))
    face_min = min(status, key=lambda r: int(r["n_faces"]))
    emit("C164", "new_decomposition", "n_faces max part:value; min part:value",
         "04adbcb7d6:374;6a53ddc2d2:18",
         f"{face_max['part_id'][:10]}:{face_max['n_faces']};"
         f"{face_min['part_id'][:10]}:{face_min['n_faces']}")
    heavy = [r for r in status
             if int(r["brepcheck_bad_wires"]) + int(r["brepcheck_seam_edges"]) >= 20]
    emit("C165", "new_decomposition",
         "parts with bad+seam>=20 count;prefixes (file order)",
         "9;04adbcb7d6;2b7d5e73dd;3586266398;5eac5773b3;75756ce67e;"
         "998e4b3944;9da604ebd4;b04ed01f8a;c93c92f909",
         f"{len(heavy)};" + ";".join(r["part_id"][:10] for r in heavy))
    join52_sum = sum(int(ref52[p]["deep_bad_wires"]) + int(ref52[p]["deep_seam_edges"])
                     for p in join_ids)
    join_p2a_sum = sum(int(by_id[p]["brepcheck_bad_wires"])
                       + int(by_id[p]["brepcheck_seam_edges"]) for p in join_ids)
    emit("C166", "new_decomposition", "dyn-52 join bad+seam dyn52-vintage;phase2a-vintage",
         "254;294", f"{join52_sum};{join_p2a_sum}")
    mesh_vol = float(summary["mesh_volume_mm3"])
    total_vol = float(summary["total_volume_mm3"])
    emit("C167", "new_decomposition",
         "negvol mesh minus total volume; abs(total)/mesh",
         "8.243800481018749;2.6467180673178072",
         f"{repr(mesh_vol - total_vol)};{repr(abs(total_vol) / mesh_vol)}")
    cross = Counter()
    for r in status:
        prim = "Invalid" if r["primary_cause"] == inv else "Self"
        toks = tuple(t.removeprefix("BRepCheck_") for t in r["occt_statuses"].split(";"))
        cross[(prim, toks)] += 1
    emit("C168", "new_decomposition",
         "primary x occt pattern InvalidPure;InvalidMixed;SelfPure",
         "2;4;6",
         f"{cross[('Invalid', ('InvalidWire',))]};"
         f"{cross[('Invalid', ('InvalidWire', 'SelfIntersectingWire'))]};"
         f"{cross[('Self', ('SelfIntersectingWire',))]}")
    bad_desc = sorted(status, key=lambda r: int(r["brepcheck_bad_wires"]), reverse=True)
    emit("C169", "new_decomposition", "bad wires descending part:value (all 12)",
         "3586266398:70;04adbcb7d6:66;75756ce67e:49;2b7d5e73dd:16;"
         "9da604ebd4:10;5eac5773b3:9;e4f41b6c48:7;998e4b3944:4;"
         "b04ed01f8a:4;6a53ddc2d2:3;c93c92f909:3;c0315f35c8:1",
         ";".join(f"{r['part_id'][:10]}:{r['brepcheck_bad_wires']}" for r in bad_desc))
    by_rel_asc = sorted(status, key=lambda r: float(r["rel_volume_err"]))
    emit("C170", "new_decomposition",
         "rel_volume_err second-max part:value; second-min part:value",
         "2b7d5e73dd:0.07566022184018963;04adbcb7d6:1.1882575466828569e-05",
         f"{by_rel_desc[1]['part_id'][:10]}:{by_rel_desc[1]['rel_volume_err']};"
         f"{by_rel_asc[1]['part_id'][:10]}:{by_rel_asc[1]['rel_volume_err']}")

    # C171-C172 dyn-244 gate against this recount's C001-C170
    raw244 = remote_csv(244)
    rows244 = parsed(raw244)
    emit("C171", "dyn244_composition",
         "dyn-244 checks = 170 rows (first 170 == recomputed C001-C170, all MATCH)",
         "170 rows; first170==recomputed:True; allMATCH:True",
         f"{len(rows244)} rows; first170==recomputed:{rows244 == rows};"
         f" allMATCH:{all(r[5] == 'MATCH' for r in rows244)}")
    emit("C172", "dyn244_composition", "dyn-244 checks sha256",
         REMOTE_CHAIN[244][2], digest(raw244))

    # C173-C180 new decompositions (not published in aggregate by dyn-244)
    seam_desc = sorted(status, key=lambda r: int(r["brepcheck_seam_edges"]), reverse=True)
    emit("C173", "new_decomposition", "seam edges descending part:value (all 12)",
         "998e4b3944:40;b04ed01f8a:40;c93c92f909:24;5eac5773b3:21;"
         "9da604ebd4:18;c0315f35c8:8;2b7d5e73dd:6;e4f41b6c48:6;"
         "6a53ddc2d2:4;75756ce67e:4;04adbcb7d6:3;3586266398:0",
         ";".join(f"{r['part_id'][:10]}:{r['brepcheck_seam_edges']}" for r in seam_desc))
    sum_desc = sorted(status,
                      key=lambda r: int(r["brepcheck_bad_wires"]) + int(r["brepcheck_seam_edges"]),
                      reverse=True)
    emit("C174", "new_decomposition", "bad+seam descending part:value (all 12)",
         "3586266398:70;04adbcb7d6:69;75756ce67e:53;998e4b3944:44;"
         "b04ed01f8a:44;5eac5773b3:30;9da604ebd4:28;c93c92f909:27;"
         "2b7d5e73dd:22;e4f41b6c48:13;c0315f35c8:9;6a53ddc2d2:7",
         ";".join(f"{r['part_id'][:10]}:"
                  f"{int(r['brepcheck_bad_wires']) + int(r['brepcheck_seam_edges'])}"
                  for r in sum_desc))
    dist_max = max(status, key=lambda r: float(r["max_vertex_dist_mm"]))
    dist_min = min(status, key=lambda r: float(r["max_vertex_dist_mm"]))
    emit("C175", "new_decomposition",
         "max_vertex_dist_mm max part:value; min part:value",
         "75756ce67e:0.9731502144079843;5eac5773b3:4.205614991132071e-07",
         f"{dist_max['part_id'][:10]}:{dist_max['max_vertex_dist_mm']};"
         f"{dist_min['part_id'][:10]}:{dist_min['max_vertex_dist_mm']}")
    light = [r for r in status
             if int(r["brepcheck_bad_wires"]) + int(r["brepcheck_seam_edges"]) < 10]
    emit("C176", "new_decomposition",
         "parts with bad+seam<10 count;prefixes (file order)",
         "2;6a53ddc2d2;c0315f35c8",
         f"{len(light)};" + ";".join(r["part_id"][:10] for r in light))
    emit("C177", "new_decomposition",
         "negvol solid-1 volume / solid-0 volume",
         "1.1434475674411944",
         repr(float(s1["volume_mm3"]) / float(s0["volume_mm3"])))
    emit("C178", "new_decomposition", "negvol step bbox spans x;y;z mm",
         "1313.9753035368994;0.90209459792742;913.4099992817531",
         ";".join(repr(float(summary[f"step_bbox_{ax}max"])
                        - float(summary[f"step_bbox_{ax}min"]))
                  for ax in ("x", "y", "z")))
    join_faces = sum(int(by_id[p]["n_faces"]) for p in join_ids)
    nonjoin_faces = sum(int(r["n_faces"]) for r in status
                        if r["part_id"] not in set(join_ids))
    emit("C179", "new_decomposition",
         "n_faces dyn-52 join; non-join; total",
         "933;709;1642", f"{join_faces};{nonjoin_faces};{join_faces + nonjoin_faces}")
    emit("C180", "new_decomposition",
         "rel_volume_err third-max part:value; third-min part:value",
         "c93c92f909:0.007079323844002173;b04ed01f8a:0.0001854339884979497",
         f"{by_rel_desc[2]['part_id'][:10]}:{by_rel_desc[2]['rel_volume_err']};"
         f"{by_rel_asc[2]['part_id'][:10]}:{by_rel_asc[2]['rel_volume_err']}")

    # C181-C182 dyn-247 gate against this recount's C001-C180
    raw247 = remote_csv(247)
    rows247 = parsed(raw247)
    emit("C181", "dyn247_composition",
         "dyn-247 checks = 180 rows (first 180 == recomputed C001-C180, all MATCH)",
         "180 rows; first180==recomputed:True; allMATCH:True",
         f"{len(rows247)} rows; first180==recomputed:{rows247 == rows};"
         f" allMATCH:{all(r[5] == 'MATCH' for r in rows247)}")
    emit("C182", "dyn247_composition", "dyn-247 checks sha256",
         REMOTE_CHAIN[247][2], digest(raw247))

    # C183-C190 new decompositions (not published in aggregate by dyn-247)
    dist_desc = sorted(status, key=lambda r: float(r["max_vertex_dist_mm"]), reverse=True)
    emit("C183", "new_decomposition",
         "max_vertex_dist_mm descending part:value (all 12)",
         "75756ce67e:0.9731502144079843;04adbcb7d6:0.000428871260790988;"
         "6a53ddc2d2:3.70729084281186e-05;3586266398:7.998689431851242e-06;"
         "e4f41b6c48:6.527409924604009e-06;998e4b3944:4.8629515092679665e-06;"
         "b04ed01f8a:4.8629515092679665e-06;2b7d5e73dd:1.9897159338528994e-06;"
         "9da604ebd4:1.3013231096178426e-06;c0315f35c8:1.278523646047893e-06;"
         "c93c92f909:5.019721049853337e-07;5eac5773b3:4.205614991132071e-07",
         ";".join(f"{r['part_id'][:10]}:{r['max_vertex_dist_mm']}" for r in dist_desc))
    faces_desc = sorted(status, key=lambda r: int(r["n_faces"]), reverse=True)
    emit("C184", "new_decomposition", "n_faces descending part:value (all 12)",
         "04adbcb7d6:374;75756ce67e:335;3586266398:309;2b7d5e73dd:151;"
         "e4f41b6c48:107;c0315f35c8:91;5eac5773b3:77;998e4b3944:59;"
         "b04ed01f8a:59;c93c92f909:36;9da604ebd4:26;6a53ddc2d2:18",
         ";".join(f"{r['part_id'][:10]}:{r['n_faces']}" for r in faces_desc))
    seam10 = [r for r in status if int(r["brepcheck_seam_edges"]) >= 10]
    emit("C185", "new_decomposition",
         "parts with seam_edges>=10 count;prefixes (file order)",
         "5;5eac5773b3;998e4b3944;9da604ebd4;b04ed01f8a;c93c92f909",
         f"{len(seam10)};" + ";".join(r["part_id"][:10] for r in seam10))
    emit("C186", "new_decomposition", "negvol mesh bbox spans x;y;z mm",
         "2.5125560760498047;1.2999999523162842;1.1990588108765223",
         ";".join(repr(float(summary[f"mesh_bbox_{ax}max"])
                        - float(summary[f"mesh_bbox_{ax}min"]))
                  for ax in ("x", "y", "z")))
    abs_total = abs(float(summary["total_volume_mm3"]))
    emit("C187", "new_decomposition",
         "negvol |solid|/|total| share solid-0;solid-1",
         "0.4695888031068504;0.53695017461015",
         f"{repr(abs(float(s0['volume_mm3'])) / abs_total)};"
         f"{repr(abs(float(s1['volume_mm3'])) / abs_total)}")
    join_badseam = sum(int(by_id[p]["brepcheck_bad_wires"])
                       + int(by_id[p]["brepcheck_seam_edges"]) for p in join_ids)
    nonjoin_badseam = sum(int(r["brepcheck_bad_wires"]) + int(r["brepcheck_seam_edges"])
                          for r in status if r["part_id"] not in set(join_ids))
    emit("C188", "new_decomposition",
         "bad+seam dyn-52 join; non-join; total",
         "294;122;416",
         f"{join_badseam};{nonjoin_badseam};{join_badseam + nonjoin_badseam}")
    emit("C189", "new_decomposition",
         "negvol per-solid bbox spans solid-0 x;y;z|solid-1 x;y;z mm",
         "722.5009026212806;0.90209459792742;913.4099992817531|"
         "718.3490547023197;0.8828127590405812;858.6525509741455",
         "|".join(";".join(repr(float(s[f"bbox_{ax}max"]) - float(s[f"bbox_{ax}min"]))
                          for ax in ("x", "y", "z")) for s in (s0, s1)))
    emit("C190", "new_decomposition",
         "rel_volume_err fourth-max part:value; fourth-min part:value",
         "9da604ebd4:0.003190959718534876;998e4b3944:0.00018924587018100085",
         f"{by_rel_desc[3]['part_id'][:10]}:{by_rel_desc[3]['rel_volume_err']};"
         f"{by_rel_asc[3]['part_id'][:10]}:{by_rel_asc[3]['rel_volume_err']}")

    # C191-C192 dyn-250 gate against this recount's C001-C190
    raw250 = remote_csv(250)
    rows250 = parsed(raw250)
    emit("C191", "dyn250_composition",
         "dyn-250 checks = 190 rows (first 190 == recomputed C001-C190, all MATCH)",
         "190 rows; first190==recomputed:True; allMATCH:True",
         f"{len(rows250)} rows; first190==recomputed:{rows250 == rows};"
         f" allMATCH:{all(r[5] == 'MATCH' for r in rows250)}")
    emit("C192", "dyn250_composition", "dyn-250 checks sha256",
         REMOTE_CHAIN[250][2], digest(raw250))

    # C193-C200 decompositions first published by dyn-254
    emit("C193", "new_decomposition",
         "rel_volume_err fifth-max part:value; fifth-min part:value",
         "6a53ddc2d2:0.0012058876173937911;e4f41b6c48:0.00019064691829126187",
         f"{by_rel_desc[4]['part_id'][:10]}:{by_rel_desc[4]['rel_volume_err']};"
         f"{by_rel_asc[4]['part_id'][:10]}:{by_rel_asc[4]['rel_volume_err']}")
    vol_desc = sorted(status, key=lambda r: float(r["volume_mm3"]), reverse=True)
    emit("C194", "new_decomposition", "volume_mm3 descending part:value (all 12)",
         "3586266398:208051.14881855264;e4f41b6c48:166584.04923251254;"
         "b04ed01f8a:53051.07543579682;998e4b3944:52978.11293908403;"
         "2b7d5e73dd:27615.702281916067;9da604ebd4:16054.452424130175;"
         "c0315f35c8:8748.79411051781;c93c92f909:7056.9080727763885;"
         "6a53ddc2d2:2261.0685540307622;5eac5773b3:1217.3277945928269;"
         "04adbcb7d6:1.1405553497629766;75756ce67e:-5.983192359184385",
         ";".join(f"{r['part_id'][:10]}:{r['volume_mm3']}" for r in vol_desc))

    def occt_pattern(r):
        toks = tuple(t.removeprefix("BRepCheck_") for t in r["occt_statuses"].split(";"))
        if toks == ("InvalidWire",):
            return "InvPure"
        if toks == ("SelfIntersectingWire",):
            return "SelfPure"
        return "Mixed"

    pat_fg = defaultdict(int)
    for r in status:
        pat_fg[occt_pattern(r)] += (int(r["brepcheck_bad_wires"])
                                    + int(r["brepcheck_seam_edges"]))
    emit("C195", "new_decomposition",
         "bad+seam by occt pattern InvPure;Mixed;SelfPure;total",
         "55;175;186;416",
         f"{pat_fg['InvPure']};{pat_fg['Mixed']};{pat_fg['SelfPure']};"
         f"{pat_fg['InvPure'] + pat_fg['Mixed'] + pat_fg['SelfPure']}")
    both5 = [r for r in status if int(r["brepcheck_bad_wires"]) >= 5
             and int(r["brepcheck_seam_edges"]) >= 5]
    emit("C196", "new_decomposition",
         "parts with bad_wires>=5 and seam_edges>=5 count;prefixes (file order)",
         "4;2b7d5e73dd;5eac5773b3;9da604ebd4;e4f41b6c48",
         f"{len(both5)};" + ";".join(r["part_id"][:10] for r in both5))
    reversed_sum = float(summary["reversed_solid_volume_sum_mm3"])
    emit("C197", "new_decomposition",
         "negvol |solid|/reversed_solid_sum share solid-0;solid-1",
         "0.46653812073125744;0.5334618792687426",
         f"{repr(abs(float(s0['volume_mm3'])) / reversed_sum)};"
         f"{repr(abs(float(s1['volume_mm3'])) / reversed_sum)}")
    emit("C198", "new_decomposition", "negvol step bbox centers x;y;z mm",
         "0.18553874773073176;-0.0008054489475225191;456.06798653671575",
         ";".join(repr((float(summary[f"step_bbox_{ax}min"])
                        + float(summary[f"step_bbox_{ax}max"])) / 2)
                  for ax in ("x", "y", "z")))

    def median12(vals):
        ordered = sorted(vals)
        return (ordered[5] + ordered[6]) / 2

    emit("C199", "new_decomposition", "median bad_wires;seam_edges;n_faces (12 parts)",
         "8;7;84",
         ";".join(f"{median12([int(r[k]) for r in status]):g}" for k in
                  ("brepcheck_bad_wires", "brepcheck_seam_edges", "n_faces")))
    seam10_faces = sum(int(r["n_faces"]) for r in seam10)
    rest = [r for r in status if int(r["brepcheck_seam_edges"]) < 10]
    rest_faces = sum(int(r["n_faces"]) for r in rest)
    emit("C200", "new_decomposition",
         "seam>=10 subset n_faces;bad+seam; rest n_faces;bad+seam",
         "257;173;1385;243",
         f"{seam10_faces};"
         f"{sum(int(r['brepcheck_bad_wires']) + int(r['brepcheck_seam_edges']) for r in seam10)};"
         f"{rest_faces};"
         f"{sum(int(r['brepcheck_bad_wires']) + int(r['brepcheck_seam_edges']) for r in rest)}")

    # C201-C202 dyn-254 gate against this recount's C001-C200
    raw254 = remote_csv(254)
    rows254 = parsed(raw254)
    emit("C201", "dyn254_composition",
         "dyn-254 checks = 200 rows (first 200 == recomputed C001-C200, all MATCH)",
         "200 rows; first200==recomputed:True; allMATCH:True",
         f"{len(rows254)} rows; first200==recomputed:{rows254 == rows};"
         f" allMATCH:{all(r[5] == 'MATCH' for r in rows254)}")
    emit("C202", "dyn254_composition", "dyn-254 checks sha256",
         REMOTE_CHAIN[254][2], digest(raw254))

    # C203-C210 new decompositions (not published in aggregate by dyn-254)
    emit("C203", "new_decomposition",
         "rel_volume_err sixth-max part:value; sixth-min part:value",
         "3586266398:0.0010057626338033263;5eac5773b3:0.0009517332644945394",
         f"{by_rel_desc[5]['part_id'][:10]}:{by_rel_desc[5]['rel_volume_err']};"
         f"{by_rel_asc[5]['part_id'][:10]}:{by_rel_asc[5]['rel_volume_err']}")
    mesh_desc = sorted(status, key=lambda r: float(r["mesh_volume_mm3"]), reverse=True)
    emit("C204", "new_decomposition", "mesh_volume_mm3 descending part:value (all 12)",
         "3586266398:207842.108991598;e4f41b6c48:166552.29655044086;"
         "b04ed01f8a:53060.91473284908;998e4b3944:52988.14072588497;"
         "2b7d5e73dd:25673.257894274833;9da604ebd4:16105.845528444386;"
         "c0315f35c8:8748.884984457925;c93c92f909:7007.301118883374;"
         "6a53ddc2d2:2258.3452434658666;5eac5773b3:1218.4874696500626;"
         "75756ce67e:2.260608121834364;04adbcb7d6:1.1405417971889984",
         ";".join(f"{r['part_id'][:10]}:{r['mesh_volume_mm3']}" for r in mesh_desc))
    bad_pat, seam_pat = defaultdict(int), defaultdict(int)
    for r in status:
        bad_pat[occt_pattern(r)] += int(r["brepcheck_bad_wires"])
        seam_pat[occt_pattern(r)] += int(r["brepcheck_seam_edges"])
    emit("C205", "new_decomposition",
         "bad wires by occt pattern InvPure;Mixed;SelfPure;total",
         "13;144;85;242",
         f"{bad_pat['InvPure']};{bad_pat['Mixed']};{bad_pat['SelfPure']};"
         f"{bad_pat['InvPure'] + bad_pat['Mixed'] + bad_pat['SelfPure']}")
    emit("C206", "new_decomposition",
         "seam edges by occt pattern InvPure;Mixed;SelfPure;total",
         "42;31;101;174",
         f"{seam_pat['InvPure']};{seam_pat['Mixed']};{seam_pat['SelfPure']};"
         f"{seam_pat['InvPure'] + seam_pat['Mixed'] + seam_pat['SelfPure']}")
    heavy30 = [r for r in status
               if int(r["brepcheck_bad_wires"]) + int(r["brepcheck_seam_edges"]) >= 30]
    emit("C207", "new_decomposition",
         "parts with bad+seam>=30 count;prefixes (file order)",
         "6;04adbcb7d6;3586266398;5eac5773b3;75756ce67e;998e4b3944;b04ed01f8a",
         f"{len(heavy30)};" + ";".join(r["part_id"][:10] for r in heavy30))
    emit("C208", "new_decomposition", "negvol mesh bbox centers x;y;z mm",
         "0.0249936580657959;-2.5391578674316406e-05;0.5995535651809405",
         ";".join(repr((float(summary[f"mesh_bbox_{ax}min"])
                        + float(summary[f"mesh_bbox_{ax}max"])) / 2)
                  for ax in ("x", "y", "z")))
    emit("C209", "new_decomposition",
         "negvol per-solid bbox centers solid-0 x;y;z|solid-1 x;y;z mm",
         "295.9227392055401;-0.0008054489475225191;456.06798653671575|"
         "-297.6275856695558;-0.008886222759264317;428.6892623941285",
         "|".join(";".join(repr((float(s[f"bbox_{ax}min"])
                                 + float(s[f"bbox_{ax}max"])) / 2)
                           for ax in ("x", "y", "z")) for s in (s0, s1)))
    rel_sorted = sorted(float(r["rel_volume_err"]) for r in status)
    emit("C210", "new_decomposition", "median rel_volume_err (12 parts)",
         "0.000978747949148933", repr((rel_sorted[5] + rel_sorted[6]) / 2))

    # C211-C212 dyn-256 gate against this recount's C001-C210
    raw256 = remote_csv(256)
    rows256 = parsed(raw256)
    emit("C211", "dyn256_composition",
         "dyn-256 checks = 210 rows (first 210 == recomputed C001-C210, all MATCH)",
         "210 rows; first210==recomputed:True; allMATCH:True",
         f"{len(rows256)} rows; first210==recomputed:{rows256 == rows};"
         f" allMATCH:{all(r[5] == 'MATCH' for r in rows256)}")
    emit("C212", "dyn256_composition", "dyn-256 checks sha256",
         REMOTE_CHAIN[256][2], digest(raw256))

    # C213-C220 new decompositions (not published in aggregate by dyn-256; dyn-260 claims)
    emit("C213", "new_decomposition",
         "rel_volume_err seventh-max part:value; seventh-min part:value",
         "5eac5773b3:0.0009517332644945394;3586266398:0.0010057626338033263",
         f"{by_rel_desc[6]['part_id'][:10]}:{by_rel_desc[6]['rel_volume_err']};"
         f"{by_rel_asc[6]['part_id'][:10]}:{by_rel_asc[6]['rel_volume_err']}")
    mesh_asc = sorted(status, key=lambda r: float(r["mesh_volume_mm3"]))
    emit("C214", "new_decomposition",
         "mesh_volume_mm3 ascending part:value (all 12)",
         "04adbcb7d6:1.1405417971889984;75756ce67e:2.260608121834364;"
         "5eac5773b3:1218.4874696500626;6a53ddc2d2:2258.3452434658666;"
         "c93c92f909:7007.301118883374;c0315f35c8:8748.884984457925;"
         "9da604ebd4:16105.845528444386;2b7d5e73dd:25673.257894274833;"
         "998e4b3944:52988.14072588497;b04ed01f8a:53060.91473284908;"
         "e4f41b6c48:166552.29655044086;3586266398:207842.108991598",
         ";".join(f"{r['part_id'][:10]}:{r['mesh_volume_mm3']}" for r in mesh_asc))
    vol_asc = sorted(status, key=lambda r: float(r["volume_mm3"]))
    emit("C215", "new_decomposition", "volume_mm3 ascending part:value (all 12)",
         "75756ce67e:-5.983192359184385;04adbcb7d6:1.1405553497629766;"
         "5eac5773b3:1217.3277945928269;6a53ddc2d2:2261.0685540307622;"
         "c93c92f909:7056.9080727763885;c0315f35c8:8748.79411051781;"
         "9da604ebd4:16054.452424130175;2b7d5e73dd:27615.702281916067;"
         "998e4b3944:52978.11293908403;b04ed01f8a:53051.07543579682;"
         "e4f41b6c48:166584.04923251254;3586266398:208051.14881855264",
         ";".join(f"{r['part_id'][:10]}:{r['volume_mm3']}" for r in vol_asc))
    badseam_asc = sorted(
        status,
        key=lambda r: int(r["brepcheck_bad_wires"]) + int(r["brepcheck_seam_edges"]))
    emit("C216", "new_decomposition", "bad+seam ascending part:value (all 12)",
         "6a53ddc2d2:7;c0315f35c8:9;e4f41b6c48:13;2b7d5e73dd:22;"
         "c93c92f909:27;9da604ebd4:28;5eac5773b3:30;998e4b3944:44;"
         "b04ed01f8a:44;75756ce67e:53;04adbcb7d6:69;3586266398:70",
         ";".join(f"{r['part_id'][:10]}:"
                  f"{int(r['brepcheck_bad_wires']) + int(r['brepcheck_seam_edges'])}"
                  for r in badseam_asc))

    def median12_float(vals):
        ordered = sorted(vals)
        return (ordered[5] + ordered[6]) / 2

    emit("C217", "new_decomposition",
         "median mesh_volume_mm3;volume_mm3;max_vertex_dist_mm (12 parts)",
         "12427.365256451156;12401.623267323994;4.8629515092679665e-06",
         ";".join(repr(median12_float([float(r[k]) for r in status]))
                  for k in ("mesh_volume_mm3", "volume_mm3",
                            "max_vertex_dist_mm")))
    bad_gt_seam = [r for r in status
                   if int(r["brepcheck_bad_wires"]) > int(r["brepcheck_seam_edges"])]
    seam_gt_bad = [r for r in status
                   if int(r["brepcheck_seam_edges"]) > int(r["brepcheck_bad_wires"])]
    emit("C218", "new_decomposition",
         "bad>seam count;prefixes (file order)|seam>bad count;prefixes (file order)",
         "5;04adbcb7d6;2b7d5e73dd;3586266398;75756ce67e;e4f41b6c48|"
         "7;5eac5773b3;6a53ddc2d2;998e4b3944;9da604ebd4;b04ed01f8a;"
         "c0315f35c8;c93c92f909",
         f"{len(bad_gt_seam)};" + ";".join(r["part_id"][:10] for r in bad_gt_seam)
         + "|" + f"{len(seam_gt_bad)};"
         + ";".join(r["part_id"][:10] for r in seam_gt_bad))
    emit("C219", "new_decomposition",
         "negvol per-solid bbox span diff solid-0 minus solid-1 x;y;z mm",
         "4.151847918960925;0.019281838886838765;54.75744830760766",
         ";".join(repr((float(s0[f"bbox_{ax}max"]) - float(s0[f"bbox_{ax}min"]))
                        - (float(s1[f"bbox_{ax}max"]) - float(s1[f"bbox_{ax}min"])))
                  for ax in ("x", "y", "z")))
    faces100 = [r for r in status if int(r["n_faces"]) >= 100]
    emit("C220", "new_decomposition",
         "parts with n_faces>=100 count;prefixes (file order)",
         "5;04adbcb7d6;2b7d5e73dd;3586266398;75756ce67e;e4f41b6c48",
         f"{len(faces100)};" + ";".join(r["part_id"][:10] for r in faces100))

    # C221-C222 dyn-260 gate against this recount's C001-C220
    raw260 = remote_csv(260)
    rows260 = parsed(raw260)
    emit("C221", "dyn260_composition",
         "dyn-260 checks = 220 rows (first 220 == recomputed C001-C220, all MATCH)",
         "220 rows; first220==recomputed:True; allMATCH:True",
         f"{len(rows260)} rows; first220==recomputed:{rows260 == rows};"
         f" allMATCH:{all(r[5] == 'MATCH' for r in rows260)}")
    emit("C222", "dyn260_composition", "dyn-260 checks sha256",
         REMOTE_CHAIN[260][2], digest(raw260))

    # C223-C230 new decompositions (not published in aggregate by dyn-260)
    emit("C223", "new_decomposition",
         "rel_volume_err eighth-max part:value; eighth-min part:value",
         "e4f41b6c48:0.00019064691829126187;6a53ddc2d2:0.0012058876173937911",
         f"{by_rel_desc[7]['part_id'][:10]}:{by_rel_desc[7]['rel_volume_err']};"
         f"{by_rel_asc[7]['part_id'][:10]}:{by_rel_asc[7]['rel_volume_err']}")
    maxvd_asc = sorted(status, key=lambda r: float(r["max_vertex_dist_mm"]))
    emit("C224", "new_decomposition",
         "max_vertex_dist_mm ascending part:value (all 12)",
         "5eac5773b3:4.205614991132071e-07;c93c92f909:5.019721049853337e-07;"
         "c0315f35c8:1.278523646047893e-06;9da604ebd4:1.3013231096178426e-06;"
         "2b7d5e73dd:1.9897159338528994e-06;998e4b3944:4.8629515092679665e-06;"
         "b04ed01f8a:4.8629515092679665e-06;e4f41b6c48:6.527409924604009e-06;"
         "3586266398:7.998689431851242e-06;6a53ddc2d2:3.70729084281186e-05;"
         "04adbcb7d6:0.000428871260790988;75756ce67e:0.9731502144079843",
         ";".join(f"{r['part_id'][:10]}:{r['max_vertex_dist_mm']}"
                  for r in maxvd_asc))
    faces_asc = sorted(status, key=lambda r: int(r["n_faces"]))
    emit("C225", "new_decomposition", "n_faces ascending part:value (all 12)",
         "6a53ddc2d2:18;9da604ebd4:26;c93c92f909:36;998e4b3944:59;"
         "b04ed01f8a:59;5eac5773b3:77;c0315f35c8:91;e4f41b6c48:107;"
         "2b7d5e73dd:151;3586266398:309;75756ce67e:335;04adbcb7d6:374",
         ";".join(f"{r['part_id'][:10]}:{r['n_faces']}" for r in faces_asc))
    mesh_minus_vol = sorted(
        status,
        key=lambda r: float(r["mesh_volume_mm3"]) - float(r["volume_mm3"]))
    emit("C226", "new_decomposition",
         "mesh_volume_mm3 minus volume_mm3 ascending part:value (all 12)",
         "2b7d5e73dd:-1942.4443876412333;3586266398:-209.03982695462764;"
         "c93c92f909:-49.60695389301418;e4f41b6c48:-31.752682071673917;"
         "6a53ddc2d2:-2.7233105648956553;04adbcb7d6:-1.3552573978170557e-05;"
         "c0315f35c8:0.09087394011476135;5eac5773b3:1.159675057235745;"
         "75756ce67e:8.243800481018749;b04ed01f8a:9.839297052261827;"
         "998e4b3944:10.027786800943431;9da604ebd4:51.39310431421109",
         ";".join(f"{r['part_id'][:10]}:"
                  f"{float(r['mesh_volume_mm3']) - float(r['volume_mm3'])!r}"
                  for r in mesh_minus_vol))
    emit("C227", "new_decomposition",
         "mean rel_volume_err;mean max_vertex_dist_mm (12 parts)",
         "0.31136662937545223;0.08113715855632267",
         ";".join(repr(sum(float(r[k]) for r in status) / len(status))
                  for k in ("rel_volume_err", "max_vertex_dist_mm")))
    vol_neg = [r for r in status if float(r["volume_mm3"]) < 0]
    vol_pos = [r for r in status if float(r["volume_mm3"]) > 0]
    mesh_neg = [r for r in status if float(r["mesh_volume_mm3"]) < 0]
    emit("C228", "new_decomposition",
         "volume_mm3 negative count;prefix|positive count|mesh negative count",
         "1;75756ce67e|11|0",
         f"{len(vol_neg)};" + ";".join(r["part_id"][:10] for r in vol_neg)
         + f"|{len(vol_pos)}|{len(mesh_neg)}")
    faces_lt50 = [r for r in status if int(r["n_faces"]) < 50]
    emit("C229", "new_decomposition",
         "parts with n_faces<50 count;prefixes (file order)|their n_faces sum",
         "3;6a53ddc2d2;9da604ebd4;c93c92f909|80",
         f"{len(faces_lt50)};" + ";".join(r["part_id"][:10] for r in faces_lt50)
         + "|" + str(sum(int(r["n_faces"]) for r in faces_lt50)))
    emit("C230", "new_decomposition",
         "negvol per-solid bbox center diff solid-0 minus solid-1 x;y;z mm",
         "593.5503248750958;0.008080773811741798;27.37872414258726",
         ";".join(repr((float(s0[f"bbox_{ax}max"]) + float(s0[f"bbox_{ax}min"])) / 2
                        - (float(s1[f"bbox_{ax}max"]) + float(s1[f"bbox_{ax}min"])) / 2)
                  for ax in ("x", "y", "z")))

    with OUT.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["check_id", "category", "description",
                         "expected", "observed", "result"])
        writer.writerows(rows)
    bad = [c for c in rows if c[5] != "MATCH"]
    print(f"dyn-260 recount: {len(status)} parts, {total_bad} bad wires, "
          f"{total_seam} seam edges, {len(rows)} checks, {len(bad)} mismatches")
    for c in bad:
        print("MISMATCH", c)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
