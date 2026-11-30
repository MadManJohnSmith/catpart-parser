#!/usr/bin/env python3
"""Empty-mesh structural census: metadata-only subgrouping of L2 failures.

Census of the ``empty-mesh`` L2 failures of a committed fitness report
using ONLY committed data: the report itself, the corpus manifest and
the two committed per-row empty-mesh CSVs (the W2 B-rep baseline and
the W13 pattern sweep, joined by sha16).  No corpus access — this runs
on a machine that carries no corpus.  The per-file B-rep content angle
is already owned by ``docs/evidence/data/w2-empty-mesh-baseline.csv``
and the marker/pattern sweep by ``w13-empty-mesh-sweep.csv``; the new
cut here is the structural metadata: directory family, detected
version, size quartile (within the split's L2 parts), duplicate
content — one joined row per failure, so the largest homogeneous
subgroup can be named with arithmetic that ties out.

Outputs (deterministic; ``--selftest`` pins the grouping rules with a
synthetic report/manifest, no corpus needed):

  - docs/evidence/data/empty-mesh-structural-census.csv
    (one row per empty-mesh failure)
  - docs/evidence/data/empty-mesh-structural-census-claims.csv
    (every summary figure as a row)
  - stdout summary tables

Run::

    .venv/bin/python -I scripts/triage/empty_mesh_structural_census.py \
        --report fitness/reports/20261129T192008Z-6b280b.json
    .venv/bin/python -I scripts/triage/empty_mesh_structural_census.py --selftest
"""

import argparse
import collections
import csv
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

DEFAULT_REPORT = "fitness/reports/20261129T192008Z-6b280b.json"
DEFAULT_MANIFEST = "manifests/corpus-manifest.csv"
DEFAULT_W2 = "docs/evidence/data/w2-empty-mesh-baseline.csv"
DEFAULT_W13 = "docs/evidence/data/w13-empty-mesh-sweep.csv"
DEFAULT_OUT = "docs/evidence/data/empty-mesh-structural-census.csv"
DEFAULT_CLAIMS = "docs/evidence/data/empty-mesh-structural-census-claims.csv"

# G3 pre-R15 census, committed as e71476fd on origin/fleet/g3-prer15-census-r3
# (scripts/triage/prer15_version_census.py, corpus read-only).  Cited, not
# re-derived: the law needs corpus bytes.  Values live in the commit message.
G3_COMMIT = "e71476fd36c8492b27300c623c13a10a7267ecb5"
G3_BRANCH = "origin/fleet/g3-prer15-census-r3"
G3_DEV_UNKNOWN_PARTS = 236
G3_RECOVERED = 178
G3_PRER15_R8_R14 = 156

W2_JOIN_COLS = [
    "spans",
    "span_containers",
    "pool_groups",
    "pool_points",
    "facet_records_in_span",
    "facet_unresolved_in_span",
    "facet_candidates_outside",
    "curve_records",
    "line_records",
    "circle_records",
]
W13_JOIN_COLS = ["zone", "pattern_hits", "mesh_now_route", "mesh_now_tris"]


def load_manifest(path):
    """Manifest rows indexed by sha256; duplicates kept as a list."""
    rows = collections.defaultdict(list)
    with open(path, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            rows[row["sha256"]].append(row)
    return rows


def load_index(path, key="sha16"):
    """Committed per-row CSV (w2 / w13) indexed by its sha16 key."""
    if not os.path.exists(path):
        return {}
    with open(path, newline="", encoding="utf-8") as fh:
        return {row[key]: row for row in csv.DictReader(fh)}


def family_of(repo, path):
    """Directory family: repo + first path component (repo alone if bare file)."""
    parts = path.split("/")
    if len(parts) == 1:
        return repo
    return "%s/%s" % (repo, parts[0])


def quartile_of(rank, n):
    """Quartile by rank position: pos = rank/n, Q1 < .25 <= ... Borders
    (pos exactly .25/.5/.75) fall in the UPPER quartile; equal sizes are
    ordered by (size, sha16) so the assignment is deterministic."""
    if n <= 0:
        return ""
    pos = rank / n
    if pos < 0.25:
        return "Q1"
    if pos < 0.5:
        return "Q2"
    if pos < 0.75:
        return "Q3"
    return "Q4"


def w2_content_class(w2):
    """Coarse content class from the W2 B-rep census columns (fact per row)."""
    if w2 is None:
        return "not-in-w2-baseline"
    spans = int(w2["spans"])
    pool = int(w2["pool_groups"])
    facets = int(w2["facet_records_in_span"])
    curves = int(w2["curve_records"])
    if pool > 0:
        return "pool"
    if facets > 0:
        return "facet-records"
    if spans > 0:
        return "store-no-facet"
    if curves > 0:
        return "curves-only"
    return "empty-brep"


def census(report, manifest_index, w2_index, w13_index):
    """One output row per empty-mesh failure + the summary tables."""
    failures = [
        row
        for row in report["files"]
        if (row.get("l2") or {}).get("failed_check") == "empty-mesh"
    ]
    dev_l2_parts_report = sum(
        1
        for row in report["files"]
        if row.get("split") == "dev"
        and row.get("kind") == "part"
        and row.get("l2") is not None
    )

    # Size rank within the manifest's dev part rows (the report carries no
    # size_bytes; the manifest does).  Deterministic tie-break by sha16.
    dev_manifest_parts = {}
    for sha, mrows in manifest_index.items():
        m = mrows[0]
        if m["split"] == "dev" and m["kind"] == "part":
            dev_manifest_parts[sha] = int(m["size_bytes"])
    dev_by_size = sorted(dev_manifest_parts.items(), key=lambda kv: (kv[1], kv[0]))
    size_rank = {sha: i for i, (sha, _) in enumerate(dev_by_size)}
    n_dev_parts = len(dev_by_size)

    pop_dupes = collections.Counter(row["sha256"] for row in failures)
    out_rows = []
    for row in sorted(failures, key=lambda r: (r["split"], r["sha256"])):
        sha = row["sha256"]
        sha16 = sha[:16]
        mrows = manifest_index.get(sha, [])
        manifest = mrows[0] if mrows else None
        if manifest is not None:
            repo = manifest["repo"]
            family = family_of(repo, row["path"])
            size = int(manifest["size_bytes"])
            copies = int(manifest.get("copies") or 1)
        else:
            repo = "<no-manifest>"
            family = "<no-manifest>/%s" % row["path"].split("/")[0]
            size = 0
            copies = 0
        w2 = w2_index.get(sha16)
        w13 = w13_index.get(sha16)
        out_rows.append(
            {
                "sha16": sha16,
                "split": row["split"],
                "kind": row.get("kind"),
                "path": row["path"],
                "repo": repo,
                "family": family,
                "detected_version": row.get("detected_version"),
                "manifest_version": (manifest or {}).get("detected_version", ""),
                "size_bytes": size,
                "size_quartile_dev_parts": (
                    quartile_of(size_rank[sha], n_dev_parts)
                    if sha in size_rank
                    else ""
                ),
                "manifest_copies": copies,
                "dup_manifest_rows": len(mrows),
                "dup_in_population": pop_dupes[sha],
                "w2_content_class": w2_content_class(w2),
                "l2_vertex_count": row["l2"].get("vertex_count"),
                "l2_triangle_count": row["l2"].get("triangle_count"),
                "containers": ";".join(sorted(row.get("container_names") or [])),
                **{
                    "w2_%s" % c: (w2 or {}).get(c, "")
                    for c in W2_JOIN_COLS
                },
                **{
                    "w13_%s" % c: (w13 or {}).get(c, "")
                    for c in W13_JOIN_COLS
                },
            }
        )

    dev_rows = [r for r in out_rows if r["split"] == "dev"]
    dev_sizes = sorted(r["size_bytes"] for r in dev_rows)
    cross_family = {}
    for r in dev_rows:
        cell = cross_family.setdefault(
            r["family"],
            {"n": 0, "unknown": 0, "known": 0, "w2_classes": collections.Counter()},
        )
        cell["n"] += 1
        if r["detected_version"] == "unknown":
            cell["unknown"] += 1
        else:
            cell["known"] += 1
        cell["w2_classes"][r["w2_content_class"]] += 1
    summary = {
        "population_total": len(out_rows),
        "population_dev": len(dev_rows),
        "dev_parts_total": n_dev_parts,
        "dev_l2_parts_report": dev_l2_parts_report,
        "dev_parts_median_size": median(dev_sizes),
        "dev_parts_median_size_all": median(sorted(dev_manifest_parts.values())),
        "dev_manifest_parts_copies_gt1": sum(
            1
            for sha, mrows in manifest_index.items()
            if mrows[0]["split"] == "dev"
            and mrows[0]["kind"] == "part"
            and int(mrows[0].get("copies") or 1) > 1
        ),
        "families": collections.Counter(r["family"] for r in dev_rows),
        "versions": collections.Counter(r["detected_version"] for r in dev_rows),
        "quartiles": collections.Counter(
            r["size_quartile_dev_parts"] for r in dev_rows
        ),
        "dups_multi_row": [r for r in out_rows if r["dup_manifest_rows"] > 1],
        "dups_in_pop": [r for r in out_rows if r["dup_in_population"] > 1],
        "copies_gt1": collections.Counter(
            "copies>1" if r["manifest_copies"] > 1 else "copies=1" for r in dev_rows
        ),
        "w2_classes": collections.Counter(r["w2_content_class"] for r in dev_rows),
        "w2_joined": sum(1 for r in dev_rows if r["w2_content_class"] != "not-in-w2-baseline"),
        "w13_joined": sum(1 for r in dev_rows if r["w13_zone"]),
        "w13_routes": collections.Counter(
            r["w13_mesh_now_route"] or "<blank>" for r in dev_rows if r["w13_zone"]
        ),
        "cross_family": cross_family,
    }
    return out_rows, summary


def median(values):
    if not values:
        return 0
    n = len(values)
    mid = n // 2
    if n % 2:
        return values[mid]
    return (values[mid - 1] + values[mid]) // 2


def write_csv(path, rows, fieldnames):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        if rows and isinstance(rows[0], dict):
            writer = csv.DictWriter(fh, fieldnames=fieldnames, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)
        else:
            writer = csv.writer(fh)
            writer.writerow(fieldnames)
            writer.writerows(rows)


def claims_rows(out_rows, summary):
    """Every note figure as a claims row (fact unless labeled inference)."""
    claims = [
        ("EM-01", "empty-mesh failures in report (all splits)", summary["population_total"], "fact", "report"),
        ("EM-02", "empty-mesh failures, dev split", summary["population_dev"], "fact", "report"),
        ("EM-03", "dev manifest part rows (quartile base)", summary["dev_parts_total"], "fact", "manifest"),
        ("EM-04", "dev failures median size_bytes", summary["dev_parts_median_size"], "fact", "census CSV"),
        ("EM-05", "dev manifest parts median size_bytes", summary["dev_parts_median_size_all"], "fact", "manifest"),
        ("EM-06", "dev failures joined to w2 baseline", summary["w2_joined"], "fact", "w2 CSV join"),
        ("EM-07", "dev failures joined to w13 sweep", summary["w13_joined"], "fact", "w13 CSV join"),
        ("EM-14", "dev manifest parts (all) with copies>1", summary["dev_manifest_parts_copies_gt1"], "fact", "manifest"),
        ("EM-15", "dev L2 parts in report (tie-out)", summary["dev_l2_parts_report"], "fact", "report"),
    ]
    top_fam = summary["families"].most_common(1)[0][0]
    cell = summary["cross_family"][top_fam]
    claims.append(("EM-C1", "dev failures in top family %s" % top_fam, cell["n"], "fact", "census CSV"))
    claims.append(("EM-C2", "top-family dev failures with detected_version unknown", cell["unknown"], "fact", "census CSV"))
    claims.append(("EM-C3", "top-family dev failures with a known version", cell["known"], "fact", "census CSV"))
    for cls, n in cell["w2_classes"].most_common():
        claims.append(("EM-C4", "top-family dev failures w2 class %s" % cls, n, "fact", "w2 join"))
    claims += [
        (
            "EM-08",
            "G3 committed: dev stored-unknown parts scanned",
            G3_DEV_UNKNOWN_PARTS,
            "fact",
            "git show %s (%s)" % (G3_COMMIT[:8], G3_BRANCH),
        ),
        (
            "EM-09",
            "G3 committed: stored-unknown dev parts recovering a version",
            G3_RECOVERED,
            "fact",
            "git show %s (%s)" % (G3_COMMIT[:8], G3_BRANCH),
        ),
        (
            "EM-10",
            "G3 committed: recoveries pre-R15 (R8-R14)",
            G3_PRER15_R8_R14,
            "fact",
            "git show %s (%s)" % (G3_COMMIT[:8], G3_BRANCH),
        ),
    ]
    for fam, n in summary["families"].most_common():
        claims.append(("EM-FAM", "dev failures in family %s" % fam, n, "fact", "census CSV"))
    for ver, n in summary["versions"].most_common():
        claims.append(("EM-VER", "dev failures detected_version=%s" % ver, n, "fact", "census CSV"))
    for q, n in sorted(summary["quartiles"].items()):
        claims.append(("EM-Q", "dev failures in %s of dev-parts size ranking" % q, n, "fact", "census CSV"))
    for cls, n in summary["w2_classes"].most_common():
        claims.append(("EM-W2", "dev failures w2 content class %s" % cls, n, "fact", "w2 join"))
    n_unknown = summary["versions"].get("unknown", 0)
    if G3_DEV_UNKNOWN_PARTS:
        est = round(n_unknown * G3_PRER15_R8_R14 / G3_DEV_UNKNOWN_PARTS)
        claims.append(
            (
                "EM-11",
                "inference: pre-R15 R8-R14 among dev unknown-version failures "
                "(n_unknown x %d/%d)" % (G3_PRER15_R8_R14, G3_DEV_UNKNOWN_PARTS),
                est,
                "inference",
                "EM-10 / EM-VER arithmetic",
            )
        )
    claims.append(
        (
            "EM-12",
            "dev failures whose sha has >1 manifest row (duplicate content)",
            len(summary["dups_multi_row"]),
            "fact",
            "manifest join",
        )
    )
    claims.append(
        (
            "EM-13",
            "dev failures with manifest copies>1",
            summary["copies_gt1"].get("copies>1", 0),
            "fact",
            "manifest join",
        )
    )
    return claims


def print_summary(summary):
    print("population: %d empty-mesh rows (%d dev)" % (summary["population_total"], summary["population_dev"]))
    print(
        "quartile base: %d manifest dev parts (report L2 parts %d); "
        "median size fail=%d all=%d"
        % (
            summary["dev_parts_total"],
            summary["dev_l2_parts_report"],
            summary["dev_parts_median_size"],
            summary["dev_parts_median_size_all"],
        )
    )
    top_fam = summary["families"].most_common(1)[0][0]
    cell = summary["cross_family"][top_fam]
    print(
        "top family %s: n=%d unknown=%d known=%d w2=%s"
        % (top_fam, cell["n"], cell["unknown"], cell["known"], dict(cell["w2_classes"]))
    )
    for title, counter in (
        ("directory families (dev)", summary["families"]),
        ("detected versions (dev)", summary["versions"]),
        ("size quartiles within dev parts (dev)", summary["quartiles"]),
        ("w2 content classes (dev)", summary["w2_classes"]),
        ("manifest copies (dev)", summary["copies_gt1"]),
    ):
        print("\n== %s ==" % title)
        for key, n in counter.most_common():
            print("  %4d  %s" % (n, key))
    print("\njoins: w2=%d w13=%d; dup multi-row=%d; dup in population=%d; w13 routes=%s" % (
        summary["w2_joined"],
        summary["w13_joined"],
        len(summary["dups_multi_row"]),
        len(summary["dups_in_pop"]),
        dict(summary["w13_routes"]),
    ))


def run(report_path, manifest_path, w2_path, w13_path, out_path, claims_path):
    with open(report_path, encoding="utf-8") as fh:
        report = json.load(fh)
    manifest_index = load_manifest(manifest_path)
    w2_index = load_index(w2_path)
    w13_index = load_index(w13_path, key="sha16")
    out_rows, summary = census(report, manifest_index, w2_index, w13_index)
    fieldnames = list(out_rows[0].keys())
    write_csv(out_path, out_rows, fieldnames)
    claims = claims_rows(out_rows, summary)
    write_csv(claims_path, claims, ["claim_id", "claim", "value", "status", "source"])
    print_summary(summary)
    print("\nwrote %s (%d rows)" % (out_path, len(out_rows)))
    print("wrote %s (%d claims)" % (claims_path, len(claims)))
    return out_rows, summary


def selftest():
    """Pins: family rule, quartile edges, duplicate flags, population filter,
    join empties — synthetic report/manifest, no corpus."""
    tmp = tempfile.mkdtemp(prefix="em-census-selftest-")
    report = {
        "files": [
            _row("aa01", "dev", "part", "V5R19SP0HF0", "dirA/x.CATPart", 100, "pass"),
            _row("bb02", "dev", "part", "V5R24SP0HF0", "dirB/y.CATPart", 200, "pass"),
            _row("cc03", "dev", "part", "unknown", "z.CATPart", 300, "pass"),
            _row("dd04", "dev", "part", "unknown", "sub/deep/w.CATPart", 400, "pass"),
            _row("ee05", "dev", "part", "unknown", "sub/deep/dup.CATPart", 500, "fail", "empty-mesh"),
            _row("ff06", "dev", "part", "unknown", "sub/deep/dup2.CATPart", 500, "fail", "empty-mesh"),
            _row("ab07", "dev", "part", "V5R19SP0HF0", "dirA/q.CATPart", 600, "fail", "empty-mesh"),
            _row("cd08", "dev", "part", "unknown", "z2.CATPart", 700, "fail", "missing-geometry-store"),
            _row("de09", "held-out", "part", "V5R19SP0HF0", "dirA/h.CATPart", 800, "fail", "empty-mesh"),
        ]
    }
    manifest_path = os.path.join(tmp, "manifest.csv")
    def msha(sha16):
        return sha16 + "0" * (64 - len(sha16))
    mrows = [
        ("aa01", "100", "dev", "V5R19SP0HF0", "repo1", "dirA/x.CATPart", "1"),
        ("bb02", "200", "dev", "V5R24SP0HF0", "repo1", "dirB/y.CATPart", "1"),
        ("cc03", "300", "dev", "", "repo2", "z.CATPart", "1"),
        ("dd04", "400", "dev", "", "repo2", "sub/deep/w.CATPart", "1"),
        ("ee05", "500", "dev", "", "repo2", "sub/deep/dup.CATPart", "1"),
        ("ee05", "500", "dev", "", "repo3", "same-content/dup.CATPart", "2"),
        ("ff06", "500", "dev", "", "repo2", "sub/deep/dup2.CATPart", "1"),
        ("ab07", "600", "dev", "V5R19SP0HF0", "repo1", "dirA/q.CATPart", "1"),
        ("cd08", "700", "dev", "", "repo2", "z2.CATPart", "1"),
        ("de09", "800", "held-out", "V5R19SP0HF0", "repo1", "dirA/h.CATPart", "1"),
    ]
    with open(manifest_path, "w", encoding="utf-8", newline="") as fh:
        fh.write("sha256,kind,size_bytes,split,detected_version,repo,path,copies\n")
        for sha16, size, split, ver, repo, path, copies in mrows:
            fh.write("%s,part,%s,%s,%s,%s,%s,%s\n" % (msha(sha16), size, split, ver, repo, path, copies))
    report_path = os.path.join(tmp, "report.json")
    with open(report_path, "w", encoding="utf-8") as fh:
        json.dump(report, fh)
    rows, summary = run(
        report_path,
        manifest_path,
        os.path.join(tmp, "missing-w2.csv"),
        os.path.join(tmp, "missing-w13.csv"),
        os.path.join(tmp, "out.csv"),
        os.path.join(tmp, "claims.csv"),
    )
    by_sha = {r["sha16"]: r for r in rows}
    assert summary["population_dev"] == 3, summary["population_dev"]
    assert summary["population_total"] == 4, summary["population_total"]
    assert summary["dev_parts_total"] == 8, summary["dev_parts_total"]
    assert by_sha["de09000000000000"]["family"] == "repo1/dirA"
    assert by_sha["ee05000000000000"]["family"] == "repo2/sub"
    assert by_sha["ff06000000000000"]["family"] == "repo2/sub"
    # Quartile edges: 8 dev parts; ranks 4/8=.5 -> Q3, 6/8=.75 -> Q4.
    assert by_sha["ee05000000000000"]["size_quartile_dev_parts"] == "Q3", by_sha["ee05000000000000"]
    assert by_sha["ab07000000000000"]["size_quartile_dev_parts"] == "Q4"
    # Held-out rows are outside the dev ranking.
    assert by_sha["de09000000000000"]["size_quartile_dev_parts"] == ""
    # Duplicates: same sha in two manifest rows.
    assert by_sha["ee05000000000000"]["dup_manifest_rows"] == 2
    assert by_sha["ab07000000000000"]["dup_manifest_rows"] == 1
    # Population filter: missing-geometry-store row excluded.
    assert all(r["sha16"] != "cd08000000000000" for r in rows)
    # Join empties: no w2/w13 files -> classes are not-in-baseline, zones blank.
    assert by_sha["ab07000000000000"]["w2_content_class"] == "not-in-w2-baseline"
    assert by_sha["ab07000000000000"]["w13_zone"] == ""
    print("selftest OK")
    return 0


def _row(sha16, split, kind, version, path, size, status, failed_check=None):
    l2 = {
        "status": status,
        "error_class": None,
        "error": None,
        "failed_check": failed_check,
        "vertex_count": 0,
        "triangle_count": 0,
        "degenerate_triangle_count": 0,
        "mesh": None,
        "bounding_box": None,
        "warnings": [],
    }
    return {
        "sha256": sha16 + "0" * (64 - len(sha16)),
        "split": split,
        "kind": kind,
        "detected_version": version,
        "path": path,
        "container_names": ["AppliCont", "CGMGeom"],
        "classification": "clean",
        "error": None,
        "l2": l2,
        "size_bytes": size,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--report", default=DEFAULT_REPORT)
    parser.add_argument("--manifest", default=DEFAULT_MANIFEST)
    parser.add_argument("--w2", default=DEFAULT_W2)
    parser.add_argument("--w13", default=DEFAULT_W13)
    parser.add_argument("--out", default=DEFAULT_OUT)
    parser.add_argument("--claims", default=DEFAULT_CLAIMS)
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)
    if args.selftest:
        return selftest()
    here = os.getcwd()
    if not os.path.isabs(args.report):
        args.report = os.path.join(ROOT, args.report)
    for attr in ("manifest", "w2", "w13", "out", "claims"):
        p = getattr(args, attr)
        if not os.path.isabs(p):
            setattr(args, attr, os.path.join(here if attr in ("out", "claims") else ROOT, p))
    run(args.report, args.manifest, args.w2, args.w13, args.out, args.claims)
    return 0


if __name__ == "__main__":
    sys.exit(main())
