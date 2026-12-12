#!/usr/bin/env python3
"""Independent recount of dyn-463 (which recounted dyn-453).

Observed values are recomputed row by row from the committed sources:
dyn-131 phase-2a status / negative-volume CSVs, crossed against
dyn-125 dev parts and dyn-52 topology refusals. The dyn-463 checks
CSV (local if present, else ``git show`` from its branch, ``main``,
or its pinned commit) supplies only the expected column under audit
plus the composition/sha gates; no dyn-463 aggregate is an input to
any observed value. The dyn-453 checks CSV is read read-only for the
C311/C312 composition gate inherited by dyn-463, the dyn-435 checks
CSV for the C303/C304 gate, the dyn-413 checks CSV for the C295/C296
gate, the dyn-396 checks CSV for C287/C288, the dyn-378 checks CSV
for C279/C280, the dyn-368 checks CSV for C271/C272, the dyn-357
checks CSV for C263/C264, the dyn-343 checks CSV for C255/C256, and
predecessor checks CSVs in the dyn-195..dyn-332 chain are read
read-only for their gates.
C319/C320 add the dyn-463 composition/sha gate and C321-C326 new
decompositions not published by dyn-463.

Run::

    python scripts/triage/audit_dyn480_dyn463_recount.py

Writes ``docs/evidence/data/dyn-480-dyn463-recount-checks.csv`` and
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
ORACLE413_PATH = "docs/evidence/data/dyn-413-dyn396-recount-checks.csv"
ORACLE413_REFS = ("origin/fleet/dyn-413-dyn396-recount",
                  "fleet/dyn-413-dyn396-recount",
                  "origin/t3/dyn-413-dyn396-recount",
                  "t3/dyn-413-dyn396-recount", "origin/main", "main",
                  "49a4d49894429237f98be0bd529bb571d3c7c1fe")
ORACLE435_PATH = "docs/evidence/data/dyn-435-dyn413-recount-checks.csv"
ORACLE435_REFS = ("origin/fleet/dyn-435-dyn413-recount",
                  "fleet/dyn-435-dyn413-recount",
                  "origin/t3/dyn-435-dyn413-recount",
                  "t3/dyn-435-dyn413-recount", "origin/main", "main",
                  "0b0a6a08ff4a43a79695b94462615fa0667afc2c")
ORACLE396_PATH = "docs/evidence/data/dyn-396-dyn378-recount-checks.csv"
ORACLE396_REFS = ("origin/fleet/dyn-396-dyn378-recount",
                  "fleet/dyn-396-dyn378-recount",
                  "origin/t3/dyn-396-dyn378-recount",
                  "t3/dyn-396-dyn378-recount", "origin/main", "main",
                  "c609a282c3a0dac2733aaeb766d2285742a8b4ae")
ORACLE378_PATH = "docs/evidence/data/dyn-378-dyn368-recount-checks.csv"
ORACLE378_REFS = ("origin/fleet/dyn-378-dyn368-recount",
                  "fleet/dyn-378-dyn368-recount",
                  "origin/t3/dyn-378-dyn368-recount",
                  "t3/dyn-378-dyn368-recount", "origin/main", "main",
                  "92bce2d2507f58d724ce1b36338cf0563cb1c32d")
ORACLE368_PATH = "docs/evidence/data/dyn-368-dyn357-recount-checks.csv"
ORACLE368_REFS = ("origin/fleet/dyn-368-dyn357-recount",
                  "fleet/dyn-368-dyn357-recount",
                  "origin/t3/dyn-368-dyn357-recount",
                  "t3/dyn-368-dyn357-recount", "origin/main", "main",
                  "424d9bb5bc665d8a59664292d59f9b22c04fd1c3")
ORACLE357_PATH = "docs/evidence/data/dyn-357-dyn343-recount-checks.csv"
ORACLE357_REFS = ("origin/fleet/dyn-357-dyn343-recount",
                  "fleet/dyn-357-dyn343-recount",
                  "origin/t3/dyn-357-dyn343-recount",
                  "t3/dyn-357-dyn343-recount", "origin/main", "main",
                  "2a1cfa91aa8b06cf3c0e1855c4fb488b6c5f5b29")
ORACLE343_PATH = "docs/evidence/data/dyn-343-dyn332-recount-checks.csv"
ORACLE343_REFS = ("origin/fleet/dyn-343-dyn332-recount",
                  "fleet/dyn-343-dyn332-recount",
                  "origin/t3/dyn-343-dyn332-recount",
                  "t3/dyn-343-dyn332-recount", "origin/main", "main",
                  "6ecfe015b7d1384a1a49d43032f78b1defa56a0c")
ORACLE332_PATH = "docs/evidence/data/dyn-332-dyn267-recount-checks.csv"
ORACLE332_REFS = ("origin/fleet/dyn-332-dyn267-recount",
                  "fleet/dyn-332-dyn267-recount",
                  "origin/t3/dyn-332-dyn267-recount",
                  "t3/dyn-332-dyn267-recount", "origin/main", "main",
                  "52043a4eae2b09fe330b7bc1b0c0aa194cd79e9e")
D267_PATH = "docs/evidence/data/dyn-267-dyn263-recount-checks.csv"
D267_REFS = ("origin/fleet/dyn-267-dyn263-recount",
             "fleet/dyn-267-dyn263-recount",
             "origin/t3/dyn-267-dyn263-recount",
             "t3/dyn-267-dyn263-recount", "origin/main", "main",
             "88eae8e1e37addbae065f3c53bcb9ffbe5b342e2")
PREV_PATH = "docs/evidence/data/dyn-263-dyn260-recount-checks.csv"
PREV_REFS = ("origin/fleet/dyn-263-dyn260-recount",
             "fleet/dyn-263-dyn260-recount",
             "origin/t3/dyn-263-dyn260-recount",
             "t3/dyn-263-dyn260-recount", "origin/main", "main",
             "69a103f55a269601d20c6a64e2553a18c5baebcb")
ORACLE453_PATH = "docs/evidence/data/dyn-453-dyn435-recount-checks.csv"
ORACLE453_REFS = ("origin/fleet/dyn-453-dyn435-recount",
                  "fleet/dyn-453-dyn435-recount",
                  "origin/t3/dyn-453-dyn435-recount",
                  "t3/dyn-453-dyn435-recount", "origin/main", "main",
                  "d674c96dac5c9d54a8008e3703ca2fcbd0a332a2")
ORACLE463_PATH = "docs/evidence/data/dyn-463-dyn453-recount-checks.csv"
ORACLE463_REFS = ("origin/fleet/dyn-463-dyn453-recount",
                  "fleet/dyn-463-dyn453-recount",
                  "origin/t3/dyn-463-dyn453-recount",
                  "t3/dyn-463-dyn453-recount", "origin/main", "main",
                  "0ddcca8873f9b6bc90705dbb2434d374537f2881")
ORACLE463_SHA = "4e82469f9425cb4242103277b24380068fdd4762a75d92d7b08e1fbb8f14bf77"
OUT = DATA / "dyn-480-dyn463-recount-checks.csv"
INV = "BRepCheck_InvalidWire"
SLF = "BRepCheck_SelfIntersectingWire"
NEG_PREFIX = "75756ce67e"


def read_csv(path):
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def rows_of(raw):
    return list(csv.reader(io.StringIO(raw.decode("utf-8"))))[1:]


def resolve(repo_path, refs):
    local = ROOT / repo_path
    if local.exists():
        return local.read_bytes()
    for ref in refs:
        got = subprocess.run(["git", "show", f"{ref}:{repo_path}"], cwd=ROOT,
                             capture_output=True, check=False)
        if got.returncode == 0 and got.stdout:
            return got.stdout
    raise SystemExit(f"not found locally or on {refs}")


def prefix_rows(ticket):
    matches = sorted(DATA.glob(f"dyn-{ticket}-*-checks.csv"))
    if not matches:
        raise SystemExit(f"dyn-{ticket} checks CSV missing in tree")
    return matches[0]


def main():
    status = read_csv(STATUS)
    measure = read_csv(MEASURE)
    dev_all = read_csv(DEV125)
    ref_all = read_csv(REFUSALS52)
    oracle396_raw = resolve(ORACLE396_PATH, ORACLE396_REFS)
    oracle413_raw = resolve(ORACLE413_PATH, ORACLE413_REFS)
    oracle435_raw = resolve(ORACLE435_PATH, ORACLE435_REFS)
    oracle453_raw = resolve(ORACLE453_PATH, ORACLE453_REFS)
    oracle463_raw = resolve(ORACLE463_PATH, ORACLE463_REFS)
    oracle = {r[0]: r for r in rows_of(oracle463_raw)}
    oracle378_raw = resolve(ORACLE378_PATH, ORACLE378_REFS)
    oracle368_raw = resolve(ORACLE368_PATH, ORACLE368_REFS)
    oracle357_raw = resolve(ORACLE357_PATH, ORACLE357_REFS)
    by_id = {r["part_id"]: r for r in status}
    dev = {r["sha256"]: r for r in dev_all}
    ref52 = {r["sha256"]: r for r in ref_all}
    neg_id = next(p for p in by_id if p.startswith(NEG_PREFIX))
    out_rows = []
    obs = {}

    def emit(cid):
        exp = oracle[cid]
        row = [cid, exp[1], exp[2], exp[3], str(obs[cid]),
               "MATCH" if exp[3] == str(obs[cid]) else "MISMATCH"]
        out_rows.append(row)

    def emit_extra(cid, category, description, expected, observed):
        exp, got = str(expected), str(observed)
        out_rows.append([cid, category, description, exp, got,
                         "MATCH" if exp == got else "MISMATCH"])

    # C001-C004 hashes of the four primary sources
    for cid, path in zip(("C001", "C002", "C003", "C004"),
                         (STATUS, MEASURE, DEV125, REFUSALS52)):
        obs[cid] = sha(path.read_bytes())
        emit(cid)

    short = [r["primary_cause"].removeprefix("BRepCheck_") for r in status]
    tokens = [set(r["occt_statuses"].split(";")) for r in status]
    obs.update({
        "C005": len(status), "C006": len(by_id),
        "C007": sum(r["status"] == "validation_failed" for r in status),
        "C008": sum(r["status"] == "exact_ok" for r in status),
        "C009": sum(p == "InvalidWire" for p in short),
        "C010": sum(p == "SelfIntersectingWire" for p in short),
        "C011": ";".join(sorted({r["primary_cause"] for r in status})),
        "C012": sum(r["brepcheck_source"] == "wire-census" for r in status),
        "C013": sum("BRepCheck_CheckFail" in r["primary_cause"] + r["occt_statuses"]
                    for r in status),
        "C014": sum(r["primary_cause"] == r["occt_statuses"].split(";")[0]
                    for r in status),
        "C015": sum(t == {SLF} for t in tokens),
        "C016": sum(t == {INV} for t in tokens),
        "C017": sum(t == {INV, SLF} for t in tokens),
        "C018": sum(r["rule1_ok"] == "True" for r in status),
        "C019": sum(r["rule2_ok"] == "False" for r in status),
        "C020": sum(r["rule3_ok"] == "True" for r in status),
        "C021": sum(r["rule3_ok"] == "False" for r in status),
        "C022": ";".join(r["part_id"][:10] for r in status
                         if r["rule3_ok"] == "False"),
        "C025": sum(int(r["brepcheck_bad_wires"]) > 0 for r in status),
        "C026": sum(int(r["n_solids"]) for r in status),
    })
    total_bad = sum(int(r["brepcheck_bad_wires"]) for r in status)
    total_seam = sum(int(r["brepcheck_seam_edges"]) for r in status)
    obs["C023"], obs["C024"] = total_bad, total_seam
    for cid in [f"C{i:03d}" for i in range(5, 27)]:
        emit(cid)

    def rep(prefix):
        r = next(x for x in status if x["part_id"].startswith(prefix))
        return ";".join((r["brepcheck_bad_wires"], r["brepcheck_seam_edges"],
                         r["n_solids"], r["rule3_ok"]))

    obs["C027"], obs["C028"] = rep("04adbcb7d6"), rep(NEG_PREFIX)
    emit("C027")
    emit("C028")

    def refusal_rebuilt(r):
        return (f"rule2: solids={r['n_solids']} valid=False free_edges=0 "
                f"volume={r['volume_mm3']} "
                f"statuses={r['occt_statuses'].split(';')} "
                f"brepcheck=wire-census:bad_wires={r['brepcheck_bad_wires']},"
                f"seam_edges={r['brepcheck_seam_edges']}")

    obs["C029"] = sum(refusal_rebuilt(r) == r["refusal"] for r in status)
    obs["C030"] = sum(math.isclose(
        abs(float(r["volume_mm3"]) - float(r["mesh_volume_mm3"]))
        / float(r["mesh_volume_mm3"]), float(r["rel_volume_err"]),
        rel_tol=1e-12, abs_tol=1e-18) for r in status)
    emit("C029")
    emit("C030")

    group = [r for r in dev_all if r["primary_cause"] == "BRepCheck_CheckFail"]
    flag = {"1": "True", "0": "False", "True": "True", "False": "False"}
    obs.update({
        "C031": len(group), "C032": set(by_id) == {r["sha256"] for r in group},
        "C033": sum(r["occt_statuses"] == "BRepCheck_CheckFail" for r in group),
        "C034": sum((flag[dev[p]["rule1_ok"]], flag[dev[p]["rule2_ok"]],
                     flag[dev[p]["rule3_ok"]])
                    == (r["rule1_ok"], r["rule2_ok"], r["rule3_ok"])
                    for p, r in by_id.items()),
        "C035": sum(all(dev[p][k] == r[k] for k in
                        ("n_solids", "n_faces", "mesh_volume_mm3",
                         "max_vertex_dist_mm")) for p, r in by_id.items()),
        "C036": sum(dev[p]["volume_mm3"] == r["volume_mm3"]
                    for p, r in by_id.items()),
        "C037": sum(dev[p]["rel_volume_err"] == r["rel_volume_err"]
                    for p, r in by_id.items()),
        "C038": ";".join(r["part_id"][:10] for p, r in by_id.items()
                         if dev[p]["volume_mm3"] != r["volume_mm3"]),
        "C039": sum(dev[p]["local_path"].startswith("corpus/")
                    for p in by_id),
        "C040": sum("heldout" in dev[p]["local_path"].lower()
                    for p in by_id),
    })
    for cid in [f"C{i:03d}" for i in range(31, 41)]:
        emit(cid)

    summary = {r["metric"]: r["value"] for r in measure
               if r["scope"] == "summary"}
    per_solid = {}
    for r in measure:
        if r["scope"] != "summary":
            per_solid.setdefault(r["scope"], {})[r["metric"]] = r["value"]
    s0, s1 = per_solid.get("solid-0", {}), per_solid.get("solid-1", {})
    obs.update({
        "C041": len(measure), "C042": len({r["part_id"] for r in measure}),
        "C043": measure[0]["part_id"] if measure else "",
        "C044": sum(r["scope"] == "summary" for r in measure),
        "C045": sum(r["scope"] == "solid-0" for r in measure),
        "C046": sum(r["scope"] == "solid-1" for r in measure),
        "C047": sum(n - 1 for n in Counter((r["scope"], r["metric"])
                                           for r in measure).values() if n > 1),
    })
    for cid in [f"C{i:03d}" for i in range(41, 48)]:
        emit(cid)
    for cid, metric in zip([f"C{i:03d}" for i in range(48, 64)],
                           ("step_sha256", "step_bytes", "n_solids", "n_shells",
                            "n_faces_step", "n_faces_occt", "is_valid",
                            "total_volume_mm3", "solid_volume_sum_mm3",
                            "reversed_solid_volume_sum_mm3",
                            "total_minus_solid_sum_mm3",
                            "per_solid_negative_count", "has_voids",
                            "shared_faces", "faces_extent_gt_10mm",
                            "mesh_volume_mm3")):
        obs[cid] = summary.get(metric, "")
        emit(cid)
    solid_sum = float(s0["volume_mm3"]) + float(s1["volume_mm3"])
    obs.update({
        "C064": s0.get("volume_mm3", ""), "C065": s1.get("volume_mm3", ""),
        "C066": repr(-float(s0.get("volume_mm3", "nan"))),
        "C067": repr(-float(s1.get("volume_mm3", "nan"))),
        "C068": repr(solid_sum),
        "C069": repr(float(s0["reversed_volume_mm3"])
                     + float(s1["reversed_volume_mm3"])),
        "C070": repr(float(summary["total_volume_mm3"]) - solid_sum),
        "C071": sum(float(s["volume_mm3"]) < 0 for s in (s0, s1)),
        "C072": f"{s0.get('shell_orientation', '')};{s1.get('shell_orientation', '')}",
        "C073": f"{s0.get('solid_orientation', '')};{s1.get('solid_orientation', '')}",
        "C074": int(s0["n_shells"]) + int(s1["n_shells"]),
        "C075": int(s0["n_faces"]) + int(s1["n_faces"]),
        "C076": int(s0["faces_extent_gt_10mm"]) + int(s1["faces_extent_gt_10mm"]),
        "C077": f"{s0.get('is_valid', '')};{s1.get('is_valid', '')}",
        "C078": by_id[neg_id]["volume_mm3"],
        "C079": by_id[neg_id]["mesh_volume_mm3"],
        "C080": by_id[neg_id]["n_solids"], "C081": by_id[neg_id]["n_faces"],
    })
    for cid in [f"C{i:03d}" for i in range(64, 82)]:
        emit(cid)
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
    obs["C082"], obs["C083"] = exact_axes, within_all
    emit("C082")
    emit("C083")
    for cid, metric in zip([f"C{i:03d}" for i in range(84, 90)],
                           ("mesh_bbox_xmin", "mesh_bbox_xmax", "step_bbox_xmin",
                            "step_bbox_xmax", "step_bbox_zmin", "step_bbox_zmax")):
        obs[cid] = summary.get(metric, "")
        emit(cid)

    family = [r for r in group
              if (r["rule1_ok"], r["rule2_ok"], r["rule3_ok"]) == ("1", "0", "1")]
    family_ids = {r["sha256"] for r in family}
    join_ids = [p for p in by_id
                if ref52.get(p, {}).get("sub_mechanism") == "occt-checkfail"]
    pid04 = next(p for p in by_id if p.startswith("04adbcb7d6"))
    pid358 = next(p for p in by_id if p.startswith("3586266398"))
    join_bad = sum(int(by_id[p]["brepcheck_bad_wires"]) for p in join_ids)
    join_seam = sum(int(by_id[p]["brepcheck_seam_edges"]) for p in join_ids)
    join52_bad = sum(int(ref52[p]["deep_bad_wires"]) for p in join_ids)
    join52_seam = sum(int(ref52[p]["deep_seam_edges"]) for p in join_ids)
    obs.update({
        "C090": len(family), "C091": family_ids == set(by_id) - {neg_id},
        "C092": family_ids <= set(by_id), "C093": len(join_ids),
        "C094": join52_bad, "C095": join52_seam,
        "C096": sum(int(ref52[p]["deep_bad_shells"]) for p in join_ids),
        "C097": set(join_ids) <= family_ids <= set(by_id),
        "C098": ";".join(p[:10] for p in by_id if p in family_ids - set(join_ids)),
        "C099": ref52[pid04]["sub_mechanism"],
        "C100": ref52[neg_id]["sub_mechanism"],
        "C101": len(join_ids),
        "C102": ";".join(r["part_id"][:10] for r in status
                         if r["part_id"] not in set(join_ids)),
        "C103": join_bad, "C104": join_seam,
        "C105": join_bad + int(by_id[pid04]["brepcheck_bad_wires"])
        + int(by_id[neg_id]["brepcheck_bad_wires"]),
        "C106": join_seam + int(by_id[pid04]["brepcheck_seam_edges"])
        + int(by_id[neg_id]["brepcheck_seam_edges"]),
        "C107": sum(by_id[p]["brepcheck_bad_wires"] == ref52[p]["deep_bad_wires"]
                    for p in join_ids),
        "C108": sum(by_id[p]["brepcheck_seam_edges"] == ref52[p]["deep_seam_edges"]
                    for p in join_ids),
        "C109": ";".join(p[:10] for p in join_ids
                         if by_id[p]["brepcheck_bad_wires"]
                         != ref52[p]["deep_bad_wires"]),
        "C110": f"{by_id[pid358]['brepcheck_bad_wires']};{ref52[pid358]['deep_bad_wires']}",
        "C111": join_bad - join52_bad,
    })
    for cid in [f"C{i:03d}" for i in range(90, 112)]:
        emit(cid)

    raw195 = prefix_rows(195).read_bytes()
    rows195 = rows_of(raw195)
    obs["C112"] = len(rows195)
    obs["C113"] = sum(r[3] == r[4] and r[5] == "MATCH" for r in rows195)
    obs["C114"] = sha(raw195)
    for cid in ("C112", "C113", "C114"):
        emit(cid)
    lines = {t: prefix_rows(t).read_bytes().splitlines()
             for t in (206, 213, 220, 225)}
    rows213 = rows_of(prefix_rows(213).read_bytes())
    obs["C115"] = (f"{len(rows213)} rows; first111==dyn206:"
                   f"{lines[213][1:112] == lines[206][1:112]}; "
                   f"tail3==provenance:{rows213[-3:] == out_rows[111:114]}")
    emit("C115")
    rows220 = rows_of(prefix_rows(220).read_bytes())
    obs["C116"] = (f"{len(rows220)} rows; first114==dyn213:"
                   f"{lines[220][1:115] == lines[213][1:115]}; "
                   f"allMATCH:{all(r[5] == 'MATCH' for r in rows220)}")
    emit("C116")

    for i, cid in enumerate([f"C{j:03d}" for j in range(117, 129)]):
        r = status[i]
        obs[cid] = ";".join((r["primary_cause"].removeprefix("BRepCheck_"),
                             r["brepcheck_bad_wires"], r["brepcheck_seam_edges"],
                             r["n_solids"], r["rule3_ok"]))
        emit(cid)

    # Composition gates C129+ : predecessor CSV vs lines / recomputed rows.
    def comp_gate(cid, sha_cid, ticket, n_rows, label):
        matches = sorted(DATA.glob(f"dyn-{ticket}-*-checks.csv"))
        if matches:
            raw = matches[0].read_bytes()
        elif ticket == 260:
            raw = resolve(
                "docs/evidence/data/dyn-260-dyn256-recount-checks.csv",
                ("origin/fleet/dyn-260-dyn256-recount",
                 "fleet/dyn-260-dyn256-recount",
                 "origin/t3/dyn-260-dyn256-recount",
                 "t3/dyn-260-dyn256-recount", "origin/main", "main"))
        else:
            raise SystemExit(f"dyn-{ticket} checks CSV missing")
        obs[cid] = (f"{n_rows} rows; first{n_rows}=={label}:"
                    f"{rows_of(raw) == out_rows}; "
                    f"allMATCH:{all(r[5] == 'MATCH' for r in rows_of(raw))}")
        emit(cid)
        obs[sha_cid] = sha(raw)
        emit(sha_cid)
        return raw

    raw231 = prefix_rows(231).read_bytes()
    rows231 = rows_of(raw231)
    obs["C129"] = (f"{len(rows231)} rows; first128==dyn225:"
                   f"{raw231.splitlines()[1:129] == lines[225][1:129]}; "
                   f"allMATCH:{all(r[5] == 'MATCH' for r in rows231)}")
    emit("C129")
    obs["C130"] = sha(raw231)
    emit("C130")
    for cid, prefix in zip([f"C{i:03d}" for i in range(131, 141)],
                           ("2b7d5e73dd", "3586266398", "5eac5773b3", "6a53ddc2d2",
                            "998e4b3944", "9da604ebd4", "b04ed01f8a", "c0315f35c8",
                            "c93c92f909", "e4f41b6c48")):
        pid = next(p for p in by_id if p.startswith(prefix))
        obs[cid] = f"{ref52[pid]['deep_bad_wires']};{ref52[pid]['deep_seam_edges']}"
        emit(cid)

    def decomp(cid):
        emit(cid)

    def blk(cid, value):
        obs[cid] = value
        decomp(cid)

    bad_prim, seam_prim = defaultdict(int), defaultdict(int)
    bad_sol, seam_sol, faces_sol, sum_sol = (defaultdict(int) for _ in range(4))
    faces_prim, sum_prim, bad_pat, seam_pat, pat_fg = (defaultdict(int)
                                                       for _ in range(5))

    def pattern(r):
        toks = tuple(t.removeprefix("BRepCheck_")
                     for t in r["occt_statuses"].split(";"))
        if toks == ("InvalidWire",):
            return "InvPure"
        if toks == ("SelfIntersectingWire",):
            return "SelfPure"
        return "Mixed"

    for r in status:
        b, s = int(r["brepcheck_bad_wires"]), int(r["brepcheck_seam_edges"])
        bad_prim[r["primary_cause"]] += b
        seam_prim[r["primary_cause"]] += s
        bad_sol[r["n_solids"]] += b
        seam_sol[r["n_solids"]] += s
        faces_sol[r["n_solids"]] += int(r["n_faces"])
        sum_sol[r["n_solids"]] += b + s
        faces_prim[r["primary_cause"]] += int(r["n_faces"])
        sum_prim[r["primary_cause"]] += b + s
        bad_pat[pattern(r)] += b
        seam_pat[pattern(r)] += s
        pat_fg[pattern(r)] += b + s
    rel_desc = sorted(status, key=lambda r: float(r["rel_volume_err"]),
                      reverse=True)
    rel_asc = sorted(status, key=lambda r: float(r["rel_volume_err"]))

    def rel_at(k):
        return (f"{rel_desc[k]['part_id'][:10]}:{rel_desc[k]['rel_volume_err']};"
                f"{rel_asc[k]['part_id'][:10]}:{rel_asc[k]['rel_volume_err']}")

    def full_list(cid, key, fmt):
        ordered = sorted(status, key=key, reverse=True)
        blk(cid, ";".join(fmt(r) for r in ordered))

    def median(vals):
        ordered = sorted(vals)
        return (ordered[5] + ordered[6]) / 2

    def subset(cid, pred):
        sel = [r for r in status if pred(r)]
        blk(cid, f"{len(sel)};" + ";".join(r["part_id"][:10] for r in sel))

    def spans(scope_map, prefix):
        return ";".join(repr(float(scope_map[f"{prefix}{ax}max"])
                             - float(scope_map[f"{prefix}{ax}min"]))
                        for ax in ("x", "y", "z"))

    def centers(scope_map, prefix):
        return ";".join(repr((float(scope_map[f"{prefix}{ax}min"])
                              + float(scope_map[f"{prefix}{ax}max"])) / 2)
                        for ax in ("x", "y", "z"))

    comp_gate("C141", "C142", 235, 140, "recomputed")
    blk("C143", f"{bad_prim[INV]};{bad_prim[SLF]};{bad_prim[INV] + bad_prim[SLF]}")
    blk("C144", f"{seam_prim[INV]};{seam_prim[SLF]};{seam_prim[INV] + seam_prim[SLF]}")
    blk("C145", f"{bad_sol['1']};{bad_sol['2']};{seam_sol['1']};{seam_sol['2']}")
    blk("C146", f"{faces_sol['1'] + faces_sol['2']};{faces_sol['1']};{faces_sol['2']}")
    blk("C147", ";".join(r["part_id"][:10] for r in status
                         if int(r["brepcheck_seam_edges"]) == 0))
    js = sorted(join_ids, key=lambda p: p[:10])
    blk("C148", ";".join(str(int(by_id[p]["brepcheck_bad_wires"])
                            - int(ref52[p]["deep_bad_wires"])) for p in js)
        + "|" + ";".join(str(int(by_id[p]["brepcheck_seam_edges"])
                             - int(ref52[p]["deep_seam_edges"])) for p in js))
    blk("C149", ";".join(nonexact))
    blk("C150", f"{by_id[pid04]['volume_mm3']};{dev[pid04]['volume_mm3']}")
    comp_gate("C151", "C152", 239, 150, "recomputed")
    blk("C153", f"{faces_prim[INV]};{faces_prim[SLF]};{faces_prim[INV] + faces_prim[SLF]}")
    blk("C154", f"{sum_prim[INV]};{sum_prim[SLF]};{sum_prim[INV] + sum_prim[SLF]}")
    max_bad = max(int(r["brepcheck_bad_wires"]) for r in status)
    max_seam = max(int(r["brepcheck_seam_edges"]) for r in status)
    blk("C155", ";".join(f"{r['part_id'][:10]}:{r['brepcheck_bad_wires']}"
                         for r in status if int(r["brepcheck_bad_wires"]) == max_bad)
        + ";" + ",".join(f"{r['part_id'][:10]}:{r['brepcheck_seam_edges']}"
                         for r in status if int(r["brepcheck_seam_edges"]) == max_seam))
    subset("C156", lambda r: int(r["brepcheck_bad_wires"]) >= 10)
    subset("C157", lambda r: int(r["brepcheck_seam_edges"]) >= 20)
    blk("C158", f"{rel_desc[0]['part_id'][:10]}:{rel_desc[0]['rel_volume_err']};"
                f"{rel_desc[-1]['part_id'][:10]}:{rel_desc[-1]['rel_volume_err']}")
    blk("C159", f"{repr(float(s0['volume_mm3']) - float(s1['volume_mm3']))};"
                f"{int(s0['n_faces']) - int(s1['n_faces'])};"
                f"{int(s0['faces_extent_gt_10mm']) - int(s1['faces_extent_gt_10mm'])}")
    tok_counts = Counter(t for r in status for t in r["occt_statuses"].split(";"))
    blk("C160", f"{tok_counts[INV]};{tok_counts[SLF]}")
    comp_gate("C161", "C162", 241, 160, "recomputed")
    blk("C163", f"{sum_sol['1']};{sum_sol['2']};{sum_sol['1'] + sum_sol['2']}")
    fmax = max(status, key=lambda r: int(r["n_faces"]))
    fmin = min(status, key=lambda r: int(r["n_faces"]))
    blk("C164", f"{fmax['part_id'][:10]}:{fmax['n_faces']};"
                f"{fmin['part_id'][:10]}:{fmin['n_faces']}")
    subset("C165", lambda r: int(r["brepcheck_bad_wires"])
           + int(r["brepcheck_seam_edges"]) >= 20)
    blk("C166", f"{join52_bad + join52_seam};{join_bad + join_seam}")
    mesh_vol, total_vol = float(summary["mesh_volume_mm3"]), float(summary["total_volume_mm3"])
    blk("C167", f"{repr(mesh_vol - total_vol)};{repr(abs(total_vol) / mesh_vol)}")
    cross = Counter()
    for r in status:
        cross[(r["primary_cause"], pattern(r))] += 1
    blk("C168", f"{cross[(INV, 'InvPure')]};{cross[(INV, 'Mixed')]};"
                f"{cross[(SLF, 'SelfPure')]}")
    full_list("C169", lambda r: int(r["brepcheck_bad_wires"]),
              lambda r: f"{r['part_id'][:10]}:{r['brepcheck_bad_wires']}")
    blk("C170", rel_at(1))
    comp_gate("C171", "C172", 244, 170, "recomputed")
    full_list("C173", lambda r: int(r["brepcheck_seam_edges"]),
              lambda r: f"{r['part_id'][:10]}:{r['brepcheck_seam_edges']}")
    full_list("C174", lambda r: int(r["brepcheck_bad_wires"])
              + int(r["brepcheck_seam_edges"]),
              lambda r: f"{r['part_id'][:10]}:"
                        f"{int(r['brepcheck_bad_wires']) + int(r['brepcheck_seam_edges'])}")
    dmax = max(status, key=lambda r: float(r["max_vertex_dist_mm"]))
    dmin = min(status, key=lambda r: float(r["max_vertex_dist_mm"]))
    blk("C175", f"{dmax['part_id'][:10]}:{dmax['max_vertex_dist_mm']};"
                f"{dmin['part_id'][:10]}:{dmin['max_vertex_dist_mm']}")
    subset("C176", lambda r: int(r["brepcheck_bad_wires"])
           + int(r["brepcheck_seam_edges"]) < 10)
    blk("C177", repr(float(s1["volume_mm3"]) / float(s0["volume_mm3"])))
    blk("C178", spans(summary, "step_bbox_"))
    join_faces = sum(int(by_id[p]["n_faces"]) for p in join_ids)
    nonjoin = [r for r in status if r["part_id"] not in set(join_ids)]
    nonjoin_faces = sum(int(r["n_faces"]) for r in nonjoin)
    blk("C179", f"{join_faces};{nonjoin_faces};{join_faces + nonjoin_faces}")
    blk("C180", rel_at(2))
    comp_gate("C181", "C182", 247, 180, "recomputed")
    full_list("C183", lambda r: float(r["max_vertex_dist_mm"]),
              lambda r: f"{r['part_id'][:10]}:{r['max_vertex_dist_mm']}")
    full_list("C184", lambda r: int(r["n_faces"]),
              lambda r: f"{r['part_id'][:10]}:{r['n_faces']}")
    seam10 = [r for r in status if int(r["brepcheck_seam_edges"]) >= 10]
    subset("C185", lambda r: int(r["brepcheck_seam_edges"]) >= 10)
    blk("C186", spans(summary, "mesh_bbox_"))
    abs_total = abs(total_vol)
    blk("C187", f"{repr(abs(float(s0['volume_mm3'])) / abs_total)};"
                f"{repr(abs(float(s1['volume_mm3'])) / abs_total)}")
    blk("C188", f"{join_bad + join_seam};"
                f"{sum(int(r['brepcheck_bad_wires']) + int(r['brepcheck_seam_edges']) for r in nonjoin)};"
                f"{total_bad + total_seam}")
    blk("C189", spans(s0, "bbox_") + "|" + spans(s1, "bbox_"))
    blk("C190", rel_at(3))
    comp_gate("C191", "C192", 250, 190, "recomputed")
    blk("C193", rel_at(4))
    full_list("C194", lambda r: float(r["volume_mm3"]),
              lambda r: f"{r['part_id'][:10]}:{r['volume_mm3']}")
    blk("C195", f"{pat_fg['InvPure']};{pat_fg['Mixed']};{pat_fg['SelfPure']};"
                f"{pat_fg['InvPure'] + pat_fg['Mixed'] + pat_fg['SelfPure']}")
    subset("C196", lambda r: int(r["brepcheck_bad_wires"]) >= 5
           and int(r["brepcheck_seam_edges"]) >= 5)
    rev_sum = float(summary["reversed_solid_volume_sum_mm3"])
    blk("C197", f"{repr(abs(float(s0['volume_mm3'])) / rev_sum)};"
                f"{repr(abs(float(s1['volume_mm3'])) / rev_sum)}")
    blk("C198", centers(summary, "step_bbox_"))
    blk("C199", ";".join(f"{median([int(r[k]) for r in status]):g}"
                         for k in ("brepcheck_bad_wires", "brepcheck_seam_edges",
                                   "n_faces")))
    rest = [r for r in status if int(r["brepcheck_seam_edges"]) < 10]
    blk("C200", f"{sum(int(r['n_faces']) for r in seam10)};"
                f"{sum(int(r['brepcheck_bad_wires']) + int(r['brepcheck_seam_edges']) for r in seam10)};"
                f"{sum(int(r['n_faces']) for r in rest)};"
                f"{sum(int(r['brepcheck_bad_wires']) + int(r['brepcheck_seam_edges']) for r in rest)}")
    comp_gate("C201", "C202", 254, 200, "recomputed")
    blk("C203", rel_at(5))
    full_list("C204", lambda r: float(r["mesh_volume_mm3"]),
              lambda r: f"{r['part_id'][:10]}:{r['mesh_volume_mm3']}")
    blk("C205", f"{bad_pat['InvPure']};{bad_pat['Mixed']};{bad_pat['SelfPure']};"
                f"{bad_pat['InvPure'] + bad_pat['Mixed'] + bad_pat['SelfPure']}")
    blk("C206", f"{seam_pat['InvPure']};{seam_pat['Mixed']};{seam_pat['SelfPure']};"
                f"{seam_pat['InvPure'] + seam_pat['Mixed'] + seam_pat['SelfPure']}")
    subset("C207", lambda r: int(r["brepcheck_bad_wires"])
           + int(r["brepcheck_seam_edges"]) >= 30)
    blk("C208", centers(summary, "mesh_bbox_"))
    blk("C209", centers(s0, "bbox_") + "|" + centers(s1, "bbox_"))
    blk("C210", repr(median([float(r["rel_volume_err"]) for r in status])))
    comp_gate("C211", "C212", 256, 210, "recomputed")
    blk("C213", rel_at(6))
    mesh_asc = sorted(status, key=lambda r: float(r["mesh_volume_mm3"]))
    blk("C214", ";".join(f"{r['part_id'][:10]}:{r['mesh_volume_mm3']}"
                         for r in mesh_asc))
    vol_asc = sorted(status, key=lambda r: float(r["volume_mm3"]))
    blk("C215", ";".join(f"{r['part_id'][:10]}:{r['volume_mm3']}" for r in vol_asc))
    bs_asc = sorted(status, key=lambda r: int(r["brepcheck_bad_wires"])
                    + int(r["brepcheck_seam_edges"]))
    blk("C216", ";".join(f"{r['part_id'][:10]}:"
                         f"{int(r['brepcheck_bad_wires']) + int(r['brepcheck_seam_edges'])}"
                         for r in bs_asc))
    blk("C217", ";".join(repr(median([float(r[k]) for r in status]))
                         for k in ("mesh_volume_mm3", "volume_mm3",
                                   "max_vertex_dist_mm")))
    bad_gt = [r for r in status if int(r["brepcheck_bad_wires"])
              > int(r["brepcheck_seam_edges"])]
    seam_gt = [r for r in status if int(r["brepcheck_seam_edges"])
               > int(r["brepcheck_bad_wires"])]
    blk("C218", f"{len(bad_gt)};" + ";".join(r["part_id"][:10] for r in bad_gt)
        + "|" + f"{len(seam_gt)};"
        + ";".join(r["part_id"][:10] for r in seam_gt))
    blk("C219", ";".join(repr((float(s0[f"bbox_{ax}max"]) - float(s0[f"bbox_{ax}min"]))
                              - (float(s1[f"bbox_{ax}max"]) - float(s1[f"bbox_{ax}min"])))
                         for ax in ("x", "y", "z")))
    subset("C220", lambda r: int(r["n_faces"]) >= 100)
    comp_gate("C221", "C222", 260, 220, "recomputed")
    blk("C223", rel_at(7))
    vd_asc = sorted(status, key=lambda r: float(r["max_vertex_dist_mm"]))
    blk("C224", ";".join(f"{r['part_id'][:10]}:{r['max_vertex_dist_mm']}"
                         for r in vd_asc))
    faces_asc = sorted(status, key=lambda r: int(r["n_faces"]))
    blk("C225", ";".join(f"{r['part_id'][:10]}:{r['n_faces']}" for r in faces_asc))
    mm_asc = sorted(status, key=lambda r: float(r["mesh_volume_mm3"])
                    - float(r["volume_mm3"]))
    blk("C226", ";".join(f"{r['part_id'][:10]}:"
                         f"{float(r['mesh_volume_mm3']) - float(r['volume_mm3'])!r}"
                         for r in mm_asc))
    blk("C227", ";".join(repr(sum(float(r[k]) for r in status) / len(status))
                         for k in ("rel_volume_err", "max_vertex_dist_mm")))
    vol_neg = [r for r in status if float(r["volume_mm3"]) < 0]
    vol_pos = [r for r in status if float(r["volume_mm3"]) > 0]
    mesh_neg = [r for r in status if float(r["mesh_volume_mm3"]) < 0]
    blk("C228", f"{len(vol_neg)};" + ";".join(r["part_id"][:10] for r in vol_neg)
        + f"|{len(vol_pos)}|{len(mesh_neg)}")
    lt50 = [r for r in status if int(r["n_faces"]) < 50]
    blk("C229", f"{len(lt50)};" + ";".join(r["part_id"][:10] for r in lt50)
        + "|" + str(sum(int(r["n_faces"]) for r in lt50)))
    blk("C230", ";".join(repr((float(s0[f"bbox_{ax}max"]) + float(s0[f"bbox_{ax}min"])) / 2
                             - (float(s1[f"bbox_{ax}max"]) + float(s1[f"bbox_{ax}min"])) / 2)
                         for ax in ("x", "y", "z")))

    prev_raw = resolve(PREV_PATH, PREV_REFS)
    prev_rows = rows_of(prev_raw)
    obs["C231"] = (f"{len(prev_rows)} rows; "
                   f"first230==recomputed:{prev_rows == out_rows}; "
                   f"allMATCH:{all(r[5] == 'MATCH' for r in prev_rows)}")
    emit("C231")
    obs["C232"] = sha(prev_raw)
    emit("C232")
    obs["C233"] = rel_at(8)
    emit("C233")
    obs["C234"] = (f"{repr(sum(float(r['volume_mm3']) for r in status))};"
                   f"{repr(sum(float(r['mesh_volume_mm3']) for r in status))}")
    emit("C234")
    bad_asc = sorted(status, key=lambda r: int(r["brepcheck_bad_wires"]))
    obs["C235"] = ";".join(f"{r['part_id'][:10]}:{r['brepcheck_bad_wires']}"
                           for r in bad_asc)
    emit("C235")

    def bbox_volume(prefix):
        vol = 1.0
        for ax in ("x", "y", "z"):
            vol *= (float(summary[f"{prefix}{ax}max"])
                    - float(summary[f"{prefix}{ax}min"]))
        return repr(vol)

    obs["C236"] = f"{bbox_volume('step_bbox_')};{bbox_volume('mesh_bbox_')}"
    emit("C236")
    lt5 = [r for r in status if int(r["brepcheck_bad_wires"]) < 5]
    obs["C237"] = (f"{len(lt5)};" + ";".join(r["part_id"][:10] for r in lt5)
                   + "|" + str(sum(int(r["brepcheck_bad_wires"]) for r in lt5)))
    emit("C237")
    obs["C238"] = (
        f"{repr(sum(int(r['n_faces']) for r in status) / len(status))};"
        f"{repr(sum(int(r['brepcheck_bad_wires']) + int(r['brepcheck_seam_edges']) for r in status) / len(status))}")
    emit("C238")
    d267_raw = resolve(D267_PATH, D267_REFS)
    d267_rows = rows_of(d267_raw)
    obs["C239"] = (f"{len(d267_rows)} rows; "
                   f"first238==recomputed:{d267_rows == out_rows}; "
                   f"allMATCH:{all(r[5] == 'MATCH' for r in d267_rows)}")
    emit("C239")
    obs["C240"] = sha(d267_raw)
    emit("C240")
    obs["C241"] = rel_at(9)
    emit("C241")
    obs["C242"] = (f"{repr(sum(float(r['rel_volume_err']) for r in status))};"
                   f"{repr(sum(float(r['max_vertex_dist_mm']) for r in status))}")
    emit("C242")
    seam_asc = sorted(status, key=lambda r: int(r["brepcheck_seam_edges"]))
    obs["C243"] = ";".join(f"{r['part_id'][:10]}:{r['brepcheck_seam_edges']}"
                           for r in seam_asc)
    emit("C243")

    def span_sum(prefix):
        return repr(sum(float(summary[f"{prefix}{ax}max"])
                        - float(summary[f"{prefix}{ax}min"])
                        for ax in ("x", "y", "z")))

    def solid_span_sum(scope_map):
        return repr(sum(float(scope_map[f"bbox_{ax}max"])
                        - float(scope_map[f"bbox_{ax}min"])
                        for ax in ("x", "y", "z")))

    obs["C244"] = f"{span_sum('step_bbox_')};{span_sum('mesh_bbox_')}"
    emit("C244")
    lt100 = [r for r in status if int(r["n_faces"]) < 100]
    obs["C245"] = (f"{len(lt100)};" + ";".join(r["part_id"][:10] for r in lt100)
                   + "|" + str(sum(int(r["n_faces"]) for r in lt100)))
    emit("C245")
    obs["C246"] = (
        f"{repr(sum(float(r['volume_mm3']) for r in status) / len(status))};"
        f"{repr(sum(float(r['mesh_volume_mm3']) for r in status) / len(status))}")
    emit("C246")
    oracle332_raw = resolve(ORACLE332_PATH, ORACLE332_REFS)
    oracle332_rows = rows_of(oracle332_raw)
    obs["C247"] = (f"{len(oracle332_rows)} rows; "
                   f"first246==recomputed:{oracle332_rows == out_rows}; "
                   f"allMATCH:{all(r[5] == 'MATCH' for r in oracle332_rows)}")
    emit("C247")
    obs["C248"] = sha(oracle332_raw)
    emit("C248")
    obs["C249"] = rel_at(10)
    emit("C249")
    obs["C250"] = f"{solid_span_sum(s0)};{solid_span_sum(s1)}"
    emit("C250")
    diffs = [float(r["mesh_volume_mm3"]) - float(r["volume_mm3"])
             for r in status]
    obs["C251"] = (f"{repr(sum(abs(d) for d in diffs))};"
                   f"{repr(sum(diffs))}")
    emit("C251")
    obs["C252"] = ";".join(repr(
        (float(summary[f"step_bbox_{ax}min"])
         + float(summary[f"step_bbox_{ax}max"])) / 2
        - (float(summary[f"mesh_bbox_{ax}min"])
           + float(summary[f"mesh_bbox_{ax}max"])) / 2)
        for ax in ("x", "y", "z"))
    emit("C252")
    equal_bs = [r for r in status
                if int(r["brepcheck_bad_wires"])
                == int(r["brepcheck_seam_edges"])]
    obs["C253"] = (f"{sum(int(r['n_faces']) for r in bad_gt)};"
                   f"{sum(int(r['n_faces']) for r in seam_gt)};"
                   f"{len(equal_bs)};"
                   f"{sum(int(r['n_faces']) for r in equal_bs)}")
    emit("C253")
    surface_cols = ("n_planes", "n_cylinders", "n_cones", "n_spheres",
                    "n_tori", "n_other_surfaces")
    obs["C254"] = ";".join(str(sum(int(dev[r["part_id"]][k]) for r in status))
                           for k in surface_cols)
    emit("C254")
    oracle343_raw = resolve(ORACLE343_PATH, ORACLE343_REFS)
    oracle343_rows = rows_of(oracle343_raw)
    obs["C255"] = (f"{len(oracle343_rows)} rows; "
                   f"first254==recomputed:{oracle343_rows == out_rows}; "
                   f"allMATCH:{all(r[5] == 'MATCH' for r in oracle343_rows)}")
    emit("C255")
    obs["C256"] = sha(oracle343_raw)
    emit("C256")
    obs["C257"] = rel_at(11)
    emit("C257")

    def solid_bbox_volume(scope_map):
        vol = 1.0
        for ax in ("x", "y", "z"):
            vol *= (float(scope_map[f"bbox_{ax}max"])
                    - float(scope_map[f"bbox_{ax}min"]))
        return repr(vol)

    obs["C258"] = f"{solid_bbox_volume(s0)};{solid_bbox_volume(s1)}"
    emit("C258")
    mesh_inv = sum(float(r["mesh_volume_mm3"]) for r in status
                   if r["primary_cause"] == INV)
    mesh_slf = sum(float(r["mesh_volume_mm3"]) for r in status
                   if r["primary_cause"] == SLF)
    obs["C259"] = (f"{repr(mesh_inv)};{repr(mesh_slf)};"
                   f"{repr(mesh_inv + mesh_slf)}")
    emit("C259")
    obs["C260"] = (
        f"{repr(median([int(r['brepcheck_bad_wires']) + int(r['brepcheck_seam_edges']) for r in status]))};"
        f"{repr(median([abs(d) for d in diffs]))}")
    emit("C260")
    abs_pairs = [(abs(d), r) for d, r in zip(diffs, status)]
    abs_max = max(abs_pairs)
    abs_min = min(abs_pairs)
    obs["C261"] = (f"{abs_max[1]['part_id'][:10]}:{abs_max[0]!r};"
                   f"{abs_min[1]['part_id'][:10]}:{abs_min[0]!r}")
    emit("C261")

    def solid_center(scope_map):
        return [(float(scope_map[f"bbox_{ax}min"])
                 + float(scope_map[f"bbox_{ax}max"])) / 2
                for ax in ("x", "y", "z")]

    center_dist = math.sqrt(sum((a - b) ** 2 for a, b in zip(
        solid_center(s0), solid_center(s1))))
    obs["C262"] = repr(center_dist)
    emit("C262")
    oracle357_rows = rows_of(oracle357_raw)
    obs["C263"] = (f"{len(oracle357_rows)} rows; "
                   f"first262==recomputed:{oracle357_rows == out_rows}; "
                   f"allMATCH:{all(r[5] == 'MATCH' for r in oracle357_rows)}")
    emit("C263")
    obs["C264"] = sha(oracle357_raw)
    emit("C264")

    def sum_by_primary(col):
        inv_sum = sum(float(r[col]) for r in status
                      if r["primary_cause"] == INV)
        slf_sum = sum(float(r[col]) for r in status
                      if r["primary_cause"] == SLF)
        return (f"{repr(inv_sum)};{repr(slf_sum)};"
                f"{repr(inv_sum + slf_sum)}")

    obs["C265"] = sum_by_primary("volume_mm3")
    emit("C265")
    obs["C266"] = sum_by_primary("max_vertex_dist_mm")
    emit("C266")
    obs["C267"] = sum_by_primary("rel_volume_err")
    emit("C267")
    step_bbox_vol = float(bbox_volume("step_bbox_"))
    mesh_bbox_vol = float(bbox_volume("mesh_bbox_"))
    obs["C268"] = (f"{repr(step_bbox_vol - mesh_bbox_vol)};"
                   f"{repr(step_bbox_vol / mesh_bbox_vol)}")
    emit("C268")
    obs["C269"] = repr(median(diffs))
    emit("C269")
    obs["C270"] = repr(step_bbox_vol - (float(solid_bbox_volume(s0))
                                        + float(solid_bbox_volume(s1))))
    emit("C270")
    oracle368_rows = rows_of(oracle368_raw)
    obs["C271"] = (f"{len(oracle368_rows)} rows; "
                   f"first270==recomputed:{oracle368_rows == out_rows}; "
                   f"allMATCH:{all(r[5] == 'MATCH' for r in oracle368_rows)}")
    emit("C271")
    obs["C272"] = sha(oracle368_raw)
    emit("C272")

    def sum_diff_by_primary(abs_flag):
        def term(r):
            d = float(r["mesh_volume_mm3"]) - float(r["volume_mm3"])
            return abs(d) if abs_flag else d
        inv_sum = sum(term(r) for r in status
                      if r["primary_cause"] == INV)
        slf_sum = sum(term(r) for r in status
                      if r["primary_cause"] == SLF)
        return (f"{repr(inv_sum)};{repr(slf_sum)};"
                f"{repr(inv_sum + slf_sum)}")

    obs["C273"] = sum_diff_by_primary(False)
    emit("C273")
    obs["C274"] = sum_diff_by_primary(True)
    emit("C274")

    def sum_by_pattern(col):
        parts = [sum(float(r[col]) for r in status
                     if pattern(r) == name)
                 for name in ("InvPure", "Mixed", "SelfPure")]
        return ";".join(repr(v) for v in parts) + ";" + repr(sum(parts))

    obs["C275"] = sum_by_pattern("volume_mm3")
    emit("C275")
    obs["C276"] = sum_by_pattern("rel_volume_err")
    emit("C276")
    obs["C277"] = repr(mesh_bbox_vol - (float(solid_bbox_volume(s0))
                                        + float(solid_bbox_volume(s1))))
    emit("C277")
    obs["C278"] = repr(float(summary["total_volume_mm3"])
                       / float(summary["mesh_volume_mm3"]))
    emit("C278")

    oracle378_rows = rows_of(oracle378_raw)
    emit_extra("C279", "dyn378_composition",
               "dyn-378 checks = 278 rows (first 278 == recomputed "
               "C001-C278, all MATCH)",
               oracle["C279"][3],
               f"{len(oracle378_rows)} rows; "
               f"first278==recomputed:{oracle378_rows == out_rows}; "
               f"allMATCH:{all(r[5] == 'MATCH' for r in oracle378_rows)}")
    emit_extra("C280", "dyn378_composition", "dyn-378 checks sha256",
               oracle["C280"][3], sha(oracle378_raw))
    emit_extra("C281", "new_decomposition",
               "sum mesh_volume_mm3 by occt pattern "
               "InvPure;Mixed;SelfPure;total mm3",
               oracle["C281"][3],
               sum_by_pattern("mesh_volume_mm3"))
    emit_extra("C282", "new_decomposition",
               "sum max_vertex_dist_mm by occt pattern "
               "InvPure;Mixed;SelfPure;total mm",
               oracle["C282"][3],
               sum_by_pattern("max_vertex_dist_mm"))
    emit_extra("C283", "new_decomposition",
               "negvol solid-0 bbox volume / solid-1 bbox volume ratio",
               oracle["C283"][3],
               repr(float(solid_bbox_volume(s0))
                    / float(solid_bbox_volume(s1))))

    def bbox_diagonal(prefix):
        return math.sqrt(sum((float(summary[f"{prefix}{ax}max"])
                              - float(summary[f"{prefix}{ax}min"])) ** 2
                             for ax in ("x", "y", "z")))

    emit_extra("C284", "new_decomposition",
               "negvol step bbox diagonal minus mesh bbox diagonal mm",
               oracle["C284"][3],
               repr(bbox_diagonal("step_bbox_")
                    - bbox_diagonal("mesh_bbox_")))

    def median6(vals):
        ordered = sorted(vals)
        return (ordered[2] + ordered[3]) / 2

    emit_extra("C285", "new_decomposition",
               "median rel_volume_err by primary InvalidWire;"
               "SelfIntersectingWire",
               oracle["C285"][3],
               ";".join(repr(median6([float(r["rel_volume_err"])
                                       for r in status
                                       if r["primary_cause"] == prim]))
                        for prim in (INV, SLF)))
    prod_inv = sum(int(r["brepcheck_bad_wires"])
                   * int(r["brepcheck_seam_edges"])
                   for r in status if r["primary_cause"] == INV)
    prod_slf = sum(int(r["brepcheck_bad_wires"])
                   * int(r["brepcheck_seam_edges"])
                   for r in status if r["primary_cause"] == SLF)
    emit_extra("C286", "new_decomposition",
               "sum bad_wires*seam_edges by primary InvalidWire;"
               "SelfIntersectingWire;total",
               oracle["C286"][3],
               f"{prod_inv};{prod_slf};{prod_inv + prod_slf}")

    oracle396_rows = rows_of(oracle396_raw)
    emit_extra("C287", "dyn396_composition",
               "dyn-396 checks = 286 rows (first 286 == recomputed "
               "C001-C286, all MATCH)",
               oracle["C287"][3],
               f"{len(oracle396_rows)} rows; "
               f"first286==recomputed:{oracle396_rows == out_rows}; "
               f"allMATCH:{all(r[5] == 'MATCH' for r in oracle396_rows)}")
    emit_extra("C288", "dyn396_composition", "dyn-396 checks sha256",
               oracle["C288"][3], sha(oracle396_raw))

    def sum_faces_by_pattern():
        parts = [sum(int(r["n_faces"]) for r in status
                     if pattern(r) == name)
                 for name in ("InvPure", "Mixed", "SelfPure")]
        return ";".join(str(v) for v in parts) + ";" + str(sum(parts))

    emit_extra("C289", "new_decomposition",
               "sum n_faces by occt pattern "
               "InvPure;Mixed;SelfPure;total",
               oracle["C289"][3], sum_faces_by_pattern())
    badfaces_inv = sum(int(r["brepcheck_bad_wires"]) * int(r["n_faces"])
                       for r in status if r["primary_cause"] == INV)
    badfaces_slf = sum(int(r["brepcheck_bad_wires"]) * int(r["n_faces"])
                       for r in status if r["primary_cause"] == SLF)
    emit_extra("C290", "new_decomposition",
               "sum bad_wires*n_faces by primary InvalidWire;"
               "SelfIntersectingWire;total",
               oracle["C290"][3],
               f"{badfaces_inv};{badfaces_slf};"
               f"{badfaces_inv + badfaces_slf}")
    emit_extra("C291", "new_decomposition",
               "median max_vertex_dist_mm by primary InvalidWire;"
               "SelfIntersectingWire mm",
               oracle["C291"][3],
               ";".join(repr(median6([float(r["max_vertex_dist_mm"])
                                       for r in status
                                       if r["primary_cause"] == prim]))
                        for prim in (INV, SLF)))
    emit_extra("C292", "new_decomposition",
               "negvol mesh bbox diagonal;step bbox diagonal mm",
               oracle["C292"][3],
               f"{bbox_diagonal('mesh_bbox_')!r};"
               f"{bbox_diagonal('step_bbox_')!r}")
    surface_cols = ("n_planes", "n_cylinders", "n_cones", "n_spheres",
                    "n_tori", "n_other_surfaces")

    def surface_by_primary():
        groups = []
        for prim in (INV, SLF):
            groups.append(";".join(
                str(sum(int(dev[r["part_id"]][col]) for r in status
                        if r["primary_cause"] == prim))
                for col in surface_cols))
        return ";".join(groups)

    emit_extra("C293", "new_decomposition",
               "dyn-125 surface counts by primary InvalidWire;"
               "SelfIntersectingWire planes;cylinders;cones;spheres;"
               "tori;other per primary",
               oracle["C293"][3],
               surface_by_primary())
    emit_extra("C294", "new_decomposition",
               "negvol solid-0 bbox volume minus solid-1 bbox volume mm3",
               oracle["C294"][3],
               repr(float(solid_bbox_volume(s0))
                    - float(solid_bbox_volume(s1))))

    oracle413_rows = rows_of(oracle413_raw)
    emit_extra("C295", "dyn413_composition",
               "dyn-413 checks = 294 rows (first 294 == recomputed "
               "C001-C294, all MATCH)",
               oracle["C295"][3],
               f"{len(oracle413_rows)} rows; "
               f"first294==recomputed:{oracle413_rows == out_rows}; "
               f"allMATCH:{all(r[5] == 'MATCH' for r in oracle413_rows)}")
    emit_extra("C296", "dyn413_composition", "dyn-413 checks sha256",
               oracle["C296"][3], sha(oracle413_raw))
    seamfaces_inv = sum(int(r["brepcheck_seam_edges"]) * int(r["n_faces"])
                        for r in status if r["primary_cause"] == INV)
    seamfaces_slf = sum(int(r["brepcheck_seam_edges"]) * int(r["n_faces"])
                        for r in status if r["primary_cause"] == SLF)
    emit_extra("C297", "new_decomposition",
               "sum seam_edges*n_faces by primary InvalidWire;"
               "SelfIntersectingWire;total",
               oracle["C297"][3],
               f"{seamfaces_inv};{seamfaces_slf};"
               f"{seamfaces_inv + seamfaces_slf}")

    def median_general(vals):
        ordered = sorted(vals)
        mid = len(ordered) // 2
        if len(ordered) % 2:
            return ordered[mid]
        return (ordered[mid - 1] + ordered[mid]) / 2

    emit_extra("C298", "new_decomposition",
               "median max_vertex_dist_mm by occt pattern "
               "InvPure;Mixed;SelfPure mm",
               oracle["C298"][3],
               ";".join(repr(median_general(
                   [float(r["max_vertex_dist_mm"]) for r in status
                    if pattern(r) == name]))
                   for name in ("InvPure", "Mixed", "SelfPure")))
    emit_extra("C299", "new_decomposition",
               "negvol step bbox diagonal / mesh bbox diagonal ratio",
               oracle["C299"][3],
               repr(bbox_diagonal("step_bbox_")
                    / bbox_diagonal("mesh_bbox_")))

    def surface_by_pattern():
        groups = []
        for name in ("InvPure", "Mixed", "SelfPure"):
            groups.append(";".join(
                str(sum(int(dev[r["part_id"]][col]) for r in status
                        if pattern(r) == name))
                for col in surface_cols))
        return ";".join(groups)

    emit_extra("C300", "new_decomposition",
               "dyn-125 surface counts by occt pattern "
               "InvPure;Mixed;SelfPure planes;cylinders;cones;spheres;"
               "tori;other per pattern",
               oracle["C300"][3],
               surface_by_pattern())
    prod_pat = [sum(int(r["brepcheck_bad_wires"])
                    * int(r["brepcheck_seam_edges"])
                    for r in status if pattern(r) == name)
                for name in ("InvPure", "Mixed", "SelfPure")]
    emit_extra("C301", "new_decomposition",
               "sum bad_wires*seam_edges by occt pattern "
               "InvPure;Mixed;SelfPure;total",
               oracle["C301"][3],
               ";".join(str(v) for v in prod_pat) + ";" + str(sum(prod_pat)))
    bsfaces_pat = [sum((int(r["brepcheck_bad_wires"])
                        + int(r["brepcheck_seam_edges"]))
                       * int(r["n_faces"])
                       for r in status if pattern(r) == name)
                   for name in ("InvPure", "Mixed", "SelfPure")]
    emit_extra("C302", "new_decomposition",
               "sum (bad_wires+seam_edges)*n_faces by occt pattern "
               "InvPure;Mixed;SelfPure;total",
               oracle["C302"][3],
               ";".join(str(v) for v in bsfaces_pat)
               + ";" + str(sum(bsfaces_pat)))

    oracle435_rows = rows_of(oracle435_raw)
    emit_extra("C303", "dyn435_composition",
               "dyn-435 checks = 302 rows (first 302 == recomputed "
               "C001-C302, all MATCH)",
               oracle["C303"][3],
               f"{len(oracle435_rows)} rows; "
               f"first302==recomputed:{oracle435_rows == out_rows}; "
               f"allMATCH:{all(r[5] == 'MATCH' for r in oracle435_rows)}")
    emit_extra("C304", "dyn435_composition", "dyn-435 checks sha256",
               oracle["C304"][3], sha(oracle435_raw))
    badfaces_pat = [sum(int(r["brepcheck_bad_wires"]) * int(r["n_faces"])
                        for r in status if pattern(r) == name)
                    for name in ("InvPure", "Mixed", "SelfPure")]
    emit_extra("C305", "new_decomposition",
               "sum bad_wires*n_faces by occt pattern "
               "InvPure;Mixed;SelfPure;total",
               oracle["C305"][3],
               ";".join(str(v) for v in badfaces_pat)
               + ";" + str(sum(badfaces_pat)))
    seamfaces_pat = [sum(int(r["brepcheck_seam_edges"]) * int(r["n_faces"])
                         for r in status if pattern(r) == name)
                     for name in ("InvPure", "Mixed", "SelfPure")]
    emit_extra("C306", "new_decomposition",
               "sum seam_edges*n_faces by occt pattern "
               "InvPure;Mixed;SelfPure;total",
               oracle["C306"][3],
               ";".join(str(v) for v in seamfaces_pat)
               + ";" + str(sum(seamfaces_pat)))
    emit_extra("C307", "new_decomposition",
               "median rel_volume_err by occt pattern "
               "InvPure;Mixed;SelfPure",
               oracle["C307"][3],
               ";".join(repr(median_general(
                   [float(r["rel_volume_err"]) for r in status
                    if pattern(r) == name]))
                   for name in ("InvPure", "Mixed", "SelfPure")))

    def solid_diagonal(scope_map):
        return math.sqrt(sum((float(scope_map[f"bbox_{ax}max"])
                              - float(scope_map[f"bbox_{ax}min"])) ** 2
                             for ax in ("x", "y", "z")))

    emit_extra("C308", "new_decomposition",
               "negvol solid-0 bbox diagonal / solid-1 bbox diagonal ratio",
               oracle["C308"][3],
               repr(solid_diagonal(s0) / solid_diagonal(s1)))
    emit_extra("C309", "new_decomposition",
               "dyn-125 surface counts by n_solids 1;2 "
               "planes;cylinders;cones;spheres;tori;other per solids group",
               oracle["C309"][3],
               ";".join(";".join(
                   str(sum(int(dev[r["part_id"]][col]) for r in status
                           if r["n_solids"] == grp))
                   for col in surface_cols)
                   for grp in ("1", "2")))
    absdiff_pat = [sum(abs(float(r["mesh_volume_mm3"])
                           - float(r["volume_mm3"]))
                       for r in status if pattern(r) == name)
                   for name in ("InvPure", "Mixed", "SelfPure")]
    emit_extra("C310", "new_decomposition",
               "sum abs(mesh_volume_mm3-volume_mm3) by occt pattern "
               "InvPure;Mixed;SelfPure;total mm3",
               oracle["C310"][3],
               ";".join(repr(v) for v in absdiff_pat)
               + ";" + repr(sum(absdiff_pat)))

    oracle453_rows = rows_of(oracle453_raw)
    emit_extra("C311", "dyn453_composition",
               "dyn-453 checks = 310 rows (first 310 == recomputed "
               "C001-C310, all MATCH)",
               oracle["C311"][3],
               f"{len(oracle453_rows)} rows; "
               f"first310==recomputed:{oracle453_rows == out_rows}; "
               f"allMATCH:{all(r[5] == 'MATCH' for r in oracle453_rows)}")
    emit_extra("C312", "dyn453_composition", "dyn-453 checks sha256",
               oracle["C312"][3], sha(oracle453_raw))
    vol_sol1 = sum(float(r["volume_mm3"]) for r in status
                   if r["n_solids"] == "1")
    vol_sol2 = sum(float(r["volume_mm3"]) for r in status
                   if r["n_solids"] == "2")
    emit_extra("C313", "new_decomposition",
               "sum volume_mm3 by n_solids 1;2;total mm3",
               oracle["C313"][3],
               f"{repr(vol_sol1)};{repr(vol_sol2)};"
               f"{repr(vol_sol1 + vol_sol2)}")
    dist_sol1 = sum(float(r["max_vertex_dist_mm"]) for r in status
                    if r["n_solids"] == "1")
    dist_sol2 = sum(float(r["max_vertex_dist_mm"]) for r in status
                    if r["n_solids"] == "2")
    emit_extra("C314", "new_decomposition",
               "sum max_vertex_dist_mm by n_solids 1;2;total mm",
               oracle["C314"][3],
               f"{repr(dist_sol1)};{repr(dist_sol2)};"
               f"{repr(dist_sol1 + dist_sol2)}")
    emit_extra("C315", "new_decomposition",
               "median volume_mm3 by occt pattern "
               "InvPure;Mixed;SelfPure mm3",
               oracle["C315"][3],
               ";".join(repr(median_general(
                   [float(r["volume_mm3"]) for r in status
                    if pattern(r) == name]))
                   for name in ("InvPure", "Mixed", "SelfPure")))
    diff_inv = sum(int(r["brepcheck_bad_wires"])
                   - int(r["brepcheck_seam_edges"])
                   for r in status if r["primary_cause"] == INV)
    diff_slf = sum(int(r["brepcheck_bad_wires"])
                   - int(r["brepcheck_seam_edges"])
                   for r in status if r["primary_cause"] == SLF)
    emit_extra("C316", "new_decomposition",
               "sum (bad_wires-seam_edges) by primary InvalidWire;"
               "SelfIntersectingWire;total",
               oracle["C316"][3],
               f"{diff_inv};{diff_slf};{diff_inv + diff_slf}")
    emit_extra("C317", "new_decomposition",
               "dyn-125 surface counts by bad_wires>=10;bad_wires<10 "
               "planes;cylinders;cones;spheres;tori;other per group",
               oracle["C317"][3],
               ";".join(";".join(
                   str(sum(int(dev[r["part_id"]][col]) for r in status
                           if (int(r["brepcheck_bad_wires"]) >= 10) == grp))
                   for col in surface_cols)
                   for grp in (True, False)))
    emit_extra("C318", "new_decomposition",
               "negvol solid-0 bbox diagonal minus solid-1 bbox "
               "diagonal mm",
               oracle["C318"][3],
               repr(solid_diagonal(s0) - solid_diagonal(s1)))

    oracle463_rows = rows_of(oracle463_raw)
    emit_extra("C319", "dyn463_composition",
               "dyn-463 checks = 318 rows (first 318 == recomputed "
               "C001-C318, all MATCH)",
               "318 rows; first318==recomputed:True; allMATCH:True",
               f"{len(oracle463_rows)} rows; "
               f"first318==recomputed:{oracle463_rows == out_rows}; "
               f"allMATCH:{all(r[5] == 'MATCH' for r in oracle463_rows)}")
    emit_extra("C320", "dyn463_composition", "dyn-463 checks sha256",
               ORACLE463_SHA, sha(oracle463_raw))
    rel_sol1 = sum(float(r["rel_volume_err"]) for r in status
                   if r["n_solids"] == "1")
    rel_sol2 = sum(float(r["rel_volume_err"]) for r in status
                   if r["n_solids"] == "2")
    emit_extra("C321", "new_decomposition",
               "sum rel_volume_err by n_solids 1;2;total",
               "0.08968148518761976;3.646718067317807;3.7363995525054268",
               f"{repr(rel_sol1)};{repr(rel_sol2)};"
               f"{repr(rel_sol1 + rel_sol2)}")
    mesh_inv = sum(float(r["mesh_volume_mm3"]) for r in status
                   if r["primary_cause"] == INV)
    mesh_slf = sum(float(r["mesh_volume_mm3"]) for r in status
                   if r["primary_cause"] == SLF)
    emit_extra("C322", "new_decomposition",
               "sum mesh_volume_mm3 by primary InvalidWire;"
               "SelfIntersectingWire;total mm3",
               "257849.2616109725;283609.72277889587;541458.9843898683",
               f"{repr(mesh_inv)};{repr(mesh_slf)};"
               f"{repr(mesh_inv + mesh_slf)}")
    emit_extra("C323", "new_decomposition",
               "median brepcheck_bad_wires by occt pattern "
               "InvPure;Mixed;SelfPure",
               "6.5;32.5;4.0",
               ";".join(repr(median_general(
                   [int(r["brepcheck_bad_wires"]) for r in status
                    if pattern(r) == name]))
                   for name in ("InvPure", "Mixed", "SelfPure")))
    faces_inv = sum(int(r["n_faces"]) for r in status
                    if r["primary_cause"] == INV)
    faces_slf = sum(int(r["n_faces"]) for r in status
                    if r["primary_cause"] == SLF)
    emit_extra("C324", "new_decomposition",
               "sum n_faces by primary InvalidWire;"
               "SelfIntersectingWire;total",
               "934;708;1642",
               f"{faces_inv};{faces_slf};{faces_inv + faces_slf}")
    emit_extra("C325", "new_decomposition",
               "negvol solid-0 bbox diagonal plus solid-1 bbox "
               "diagonal mm",
               "2284.1276249318507",
               repr(solid_diagonal(s0) + solid_diagonal(s1)))
    emit_extra("C326", "new_decomposition",
               "dyn-125 surface counts by seam_edges>=10;seam_edges<10 "
               "planes;cylinders;cones;spheres;tori;other per group",
               "105;140;12;0;0;0;1124;245;13;3;0;0",
               ";".join(";".join(
                   str(sum(int(dev[r["part_id"]][col]) for r in status
                           if (int(r["brepcheck_seam_edges"]) >= 10) == grp))
                   for col in surface_cols)
                   for grp in (True, False)))

    with OUT.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["check_id", "category", "description",
                         "expected", "observed", "result"])
        writer.writerows(out_rows)
    mism = [r for r in out_rows if r[5] != "MATCH"]
    print(f"dyn-463 recount: {len(status)} parts, {total_bad} bad wires, "
          f"{total_seam} seam edges, {len(out_rows)} checks, "
          f"{len(mism)} mismatches")
    for r in mism:
        print("MISMATCH", r)
    return 1 if mism else 0


if __name__ == "__main__":
    raise SystemExit(main())
