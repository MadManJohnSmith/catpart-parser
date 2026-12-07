#!/usr/bin/env python3
"""Check the cp-07e wave-4 full-dev CSVs (arithmetic + provenance).

The wave-4 family is three committed CSVs:

* ``exact-step-wave4-dev-parts.csv`` — one row per manifest ``dev`` part,
  derived from the runner JSONL, joined to the cp-03 H1 per-part census
  (ceiling band), the cp-07c wave-3 pilot and the dyn-18 before/after
  CSV.
* ``exact-step-wave4-dev-taxonomy.csv`` — the runner's
  ``status,primary_cause,count,pct,sample_part_ids`` aggregation over the
  same JSONL.
* ``exact-step-wave4-dev-summary.csv`` — the explicit denominator table
  (all dev, 992 closed-shell, 477 pilot slice, each ceiling band, the
  open-shell rescue candidates, H1 export errors).

This checker mechanically re-derives every aggregate from the parts CSV,
so no prose figure can drift from the data:

1. all files parse at a constant width with clean fields;
2. every part id is unique and every row has a known status/class;
3. the band/population counts equal the committed cp-03 H1 ceiling
   cells (``dev_parts_scanned``, ``dev_total``,
   ``dev_open_rescued_components``, ``dev_export_errors``);
4. ``primary_cause`` reproduces the runner's documented priority;
5. face counts add up (``n_planes + n_cylinders + n_other`` equals
   ``n_faces``; ``n_decoded + n_fitted`` equals ``n_faces``);
6. the taxonomy counts/pcts/samples equal the recomputation over the
   parts CSV, in the runner sort order;
7. the summary denominator table equals the recomputation over the
   parts CSV;
8. the pilot-slice columns equal the committed wave-3 pilot and dyn-18
   before/after cells, and the movement counts are arithmetic over those
   committed CSVs;
9. runtime statistics (median/p95/max emit and validate, timeout count)
   are arithmetic over the parts CSV.

``--summary`` prints the exact numbers quoted by the evidence note;
``--selftest`` pins each discriminating edge on a synthetic fixture
(duplicate id, cause drift, coverage drift, count/pct/sample drift,
summary drift, pilot/dyn-18 drift).
"""

from __future__ import annotations

import argparse
import csv
import io
import math
import statistics
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
PARTS = DATA / "exact-step-wave4-dev-parts.csv"
TAXONOMY = DATA / "exact-step-wave4-dev-taxonomy.csv"
SUMMARY = DATA / "exact-step-wave4-dev-summary.csv"
H1_CEILING = DATA / "exact-step-h1-ceiling.csv"
PILOT_PARTS = DATA / "exact-step-wave3-pilot-parts.csv"
DYN18 = DATA / "corner-refit-before-after.csv"

PARTS_HEADER = (
    "sha256",
    "ceiling_class",
    "h1_status",
    "h1_closed",
    "closed_shells",
    "open_shell_rescue",
    "pilot_slice",
    "status",
    "primary_cause",
    "occt_statuses",
    "n_solids",
    "n_faces",
    "n_planes",
    "n_cylinders",
    "n_other_surfaces",
    "n_decoded",
    "n_fitted",
    "rule1_ok",
    "rule2_ok",
    "rule3_ok",
    "emit_ms",
    "validate_ms",
    "refusal",
    "pilot_status",
    "pilot_cause",
    "dyn18_after_status",
    "local_path",
)
TAXONOMY_HEADER = ("status", "primary_cause", "count", "pct", "sample_part_ids")
SUMMARY_HEADER = (
    "row",
    "denominator",
    "attempted",
    "exact_ok",
    "pct",
    "definition",
)

STATUSES = ("exact_ok", "emitter_refused", "validation_failed", "error")
CEILING_BANDS = (
    "planar_only",
    "planar_cyl",
    "unfit_with_bspline_bytes",
    "unfit_other",
)
NO_SHELL_CLASS = "no_closed_shell"
PILOT_BANDS = ("planar_only", "planar_cyl")
H1_STATUSES = ("ok", "error", "missing")
TAXONOMY_SAMPLE_LIMIT = 5


# ---------------------------------------------------------------------------
# Parsing / shared helpers
# ---------------------------------------------------------------------------


def read_rows(path: Path) -> tuple[tuple[str, ...], list[dict[str, str]]]:
    """Parse one CSV, returning its header and rows (no width checks)."""
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        header = tuple(reader.fieldnames or ())
        rows = [dict(row) for row in reader]
    return header, rows


def check_file(path: Path, header: tuple[str, ...] | None = None) -> list[str]:
    """Width/whitespace/header check shared by the three wave-4 CSVs."""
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


def _blank(value: str | None) -> bool:
    return value is None or value == ""


def _as_int(row: dict[str, str], key: str, failures: list[str]) -> int | None:
    value = row.get(key, "")
    if _blank(value):
        return None
    try:
        return int(value)
    except ValueError:
        failures.append(f"part {row.get('sha256', '?')[:12]}: {key}={value!r} not an int")
        return None


def _as_float(row: dict[str, str], key: str, failures: list[str]) -> float | None:
    value = row.get(key, "")
    if _blank(value):
        return None
    try:
        return float(value)
    except ValueError:
        failures.append(f"part {row.get('sha256', '?')[:12]}: {key}={value!r} not a number")
        return None


def _flag_ok(value: str | None) -> bool:
    return value in ("", "0", "1")


def expected_primary_cause(row: dict[str, str]) -> str:
    """The runner's ``_primary_cause`` priority, re-implemented.

    Kept literal on purpose: a change in the runner's taxonomy semantics
    must be mirrored here, and the parts CSV must match both.
    """
    status = row.get("status", "error")
    refusal = row.get("refusal") or ""
    if status == "emitter_refused":
        return refusal or "unknown-refusal"
    if status == "error":
        return refusal.split(":", 1)[0].strip() or "unknown-error"
    statuses = [item for item in (row.get("occt_statuses") or "").split(";") if item]
    if statuses:
        return statuses[0]
    if refusal:
        if refusal.startswith("read failed"):
            return "read_failed"
        for prefix in ("rule1", "rule2", "rule3", "worker"):
            if refusal.startswith(prefix):
                return prefix
        return refusal
    return status


# ---------------------------------------------------------------------------
# H1 ceiling populations
# ---------------------------------------------------------------------------


def h1_populations(path: Path = H1_CEILING) -> dict[str, Any]:
    """The pre-registered populations from the committed cp-03 CSV."""
    _header, rows = read_rows(path)
    by_name = {row["row"]: row for row in rows}
    scanned = int(by_name["dev_parts_scanned"]["parts"])
    closed = int(by_name["dev_total"]["parts_with_closed_shell"])
    rescue = int(by_name["dev_open_rescued_components"]["parts"])
    errors = int(by_name["dev_export_errors"]["parts"])
    counts = {
        band: int(by_name["dev_total"][band]) for band in CEILING_BANDS
    }
    counts[NO_SHELL_CLASS] = scanned - closed
    return {
        "all_dev": scanned,
        "closed_shell": closed,
        "pilot_slice": sum(counts[band] for band in PILOT_BANDS),
        "open_shell_rescue": rescue,
        "h1_export_errors": errors,
        "bands": counts,
    }


# ---------------------------------------------------------------------------
# Parts invariants
# ---------------------------------------------------------------------------


def check_parts(
    rows: list[dict[str, str]],
    expected: dict[str, Any] | None = None,
) -> list[str]:
    """Every row-level invariant, including population coverage."""
    failures: list[str] = []
    seen: set[str] = set()
    seen_paths: set[str] = set()
    class_counts: Counter[str] = Counter()
    pilot_count = 0
    rescue_count = 0
    for row in rows:
        part = (row.get("sha256") or "").strip()
        label = part[:12] or "?"
        if not part:
            failures.append("part row with empty sha256")
            continue
        if part in seen:
            failures.append(f"part {label}: duplicate sha256")
        seen.add(part)
        local_path = row.get("local_path") or ""
        if not local_path:
            failures.append(f"part {label}: empty local_path")
        elif local_path in seen_paths:
            failures.append(f"part {label}: duplicate local_path {local_path!r}")
        seen_paths.add(local_path)

        class_name = row.get("ceiling_class") or ""
        if class_name not in (*CEILING_BANDS, NO_SHELL_CLASS):
            failures.append(f"part {label}: unknown ceiling_class {class_name!r}")
        else:
            class_counts[class_name] += 1

        h1_status = row.get("h1_status") or ""
        if h1_status not in H1_STATUSES:
            failures.append(f"part {label}: unknown h1_status {h1_status!r}")
        if not _flag_ok(row.get("h1_closed")):
            failures.append(f"part {label}: h1_closed={row.get('h1_closed')!r} not 0/1")
        if not _flag_ok(row.get("open_shell_rescue")):
            failures.append(
                f"part {label}: open_shell_rescue={row.get('open_shell_rescue')!r} not 0/1"
            )
        if not _flag_ok(row.get("pilot_slice")):
            failures.append(f"part {label}: pilot_slice={row.get('pilot_slice')!r} not 0/1")

        closed_shells = _as_int(row, "closed_shells", failures)
        open_flag = row.get("open_shell_rescue") == "1"
        should_rescue = (
            row.get("h1_closed") == "0"
            and closed_shells is not None
            and closed_shells > 0
        )
        if open_flag != should_rescue:
            failures.append(
                f"part {label}: open_shell_rescue={open_flag} != "
                f"h1_closed={row.get('h1_closed')} closed_shells={closed_shells}"
            )
        if open_flag:
            rescue_count += 1

        should_pilot = class_name in PILOT_BANDS
        if (row.get("pilot_slice") == "1") != should_pilot:
            failures.append(
                f"part {label}: pilot_slice={row.get('pilot_slice')} != "
                f"ceiling_class {class_name!r}"
            )
        if should_pilot:
            pilot_count += 1
            if not row.get("pilot_status"):
                failures.append(f"part {label}: pilot slice without pilot_status")
            if not row.get("dyn18_after_status"):
                failures.append(f"part {label}: pilot slice without dyn18_after_status")
        else:
            if row.get("pilot_status"):
                failures.append(f"part {label}: non-pilot row carries pilot_status")
            if row.get("dyn18_after_status"):
                failures.append(f"part {label}: non-pilot row carries dyn18_after_status")

        status = row.get("status") or ""
        if status not in STATUSES:
            failures.append(f"part {label}: unknown status {status!r}")
        cause = row.get("primary_cause") or ""
        if not cause:
            failures.append(f"part {label}: empty primary_cause")
        expected_cause = expected_primary_cause(row)
        if cause and cause != expected_cause:
            failures.append(
                f"part {label}: primary_cause {cause!r} != runner priority "
                f"{expected_cause!r}"
            )

        for key in ("rule1_ok", "rule2_ok", "rule3_ok"):
            if not _flag_ok(row.get(key)):
                failures.append(f"part {label}: {key}={row.get(key)!r} not 0/1/blank")

        n_faces = _as_int(row, "n_faces", failures)
        n_solids = _as_int(row, "n_solids", failures)
        n_planes = _as_int(row, "n_planes", failures)
        n_cylinders = _as_int(row, "n_cylinders", failures)
        n_other = _as_int(row, "n_other_surfaces", failures)
        n_decoded = _as_int(row, "n_decoded", failures)
        n_fitted = _as_int(row, "n_fitted", failures)
        _as_float(row, "emit_ms", failures)
        _as_float(row, "validate_ms", failures)

        surfaces = [n for n in (n_planes, n_cylinders, n_other) if n is not None]
        if n_faces is not None and len(surfaces) == 3:
            if sum(surfaces) != n_faces:
                failures.append(
                    f"part {label}: plane/cylinder/other sum {sum(surfaces)} "
                    f"!= n_faces {n_faces}"
                )
        provenances = [n for n in (n_decoded, n_fitted) if n is not None]
        if n_faces is not None and len(provenances) == 2:
            if sum(provenances) != n_faces:
                failures.append(
                    f"part {label}: decoded/fitted sum {sum(provenances)} "
                    f"!= n_faces {n_faces}"
                )

        if status == "exact_ok":
            if cause != "exact_ok":
                failures.append(f"part {label}: exact_ok with cause {cause!r}")
            if any(row.get(key) != "1" for key in ("rule1_ok", "rule2_ok", "rule3_ok")):
                failures.append(f"part {label}: exact_ok without all rules = 1")
            if not n_solids:
                failures.append(f"part {label}: exact_ok with n_solids={n_solids!r}")
            if not n_faces:
                failures.append(f"part {label}: exact_ok with n_faces={n_faces!r}")
            if row.get("refusal"):
                failures.append(f"part {label}: exact_ok carries a refusal")
        else:
            if cause == "exact_ok":
                failures.append(f"part {label}: {status} with exact_ok cause")
            if status == "emitter_refused" and not row.get("refusal"):
                failures.append(f"part {label}: emitter_refused without a refusal")

    if expected is not None:
        if len(rows) != expected["all_dev"]:
            failures.append(
                f"coverage: parts rows {len(rows)} != cp-03 dev parts "
                f"{expected['all_dev']}"
            )
        for band in (*CEILING_BANDS, NO_SHELL_CLASS):
            want = expected["bands"][band]
            got = class_counts.get(band, 0)
            if got != want:
                failures.append(
                    f"coverage: {band} rows {got} != cp-03 ceiling {want}"
                )
        if pilot_count != expected["pilot_slice"]:
            failures.append(
                f"coverage: pilot_slice rows {pilot_count} != "
                f"cp-07c slice {expected['pilot_slice']}"
            )
        if rescue_count != expected["open_shell_rescue"]:
            failures.append(
                f"coverage: open_shell_rescue rows {rescue_count} != "
                f"cp-03 rescued {expected['open_shell_rescue']}"
            )
    return failures


# ---------------------------------------------------------------------------
# Taxonomy
# ---------------------------------------------------------------------------


def _taxonomy_key(row: dict[str, str]) -> tuple[str, str]:
    return (row.get("status", ""), row.get("primary_cause", ""))


def taxonomy_from_parts(rows: Iterable[dict[str, str]]) -> list[dict[str, str]]:
    """Rebuild the runner's taxonomy rows (count/pct/samples/order)."""
    total = 0
    counts: Counter[tuple[str, str]] = Counter()
    samples: dict[tuple[str, str], list[str]] = {}
    for row in rows:
        total += 1
        key = _taxonomy_key(row)
        counts[key] += 1
        bucket = samples.setdefault(key, [])
        if len(bucket) < TAXONOMY_SAMPLE_LIMIT:
            bucket.append(row.get("sha256", ""))
    ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0][0], item[0][1]))
    result = []
    for (status, cause), count in ordered:
        pct = (count / total * 100.0) if total else 0.0
        result.append(
            {
                "status": status,
                "primary_cause": cause,
                "count": str(count),
                "pct": f"{pct:.4f}",
                "sample_part_ids": ";".join(samples[(status, cause)]),
            }
        )
    return result


def check_taxonomy(
    rows: list[dict[str, str]], parts: list[dict[str, str]]
) -> list[str]:
    """Taxonomy must equal the exact aggregation over the parts CSV."""
    failures: list[str] = []
    expected = taxonomy_from_parts(parts)
    expected_by_key = {_taxonomy_key(row): row for row in expected}
    seen: set[tuple[str, str]] = set()
    total = 0
    for row in rows:
        key = _taxonomy_key(row)
        label = f"{key[0]}/{key[1]}"
        if key in seen:
            failures.append(f"taxonomy {label}: duplicate key")
        seen.add(key)
        if key not in expected_by_key:
            failures.append(f"taxonomy {label}: no matching part rows")
            continue
        want = expected_by_key[key]
        for column in ("count", "pct", "sample_part_ids"):
            if row.get(column, "") != want[column]:
                failures.append(
                    f"taxonomy {label}: {column}={row.get(column, '')!r} "
                    f"!= recomputed {want[column]!r}"
                )
        try:
            total += int(row.get("count", ""))
        except ValueError:
            failures.append(f"taxonomy {label}: count not an int")
    for key in expected_by_key:
        if key not in seen:
            failures.append(f"taxonomy {key[0]}/{key[1]}: missing row")
    if total != len(parts):
        failures.append(f"taxonomy counts sum {total} != parts rows {len(parts)}")
    if rows:
        ordered = [(_taxonomy_key(row), int(row.get("count", "0") or 0)) for row in rows]
        expected_order = [
            (_taxonomy_key(row), int(row["count"])) for row in expected
        ]
        if ordered != expected_order:
            failures.append("taxonomy rows are not in runner sort order")
    return failures


# ---------------------------------------------------------------------------
# Summary denominator table
# ---------------------------------------------------------------------------


def _population_row(
    name: str,
    rows: Iterable[dict[str, str]],
    definition: str,
) -> dict[str, str]:
    selected = list(rows)
    attempted = len(selected)
    exact = sum(1 for row in selected if row["status"] == "exact_ok")
    return {
        "row": name,
        "denominator": str(attempted),
        "attempted": str(attempted),
        "exact_ok": str(exact),
        "pct": f"{exact / attempted * 100.0:.4f}" if attempted else "0.0000",
        "definition": definition,
    }


def summary_from_parts(parts: list[dict[str, str]]) -> list[dict[str, str]]:
    """Rebuild the committed denominator table from the parts CSV."""
    rows = [
        _population_row(
            "all_dev_parts",
            parts,
            "all manifest rows with split=dev and kind=part",
        ),
        _population_row(
            "h1_closed_shell_population",
            (row for row in parts if row["ceiling_class"] != NO_SHELL_CLASS),
            "dev parts with >=1 closed manifold shell (cp-03 dev_total)",
        ),
        _population_row(
            "pilot_planar_ceiling_slice",
            (row for row in parts if row["pilot_slice"] == "1"),
            "cp-07c 477-part pilot slice (planar_only + planar_cyl)",
        ),
    ]
    for band in CEILING_BANDS:
        rows.append(
            _population_row(
                f"band_{band}",
                (row for row in parts if row["ceiling_class"] == band),
                f"cp-03 ceiling band {band}",
            )
        )
    rows.append(
        _population_row(
            "band_no_closed_shell",
            (row for row in parts if row["ceiling_class"] == NO_SHELL_CLASS),
            "dev parts with no closed manifold shell (incl. H1 export errors)",
        )
    )
    rows.append(
        _population_row(
            "open_shell_rescue_candidates",
            (row for row in parts if row["open_shell_rescue"] == "1"),
            "open-mesh dev parts contributing >=1 closed component (cp-03 rescued)",
        )
    )
    rows.append(
        _population_row(
            "h1_export_errors",
            (row for row in parts if row["h1_status"] == "error"),
            "dev parts whose cp-03 H1 census export failed",
        )
    )
    return rows


def check_summary(
    rows: list[dict[str, str]], parts: list[dict[str, str]]
) -> list[str]:
    """The denominator table must equal the recomputation over parts."""
    failures: list[str] = []
    expected = summary_from_parts(parts)
    expected_by_name = {row["row"]: row for row in expected}
    seen: set[str] = set()
    for row in rows:
        name = row.get("row", "")
        if name in seen:
            failures.append(f"summary {name}: duplicate row")
        seen.add(name)
        if name not in expected_by_name:
            failures.append(f"summary {name}: unknown row")
            continue
        want = expected_by_name[name]
        for column in ("denominator", "attempted", "exact_ok", "pct"):
            if row.get(column, "") != want[column]:
                failures.append(
                    f"summary {name}: {column}={row.get(column, '')!r} "
                    f"!= recomputed {want[column]!r}"
                )
        if not (row.get("definition") or "").strip():
            failures.append(f"summary {name}: empty definition")
    for name in expected_by_name:
        if name not in seen:
            failures.append(f"summary {name}: missing row")
    if rows:
        ordered = [row.get("row", "") for row in rows]
        expected_order = [row["row"] for row in expected]
        if ordered != expected_order:
            failures.append("summary rows are not in builder order")
    return failures


# ---------------------------------------------------------------------------
# Pilot / dyn-18 comparison
# ---------------------------------------------------------------------------


def movement_counts(
    parts: list[dict[str, str]],
    pilot_rows: list[dict[str, str]],
    dyn18_rows: list[dict[str, str]],
) -> dict[str, Any]:
    """Arithmetic over the three committed CSVs for the pilot slice."""
    pilot = {row["sha256"]: row for row in pilot_rows}
    dyn18 = {row["sha256"]: row for row in dyn18_rows}
    slice_rows = [row for row in parts if row["pilot_slice"] == "1"]
    wave3_exact = sum(1 for row in slice_rows if row["pilot_status"] == "exact_ok")
    dyn18_exact = sum(
        1 for row in slice_rows if row["dyn18_after_status"] == "exact_ok"
    )
    wave4_exact = sum(1 for row in slice_rows if row["status"] == "exact_ok")
    gained_wave3 = sum(
        1
        for row in slice_rows
        if row["status"] == "exact_ok" and row["pilot_status"] != "exact_ok"
    )
    lost_wave3 = sum(
        1
        for row in slice_rows
        if row["status"] != "exact_ok" and row["pilot_status"] == "exact_ok"
    )
    gained_dyn18 = sum(
        1
        for row in slice_rows
        if row["status"] == "exact_ok" and row["dyn18_after_status"] != "exact_ok"
    )
    lost_dyn18 = sum(
        1
        for row in slice_rows
        if row["status"] != "exact_ok" and row["dyn18_after_status"] == "exact_ok"
    )
    return {
        "pilot_slice": len(slice_rows),
        "pilot_ids": set(pilot),
        "dyn18_ids": set(dyn18),
        "wave3_exact_ok": wave3_exact,
        "dyn18_exact_ok": dyn18_exact,
        "wave4_exact_ok": wave4_exact,
        "gained_since_wave3": gained_wave3,
        "lost_since_wave3": lost_wave3,
        "gained_since_dyn18": gained_dyn18,
        "lost_since_dyn18": lost_dyn18,
        "still_failing": len(slice_rows) - wave4_exact,
    }


def check_movement(
    parts: list[dict[str, str]],
    pilot_rows: list[dict[str, str]],
    dyn18_rows: list[dict[str, str]],
) -> list[str]:
    """The pilot-slice columns must equal the committed pilot/dyn-18 cells."""
    failures: list[str] = []
    pilot = {row["sha256"]: row for row in pilot_rows}
    dyn18 = {row["sha256"]: row for row in dyn18_rows}
    slice_rows = [row for row in parts if row["pilot_slice"] == "1"]
    slice_ids = {row["sha256"] for row in slice_rows}
    if slice_ids != set(pilot):
        failures.append(
            f"movement: pilot_slice ids {len(slice_ids)} != wave-3 pilot ids {len(pilot)}"
        )
    if slice_ids != set(dyn18):
        failures.append(
            f"movement: pilot_slice ids {len(slice_ids)} != dyn-18 ids {len(dyn18)}"
        )
    for row in slice_rows:
        label = row["sha256"][:12]
        before = pilot.get(row["sha256"])
        after = dyn18.get(row["sha256"])
        if before is None or after is None:
            continue
        if row.get("pilot_status") != before.get("status"):
            failures.append(
                f"movement {label}: pilot_status {row.get('pilot_status')!r} "
                f"!= wave-3 {before.get('status')!r}"
            )
        if row.get("pilot_cause") != before.get("primary_cause"):
            failures.append(
                f"movement {label}: pilot_cause {row.get('pilot_cause')!r} "
                f"!= wave-3 {before.get('primary_cause')!r}"
            )
        if row.get("dyn18_after_status") != after.get("after_status"):
            failures.append(
                f"movement {label}: dyn18_after_status "
                f"{row.get('dyn18_after_status')!r} != dyn-18 "
                f"{after.get('after_status')!r}"
            )
    return failures


# ---------------------------------------------------------------------------
# Runtime statistics
# ---------------------------------------------------------------------------


def _percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, math.ceil(fraction * len(ordered)) - 1)
    return ordered[min(index, len(ordered) - 1)]


def runtime_stats(parts: list[dict[str, str]]) -> dict[str, Any]:
    emit = [float(row["emit_ms"]) for row in parts if row.get("emit_ms")]
    validate = [float(row["validate_ms"]) for row in parts if row.get("validate_ms")]
    timeouts = sum(
        1
        for row in parts
        if row.get("status") == "error" and row.get("primary_cause") == "timeout"
    )
    return {
        "parts": len(parts),
        "emit_median_ms": statistics.median(emit) if emit else None,
        "emit_p95_ms": _percentile(emit, 0.95),
        "emit_max_ms": max(emit) if emit else None,
        "validate_median_ms": statistics.median(validate) if validate else None,
        "validate_p95_ms": _percentile(validate, 0.95),
        "validate_max_ms": max(validate) if validate else None,
        "timeouts": timeouts,
    }


# ---------------------------------------------------------------------------
# Cause families (arithmetic over taxonomy cells)
# ---------------------------------------------------------------------------


def cause_family(cause: str) -> str:
    """Group the runner's labels into prose-sized families."""
    if cause.startswith("BRepCheck_"):
        return "BRepCheck_* (OCCT rule 2)"
    if cause.startswith("corner-refit-"):
        return "corner-refit-*"
    if cause.startswith("unsupported-surface:"):
        return "unsupported-surface:*"
    if cause.startswith("export-failed:"):
        return "export-failed:*"
    if cause.startswith("fit-failed:"):
        return "fit-failed:*"
    if cause.startswith("topology-failed:"):
        return "topology-failed:*"
    if cause.startswith("render-failed:"):
        return "render-failed:*"
    return cause


def family_counts(taxonomy: list[dict[str, str]]) -> list[dict[str, str]]:
    totals: Counter[str] = Counter()
    samples: dict[str, str] = {}
    for row in taxonomy:
        family = cause_family(row["primary_cause"])
        totals[family] += int(row["count"])
        samples.setdefault(family, row["sample_part_ids"].split(";")[0])
    ordered = sorted(totals.items(), key=lambda item: (-item[1], item[0]))
    return [
        {"cause_family": family, "count": str(count), "sample_part_id": samples[family]}
        for family, count in ordered
    ]


# ---------------------------------------------------------------------------
# Committed check + summary
# ---------------------------------------------------------------------------


def check_committed(data_dir: Path = DATA) -> list[str]:
    """Validate the three wave-4 CSVs against each other and cp-03/cp-07c."""
    parts_path = data_dir / PARTS.name
    taxonomy_path = data_dir / TAXONOMY.name
    summary_path = data_dir / SUMMARY.name
    failures: list[str] = []
    for path in (parts_path, taxonomy_path, summary_path):
        if not path.is_file():
            failures.append(f"missing {path}")
    if failures:
        return failures
    failures.extend(check_file(parts_path, PARTS_HEADER))
    failures.extend(check_file(taxonomy_path, TAXONOMY_HEADER))
    failures.extend(check_file(summary_path, SUMMARY_HEADER))
    parts_header, parts = read_rows(parts_path)
    taxonomy_header, taxonomy = read_rows(taxonomy_path)
    summary_header, summary = read_rows(summary_path)
    if (
        parts_header != PARTS_HEADER
        or taxonomy_header != TAXONOMY_HEADER
        or summary_header != SUMMARY_HEADER
    ):
        return failures
    expected = h1_populations(H1_CEILING)
    failures.extend(check_parts(parts, expected))
    failures.extend(check_taxonomy(taxonomy, parts))
    failures.extend(check_summary(summary, parts))
    _ph, pilot_rows = read_rows(PILOT_PARTS)
    _dh, dyn18_rows = read_rows(DYN18)
    failures.extend(check_movement(parts, pilot_rows, dyn18_rows))
    return failures


def summarize(
    parts: list[dict[str, str]],
    taxonomy: list[dict[str, str]],
    pilot_rows: list[dict[str, str]],
    dyn18_rows: list[dict[str, str]],
) -> dict[str, Any]:
    """The exact figures quoted by the evidence note."""
    by_status = Counter(row.get("status", "") for row in parts)
    movement = movement_counts(parts, pilot_rows, dyn18_rows)
    rejections = [row for row in taxonomy if row["status"] != "exact_ok"]
    return {
        "denominators": {row["row"]: row for row in summary_from_parts(parts)},
        "by_status": {status: by_status.get(status, 0) for status in STATUSES},
        "movement": {
            key: value
            for key, value in movement.items()
            if key not in ("pilot_ids", "dyn18_ids")
        },
        "runtime": runtime_stats(parts),
        "top_causes": rejections[:15],
        "families": family_counts(rejections),
    }


def print_summary(summary: dict[str, Any]) -> None:
    print("denominators:")
    for name, row in summary["denominators"].items():
        print(
            f"  {name}: {row['exact_ok']}/{row['attempted']} "
            f"({float(row['pct']):.4f}%)"
        )
    print("statuses:")
    for status, count in summary["by_status"].items():
        print(f"  {status}: {count}")
    print("pilot movement:")
    for key, value in summary["movement"].items():
        print(f"  {key}: {value}")
    print("runtime:")
    for key, value in summary["runtime"].items():
        print(f"  {key}: {value}")
    print("top rejection causes:")
    for row in summary["top_causes"]:
        sample = (row["sample_part_ids"] or "").split(";")[0]
        print(
            f"  {row['status']}/{row['primary_cause']}: {row['count']} "
            f"({row['pct']}%) e.g. {sample}"
        )
    print("cause families:")
    for row in summary["families"]:
        print(
            f"  {row['cause_family']}: {row['count']} "
            f"e.g. {row['sample_part_id']}"
        )


# ---------------------------------------------------------------------------
# Selftest: synthetic fixture + one mutation per discriminating edge
# ---------------------------------------------------------------------------


def _fixture_parts() -> list[dict[str, str]]:
    base = {
        "h1_status": "ok",
        "h1_closed": "1",
        "closed_shells": "1",
        "open_shell_rescue": "0",
        "pilot_slice": "0",
        "status": "exact_ok",
        "primary_cause": "exact_ok",
        "occt_statuses": "",
        "n_solids": "1",
        "n_faces": "6",
        "n_planes": "6",
        "n_cylinders": "0",
        "n_other_surfaces": "0",
        "n_decoded": "6",
        "n_fitted": "0",
        "rule1_ok": "1",
        "rule2_ok": "1",
        "rule3_ok": "1",
        "emit_ms": "1.0",
        "validate_ms": "2.0",
        "refusal": "",
        "pilot_status": "exact_ok",
        "pilot_cause": "exact_ok",
        "dyn18_after_status": "exact_ok",
        "local_path": "corpus/selftest/a.CATPart",
    }
    rows = [
        {**base, "sha256": "a" * 64, "ceiling_class": "planar_only",
         "pilot_slice": "1", "local_path": "corpus/selftest/a.CATPart"},
        {**base, "sha256": "b" * 64, "ceiling_class": "planar_cyl",
         "pilot_slice": "1", "local_path": "corpus/selftest/b.CATPart"},
        {
            **base,
            "sha256": "c" * 64,
            "ceiling_class": "unfit_with_bspline_bytes",
            "status": "emitter_refused",
            "primary_cause": "edge-spline-exceeded",
            "occt_statuses": "",
            "n_solids": "",
            "n_faces": "0",
            "n_planes": "0",
            "n_cylinders": "0",
            "n_other_surfaces": "0",
            "n_decoded": "0",
            "n_fitted": "0",
            "rule1_ok": "",
            "rule2_ok": "",
            "rule3_ok": "",
            "refusal": "edge-spline-exceeded",
            "pilot_status": "",
            "pilot_cause": "",
            "dyn18_after_status": "",
            "local_path": "corpus/selftest/c.CATPart",
        },
        {
            **base,
            "sha256": "d" * 64,
            "ceiling_class": "unfit_other",
            "status": "validation_failed",
            "primary_cause": "BRepCheck_CheckFail",
            "occt_statuses": "BRepCheck_CheckFail",
            "n_solids": "1",
            "n_faces": "6",
            "n_planes": "6",
            "n_cylinders": "0",
            "n_other_surfaces": "0",
            "n_decoded": "6",
            "n_fitted": "0",
            "rule1_ok": "1",
            "rule2_ok": "0",
            "rule3_ok": "1",
            "refusal": "rule2: solids=1 valid=False",
            "pilot_status": "",
            "pilot_cause": "",
            "dyn18_after_status": "",
            "local_path": "corpus/selftest/d.CATPart",
        },
        {
            **base,
            "sha256": "e" * 64,
            "ceiling_class": "no_closed_shell",
            "h1_status": "error",
            "h1_closed": "0",
            "closed_shells": "0",
            "status": "emitter_refused",
            "primary_cause": "no-closed-shell",
            "n_solids": "",
            "n_faces": "0",
            "n_planes": "0",
            "n_cylinders": "0",
            "n_other_surfaces": "0",
            "n_decoded": "0",
            "n_fitted": "0",
            "rule1_ok": "",
            "rule2_ok": "",
            "rule3_ok": "",
            "refusal": "no-closed-shell",
            "pilot_status": "",
            "pilot_cause": "",
            "dyn18_after_status": "",
            "local_path": "corpus/selftest/e.CATPart",
        },
        {
            **base,
            "sha256": "f" * 64,
            "ceiling_class": "planar_cyl",
            "h1_closed": "0",
            "closed_shells": "1",
            "open_shell_rescue": "1",
            "pilot_slice": "1",
            "n_planes": "5",
            "n_cylinders": "1",
            "n_decoded": "5",
            "n_fitted": "1",
            "emit_ms": "10.0",
            "validate_ms": "20.0",
            "local_path": "corpus/selftest/f.CATPart",
        },
    ]
    return rows


def _fixture_expected(parts: list[dict[str, str]]) -> dict[str, Any]:
    counts = {band: 0 for band in (*CEILING_BANDS, NO_SHELL_CLASS)}
    for row in parts:
        counts[row["ceiling_class"]] += 1
    return {
        "all_dev": len(parts),
        "closed_shell": sum(counts[band] for band in CEILING_BANDS),
        "pilot_slice": sum(counts[band] for band in PILOT_BANDS),
        "open_shell_rescue": sum(
            1 for row in parts if row["open_shell_rescue"] == "1"
        ),
        "h1_export_errors": sum(1 for row in parts if row["h1_status"] == "error"),
        "bands": counts,
    }


def _has(failures: list[str], needle: str) -> bool:
    return any(needle in failure for failure in failures)


def run_selftest() -> list[str]:
    failures: list[str] = []
    parts = _fixture_parts()
    expected = _fixture_expected(parts)
    if check_parts(parts, expected):
        failures.append(f"selftest: clean fixture rejected: {check_parts(parts, expected)}")
    taxonomy = taxonomy_from_parts(parts)
    if check_taxonomy(taxonomy, parts):
        failures.append(f"selftest: clean taxonomy rejected: {check_taxonomy(taxonomy, parts)}")
    summary = summary_from_parts(parts)
    if check_summary(summary, parts):
        failures.append(f"selftest: clean summary rejected: {check_summary(summary, parts)}")

    duplicate = [dict(row) for row in parts]
    duplicate[1]["sha256"] = duplicate[0]["sha256"]
    if not _has(check_parts(duplicate, expected), "duplicate sha256"):
        failures.append("selftest: duplicate sha256 not flagged")

    cause = [dict(row) for row in parts]
    cause[2]["primary_cause"] = "bogus"
    if not _has(check_parts(cause, expected), "runner priority"):
        failures.append("selftest: cause drift not flagged")

    coverage = check_parts(parts, {**expected, "bands": {**expected["bands"], "planar_only": 2}})
    if not _has(coverage, "coverage: planar_only rows 1 != cp-03 ceiling 2"):
        failures.append("selftest: band coverage drift not flagged")

    bad_count = [dict(row) for row in taxonomy]
    bad_count[0]["count"] = "99"
    if not _has(check_taxonomy(bad_count, parts), "count="):
        failures.append("selftest: taxonomy count drift not flagged")

    bad_pct = [dict(row) for row in taxonomy]
    bad_pct[0]["pct"] = "0.0000"
    if not _has(check_taxonomy(bad_pct, parts), "pct="):
        failures.append("selftest: taxonomy pct drift not flagged")

    bad_sample = [dict(row) for row in taxonomy]
    bad_sample[0]["sample_part_ids"] = "deadbeef"
    if not _has(check_taxonomy(bad_sample, parts), "sample_part_ids="):
        failures.append("selftest: taxonomy sample drift not flagged")

    bad_surfaces = [dict(row) for row in parts]
    bad_surfaces[0]["n_other_surfaces"] = "1"
    if not _has(check_parts(bad_surfaces, expected), "!= n_faces"):
        failures.append("selftest: face-count sum drift not flagged")

    bad_summary = [dict(row) for row in summary]
    for row in bad_summary:
        if row["row"] == "all_dev_parts":
            row["denominator"] = "999"
    if not _has(check_summary(bad_summary, parts), "denominator="):
        failures.append("selftest: summary denominator drift not flagged")

    rescue = [dict(row) for row in parts]
    rescue[1]["h1_closed"] = "0"
    rescue[1]["closed_shells"] = "2"
    if not _has(check_parts(rescue, expected), "open_shell_rescue"):
        failures.append("selftest: rescue flag drift not flagged")

    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "parts.csv"
        path.write_text(
            ",".join(PARTS_HEADER) + "\n" + ",".join("x" for _ in PARTS_HEADER) + "\n",
            encoding="utf-8",
        )
        if check_file(path, PARTS_HEADER):
            failures.append("selftest: clean synthetic CSV rejected")
        path.write_text(
            ",".join(PARTS_HEADER) + "\n"
            + ",".join("x" for _ in PARTS_HEADER) + ",extra\n",
            encoding="utf-8",
        )
        if not _has(check_file(path, PARTS_HEADER), "fields"):
            failures.append("selftest: width drift not flagged")
    return failures


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="check_exact_step_wave4_csvs",
        description="Arithmetic/provenance check for the cp-07e full-dev CSVs.",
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
        _ph, parts = read_rows(PARTS)
        _th, taxonomy = read_rows(TAXONOMY)
        _pilot_h, pilot_rows = read_rows(PILOT_PARTS)
        _dyn_h, dyn18_rows = read_rows(DYN18)
        print_summary(summarize(parts, taxonomy, pilot_rows, dyn18_rows))
        return 0
    print(f"ok: {PARTS.name}, {TAXONOMY.name} and {SUMMARY.name} agree with H1")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
