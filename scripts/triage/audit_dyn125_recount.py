#!/usr/bin/env python3
"""Independent recount audit of the dyn-125 full-Dev exact STEP measurement."""

from __future__ import annotations

import argparse
import csv
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
PARTS = DATA / "dyn-125-dev-parts.csv"
TAXONOMY = DATA / "dyn-125-dev-taxonomy.csv"
SUMMARY = DATA / "dyn-125-dev-summary.csv"
VOLUME_STRATA = DATA / "dyn-125-volume-strata.csv"

CURVED_COLUMNS = ("n_cylinders", "n_cones", "n_spheres", "n_tori")


def read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), [dict(row) for row in reader]


def is_curved(row: dict[str, str]) -> bool:
    curved = sum(int(row[c] or 0) for c in CURVED_COLUMNS) + int(row["n_other_surfaces"] or 0)
    return curved > 0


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
    parser.add_argument("--parts", type=Path, default=PARTS)
    parser.add_argument("--taxonomy", type=Path, default=TAXONOMY)
    parser.add_argument("--summary", type=Path, default=SUMMARY)
    parser.add_argument("--volume-strata", type=Path, default=VOLUME_STRATA)
    parser.add_argument("--out", type=Path, default=DATA / "dyn-147-dyn125-recount-checks.csv")
    args = parser.parse_args()

    audit = Audit()

    _header, parts = read_csv(args.parts)
    n = len(parts)

    audit.add("population", "total dev part rows", 1381, n)
    ids = [r["sha256"] for r in parts]
    audit.add("population", "unique sha256", n, len(set(ids)))
    statuses = Counter(r["status"] for r in parts)
    audit.add("population", "exact_ok count", 530, statuses.get("exact_ok", 0))
    audit.add("population", "emitter_refused count", 813, statuses.get("emitter_refused", 0))
    audit.add("population", "validation_failed count", 33, statuses.get("validation_failed", 0))
    audit.add("population", "error (timeout) count", 5, statuses.get("error", 0))

    exact = [r for r in parts if r["status"] == "exact_ok"]
    planar = sum(1 for r in exact if not is_curved(r))
    curved = sum(1 for r in exact if is_curved(r))
    audit.add("planar_curved", "all-planar exact rows", 88, planar)
    audit.add("planar_curved", "curved exact rows", 442, curved)
    audit.add("planar_curved", "planar + curved == exact_ok", 530, planar + curved)

    strata_expected = {"le_1e-6": 120, "le_1e-4": 75, "le_1e-3": 160, "le_1e-2": 125, "le_1e-1": 47, "gt_1e-1": 3}
    bounds = [("le_1e-6", 0.0, 1e-6), ("le_1e-4", 1e-6, 1e-4), ("le_1e-3", 1e-4, 1e-3),
              ("le_1e-2", 1e-3, 1e-2), ("le_1e-1", 1e-2, 1e-1), ("gt_1e-1", 1e-1, None)]
    strata_observed = {}
    for name, low, high in bounds:
        vals = []
        for r in exact:
            v = float(r["rel_volume_err"])
            inside_low = v >= low if low == 0.0 else v > low
            if inside_low and (high is None or v <= high):
                vals.append(v)
        strata_observed[name] = len(vals)
        audit.add("volume_strata", "stratum " + name, strata_expected[name], len(vals))
    audit.add("volume_strata", "strata sum == exact_ok", 530, sum(strata_observed.values()))
    max_err = max(float(r["rel_volume_err"]) for r in exact)
    audit.add("volume_strata", "max rel_volume_err", 0.110721, round(max_err, 6))

    tols = [float(r["volume_tol_rel"]) for r in exact]
    audit.add("tolerance", "max applied tolerance on exact row", 8.617412, round(max(tols), 6))
    planar_tols = {round(float(r["volume_tol_rel"]), 12) for r in exact if not is_curved(r)}
    audit.add("tolerance", "all-planar exact rows use 1e-6", {1e-6}, planar_tols)
    curved_tols = [float(r["volume_tol_rel"]) for r in exact if is_curved(r)]
    audit.add("tolerance", "smallest curved applied tolerance", 0.0001, min(curved_tols))
    all_within = all(
        float(r["rel_volume_err"]) <= float(r["volume_tol_rel"]) + 1e-12
        and float(r["max_vertex_dist_mm"]) <= 1e-3
        for r in exact
    )
    audit.add("tolerance", "all 530 exact satisfy rel_err<=tol and dist<=1e-3", True, all_within)

    movement = Counter()
    for r in parts:
        w, c = r["wave5_status"], r["status"]
        if w == "exact_ok":
            movement["retained_exact" if c == "exact_ok" else "lost"] += 1
        elif c == "exact_ok":
            movement["gained"] += 1
        else:
            movement["still_failing"] += 1
    audit.add("movement", "retained_exact", 502, movement["retained_exact"])
    audit.add("movement", "gained", 28, movement["gained"])
    audit.add("movement", "lost", 0, movement["lost"])
    audit.add("movement", "still_failing", 851, movement["still_failing"])

    note_figures = {
        "census closed-shell exact 525": (525, sum(1 for r in parts if r["status"] == "exact_ok" and r["census_band"] != "no_closed_shell")),
        "census closed-shell denom 992": (992, sum(1 for r in parts if r["census_band"] != "no_closed_shell")),
        "pilot 441": (441, sum(1 for r in parts if r["status"] == "exact_ok" and r["pilot_slice"] == "1")),
        "pilot denom 477": (477, sum(1 for r in parts if r["pilot_slice"] == "1")),
        "band planar_only exact 88": (88, sum(1 for r in parts if r["status"] == "exact_ok" and r["census_band"] == "planar_only")),
        "band planar_only denom 92": (92, sum(1 for r in parts if r["census_band"] == "planar_only")),
        "band planar_cyl exact 353": (353, sum(1 for r in parts if r["status"] == "exact_ok" and r["census_band"] == "planar_cyl")),
        "band planar_cyl denom 385": (385, sum(1 for r in parts if r["census_band"] == "planar_cyl")),
        "band unfit_bspline exact 3": (3, sum(1 for r in parts if r["status"] == "exact_ok" and r["census_band"] == "unfit_with_bspline_bytes")),
        "band unfit_bspline denom 206": (206, sum(1 for r in parts if r["census_band"] == "unfit_with_bspline_bytes")),
        "band unfit_other exact 81": (81, sum(1 for r in parts if r["status"] == "exact_ok" and r["census_band"] == "unfit_other")),
        "band unfit_other denom 309": (309, sum(1 for r in parts if r["census_band"] == "unfit_other")),
        "no closed shell decoded ok exact 5": (5, sum(1 for r in parts if r["status"] == "exact_ok" and r["census_band"] == "no_closed_shell" and r["census_status"] == "ok")),
        "no closed shell decoded ok denom 360": (360, sum(1 for r in parts if r["census_band"] == "no_closed_shell" and r["census_status"] == "ok")),
        "no closed shell export error exact 0": (0, sum(1 for r in parts if r["status"] == "exact_ok" and r["census_band"] == "no_closed_shell" and r["census_status"] == "error")),
        "no closed shell export error denom 29": (29, sum(1 for r in parts if r["census_band"] == "no_closed_shell" and r["census_status"] == "error")),
        "magic_ok=no exact 0": (0, sum(1 for r in parts if r["status"] == "exact_ok" and r["magic_ok"] == "no")),
        "magic_ok=no denom 4": (4, sum(1 for r in parts if r["magic_ok"] == "no")),
        "open shell rescue exact 2": (2, sum(1 for r in parts if r["status"] == "exact_ok" and r["open_shell_rescue"] == "1")),
        "open shell rescue denom 68": (68, sum(1 for r in parts if r["open_shell_rescue"] == "1")),
    }
    for desc, (exp, obs) in note_figures.items():
        audit.add("note_figure", desc, exp, obs)

    cause_checks = {
        "emitter_refused no-closed-shell": (311, sum(1 for r in parts if r["primary_cause"] == "no-closed-shell")),
        "emitter_refused unfitted-faces": (298, sum(1 for r in parts if r["primary_cause"] == "unfitted-faces")),
        "emitter_refused edge-spline-exceeded": (134, sum(1 for r in parts if r["primary_cause"] == "edge-spline-exceeded")),
        "validation_failed BRepCheck_CheckFail": (12, sum(1 for r in parts if r["status"] == "validation_failed" and r["primary_cause"] == "BRepCheck_CheckFail")),
        "validation_failed rule3": (12, sum(1 for r in parts if r["status"] == "validation_failed" and r["primary_cause"] == "rule3")),
        "validation_failed rule1": (7, sum(1 for r in parts if r["status"] == "validation_failed" and r["primary_cause"] == "rule1")),
        "validation_failed rule2": (2, sum(1 for r in parts if r["status"] == "validation_failed" and r["primary_cause"] == "rule2")),
        "error timeout": (5, sum(1 for r in parts if r["status"] == "error")),
    }
    for desc, (exp, obs) in cause_checks.items():
        audit.add("cause_count", desc, exp, obs)

    _h, tax_rows = read_csv(args.taxonomy)
    total = n
    counts: Counter[tuple[str, str]] = Counter()
    samples: dict[tuple[str, str], list[str]] = {}
    for r in parts:
        key = (r["status"], r["primary_cause"])
        counts[key] += 1
        bucket = samples.setdefault(key, [])
        if len(bucket) < 5:
            bucket.append(r["sha256"])
    ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0][0], item[0][1]))
    recomputed_tax = []
    for (status, cause), count in ordered:
        recomputed_tax.append({
            "status": status,
            "primary_cause": cause,
            "count": str(count),
            "pct": "%0.4f" % (count / total * 100.0),
            "sample_part_ids": ";".join(samples[(status, cause)]),
        })
    audit.add("taxonomy_table", "taxonomy row count", len(tax_rows), len(recomputed_tax))
    tax_match = (
        [(r["status"], r["primary_cause"], r["count"], r["pct"]) for r in tax_rows]
        == [(r["status"], r["primary_cause"], r["count"], r["pct"]) for r in recomputed_tax]
    )
    audit.add("taxonomy_table", "taxonomy rows match recomputation", True, tax_match)
    audit.add("taxonomy_table", "taxonomy total count", n, sum(int(r["count"]) for r in tax_rows))

    _h, sum_rows = read_csv(args.summary)

    def pop_row(name, selected):
        sel = list(selected)
        attempted = len(sel)
        exactc = sum(1 for r in sel if r["status"] == "exact_ok")
        wave5 = sum(1 for r in sel if r["wave5_status"] == "exact_ok")
        return {
            "row": name,
            "denominator": str(attempted),
            "attempted": str(attempted),
            "exact_ok": str(exactc),
            "pct": "%0.4f" % (exactc / attempted * 100.0) if attempted else "0.0000",
            "wave5_exact_ok": str(wave5),
            "wave5_pct": "%0.4f" % (wave5 / attempted * 100.0) if attempted else "0.0000",
            "delta": str(exactc - wave5),
        }

    closed_rows = [r for r in parts if r["census_band"] != "no_closed_shell"]
    pilot_rows = [r for r in parts if r["pilot_slice"] == "1"]
    recomputed_summary = []
    recomputed_summary.append(pop_row("all_dev_parts", parts))
    recomputed_summary.append(pop_row("census_closed_shell_population", closed_rows))
    recomputed_summary.append(pop_row("pilot_planar_ceiling_slice", pilot_rows))
    for band in ("planar_only", "planar_cyl", "unfit_with_bspline_bytes", "unfit_other"):
        recomputed_summary.append(pop_row("band_" + band, [r for r in parts if r["census_band"] == band]))
    recomputed_summary.append(pop_row("band_no_closed_shell", [r for r in parts if r["census_band"] == "no_closed_shell"]))
    recomputed_summary.append(pop_row("band_no_closed_shell_decoded_ok", [r for r in parts if r["census_band"] == "no_closed_shell" and r["census_status"] == "ok"]))
    recomputed_summary.append(pop_row("band_no_closed_shell_export_error", [r for r in parts if r["census_band"] == "no_closed_shell" and r["census_status"] == "error"]))
    recomputed_summary.append(pop_row("manifest_magic_ok_no", [r for r in parts if r["magic_ok"] == "no"]))
    recomputed_summary.append(pop_row("open_shell_rescue_candidates", [r for r in parts if r["open_shell_rescue"] == "1"]))
    recomputed_summary.append(pop_row("census_export_errors", [r for r in parts if r["census_status"] == "error"]))

    audit.add("summary_table", "summary row count", len(sum_rows), len(recomputed_summary))
    summary_match = True
    if len(sum_rows) != len(recomputed_summary):
        summary_match = False
    else:
        for a, b in zip(sum_rows, recomputed_summary):
            for field in ("row", "denominator", "attempted", "exact_ok", "pct", "wave5_exact_ok", "wave5_pct", "delta"):
                if a.get(field) != b.get(field):
                    summary_match = False
                    break
            if not summary_match:
                break
    audit.add("summary_table", "summary rows match recomputation", True, summary_match)

    _h, vs_rows = read_csv(args.volume_strata)
    recomputed_vs = []
    for name, low, high in bounds:
        vals = []
        for r in exact:
            v = float(r["rel_volume_err"])
            inside_low = v >= low if low == 0.0 else v > low
            if inside_low and (high is None or v <= high):
                vals.append(v)
        recomputed_vs.append({"stratum": name, "count": str(len(vals))})
    vs_match = (
        [(r["stratum"], r["count"]) for r in vs_rows]
        == [(r["stratum"], r["count"]) for r in recomputed_vs]
    )
    audit.add("volume_strata_table", "volume strata rows match recomputation", True, vs_match)
    audit.add("volume_strata_table", "volume strata row count", len(vs_rows), len(recomputed_vs))

    audit.write(args.out)

    print("dyn-125 recount audit: %d rows, %d checks, %d mismatches" % (len(parts), len(audit.checks), len(audit.failures)))
    print("output: %s" % args.out)
    if audit.failures:
        print("MISMATCHES:")
        for c in audit.failures:
            print("  %s %s: %s expected=%s observed=%s" % (c["check_id"], c["category"], c["description"], c["expected"], c["observed"]))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
