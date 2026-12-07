#!/usr/bin/env python3
"""Check the dyn-27 unfitted-face taxonomy CSVs (arithmetic + provenance).

The family is three committed CSVs derived from the runtime JSONL of
``diag_unfitted_faces.py``:

* ``unfitted-faces-per-part.csv`` -- one row per part of the population
  (dev parts in the two ``unfit_*`` ceiling bands with >= 1 closed shell),
  with the rejected-face counts, areas and per-family tallies;
* ``unfitted-faces-families.csv`` -- one row per surface family: faces,
  parts, area and "parts unlocked if this family alone were supported"
  (plus the marginal over the already-supported baseline);
* ``unfitted-faces-greedy-curve.csv`` -- the greedy build order over the
  emitter capabilities (cone, sphere, torus, bspline) with the cumulative
  surface-unlocked count and the optimistic exact-valid upper bound.

This checker re-derives every aggregate from the per-part CSV and the
committed wave-4 parts CSV (the population source), so no prose figure
can drift from the data:

1. all files parse at a constant width with clean fields;
2. the per-part population is exactly the unfit-band closed-shell rows of
   ``exact-step-wave4-dev-parts.csv`` (both bands, no extras);
3. per-part rows are internally consistent (families <-> counts, counts
   sum to the rejected faces, areas sum, share in [0, 1], the
   B-spline-class flag matches the family set);
4. the family table equals the recomputation over the per-part rows,
   including ``parts_unlocked_alone`` and its marginal;
5. the greedy curve equals the deterministic greedy replay (same tie
   break), the cumulative counts are monotone, and the upper bound is
   ``409 + (unlocked - baseline)`` against the 992 closed-shell
   denominator and the 1,381 all-dev denominator.

``--summary`` prints the exact numbers quoted by the evidence note;
``--selftest`` pins each discriminating edge on a synthetic fixture
(duplicate part, unknown family, count/area drift, unlocked drift,
greedy order drift, upper-bound drift, population drift).
"""

from __future__ import annotations

import argparse
import csv
import io
import tempfile
from pathlib import Path
from typing import Any, Iterable, Sequence

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
PER_PART = DATA / "unfitted-faces-per-part.csv"
FAMILIES_CSV = DATA / "unfitted-faces-families.csv"
GREEDY = DATA / "unfitted-faces-greedy-curve.csv"
WAVE4_PARTS = DATA / "exact-step-wave4-dev-parts.csv"

PER_PART_HEADER = (
    "sha256",
    "ceiling_class",
    "wave4_cause",
    "status",
    "closed_restriction",
    "n_groups",
    "n_refined_groups",
    "n_rejected_all",
    "n_rejected_closed",
    "n_solid_components",
    "rejected_area_mm2",
    "total_area_mm2",
    "rejected_area_share",
    "families",
    "best_family",
    "family_counts",
    "family_area_mm2",
    "ambiguous_faces",
    "none_faces",
    "blocked_regardless",
    "elapsed_s",
    "detail",
)
FAMILIES_HEADER = (
    "family",
    "class",
    "n_faces",
    "n_parts",
    "parts_unlocked_alone",
    "marginal_unlocked",
    "area_mm2",
    "area_share_pct",
)
GREEDY_HEADER = (
    "step",
    "capability",
    "families_covered",
    "supported_capabilities",
    "parts_surface_unlocked",
    "newly_unlocked",
    "gain_upper_bound",
    "upper_bound_exact_valid",
    "pct_of_closed_shell_992",
    "pct_of_all_dev_1381",
)

UNFIT_BANDS = ("unfit_with_bspline_bytes", "unfit_other")
FAMILY_ORDER = (
    "plane",
    "cylinder",
    "cone",
    "sphere",
    "torus",
    "revolution",
    "bspline",
)
FAMILIES = FAMILY_ORDER + ("none",)
BASELINE_FAMILIES = ("plane", "cylinder")
BSPLINE_CLASS = ("revolution", "bspline")
CAPABILITIES = (
    ("cone", ("cone",)),
    ("sphere", ("sphere",)),
    ("torus", ("torus",)),
    ("bspline", ("revolution", "bspline")),
)
FAMILY_CLASS = {
    "plane": "baseline",
    "cylinder": "baseline",
    "cone": "analytic",
    "sphere": "analytic",
    "torus": "analytic",
    "revolution": "bspline-class",
    "bspline": "bspline-class",
    "none": "unclassified",
}
STATUS_PREFIXES = ("analyzed", "timeout", "error:")


# ---------------------------------------------------------------------------
# Parsing / shared helpers
# ---------------------------------------------------------------------------


def read_rows(path: Path) -> tuple[tuple[str, ...], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        header = tuple(reader.fieldnames or ())
        rows = [dict(row) for row in reader]
    return header, rows


def check_file(path: Path, header: tuple[str, ...] | None = None) -> list[str]:
    """Width/whitespace/header check shared by the three CSVs."""
    failures: list[str] = []
    text = path.read_text(encoding="utf-8")
    raw = list(csv.reader(io.StringIO(text)))
    if not raw:
        return [f"{path.name}: empty"]
    width = len(raw[0])
    if header is not None and tuple(raw[0]) != header:
        failures.append(f"{path.name}: header {tuple(raw[0])} != expected {header}")
    for line_number, row in enumerate(raw):
        if len(row) != width:
            failures.append(
                f"{path.name}: row {line_number} has {len(row)} fields, "
                f"header has {width}"
            )
        for field in row:
            if field != field.strip():
                failures.append(
                    f"{path.name}: row {line_number} field has stray whitespace"
                )
                break
    return failures


def _flag_ok(value: str | None) -> bool:
    return value in ("", "0", "1")


def _as_int(value: str, label: str, failures: list[str]) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        failures.append(f"{label}: {value!r} not an int")
        return None


def _as_float(value: str, label: str, failures: list[str]) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        failures.append(f"{label}: {value!r} not a number")
        return None


def decode_family_map(
    text: str, label: str, failures: list[str], *, digits: int = 0
) -> dict[str, float]:
    result: dict[str, float] = {}
    if not text:
        return result
    for chunk in text.split(";"):
        family, _, raw = chunk.partition("=")
        if family not in FAMILIES or not raw:
            failures.append(f"{label}: bad family field {chunk!r}")
            continue
        try:
            value = float(raw)
        except ValueError:
            failures.append(f"{label}: {chunk!r} not numeric")
            continue
        if value < 0:
            failures.append(f"{label}: negative {chunk!r}")
        if digits == 0 and value != int(value):
            failures.append(f"{label}: non-integer {chunk!r}")
        result[family] = value
    return result


def family_set(row: dict[str, str]) -> set[str]:
    return {chunk for chunk in (row.get("families") or "").split(";") if chunk}


def covered(families: Iterable[str], supported: Iterable[str]) -> bool:
    return set(families) <= set(supported)


def capability_covered(capability: str) -> set[str]:
    for name, families in CAPABILITIES:
        if name == capability:
            return set(families)
    return set()


# ---------------------------------------------------------------------------
# Population: the unfit-band closed-shell rows of the wave-4 parts CSV
# ---------------------------------------------------------------------------


def wave4_population(path: Path = WAVE4_PARTS) -> dict[str, dict[str, str]]:
    _header, rows = read_rows(path)
    population: dict[str, dict[str, str]] = {}
    for row in rows:
        if row.get("ceiling_class") not in UNFIT_BANDS:
            continue
        try:
            closed = int(row.get("closed_shells") or 0)
        except ValueError:
            closed = 0
        if closed <= 0:
            continue
        population[row["sha256"]] = row
    return population


def wave4_denominators(path: Path = WAVE4_PARTS) -> dict[str, int]:
    _header, rows = read_rows(path)
    return {
        "all_dev": len(rows),
        "closed_shell": sum(
            1 for row in rows if row.get("ceiling_class") != "no_closed_shell"
        ),
        "exact": sum(1 for row in rows if row.get("status") == "exact_ok"),
    }


# ---------------------------------------------------------------------------
# Per-part rows
# ---------------------------------------------------------------------------


def analysed_parts(rows: Iterable[dict[str, str]]) -> list[dict[str, str]]:
    return [row for row in rows if row.get("status") == "analyzed"]


def check_per_part(
    rows: Sequence[dict[str, str]], population: dict[str, dict[str, str]]
) -> list[str]:
    failures: list[str] = []
    seen: set[str] = set()
    for row in rows:
        part = (row.get("sha256") or "").strip()
        label = part[:12] or "?"
        if not part:
            failures.append("part row with empty sha256")
            continue
        if part in seen:
            failures.append(f"part {label}: duplicate sha256")
        seen.add(part)
        source = population.get(part)
        if source is None:
            failures.append(f"part {label}: not an unfit-band closed-shell part")
            continue
        if row.get("ceiling_class") != source.get("ceiling_class"):
            failures.append(
                f"part {label}: ceiling_class {row.get('ceiling_class')!r} != "
                f"wave-4 {source.get('ceiling_class')!r}"
            )
        if row.get("wave4_cause") != source.get("primary_cause"):
            failures.append(
                f"part {label}: wave4_cause {row.get('wave4_cause')!r} != "
                f"wave-4 {source.get('primary_cause')!r}"
            )
        status = row.get("status") or ""
        if not status.startswith(STATUS_PREFIXES):
            failures.append(f"part {label}: unknown status {status!r}")
        if not _flag_ok(row.get("blocked_regardless")):
            failures.append(f"part {label}: blocked_regardless not 0/1")
        families = family_set(row)
        unknown = families - set(FAMILIES)
        if unknown:
            failures.append(f"part {label}: unknown families {sorted(unknown)}")
        if status != "analyzed":
            if families or row.get("family_counts"):
                failures.append(f"part {label}: {status} row carries family data")
            continue
        counts = decode_family_map(
            row.get("family_counts", ""), f"part {label} family_counts", failures
        )
        areas = decode_family_map(
            row.get("family_area_mm2", ""),
            f"part {label} family_area_mm2",
            failures,
            digits=6,
        )
        if families != set(counts):
            failures.append(
                f"part {label}: families {sorted(families)} != "
                f"count keys {sorted(counts)}"
            )
        n_rejected_closed = _as_int(
            row.get("n_rejected_closed", ""), f"part {label} n_rejected_closed", failures
        )
        n_rejected_all = _as_int(
            row.get("n_rejected_all", ""), f"part {label} n_rejected_all", failures
        )
        if n_rejected_closed is not None and counts:
            if int(sum(counts.values())) != n_rejected_closed:
                failures.append(
                    f"part {label}: family counts {int(sum(counts.values()))} != "
                    f"n_rejected_closed {n_rejected_closed}"
                )
        if (
            n_rejected_closed is not None
            and n_rejected_all is not None
            and n_rejected_closed > n_rejected_all
        ):
            failures.append(
                f"part {label}: n_rejected_closed {n_rejected_closed} > "
                f"n_rejected_all {n_rejected_all}"
            )
        rejected = _as_float(
            row.get("rejected_area_mm2", ""), f"part {label} rejected_area", failures
        )
        total = _as_float(
            row.get("total_area_mm2", ""), f"part {label} total_area", failures
        )
        share = _as_float(
            row.get("rejected_area_share", ""), f"part {label} area_share", failures
        )
        if rejected is not None and areas:
            if abs(sum(areas.values()) - rejected) > 1e-6:
                failures.append(
                    f"part {label}: family areas {sum(areas.values()):.6f} != "
                    f"rejected_area {rejected:.6f}"
                )
        if rejected is not None and total is not None and share is not None:
            expected_share = rejected / total if total else 0.0
            if abs(share - expected_share) > 1e-6:
                failures.append(
                    f"part {label}: rejected_area_share {share} != "
                    f"{expected_share:.6f}"
                )
            if not 0.0 <= share <= 1.0:
                failures.append(f"part {label}: rejected_area_share outside [0, 1]")
        blocked = "1" if families & set(BSPLINE_CLASS) else "0"
        if row.get("blocked_regardless") != blocked:
            failures.append(
                f"part {label}: blocked_regardless {row.get('blocked_regardless')} "
                f"!= {blocked} from the family set"
            )
        none_faces = _as_int(row.get("none_faces", ""), f"part {label} none_faces", failures)
        if none_faces is not None and none_faces != int(counts.get("none", 0)):
            failures.append(
                f"part {label}: none_faces {none_faces} != family count "
                f"{int(counts.get('none', 0))}"
            )
        best = row.get("best_family") or ""
        if counts and best not in counts:
            failures.append(f"part {label}: best_family {best!r} not in the set")
        if not counts and best:
            failures.append(f"part {label}: best_family {best!r} without faces")
    missing = set(population) - seen
    if missing:
        failures.append(
            f"population: {len(missing)} unfit closed-shell parts missing "
            f"(e.g. {sorted(missing)[0][:12]})"
        )
    return failures


# ---------------------------------------------------------------------------
# Family table and unlocked counts
# ---------------------------------------------------------------------------


def baseline_unlocked(parts: Sequence[dict[str, str]]) -> int:
    return sum(1 for row in parts if covered(family_set(row), BASELINE_FAMILIES))


def single_family_unlocked(parts: Sequence[dict[str, str]], family: str) -> int:
    if family == "none":
        return 0
    return sum(
        1
        for row in parts
        if covered(family_set(row), {*BASELINE_FAMILIES, family})
    )


def families_from_parts(parts: Sequence[dict[str, str]]) -> list[dict[str, str]]:
    faces = {family: 0 for family in FAMILIES}
    area = {family: 0.0 for family in FAMILIES}
    present = {family: 0 for family in FAMILIES}
    for row in parts:
        if row.get("status") != "analyzed":
            continue
        counts = {family: 0 for family in FAMILIES}
        areas = {family: 0.0 for family in FAMILIES}
        for chunk in (row.get("family_counts") or "").split(";"):
            if chunk:
                family, _, raw = chunk.partition("=")
                counts[family] = int(float(raw))
        for chunk in (row.get("family_area_mm2") or "").split(";"):
            if chunk:
                family, _, raw = chunk.partition("=")
                areas[family] = float(raw)
        for family in FAMILIES:
            faces[family] += counts[family]
            area[family] += areas[family]
            if counts[family] > 0:
                present[family] += 1
    total = sum(area.values())
    baseline = baseline_unlocked(parts)
    result: list[dict[str, str]] = []
    for family in FAMILIES:
        alone = single_family_unlocked(parts, family)
        result.append(
            {
                "family": family,
                "class": FAMILY_CLASS[family],
                "n_faces": str(faces[family]),
                "n_parts": str(present[family]),
                "parts_unlocked_alone": str(alone),
                "marginal_unlocked": str(max(0, alone - baseline)),
                "area_mm2": f"{area[family]:.6f}",
                "area_share_pct": (
                    f"{area[family] / total * 100.0:.4f}" if total else "0.0000"
                ),
            }
        )
    return result


def check_families(
    rows: Sequence[dict[str, str]], parts: Sequence[dict[str, str]]
) -> list[str]:
    failures: list[str] = []
    expected = families_from_parts(parts)
    expected_by_family = {row["family"]: row for row in expected}
    seen: list[str] = []
    for row in rows:
        family = row.get("family", "")
        seen.append(family)
        if family not in expected_by_family:
            failures.append(f"families: unknown family {family!r}")
            continue
        want = expected_by_family[family]
        for column in (
            "class",
            "n_faces",
            "n_parts",
            "parts_unlocked_alone",
            "marginal_unlocked",
        ):
            if row.get(column, "") != want[column]:
                failures.append(
                    f"families {family}: {column}={row.get(column, '')!r} "
                    f"!= recomputed {want[column]!r}"
                )
        for column in ("area_mm2", "area_share_pct"):
            try:
                got_value = float(row.get(column, ""))
                want_value = float(want[column])
            except ValueError:
                failures.append(f"families {family}: {column} is not numeric")
                continue
            if abs(got_value - want_value) > 1e-5:
                failures.append(
                    f"families {family}: {column}={row.get(column, '')!r} "
                    f"!= recomputed {want[column]!r}"
                )
    if seen != [row["family"] for row in expected]:
        failures.append("families rows are not one-per-family in Occam order")
    return failures


# ---------------------------------------------------------------------------
# Greedy curve
# ---------------------------------------------------------------------------


def greedy_from_parts(
    parts: Sequence[dict[str, str]], denominators: dict[str, int]
) -> list[dict[str, str]]:
    baseline = baseline_unlocked(parts)
    baseline_exact = denominators["exact"]
    closed_shell = denominators["closed_shell"]
    all_dev = denominators["all_dev"]
    support: list[str] = []
    remaining = [name for name, _families in CAPABILITIES]
    rows: list[dict[str, str]] = []

    def unlocked(names: Iterable[str]) -> int:
        families = set(BASELINE_FAMILIES)
        for name in names:
            families |= capability_covered(name)
        return sum(1 for row in parts if covered(family_set(row), families))

    def add_row(step: int, capability: str) -> None:
        count = unlocked(support)
        gain = max(0, count - baseline)
        upper = baseline_exact + gain
        previous = baseline if step == 0 else int(rows[-1]["parts_surface_unlocked"])
        rows.append(
            {
                "step": str(step),
                "capability": capability,
                "families_covered": ";".join(
                    family
                    for family in FAMILY_ORDER
                    if family in BASELINE_FAMILIES
                    or any(family in capability_covered(name) for name in support)
                ),
                "supported_capabilities": ";".join(support),
                "parts_surface_unlocked": str(count),
                "newly_unlocked": str(count - previous),
                "gain_upper_bound": str(gain),
                "upper_bound_exact_valid": str(upper),
                "pct_of_closed_shell_992": (
                    f"{upper / closed_shell * 100.0:.4f}" if closed_shell else "0.0000"
                ),
                "pct_of_all_dev_1381": (
                    f"{upper / all_dev * 100.0:.4f}" if all_dev else "0.0000"
                ),
            }
        )

    add_row(0, "baseline")
    step = 0
    while remaining:
        step += 1
        best = max(
            remaining,
            key=lambda name: (unlocked([*support, name]), -remaining.index(name)),
        )
        support.append(best)
        remaining.remove(best)
        add_row(step, best)
    return rows


def check_greedy(
    rows: Sequence[dict[str, str]],
    parts: Sequence[dict[str, str]],
    denominators: dict[str, int],
) -> list[str]:
    failures: list[str] = []
    expected = greedy_from_parts(parts, denominators)
    if len(rows) != len(expected):
        failures.append(f"greedy: {len(rows)} rows != {len(expected)} expected")
    for got, want in zip(rows, expected):
        for column in GREEDY_HEADER:
            if got.get(column, "") != want[column]:
                failures.append(
                    f"greedy step {want['step']}: {column}={got.get(column, '')!r} "
                    f"!= recomputed {want[column]!r}"
                )
    previous = -1
    for row in rows:
        count = int(row.get("parts_surface_unlocked", "0") or 0)
        if count < previous:
            failures.append("greedy: cumulative count is not monotone")
        previous = count
    return failures


# ---------------------------------------------------------------------------
# Committed check + summary
# ---------------------------------------------------------------------------


def check_committed(data_dir: Path = DATA) -> list[str]:
    per_part = data_dir / PER_PART.name
    families = data_dir / FAMILIES_CSV.name
    greedy = data_dir / GREEDY.name
    failures: list[str] = []
    for path in (per_part, families, greedy):
        if not path.is_file():
            failures.append(f"missing {path}")
    if failures:
        return failures
    failures.extend(check_file(per_part, PER_PART_HEADER))
    failures.extend(check_file(families, FAMILIES_HEADER))
    failures.extend(check_file(greedy, GREEDY_HEADER))
    per_part_header, part_rows = read_rows(per_part)
    families_header, family_rows = read_rows(families)
    greedy_header, greedy_rows = read_rows(greedy)
    if (
        per_part_header != PER_PART_HEADER
        or families_header != FAMILIES_HEADER
        or greedy_header != GREEDY_HEADER
    ):
        return failures
    population = wave4_population()
    denominators = wave4_denominators()
    failures.extend(check_per_part(part_rows, population))
    failures.extend(check_families(family_rows, part_rows))
    failures.extend(check_greedy(greedy_rows, part_rows, denominators))
    return failures


def summarize(
    parts: Sequence[dict[str, str]],
    families: Sequence[dict[str, str]],
    greedy: Sequence[dict[str, str]],
    denominators: dict[str, int],
) -> dict[str, Any]:
    analysed = analysed_parts(parts)
    bands: dict[str, int] = {}
    for row in analysed:
        bands[row["ceiling_class"]] = bands.get(row["ceiling_class"], 0) + 1
    return {
        "population": len(parts),
        "analysed": len(analysed),
        "bands": bands,
        "denominators": denominators,
        "baseline_unlocked": baseline_unlocked(parts),
        "blocked_regardless": sum(
            1 for row in parts if row.get("blocked_regardless") == "1"
        ),
        "parts_with_none": sum(1 for row in parts if "none" in family_set(row)),
        "rejected_faces": sum(
            int(row["n_rejected_closed"] or 0) for row in analysed
        ),
        "rejected_area_mm2": sum(
            float(row["rejected_area_mm2"] or 0.0) for row in analysed
        ),
        "total_area_mm2": sum(
            float(row["total_area_mm2"] or 0.0) for row in analysed
        ),
        "ambiguous_faces": sum(int(row["ambiguous_faces"] or 0) for row in analysed),
        "families": [
            row
            for row in families
            if row["class"] != "baseline" and int(row["n_faces"]) > 0
        ],
        "greedy": list(greedy),
    }


def print_summary(summary: dict[str, Any]) -> None:
    print("population:")
    print(f"  parts: {summary['population']} (analysed {summary['analysed']})")
    for band, count in sorted(summary["bands"].items()):
        print(f"  analysed {band}: {count}")
    for key, value in summary["denominators"].items():
        print(f"  {key}: {value}")
    print(f"  baseline unlocked (already supported): {summary['baseline_unlocked']}")
    print(f"  blocked by B-spline-class faces: {summary['blocked_regardless']}")
    print(f"  parts with an unclassified face: {summary['parts_with_none']}")
    print(f"  rejected closed-shell faces: {summary['rejected_faces']}")
    print(
        f"  rejected area: {summary['rejected_area_mm2']:.3f} mm^2 of "
        f"{summary['total_area_mm2']:.3f} mm^2"
    )
    print(f"  ambiguous faces: {summary['ambiguous_faces']}")
    print("families (faces / parts / unlocked alone / marginal):")
    for row in summary["families"]:
        print(
            f"  {row['family']}: {row['n_faces']} faces, {row['n_parts']} parts, "
            f"unlocks {row['parts_unlocked_alone']} alone "
            f"(+{row['marginal_unlocked']} over baseline)"
        )
    print("greedy curve:")
    for row in summary["greedy"]:
        print(
            f"  step {row['step']} {row['capability']}: "
            f"unlocked {row['parts_surface_unlocked']} "
            f"(+{row['newly_unlocked']}), upper bound "
            f"{row['upper_bound_exact_valid']} exact "
            f"({row['pct_of_closed_shell_992']}% of 992, "
            f"{row['pct_of_all_dev_1381']}% of 1381)"
        )


# ---------------------------------------------------------------------------
# Selftest: synthetic fixture + one mutation per discriminating edge
# ---------------------------------------------------------------------------


def _fixture_parts() -> list[dict[str, str]]:
    base = {
        "ceiling_class": "unfit_other",
        "wave4_cause": "unfitted-faces",
        "status": "analyzed",
        "closed_restriction": "extracted",
        "n_groups": "10",
        "n_refined_groups": "10",
        "n_rejected_all": "2",
        "n_rejected_closed": "2",
        "n_solid_components": "1",
        "rejected_area_mm2": "3.000000",
        "total_area_mm2": "10.000000",
        "rejected_area_share": "0.300000",
        "ambiguous_faces": "0",
        "elapsed_s": "1.000",
        "detail": "",
    }
    return [
        {
            **base,
            "sha256": "a" * 64,
            "families": "cone",
            "best_family": "cone",
            "family_counts": "cone=2",
            "family_area_mm2": "cone=3.000000",
            "none_faces": "0",
            "blocked_regardless": "0",
        },
        {
            **base,
            "sha256": "b" * 64,
            "families": "cone;sphere",
            "best_family": "cone",
            "family_counts": "cone=1;sphere=1",
            "family_area_mm2": "cone=1.000000;sphere=2.000000",
            "none_faces": "0",
            "blocked_regardless": "0",
        },
        {
            **base,
            "sha256": "c" * 64,
            "families": "bspline",
            "best_family": "bspline",
            "family_counts": "bspline=2",
            "family_area_mm2": "bspline=3.000000",
            "none_faces": "0",
            "blocked_regardless": "1",
        },
        {
            **base,
            "sha256": "d" * 64,
            "families": "",
            "best_family": "",
            "family_counts": "",
            "family_area_mm2": "",
            "none_faces": "0",
            "blocked_regardless": "0",
            "n_rejected_all": "0",
            "n_rejected_closed": "0",
            "rejected_area_mm2": "0.000000",
            "rejected_area_share": "0.000000",
        },
        {
            **base,
            "sha256": "e" * 64,
            "families": "",
            "best_family": "",
            "family_counts": "",
            "family_area_mm2": "",
            "none_faces": "0",
            "blocked_regardless": "0",
            "status": "timeout",
            "n_groups": "",
            "n_refined_groups": "",
            "n_rejected_all": "",
            "n_rejected_closed": "",
            "n_solid_components": "",
            "rejected_area_mm2": "",
            "total_area_mm2": "",
            "rejected_area_share": "",
            "elapsed_s": "120.000",
            "detail": "exceeded 120s",
        },
    ]


def _fixture_population(parts: Sequence[dict[str, str]]) -> dict[str, dict[str, str]]:
    return {
        row["sha256"]: {
            "sha256": row["sha256"],
            "ceiling_class": row["ceiling_class"],
            "closed_shells": "1",
            "primary_cause": row["wave4_cause"],
        }
        for row in parts
    }


def _fixture_denominators() -> dict[str, int]:
    return {"all_dev": 100, "closed_shell": 50, "exact": 20}


def _has(failures: Sequence[str], needle: str) -> bool:
    return any(needle in failure for failure in failures)


def run_selftest() -> list[str]:
    failures: list[str] = []
    parts = _fixture_parts()
    population = _fixture_population(parts)
    denominators = _fixture_denominators()
    if check_per_part(parts, population):
        failures.append(
            f"selftest: clean parts rejected: {check_per_part(parts, population)}"
        )
    families = families_from_parts(parts)
    if check_families(families, parts):
        failures.append(
            f"selftest: clean families rejected: {check_families(families, parts)}"
        )
    greedy = greedy_from_parts(parts, denominators)
    if check_greedy(greedy, parts, denominators):
        failures.append(
            f"selftest: clean greedy rejected: {check_greedy(greedy, parts, denominators)}"
        )

    duplicate = [dict(row) for row in parts]
    duplicate[1]["sha256"] = duplicate[0]["sha256"]
    if not _has(check_per_part(duplicate, population), "duplicate sha256"):
        failures.append("selftest: duplicate sha256 not flagged")

    unknown = [dict(row) for row in parts]
    unknown[0]["families"] = "cone;magic"
    if not _has(check_per_part(unknown, population), "unknown families"):
        failures.append("selftest: unknown family not flagged")

    count_drift = [dict(row) for row in parts]
    count_drift[0]["family_counts"] = "cone=1"
    if not _has(check_per_part(count_drift, population), "n_rejected_closed"):
        failures.append("selftest: family count drift not flagged")

    area_drift = [dict(row) for row in parts]
    area_drift[0]["family_area_mm2"] = "cone=2.000000"
    if not _has(check_per_part(area_drift, population), "rejected_area"):
        failures.append("selftest: family area drift not flagged")

    share_drift = [dict(row) for row in parts]
    share_drift[0]["rejected_area_share"] = "0.900000"
    if not _has(check_per_part(share_drift, population), "rejected_area_share"):
        failures.append("selftest: area share drift not flagged")

    blocked_drift = [dict(row) for row in parts]
    blocked_drift[2]["blocked_regardless"] = "0"
    if not _has(check_per_part(blocked_drift, population), "blocked_regardless"):
        failures.append("selftest: blocked flag drift not flagged")

    missing = dict(population)
    missing["f" * 64] = {
        "sha256": "f" * 64,
        "ceiling_class": "unfit_other",
        "closed_shells": "1",
        "primary_cause": "unfitted-faces",
    }
    if not _has(check_per_part(parts, missing), "missing"):
        failures.append("selftest: population drift not flagged")

    unlocked_drift = [dict(row) for row in families]
    unlocked_drift[0]["parts_unlocked_alone"] = "99"
    if not _has(check_families(unlocked_drift, parts), "parts_unlocked_alone"):
        failures.append("selftest: unlocked drift not flagged")

    greedy_drift = [dict(row) for row in greedy]
    greedy_drift[1]["capability"] = "sphere"
    if not _has(check_greedy(greedy_drift, parts, denominators), "capability"):
        failures.append("selftest: greedy order drift not flagged")

    upper_drift = [dict(row) for row in greedy]
    upper_drift[0]["upper_bound_exact_valid"] = "0"
    if not _has(
        check_greedy(upper_drift, parts, denominators), "upper_bound_exact_valid"
    ):
        failures.append("selftest: upper bound drift not flagged")

    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "per-part.csv"
        path.write_text(
            ",".join(PER_PART_HEADER)
            + "\n"
            + ",".join("x" for _ in PER_PART_HEADER)
            + "\n",
            encoding="utf-8",
        )
        if check_file(path, PER_PART_HEADER):
            failures.append("selftest: clean synthetic CSV rejected")
        path.write_text(
            ",".join(PER_PART_HEADER)
            + "\n"
            + ",".join("x" for _ in PER_PART_HEADER)
            + ",extra\n",
            encoding="utf-8",
        )
        if not _has(check_file(path, PER_PART_HEADER), "fields"):
            failures.append("selftest: width drift not flagged")
    return failures


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="check_unfitted_faces_csvs",
        description="Arithmetic/provenance check for the dyn-27 taxonomy CSVs.",
    )
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--summary", action="store_true", help="print the note figures")
    args = parser.parse_args(argv)

    if args.selftest:
        failures = run_selftest()
        if failures:
            for failure in failures:
                print(f"selftest FAIL: {failure}")
            return 1
        print("selftest ok")
        return 0

    failures = check_committed()
    if failures:
        for failure in failures:
            print(f"FAIL: {failure}")
        return 1
    if args.summary:
        _ph, parts = read_rows(PER_PART)
        _fh, families = read_rows(FAMILIES_CSV)
        _gh, greedy = read_rows(GREEDY)
        print_summary(summarize(parts, families, greedy, wave4_denominators()))
        return 0
    print(f"ok: {PER_PART.name}, {FAMILIES_CSV.name} and {GREEDY.name} agree")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
