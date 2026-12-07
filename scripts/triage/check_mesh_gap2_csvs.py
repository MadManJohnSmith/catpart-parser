#!/usr/bin/env python3
"""Hygiene and arithmetic check for the dyn-37 round-2 mesh-gap CSVs.

Validates the committed artifacts:

* ``docs/evidence/data/mesh-gap2-before-after.csv`` -- the round-2
  population (the round-1 open rows: 16 see-body + 1 mesh-records part)
  exported before/after the round-2 laws;
* ``docs/evidence/data/mesh-gap2-regression-sample.csv`` -- a NEW seeded
  40-part sample of currently-exporting dev parts (seed 37, the round-1
  sample excluded): the fail-closed guard, every row must be identical;
* ``docs/evidence/data/mesh-gap2-census.csv`` -- the per-part experiment
  census (see-body count-width / signature-optional columns, W17 pairing
  columns) whose cells the round-2 evidence note quotes.

Every number printed by ``--summary`` is a cell or arithmetic over the
committed CSVs; the evidence note quotes the same numbers.

Usage::

    python scripts/triage/check_mesh_gap2_csvs.py --selftest
    python scripts/triage/check_mesh_gap2_csvs.py
    python scripts/triage/check_mesh_gap2_csvs.py --summary
"""

from __future__ import annotations

import argparse
import csv
import sys
import tempfile
from collections import Counter
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_ROUND1_GAP = _REPO_ROOT / "docs/evidence/data/mesh-gap-before-after.csv"
DEFAULT_ROUND1_REG = _REPO_ROOT / "docs/evidence/data/mesh-gap-regression-sample.csv"
DEFAULT_GAP2 = _REPO_ROOT / "docs/evidence/data/mesh-gap2-before-after.csv"
DEFAULT_REG2 = _REPO_ROOT / "docs/evidence/data/mesh-gap2-regression-sample.csv"
DEFAULT_CENSUS = _REPO_ROOT / "docs/evidence/data/mesh-gap2-census.csv"

GAP_COLUMNS = (
    "source",
    "part_id",
    "rel_path",
    "structural_class",
    "triangles_before",
    "triangles_after",
    "face_groups_before",
    "face_groups_after",
    "closed_shell_before",
    "closed_shell_after",
    "outcome",
    "before_detail",
    "after_detail",
)
REG_COLUMNS = (
    "source",
    "part_id",
    "rel_path",
    "seed",
    "triangles_before",
    "triangles_after",
    "face_groups_before",
    "face_groups_after",
    "identical",
)
CENSUS_COLUMNS = (
    "source",
    "part_id",
    "rel_path",
    "structural_class",
    "node_magics",
    "ff_tokens",
    "walk_exact_widths",
    "header_sig",
    "sag_angle_adjacent",
    "shipped_token_exact",
    "leading_keep_nodes",
    "pool_groups",
    "container_reps",
    "container_points",
    "pool_pairs_exact",
    "multiregion_reps",
    "multiregion_triangles",
    "multiregion_degenerate",
    "merged_manifold",
)
SEEBODY_COLUMNS = (
    "node_magics",
    "ff_tokens",
    "walk_exact_widths",
    "header_sig",
    "sag_angle_adjacent",
    "shipped_token_exact",
    "leading_keep_nodes",
)
W17_COLUMNS = (
    "pool_groups",
    "container_reps",
    "container_points",
    "pool_pairs_exact",
    "multiregion_reps",
    "multiregion_triangles",
    "multiregion_degenerate",
    "merged_manifold",
)
CLASSES = ("mesh-records-undecoded", "see-body-records-unanchored")
OUTCOMES = frozenset({"fixed", "open", "unchanged", "regressed"})
REGRESSION_SAMPLE = 40


def _read(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        rows = list(reader)
        return list(reader.fieldnames or ()), rows


def _int(value: str, label: str, failures: list[str]) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        failures.append(f"{label}: not an integer: {value!r}")
        return None


def round2_ids(round1_gap: Path = DEFAULT_ROUND1_GAP) -> list[tuple[str, str, str]]:
    """The round-2 population ``(source, part_id, structural_class)``.

    Derived from the round-1 before/after CSV: every open row is round 2's
    part.  The class travels with the row.
    """
    _header, rows = _read(round1_gap)
    return [
        (row["source"], row["part_id"], row["structural_class"])
        for row in rows
        if row["outcome"] == "open"
    ]


def check_gap2(
    path: Path = DEFAULT_GAP2, round1_gap: Path = DEFAULT_ROUND1_GAP
) -> tuple[list[str], dict]:
    failures: list[str] = []
    header, rows = _read(path)
    if header != list(GAP_COLUMNS):
        return [f"gap2 header mismatch: {header}"], {}
    expected = {pid: cls for _s, pid, cls in round2_ids(round1_gap)}
    seen = set()
    fixed = Counter()
    open_parts = Counter()
    for index, row in enumerate(rows, start=2):
        label = f"gap2 line {index}"
        if row["part_id"] in seen:
            failures.append(f"{label}: duplicate part")
        seen.add(row["part_id"])
        if expected and row["part_id"] not in expected:
            failures.append(f"{label}: part not in the round-2 population")
        elif expected and expected[row["part_id"]] != row["structural_class"]:
            failures.append(f"{label}: class differs from the population")
        tb = _int(row["triangles_before"], label, failures)
        ta = _int(row["triangles_after"], label, failures)
        gb = _int(row["face_groups_before"], label, failures)
        ga = _int(row["face_groups_after"], label, failures)
        if row["outcome"] not in OUTCOMES:
            failures.append(f"{label}: unknown outcome {row['outcome']!r}")
        if tb is None or ta is None or gb is None or ga is None:
            continue
        # the round-1 premise carried forward: every round-2 part was
        # decoder-empty before.
        if tb != 0 or gb != 0:
            failures.append(f"{label}: before is not empty ({tb} triangles, {gb} groups)")
        if row["outcome"] == "fixed":
            if ta <= tb:
                failures.append(f"{label}: fixed but triangles {tb} -> {ta}")
            if ga < gb:
                failures.append(f"{label}: fixed but face groups {gb} -> {ga}")
            fixed[row["structural_class"]] += 1
        elif row["outcome"] in ("open", "unchanged"):
            if (ta, ga) != (tb, gb):
                failures.append(f"{label}: {row['outcome']} but counts changed")
            if row["outcome"] == "open":
                open_parts[row["structural_class"]] += 1
        elif row["outcome"] == "regressed":
            failures.append(f"{label}: regressed")
        for field in ("closed_shell_before", "closed_shell_after"):
            if row[field] not in ("True", "False", "n/a"):
                failures.append(f"{label}: bad {field} {row[field]!r}")
        if ta == 0 and row["closed_shell_after"] != "n/a":
            failures.append(f"{label}: empty after-mesh must read closed n/a")
    if expected and seen != set(expected):
        failures.append(
            f"gap2 population mismatch: {len(seen)} rows for {len(expected)} round-1 open parts"
        )
    return failures, {
        "rows": len(rows),
        "fixed": dict(fixed),
        "fixed_total": sum(fixed.values()),
        "open": dict(open_parts),
        "open_total": sum(open_parts.values()),
        "fixed_triangles": sum(int(r["triangles_after"]) for r in rows),
        "fixed_face_groups": sum(int(r["face_groups_after"]) for r in rows),
    }


def check_regression2(
    path: Path = DEFAULT_REG2, round1_reg: Path = DEFAULT_ROUND1_REG
) -> tuple[list[str], dict]:
    failures: list[str] = []
    header, rows = _read(path)
    if header != list(REG_COLUMNS):
        return [f"regression2 header mismatch: {header}"], {}
    round1 = set()
    if round1_reg.exists():
        _h, old = _read(round1_reg)
        round1 = {row["part_id"] for row in old}
    seeds = set()
    seen = set()
    for index, row in enumerate(rows, start=2):
        label = f"regression2 line {index}"
        if row["part_id"] in seen:
            failures.append(f"{label}: duplicate part")
        if row["part_id"] in round1:
            failures.append(f"{label}: part repeats the round-1 sample")
        seen.add(row["part_id"])
        seeds.add(row["seed"])
        tb = _int(row["triangles_before"], label, failures)
        ta = _int(row["triangles_after"], label, failures)
        gb = _int(row["face_groups_before"], label, failures)
        ga = _int(row["face_groups_after"], label, failures)
        if tb is None or ta is None or gb is None or ga is None:
            continue
        if tb <= 0:
            failures.append(f"{label}: sampled part did not export before ({tb})")
        if (tb, gb) != (ta, ga):
            failures.append(f"{label}: NOT identical ({tb},{gb}) -> ({ta},{ga})")
        if row["identical"] != "True":
            failures.append(f"{label}: identical={row['identical']!r}")
    if len(rows) != REGRESSION_SAMPLE:
        failures.append(f"regression2 rows {len(rows)} != {REGRESSION_SAMPLE}")
    if len(seeds) != 1:
        failures.append(f"regression2 carries several seeds: {sorted(seeds)}")
    identical = sum(
        1
        for row in rows
        if (row["triangles_before"], row["face_groups_before"])
        == (row["triangles_after"], row["face_groups_after"])
        and row["identical"] == "True"
    )
    return failures, {
        "rows": len(rows),
        "identical": identical,
        "seed": sorted(seeds),
        "triangles_total": sum(int(r["triangles_before"]) for r in rows),
        "face_groups_total": sum(int(r["face_groups_before"]) for r in rows),
    }


def check_census(
    path: Path = DEFAULT_CENSUS, gap2: Path = DEFAULT_GAP2
) -> tuple[list[str], dict]:
    failures: list[str] = []
    header, rows = _read(path)
    if header != list(CENSUS_COLUMNS):
        return [f"census header mismatch: {header}"], {}
    _h, gap_rows = _read(gap2)
    outcome = {row["part_id"]: row for row in gap_rows}
    seen = set()
    classes = Counter()
    widths = Counter()
    header_sig = 0
    adjacent = 0
    leading_keep = 0
    shipped_exact = 0
    node_magics = 0
    ff_tokens = 0
    pool_groups = 0
    container_reps = 0
    container_points = 0
    pool_pairs = 0
    merged_manifold = 0
    mr_triangles = 0
    mr_degenerate = 0
    for index, row in enumerate(rows, start=2):
        label = f"census line {index}"
        if row["part_id"] in seen:
            failures.append(f"{label}: duplicate part")
        seen.add(row["part_id"])
        cls = row["structural_class"]
        classes[cls] += 1
        if row["part_id"] not in outcome:
            failures.append(f"{label}: part not in the round-2 population")
        elif outcome[row["part_id"]]["structural_class"] != cls:
            failures.append(f"{label}: class differs from the population")
        if cls == "see-body-records-unanchored":
            if any(row[c] for c in W17_COLUMNS):
                failures.append(f"{label}: see-body row carries W17 columns")
            for column in ("node_magics", "ff_tokens", "header_sig", "sag_angle_adjacent",
                           "shipped_token_exact", "leading_keep_nodes"):
                if _int(row[column], f"{label} {column}", failures) is None:
                    continue
            cell = row["walk_exact_widths"]
            values = cell.split("|") if cell else []
            if values != [str(v) for v in sorted({int(v) for v in values})]:
                failures.append(f"{label}: widths not sorted unique: {cell!r}")
            for value in values:
                if value not in ("1", "2", "3", "4"):
                    failures.append(f"{label}: bad width {value!r}")
                widths[value] += 1
            if row["header_sig"] not in ("0", "1"):
                failures.append(f"{label}: bad header_sig {row['header_sig']!r}")
            header_sig += int(row["header_sig"] or 0)
            adjacent += int(row["sag_angle_adjacent"] or 0)
            leading_keep += int(row["leading_keep_nodes"] or 0)
            shipped_exact += int(row["shipped_token_exact"] or 0)
            node_magics += int(row["node_magics"] or 0)
            ff_tokens += int(row["ff_tokens"] or 0)
        else:
            if any(row[c] for c in SEEBODY_COLUMNS):
                failures.append(f"{label}: W17 row carries see-body columns")
            for column in W17_COLUMNS:
                if _int(row[column], f"{label} {column}", failures) is None:
                    continue
            pool_groups += int(row["pool_groups"] or 0)
            container_reps += int(row["container_reps"] or 0)
            container_points += int(row["container_points"] or 0)
            pool_pairs += int(row["pool_pairs_exact"] or 0)
            merged_manifold += int(row["merged_manifold"] or 0)
            mr_triangles += int(row["multiregion_triangles"] or 0)
            mr_degenerate += int(row["multiregion_degenerate"] or 0)
            if row["pool_pairs_exact"] and int(row["pool_pairs_exact"]) > int(
                row["container_reps"] or 0
            ):
                failures.append(f"{label}: more paired reps than container reps")
            # the adoption gate's two named failure reasons: a reading that
            # decodes but does not export must fail manifold or degenerate-free
            if row["part_id"] in outcome:
                exported = int(outcome[row["part_id"]]["triangles_after"] or 0)
                if exported == 0 and int(row["multiregion_triangles"] or 0) > 0:
                    if int(row["merged_manifold"] or 0) and not int(
                        row["multiregion_degenerate"] or 0
                    ):
                        failures.append(
                            f"{label}: multiregion reading is adoptable but not exported"
                        )
    if len(rows) != len(gap_rows):
        failures.append(f"census rows {len(rows)} != gap2 rows {len(gap_rows)}")
    eligible = sum(
        int(row["sag_angle_adjacent"] or 0)
        for row in rows
        if row["structural_class"] == "see-body-records-unanchored"
        and row["header_sig"] == "0"
    )
    return failures, {
        "rows": len(rows),
        "classes": dict(classes),
        "node_magics": node_magics,
        "ff_tokens": ff_tokens,
        "widths": dict(widths),
        "header_sig": header_sig,
        "sag_angle_adjacent": adjacent,
        "signature_optional_eligible": eligible,
        "shipped_token_exact": shipped_exact,
        "leading_keep_nodes": leading_keep,
        "pool_groups": pool_groups,
        "container_reps": container_reps,
        "container_points": container_points,
        "pool_pairs_exact": pool_pairs,
        "multiregion_triangles": mr_triangles,
        "multiregion_degenerate": mr_degenerate,
        "merged_manifold": merged_manifold,
    }


def summary_line() -> str:
    _f, gap = check_gap2()
    _f, reg = check_regression2()
    _f, census = check_census()
    return (
        f"round2 parts {gap['rows']}: fixed {gap['fixed_total']} "
        f"({gap['fixed_triangles']} triangles, {gap['fixed_face_groups']} face groups), "
        f"open {gap['open_total']}; "
        f"regression seed {reg['seed']} identical {reg['identical']}/{reg['rows']} "
        f"({reg['triangles_total']} triangles, {reg['face_groups_total']} face groups); "
        f"census see-body {census['classes'].get('see-body-records-unanchored', 0)} "
        f"node magics {census['node_magics']} ff tokens {census['ff_tokens']} "
        f"walk-exact widths {census['widths']} header sig {census['header_sig']} "
        f"sag/angle adjacent {census['sag_angle_adjacent']} "
        f"signature-optional eligible {census['signature_optional_eligible']} "
        f"leading keep {census['leading_keep_nodes']}; "
        f"W17 pool groups {census['pool_groups']} container reps "
        f"{census['container_reps']} points {census['container_points']} paired "
        f"{census['pool_pairs_exact']} multiregion triangles "
        f"{census['multiregion_triangles']} degenerate {census['multiregion_degenerate']} "
        f"manifold {census['merged_manifold']}"
    )


def _write(path: Path, header, rows) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=header)
        writer.writeheader()
        writer.writerows(rows)


def selftest() -> int:
    """The three checks on synthetic CSVs: clean passes, corruption fails."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        round1 = [
            {
                "source": "dev",
                "part_id": "p0",
                "rel_path": "corpus/p0.CATPart",
                "structural_class": "mesh-records-undecoded",
                "triangles_before": "0",
                "triangles_after": "0",
                "face_groups_before": "0",
                "face_groups_after": "0",
                "closed_shell_before": "n/a",
                "closed_shell_after": "n/a",
                "outcome": "open",
                "before_detail": "warn:no-surface-display",
                "after_detail": "warn:no-surface-display",
            },
            {
                "source": "dev",
                "part_id": "p1",
                "rel_path": "corpus/p1.CATPart",
                "structural_class": "see-body-records-unanchored",
                "triangles_before": "0",
                "triangles_after": "0",
                "face_groups_before": "0",
                "face_groups_after": "0",
                "closed_shell_before": "n/a",
                "closed_shell_after": "n/a",
                "outcome": "open",
                "before_detail": "warn:no-surface-display",
                "after_detail": "warn:no-surface-display",
            },
            {
                "source": "dev",
                "part_id": "p2",
                "rel_path": "corpus/p2.CATPart",
                "structural_class": "see-body-records-unanchored",
                "triangles_before": "0",
                "triangles_after": "9",
                "face_groups_before": "0",
                "face_groups_after": "1",
                "closed_shell_before": "n/a",
                "closed_shell_after": "False",
                "outcome": "fixed",
                "before_detail": "warn:no-surface-display",
                "after_detail": "warn:seebody-compact-face-gp-meshed,open-shell",
            },
        ]
        round1_csv = tmp / "round1.csv"
        _write(round1_csv, GAP_COLUMNS, round1)
        gap2 = []
        for row in round1[:2]:
            gap2.append(
                {
                    **row,
                    "triangles_after": "24" if row["part_id"] == "p1" else "0",
                    "face_groups_after": "1" if row["part_id"] == "p1" else "0",
                    "closed_shell_after": "False" if row["part_id"] == "p1" else "n/a",
                    "outcome": "fixed" if row["part_id"] == "p1" else "open",
                    "after_detail": (
                        "warn:seebody-compact-face-gp-meshed,open-shell"
                        if row["part_id"] == "p1"
                        else "warn:no-surface-display"
                    ),
                }
            )
        gap2_csv = tmp / "gap2.csv"
        _write(gap2_csv, GAP_COLUMNS, gap2)
        failures, summary = check_gap2(gap2_csv, round1_csv)
        assert failures == [], failures
        assert summary["fixed_total"] == 1 and summary["open_total"] == 1
        corrupt = [dict(r) for r in gap2]
        corrupt[1]["triangles_after"] = "0"
        corrupt[1]["face_groups_after"] = "0"
        _write(gap2_csv, GAP_COLUMNS, corrupt)
        failures, _summary = check_gap2(gap2_csv, round1_csv)
        assert any("fixed but triangles" in f for f in failures), failures
        _write(gap2_csv, GAP_COLUMNS, gap2)

        reg = [
            {
                "source": "dev",
                "part_id": f"r{i:02d}",
                "rel_path": f"corpus/r{i:02d}.CATPart",
                "seed": "37",
                "triangles_before": "10",
                "triangles_after": "10",
                "face_groups_before": "2",
                "face_groups_after": "2",
                "identical": "True",
            }
            for i in range(REGRESSION_SAMPLE)
        ]
        round1_reg = tmp / "round1-reg.csv"
        _write(
            round1_reg,
            REG_COLUMNS,
            [{**reg[0], "part_id": "old"}],
        )
        reg_csv = tmp / "reg2.csv"
        _write(reg_csv, REG_COLUMNS, reg)
        failures, summary = check_regression2(reg_csv, round1_reg)
        assert failures == [], failures
        assert summary["identical"] == REGRESSION_SAMPLE
        changed = [dict(r) for r in reg]
        changed[0]["triangles_after"] = "9"
        _write(reg_csv, REG_COLUMNS, changed)
        failures, _summary = check_regression2(reg_csv, round1_reg)
        assert any("NOT identical" in f for f in failures), failures
        _write(reg_csv, REG_COLUMNS, reg)

        census = []
        for row in gap2:
            out = {column: "" for column in CENSUS_COLUMNS}
            out.update(
                source=row["source"],
                part_id=row["part_id"],
                rel_path=row["rel_path"],
                structural_class=row["structural_class"],
            )
            if row["structural_class"] == "see-body-records-unanchored":
                out.update(
                    node_magics="1",
                    ff_tokens="1",
                    walk_exact_widths="1",
                    header_sig="1",
                    sag_angle_adjacent="1",
                    shipped_token_exact="1",
                    leading_keep_nodes="1",
                )
            else:
                out.update(
                    pool_groups="3",
                    container_reps="3",
                    container_points="9",
                    pool_pairs_exact="3",
                    multiregion_reps="3",
                    multiregion_triangles="12",
                    multiregion_degenerate="1",
                    merged_manifold="0",
                )
            census.append(out)
        census_csv = tmp / "census.csv"
        _write(census_csv, CENSUS_COLUMNS, census)
        failures, summary = check_census(census_csv, gap2_csv)
        assert failures == [], failures
        assert summary["widths"] == {"1": 1}
        bad = [dict(r) for r in census]
        for row in bad:
            if row["structural_class"] == "mesh-records-undecoded":
                row["merged_manifold"] = "1"
                row["multiregion_degenerate"] = "0"
                row["multiregion_triangles"] = "12"
        _write(census_csv, CENSUS_COLUMNS, bad)
        failures, _summary = check_census(census_csv, gap2_csv)
        assert any("adoptable but not exported" in f for f in failures), failures
    print("selftest ok")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--round1-gap", type=Path, default=DEFAULT_ROUND1_GAP)
    parser.add_argument("--round1-regression", type=Path, default=DEFAULT_ROUND1_REG)
    parser.add_argument("--gap2", type=Path, default=DEFAULT_GAP2)
    parser.add_argument("--regression2", type=Path, default=DEFAULT_REG2)
    parser.add_argument("--census", type=Path, default=DEFAULT_CENSUS)
    parser.add_argument("--summary", action="store_true")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)
    if args.selftest:
        return selftest()
    failures = []
    for check, path in (
        (lambda: check_gap2(args.gap2, args.round1_gap), args.gap2),
        (
            lambda: check_regression2(args.regression2, args.round1_regression),
            args.regression2,
        ),
        (lambda: check_census(args.census, args.gap2), args.census),
    ):
        if not path.exists():
            failures.append(f"{path}: missing")
            continue
        check_failures, _summary = check()
        failures.extend(check_failures)
    if failures:
        for failure in failures:
            print(f"FAIL {failure}", file=sys.stderr)
        return 1
    if args.summary:
        print(summary_line())
    else:
        print("mesh-gap2 CSVs ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
