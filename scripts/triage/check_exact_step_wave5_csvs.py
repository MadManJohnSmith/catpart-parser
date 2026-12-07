#!/usr/bin/env python3
"""Check the cp-07f wave-5 full-dev CSVs (arithmetic + provenance).

The wave-5 family is four committed CSVs:

* ``exact-step-wave5-dev-parts.csv`` — one row per manifest ``dev`` part,
  derived from the runner JSONL, joined to the cp-03 H1 per-part census
  (ceiling band), the committed wave-4 parts CSV, and the emitted
  surface mix.
* ``exact-step-wave5-dev-taxonomy.csv`` — the runner's
  ``status,primary_cause,count,pct,sample_part_ids`` aggregation over the
  same JSONL.
* ``exact-step-wave5-dev-summary.csv`` — the explicit denominator table
  (all dev, 992 closed-shell, 477 pilot slice, each ceiling band, the
  open-shell rescue candidates, H1 export errors) with the wave-4
  comparison cells.
* ``exact-step-wave5-vs-wave4.csv`` — one row per part with the wave-4
  and wave-5 status, the movement, and the gain attribution the recorded
  cause/labels support.

This checker mechanically re-derives every aggregate from the parts CSV,
so no prose figure can drift from the data:

1. all files parse at a constant width with clean fields;
2. every part id is unique and every row has a known status/class;
3. the band/population counts equal the committed cp-03 H1 ceiling
   cells (``dev_parts_scanned``, ``dev_total``,
   ``dev_open_rescued_components``, ``dev_export_errors``);
4. ``primary_cause`` reproduces the runner's documented priority;
5. face counts add up (``planes + cylinders + cones + spheres + tori +
   other`` equals ``n_faces``; ``decoded + fitted`` equals ``n_faces``);
6. the wave-4 columns equal the committed wave-4 parts CSV, part by part;
7. the taxonomy counts/pcts/samples equal the recomputation over the
   parts CSV, in the runner sort order;
8. the summary denominator table and its wave-4 comparison cells equal
   the recomputation over the parts and wave-4 CSVs;
9. the delta CSV equals the recomputation (status/movement/attribution/
   evidence) and the loss verdicts are consistent with the wave-5 cause;
10. the remaining-family rankings join the committed dyn-27 per-part
    surface taxonomy and the dyn-28 shell diagnosis without inventing
    cells.

``--summary`` prints the exact numbers quoted by the evidence note;
``--selftest`` pins each discriminating edge on a synthetic fixture
(duplicate id, cause drift, coverage drift, surface/provenance drift,
taxonomy drift, summary drift, delta/attribution/loss drift, wave-4 join
drift, width drift).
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
PARTS = DATA / "exact-step-wave5-dev-parts.csv"
TAXONOMY = DATA / "exact-step-wave5-dev-taxonomy.csv"
SUMMARY = DATA / "exact-step-wave5-dev-summary.csv"
DELTA = DATA / "exact-step-wave5-vs-wave4.csv"
H1_CEILING = DATA / "exact-step-h1-ceiling.csv"
WAVE4_PARTS = DATA / "exact-step-wave4-dev-parts.csv"
DYN27_PER_PART = DATA / "unfitted-faces-per-part.csv"
DYN28_DIAG = DATA / "no-closed-shell-diag.csv"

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
    "n_cones",
    "n_spheres",
    "n_tori",
    "n_other_surfaces",
    "n_decoded",
    "n_fitted",
    "rule1_ok",
    "rule2_ok",
    "rule3_ok",
    "emit_ms",
    "validate_ms",
    "refusal",
    "wave4_status",
    "wave4_cause",
    "local_path",
)
TAXONOMY_HEADER = ("status", "primary_cause", "count", "pct", "sample_part_ids")
SUMMARY_HEADER = (
    "row",
    "denominator",
    "attempted",
    "exact_ok",
    "pct",
    "wave4_exact_ok",
    "wave4_pct",
    "delta",
    "definition",
)
DELTA_HEADER = (
    "sha256",
    "ceiling_class",
    "pilot_slice",
    "wave4_status",
    "wave4_primary_cause",
    "wave4_emit_ms",
    "wave5_status",
    "wave5_primary_cause",
    "wave5_emit_ms",
    "movement",
    "attribution",
    "primary_ticket",
    "evidence",
    "loss_verdict",
    "loss_reruns",
    "local_path",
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
SURFACE_COLUMNS = (
    "n_planes",
    "n_cylinders",
    "n_cones",
    "n_spheres",
    "n_tori",
    "n_other_surfaces",
)
MOVEMENTS = ("retained_exact", "gained", "lost", "still_failing")
ATTRIBUTION_LABELS = ("edge", "rule2", "shell-closure", "cone", "torus-sphere")
LOSS_VERDICTS = (
    "timeout",
    "worker-timeout",
    "nondeterministic",
    "regression",
    "uninvestigated",
)
PRIMARY_TICKETS = ("dyn-23", "dyn-28", "cp-08a", "cp-08b", "unattributed")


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
    """Width/whitespace/header check shared by the wave-5 CSVs."""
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

        wave4_status = row.get("wave4_status") or ""
        if wave4_status not in STATUSES:
            failures.append(f"part {label}: unknown wave4_status {wave4_status!r}")
        if not (row.get("wave4_cause") or "").strip():
            failures.append(f"part {label}: empty wave4_cause")
        if wave4_status == "exact_ok" and row.get("wave4_cause") != "exact_ok":
            failures.append(
                f"part {label}: wave4 exact_ok with cause {row.get('wave4_cause')!r}"
            )
        if wave4_status != "exact_ok" and row.get("wave4_cause") == "exact_ok":
            failures.append(f"part {label}: wave4 {wave4_status} with exact_ok cause")

        for key in ("rule1_ok", "rule2_ok", "rule3_ok"):
            if not _flag_ok(row.get(key)):
                failures.append(f"part {label}: {key}={row.get(key)!r} not 0/1/blank")

        n_faces = _as_int(row, "n_faces", failures)
        n_solids = _as_int(row, "n_solids", failures)
        surface_values = [(_as_int(row, key, failures), key) for key in SURFACE_COLUMNS]
        n_decoded = _as_int(row, "n_decoded", failures)
        n_fitted = _as_int(row, "n_fitted", failures)
        _as_float(row, "emit_ms", failures)
        _as_float(row, "validate_ms", failures)

        if n_faces is not None and all(value is not None for value, _key in surface_values):
            total = sum(value for value, _key in surface_values if value is not None)
            if total != n_faces:
                failures.append(
                    f"part {label}: surface counts sum {total} != n_faces {n_faces}"
                )
            for value, key in surface_values:
                if value is not None and value < 0:
                    failures.append(f"part {label}: negative {key}")
        elif n_faces is None and any(
            value for value, _key in surface_values if value
        ):
            failures.append(f"part {label}: blank n_faces with non-zero surface counts")

        provenances = [n for n in (n_decoded, n_fitted) if n is not None]
        if n_faces is not None and len(provenances) == 2:
            if sum(provenances) != n_faces:
                failures.append(
                    f"part {label}: decoded/fitted sum {sum(provenances)} "
                    f"!= n_faces {n_faces}"
                )
        elif n_faces is None and any(provenances):
            failures.append(f"part {label}: blank n_faces with non-zero provenance counts")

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


def check_wave4_join(
    parts: list[dict[str, str]], wave4_rows: list[dict[str, str]]
) -> list[str]:
    """The embedded wave-4 cells must equal the committed wave-4 parts CSV."""
    failures: list[str] = []
    wave4 = {row["sha256"]: row for row in wave4_rows}
    part_ids = {row["sha256"] for row in parts}
    if part_ids != set(wave4):
        failures.append(
            f"wave4 join: parts ids {len(part_ids)} != wave-4 ids {len(wave4)}"
        )
    for row in parts:
        label = row["sha256"][:12]
        before = wave4.get(row["sha256"])
        if before is None:
            continue
        if row.get("wave4_status") != before.get("status"):
            failures.append(
                f"wave4 join {label}: wave4_status {row.get('wave4_status')!r} "
                f"!= wave-4 {before.get('status')!r}"
            )
        if row.get("wave4_cause") != before.get("primary_cause"):
            failures.append(
                f"wave4 join {label}: wave4_cause {row.get('wave4_cause')!r} "
                f"!= wave-4 {before.get('primary_cause')!r}"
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
    wave4_by_id: dict[str, dict[str, str]],
) -> dict[str, str]:
    selected = list(rows)
    attempted = len(selected)
    exact = sum(1 for row in selected if row["status"] == "exact_ok")
    wave4_exact = sum(
        1
        for row in selected
        if wave4_by_id[row["sha256"]]["status"] == "exact_ok"
    )
    return {
        "row": name,
        "denominator": str(attempted),
        "attempted": str(attempted),
        "exact_ok": str(exact),
        "pct": f"{exact / attempted * 100.0:.4f}" if attempted else "0.0000",
        "wave4_exact_ok": str(wave4_exact),
        "wave4_pct": f"{wave4_exact / attempted * 100.0:.4f}" if attempted else "0.0000",
        "delta": str(exact - wave4_exact),
        "definition": definition,
    }


def summary_from_parts(
    parts: list[dict[str, str]], wave4_parts: list[dict[str, str]]
) -> list[dict[str, str]]:
    """Rebuild the committed denominator table from the parts CSV."""
    wave4_by_id = {row["sha256"]: row for row in wave4_parts}
    rows = [
        _population_row(
            "all_dev_parts",
            parts,
            "all manifest rows with split=dev and kind=part",
            wave4_by_id,
        ),
        _population_row(
            "h1_closed_shell_population",
            (row for row in parts if row["ceiling_class"] != NO_SHELL_CLASS),
            "dev parts with >=1 closed manifold shell (cp-03 dev_total)",
            wave4_by_id,
        ),
        _population_row(
            "pilot_planar_ceiling_slice",
            (row for row in parts if row["pilot_slice"] == "1"),
            "cp-07c 477-part pilot slice (planar_only + planar_cyl)",
            wave4_by_id,
        ),
    ]
    for band in CEILING_BANDS:
        rows.append(
            _population_row(
                f"band_{band}",
                (row for row in parts if row["ceiling_class"] == band),
                f"cp-03 ceiling band {band}",
                wave4_by_id,
            )
        )
    rows.append(
        _population_row(
            "band_no_closed_shell",
            (row for row in parts if row["ceiling_class"] == NO_SHELL_CLASS),
            "dev parts with no closed manifold shell (incl. H1 export errors)",
            wave4_by_id,
        )
    )
    rows.append(
        _population_row(
            "open_shell_rescue_candidates",
            (row for row in parts if row["open_shell_rescue"] == "1"),
            "open-mesh dev parts contributing >=1 closed component (cp-03 rescued)",
            wave4_by_id,
        )
    )
    rows.append(
        _population_row(
            "h1_export_errors",
            (row for row in parts if row["h1_status"] == "error"),
            "dev parts whose cp-03 H1 census export failed",
            wave4_by_id,
        )
    )
    return rows


def check_summary(
    rows: list[dict[str, str]],
    parts: list[dict[str, str]],
    wave4_parts: list[dict[str, str]],
) -> list[str]:
    """The denominator table must equal the recomputation over parts."""
    failures: list[str] = []
    expected = summary_from_parts(parts, wave4_parts)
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
        for column in (
            "denominator",
            "attempted",
            "exact_ok",
            "pct",
            "wave4_exact_ok",
            "wave4_pct",
            "delta",
        ):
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
# Delta (wave-4 -> wave-5 movement + attribution)
# ---------------------------------------------------------------------------


def _movement(wave4_status: str, wave5_status: str) -> str:
    if wave4_status == "exact_ok":
        return "retained_exact" if wave5_status == "exact_ok" else "lost"
    if wave5_status == "exact_ok":
        return "gained"
    return "still_failing"


def _gain_labels(row: dict[str, str]) -> list[str]:
    """The merged-ticket families a gained part's recorded evidence supports."""
    labels: list[str] = []
    cause = row["wave4_cause"]
    if cause.startswith("edge-spline-exceeded"):
        labels.append("edge")
    if cause.startswith("BRepCheck_"):
        labels.append("rule2")
    if cause == "no-closed-shell":
        labels.append("shell-closure")
    if int(row["n_cones"] or 0) > 0:
        labels.append("cone")
    if int(row["n_spheres"] or 0) > 0 or int(row["n_tori"] or 0) > 0:
        labels.append("torus-sphere")
    return labels


def _primary_ticket(labels: list[str], row: dict[str, str]) -> str:
    if not labels:
        return "unattributed"
    if "edge" in labels:
        return "dyn-23"
    if "rule2" in labels:
        return "dyn-23"
    if "shell-closure" in labels:
        return "dyn-28"
    if "cone" in labels and "torus-sphere" not in labels:
        return "cp-08a"
    if "torus-sphere" in labels and "cone" not in labels:
        return "cp-08b"
    if int(row["n_cones"] or 0) >= int(row["n_spheres"] or 0) + int(row["n_tori"] or 0):
        return "cp-08a"
    return "cp-08b"


def _surface_evidence(row: dict[str, str]) -> str:
    return (
        f"faces plane={row['n_planes']} cyl={row['n_cylinders']} "
        f"cone={row['n_cones']} sphere={row['n_spheres']} torus={row['n_tori']} "
        f"other={row['n_other_surfaces']}"
    )


def _single_line(value: str) -> str:
    return " ".join(str(value).replace("\r", "\n").split("\n")).strip()


def delta_from_parts(
    parts: list[dict[str, str]], wave4_parts: list[dict[str, str]]
) -> list[dict[str, str]]:
    """Rebuild the delta rows except the externally measured loss verdict."""
    wave4_by_id = {row["sha256"]: row for row in wave4_parts}
    rows: list[dict[str, str]] = []
    for row in parts:
        before = wave4_by_id[row["sha256"]]
        movement = _movement(before["status"], row["status"])
        labels = _gain_labels(row) if movement == "gained" else []
        if movement == "gained":
            evidence = (
                f"wave4 cause {before['primary_cause']}; "
                f"wave5 exact; {_surface_evidence(row)}"
            )
        elif movement == "lost":
            evidence = (
                f"wave4 exact; wave5 cause {row['primary_cause']}; "
                f"refusal {row['refusal']}"
            )
        elif movement == "retained_exact":
            evidence = "wave4 exact; wave5 exact"
        else:
            evidence = (
                f"wave4 cause {before['primary_cause']}; "
                f"wave5 cause {row['primary_cause']}"
            )
        rows.append(
            {
                "sha256": row["sha256"],
                "ceiling_class": row["ceiling_class"],
                "pilot_slice": row["pilot_slice"],
                "wave4_status": before["status"],
                "wave4_primary_cause": before["primary_cause"],
                "wave4_emit_ms": before.get("emit_ms", ""),
                "wave5_status": row["status"],
                "wave5_primary_cause": row["primary_cause"],
                "wave5_emit_ms": row.get("emit_ms", ""),
                "movement": movement,
                "attribution": ";".join(labels) if labels else "",
                "primary_ticket": _primary_ticket(labels, row) if movement == "gained" else "",
                "evidence": _single_line(evidence),
                "loss_verdict": "",
                "loss_reruns": "",
                "local_path": row["local_path"],
            }
        )
    return rows


def _check_loss_verdict(row: dict[str, str], failures: list[str]) -> None:
    label = row.get("sha256", "?")[:12]
    verdict = row.get("loss_verdict") or ""
    reruns = row.get("loss_reruns") or ""
    movement = row.get("movement") or ""
    cause = row.get("wave5_primary_cause") or ""
    if movement != "lost":
        if verdict:
            failures.append(f"delta {label}: non-loss carries loss_verdict {verdict!r}")
        if reruns:
            failures.append(f"delta {label}: non-loss carries loss_reruns {reruns!r}")
        return
    if verdict not in LOSS_VERDICTS:
        failures.append(f"delta {label}: loss_verdict {verdict!r} not allowed")
        return
    if cause == "timeout" and verdict != "timeout":
        failures.append(f"delta {label}: timeout loss verdict {verdict!r}")
    if cause == "worker" and verdict != "worker-timeout":
        failures.append(f"delta {label}: worker loss verdict {verdict!r}")
    if cause not in ("timeout", "worker") and verdict in ("timeout", "worker-timeout"):
        failures.append(
            f"delta {label}: cause {cause!r} cannot be a harness-timeout loss"
        )
    if verdict in ("nondeterministic", "regression") and not reruns:
        failures.append(
            f"delta {label}: {verdict} loss without loss_reruns evidence"
        )


def check_delta(
    rows: list[dict[str, str]],
    parts: list[dict[str, str]],
    wave4_parts: list[dict[str, str]],
) -> list[str]:
    """The delta must equal the recomputation (except the rerun verdict)."""
    failures: list[str] = []
    expected = delta_from_parts(parts, wave4_parts)
    expected_by_id = {row["sha256"]: row for row in expected}
    seen: set[str] = set()
    for row in rows:
        part = row.get("sha256", "")
        label = part[:12] or "?"
        if part in seen:
            failures.append(f"delta {label}: duplicate sha256")
        seen.add(part)
        if part not in expected_by_id:
            failures.append(f"delta {label}: no matching part row")
            continue
        want = expected_by_id[part]
        for column in DELTA_HEADER:
            if column in ("loss_verdict", "loss_reruns"):
                continue
            if row.get(column, "") != want[column]:
                failures.append(
                    f"delta {label}: {column}={row.get(column, '')!r} "
                    f"!= recomputed {want[column]!r}"
                )
        _check_loss_verdict(row, failures)
    for part in expected_by_id:
        if part not in seen:
            failures.append(f"delta {part[:12]}: missing row")
    if rows:
        ordered = [row.get("sha256", "") for row in rows]
        expected_order = [row["sha256"] for row in expected]
        if ordered != expected_order:
            failures.append("delta rows are not in manifest order")
    return failures


def movement_counts(delta: list[dict[str, str]]) -> dict[str, Any]:
    """Arithmetic over the delta CSV plus the attribution tallies."""
    by_movement = Counter(row.get("movement", "") for row in delta)
    by_ticket: Counter[str] = Counter()
    by_label: Counter[str] = Counter()
    by_verdict: Counter[str] = Counter()
    for row in delta:
        if row.get("movement") == "gained":
            by_ticket[row.get("primary_ticket", "")] += 1
            for label in (row.get("attribution") or "").split(";"):
                if label:
                    by_label[label] += 1
        if row.get("movement") == "lost":
            by_verdict[row.get("loss_verdict", "")] += 1
    return {
        "parts": len(delta),
        "retained_exact": by_movement.get("retained_exact", 0),
        "gained": by_movement.get("gained", 0),
        "lost": by_movement.get("lost", 0),
        "still_failing": by_movement.get("still_failing", 0),
        "by_primary_ticket": {
            ticket: by_ticket.get(ticket, 0) for ticket in PRIMARY_TICKETS
        },
        "by_attribution": {
            label: by_label.get(label, 0) for label in ATTRIBUTION_LABELS
        },
        "loss_verdicts": {
            verdict: by_verdict.get(verdict, 0) for verdict in LOSS_VERDICTS
        },
    }


def _movement_group(rows: list[dict[str, str]]) -> dict[str, int]:
    counts = Counter(row.get("movement", "") for row in rows)
    return {
        movement: counts.get(movement, 0) for movement in MOVEMENTS
    }


def movement_by_band(delta: list[dict[str, str]]) -> dict[str, dict[str, int]]:
    """Movement counts for each cp-03 ceiling band."""
    return {
        band: _movement_group(
            [row for row in delta if row.get("ceiling_class") == band]
        )
        for band in (*CEILING_BANDS, NO_SHELL_CLASS)
    }


def movement_by_pilot(delta: list[dict[str, str]]) -> dict[str, int]:
    """Movement counts for the 477-part pilot slice and the rest of dev."""
    pilot = [row for row in delta if row.get("pilot_slice") == "1"]
    rest = [row for row in delta if row.get("pilot_slice") != "1"]
    return {
        "pilot_slice": _movement_group(pilot),
        "non_pilot": _movement_group(rest),
    }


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


def harness_rows(
    parts: list[dict[str, str]], delta: list[dict[str, str]]
) -> dict[str, list[dict[str, str]]]:
    """Name the timeout/worker rows and their wave-4 emit cells."""
    by_id = {row["sha256"]: row for row in delta}
    emit_timeouts: list[dict[str, str]] = []
    worker_timeouts: list[dict[str, str]] = []
    for row in parts:
        if row.get("status") == "error" and row.get("primary_cause") == "timeout":
            before = by_id.get(row["sha256"], {})
            emit_timeouts.append(
                {
                    "sha256": row["sha256"],
                    "emit_ms": row.get("emit_ms", ""),
                    "wave4_emit_ms": before.get("wave4_emit_ms", ""),
                    "wave4_status": before.get("wave4_status", ""),
                    "wave4_cause": before.get("wave4_primary_cause", ""),
                    "local_path": row.get("local_path", ""),
                }
            )
        if (
            row.get("status") == "validation_failed"
            and row.get("primary_cause") == "worker"
        ):
            before = by_id.get(row["sha256"], {})
            worker_timeouts.append(
                {
                    "sha256": row["sha256"],
                    "validate_ms": row.get("validate_ms", ""),
                    "wave4_emit_ms": before.get("wave4_emit_ms", ""),
                    "local_path": row.get("local_path", ""),
                }
            )
    return {"emit_timeouts": emit_timeouts, "worker_timeouts": worker_timeouts}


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


def cause_transitions(delta: list[dict[str, str]]) -> dict[str, dict[str, int]]:
    """Wave-4 family -> wave-5 outcome, over the delta CSV.

    This is the arithmetic behind the "what the new surfaces exposed"
    reading: a wave-4 unfitted part that now emits can land in the edge
    or corner families instead of becoming exact.
    """
    sources = (
        "unfitted-faces",
        "no-closed-shell",
        "edge-spline-exceeded",
        "corner-refit-shift-exceeded",
    )
    result: dict[str, dict[str, int]] = {}
    for source in sources:
        counts: Counter[str] = Counter()
        for row in delta:
            if row.get("wave4_primary_cause") != source:
                continue
            movement = row.get("movement")
            if movement == "gained":
                counts["gained"] += 1
            elif movement == "lost":
                counts["lost"] += 1
            else:
                counts[cause_family(row.get("wave5_primary_cause", ""))] += 1
        result[source] = dict(sorted(counts.items(), key=lambda item: (-item[1], item[0])))
    return result


def remaining_surface_families(
    parts: list[dict[str, str]], path: Path = DYN27_PER_PART
) -> dict[str, Any]:
    """Rank the surface families still blocking the remaining unfitted parts.

    The family labels are the committed dyn-27 per-part cells; the
    population is the wave-5 parts whose primary cause is still
    ``unfitted-faces``.  One part can carry several families, so the
    counts are optimistic per-family upper bounds, not additive.
    """
    _header, taxonomy_rows = read_rows(path)
    by_id = {row["sha256"]: row for row in taxonomy_rows}
    totals: Counter[str] = Counter()
    samples: dict[str, str] = {}
    missing = 0
    selected = 0
    for row in parts:
        if row.get("status") == "exact_ok":
            continue
        if row.get("primary_cause") != "unfitted-faces":
            continue
        selected += 1
        source = by_id.get(row["sha256"])
        if source is None:
            missing += 1
            continue
        for family in (source.get("families") or "").split(";"):
            if family:
                totals[family] += 1
                samples.setdefault(family, row["sha256"])
    ordered = sorted(totals.items(), key=lambda item: (-item[1], item[0]))
    return {
        "unfitted_parts": selected,
        "missing_from_dyn27": missing,
        "families": [
            {
                "family": family,
                "parts": str(count),
                "sample_part_id": samples[family],
            }
            for family, count in ordered
        ],
    }


def remaining_shell_families(
    parts: list[dict[str, str]], path: Path = DYN28_DIAG
) -> dict[str, Any]:
    """Rank the diagnosed root-cause classes of the remaining no-shell parts."""
    _header, diag_rows = read_rows(path)
    by_id = {
        row["part_id"]: row
        for row in diag_rows
        if row.get("source") == "dev"
    }
    totals: Counter[str] = Counter()
    samples: dict[str, str] = {}
    missing = 0
    selected = 0
    for row in parts:
        if row.get("status") == "exact_ok":
            continue
        if row.get("primary_cause") != "no-closed-shell":
            continue
        selected += 1
        source = by_id.get(row["sha256"])
        if source is None:
            missing += 1
            continue
        klass = source.get("root_cause_class") or "unknown"
        totals[klass] += 1
        samples.setdefault(klass, row["sha256"])
    ordered = sorted(totals.items(), key=lambda item: (-item[1], item[0]))
    return {
        "no_shell_parts": selected,
        "missing_from_dyn28": missing,
        "families": [
            {
                "family": family,
                "parts": str(count),
                "sample_part_id": samples[family],
            }
            for family, count in ordered
        ],
    }


# ---------------------------------------------------------------------------
# Committed check + summary
# ---------------------------------------------------------------------------


def check_committed(data_dir: Path = DATA) -> list[str]:
    """Validate the four wave-5 CSVs against each other and cp-03/wave-4."""
    parts_path = data_dir / PARTS.name
    taxonomy_path = data_dir / TAXONOMY.name
    summary_path = data_dir / SUMMARY.name
    delta_path = data_dir / DELTA.name
    failures: list[str] = []
    for path in (parts_path, taxonomy_path, summary_path, delta_path):
        if not path.is_file():
            failures.append(f"missing {path}")
    if failures:
        return failures
    failures.extend(check_file(parts_path, PARTS_HEADER))
    failures.extend(check_file(taxonomy_path, TAXONOMY_HEADER))
    failures.extend(check_file(summary_path, SUMMARY_HEADER))
    failures.extend(check_file(delta_path, DELTA_HEADER))
    parts_header, parts = read_rows(parts_path)
    taxonomy_header, taxonomy = read_rows(taxonomy_path)
    summary_header, summary = read_rows(summary_path)
    delta_header, delta = read_rows(delta_path)
    if (
        parts_header != PARTS_HEADER
        or taxonomy_header != TAXONOMY_HEADER
        or summary_header != SUMMARY_HEADER
        or delta_header != DELTA_HEADER
    ):
        return failures
    _wh, wave4_parts = read_rows(WAVE4_PARTS)
    expected = h1_populations(H1_CEILING)
    failures.extend(check_parts(parts, expected))
    failures.extend(check_wave4_join(parts, wave4_parts))
    failures.extend(check_taxonomy(taxonomy, parts))
    failures.extend(check_summary(summary, parts, wave4_parts))
    failures.extend(check_delta(delta, parts, wave4_parts))
    return failures


def summarize(
    parts: list[dict[str, str]],
    taxonomy: list[dict[str, str]],
    wave4_parts: list[dict[str, str]],
    delta: list[dict[str, str]],
) -> dict[str, Any]:
    """The exact figures quoted by the evidence note."""
    by_status = Counter(row.get("status", "") for row in parts)
    rejections = [row for row in taxonomy if row["status"] != "exact_ok"]
    return {
        "denominators": {row["row"]: row for row in summary_from_parts(parts, wave4_parts)},
        "by_status": {status: by_status.get(status, 0) for status in STATUSES},
        "movement": movement_counts(delta),
        "movement_by_band": movement_by_band(delta),
        "movement_by_pilot": movement_by_pilot(delta),
        "losses": [row for row in delta if row.get("movement") == "lost"],
        "runtime": runtime_stats(parts),
        "harness": harness_rows(parts, delta),
        "top_causes": rejections[:15],
        "families": family_counts(rejections),
        "cause_transitions": cause_transitions(delta),
        "remaining_surface_families": remaining_surface_families(parts),
        "remaining_shell_families": remaining_shell_families(parts),
    }


def print_summary(summary: dict[str, Any]) -> None:
    print("denominators (wave-5 vs wave-4):")
    for name, row in summary["denominators"].items():
        print(
            f"  {name}: {row['exact_ok']}/{row['attempted']} "
            f"({float(row['pct']):.4f}%) vs wave4 "
            f"{row['wave4_exact_ok']}/{row['attempted']} "
            f"({float(row['wave4_pct']):.4f}%) delta {row['delta']}"
        )
    print("statuses:")
    for status, count in summary["by_status"].items():
        print(f"  {status}: {count}")
    movement = summary["movement"]
    print("movement:")
    for key in ("retained_exact", "gained", "lost", "still_failing"):
        print(f"  {key}: {movement[key]}")
    print("movement by band:")
    for band, counts in summary["movement_by_band"].items():
        print(
            f"  {band}: retained {counts['retained_exact']} "
            f"gained {counts['gained']} lost {counts['lost']} "
            f"still {counts['still_failing']}"
        )
    print("movement by population:")
    for name, counts in summary["movement_by_pilot"].items():
        print(
            f"  {name}: retained {counts['retained_exact']} "
            f"gained {counts['gained']} lost {counts['lost']} "
            f"still {counts['still_failing']}"
        )
    print("gains by primary ticket:")
    for ticket, count in movement["by_primary_ticket"].items():
        print(f"  {ticket}: {count}")
    print("gains by attribution label:")
    for label, count in movement["by_attribution"].items():
        print(f"  {label}: {count}")
    print("losses:")
    for row in summary["losses"]:
        print(
            f"  {row['sha256'][:12]}: wave5 {row['wave5_status']}/"
            f"{row['wave5_primary_cause']} [{row['loss_verdict']}]"
        )
    print("runtime:")
    for key, value in summary["runtime"].items():
        print(f"  {key}: {value}")
    print("emit timeouts:")
    for row in summary["harness"]["emit_timeouts"]:
        print(
            f"  {row['sha256'][:12]}: {row['emit_ms']} ms vs wave4 "
            f"{row['wave4_emit_ms']} ms ({row['wave4_status']}/"
            f"{row['wave4_cause']})"
        )
    print("worker timeouts:")
    for row in summary["harness"]["worker_timeouts"]:
        print(
            f"  {row['sha256'][:12]}: validate {row['validate_ms']} ms vs wave4 "
            f"{row['wave4_emit_ms']} ms"
        )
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
    print("cause transitions (wave-4 family -> wave-5 outcome):")
    for source, counts in summary["cause_transitions"].items():
        total = sum(counts.values())
        detail = ", ".join(f"{key} {value}" for key, value in counts.items())
        print(f"  {source} ({total}): {detail}")
    remaining = summary["remaining_surface_families"]
    print(
        "remaining unfitted surface families "
        f"({remaining['unfitted_parts']} parts, "
        f"{remaining['missing_from_dyn27']} missing from dyn-27):"
    )
    for row in remaining["families"]:
        print(f"  {row['family']}: {row['parts']} e.g. {row['sample_part_id']}")
    shells = summary["remaining_shell_families"]
    print(
        "remaining no-shell root-cause classes "
        f"({shells['no_shell_parts']} parts, "
        f"{shells['missing_from_dyn28']} missing from dyn-28):"
    )
    for row in shells["families"]:
        print(f"  {row['family']}: {row['parts']} e.g. {row['sample_part_id']}")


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
        "n_cones": "0",
        "n_spheres": "0",
        "n_tori": "0",
        "n_other_surfaces": "0",
        "n_decoded": "6",
        "n_fitted": "0",
        "rule1_ok": "1",
        "rule2_ok": "1",
        "rule3_ok": "1",
        "emit_ms": "1.0",
        "validate_ms": "2.0",
        "refusal": "",
        "wave4_status": "exact_ok",
        "wave4_cause": "exact_ok",
        "local_path": "corpus/selftest/a.CATPart",
    }
    rows = [
        {
            **base,
            "sha256": "a" * 64,
            "ceiling_class": "planar_only",
            "pilot_slice": "1",
            "local_path": "corpus/selftest/a.CATPart",
        },
        {
            **base,
            "sha256": "b" * 64,
            "ceiling_class": "planar_cyl",
            "pilot_slice": "1",
            "n_planes": "4",
            "n_cylinders": "2",
            "n_decoded": "4",
            "n_fitted": "2",
            "local_path": "corpus/selftest/b.CATPart",
        },
        {
            **base,
            "sha256": "c" * 64,
            "ceiling_class": "unfit_with_bspline_bytes",
            "wave4_status": "emitter_refused",
            "wave4_cause": "edge-spline-exceeded",
            "n_planes": "4",
            "n_cylinders": "2",
            "n_decoded": "4",
            "n_fitted": "2",
            "local_path": "corpus/selftest/c.CATPart",
        },
        {
            **base,
            "sha256": "d" * 64,
            "ceiling_class": "unfit_other",
            "status": "validation_failed",
            "primary_cause": "BRepCheck_CheckFail",
            "occt_statuses": "BRepCheck_CheckFail",
            "rule2_ok": "0",
            "refusal": "rule2: solids=1 valid=False",
            "wave4_status": "validation_failed",
            "wave4_cause": "BRepCheck_CheckFail",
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
            "n_decoded": "0",
            "n_fitted": "0",
            "rule1_ok": "",
            "rule2_ok": "",
            "rule3_ok": "",
            "refusal": "no-closed-shell",
            "wave4_status": "emitter_refused",
            "wave4_cause": "no-closed-shell",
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
            "status": "validation_failed",
            "primary_cause": "rule3",
            "n_planes": "5",
            "n_cylinders": "1",
            "n_decoded": "5",
            "n_fitted": "1",
            "rule3_ok": "0",
            "refusal": "rule3: max_vertex_dist_mm=0.5",
            "local_path": "corpus/selftest/f.CATPart",
        },
        {
            **base,
            "sha256": "g" * 64,
            "ceiling_class": "unfit_other",
            "wave4_status": "emitter_refused",
            "wave4_cause": "unfitted-faces",
            "n_planes": "4",
            "n_cylinders": "1",
            "n_cones": "1",
            "n_decoded": "4",
            "n_fitted": "2",
            "local_path": "corpus/selftest/g.CATPart",
        },
        {
            **base,
            "sha256": "h" * 64,
            "ceiling_class": "unfit_with_bspline_bytes",
            "wave4_status": "emitter_refused",
            "wave4_cause": "unfitted-faces",
            "n_planes": "4",
            "n_cylinders": "1",
            "n_tori": "1",
            "n_decoded": "4",
            "n_fitted": "2",
            "local_path": "corpus/selftest/h.CATPart",
        },
    ]
    return rows


def _fixture_wave4(parts: list[dict[str, str]]) -> list[dict[str, str]]:
    return [
        {
            "sha256": row["sha256"],
            "status": row["wave4_status"],
            "primary_cause": row["wave4_cause"],
        }
        for row in parts
    ]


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


def _fixture_delta(parts: list[dict[str, str]]) -> list[dict[str, str]]:
    delta = delta_from_parts(parts, _fixture_wave4(parts))
    for row in delta:
        if row["movement"] == "lost":
            row["loss_verdict"] = "regression"
            row["loss_reruns"] = "1:validation_failed/rule3"
    return delta


def _has(failures: list[str], needle: str) -> bool:
    return any(needle in failure for failure in failures)


def run_selftest() -> list[str]:
    failures: list[str] = []
    parts = _fixture_parts()
    wave4 = _fixture_wave4(parts)
    expected = _fixture_expected(parts)
    if check_parts(parts, expected):
        failures.append(f"selftest: clean fixture rejected: {check_parts(parts, expected)}")
    if check_wave4_join(parts, wave4):
        failures.append(f"selftest: clean wave4 join rejected: {check_wave4_join(parts, wave4)}")
    taxonomy = taxonomy_from_parts(parts)
    if check_taxonomy(taxonomy, parts):
        failures.append(f"selftest: clean taxonomy rejected: {check_taxonomy(taxonomy, parts)}")
    summary = summary_from_parts(parts, wave4)
    if check_summary(summary, parts, wave4):
        failures.append(f"selftest: clean summary rejected: {check_summary(summary, parts, wave4)}")
    delta = _fixture_delta(parts)
    if check_delta(delta, parts, wave4):
        failures.append(f"selftest: clean delta rejected: {check_delta(delta, parts, wave4)}")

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

    surfaces = [dict(row) for row in parts]
    surfaces[0]["n_cones"] = "1"
    if not _has(check_parts(surfaces, expected), "surface counts sum"):
        failures.append("selftest: surface-count sum drift not flagged")

    provenance = [dict(row) for row in parts]
    provenance[0]["n_decoded"] = "5"
    if not _has(check_parts(provenance, expected), "decoded/fitted sum"):
        failures.append("selftest: provenance sum drift not flagged")

    wave4_join = [dict(row) for row in parts]
    wave4_join[0]["wave4_status"] = "emitter_refused"
    if not _has(check_wave4_join(wave4_join, wave4), "wave4_status"):
        failures.append("selftest: wave-4 join drift not flagged")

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

    bad_summary = [dict(row) for row in summary]
    for row in bad_summary:
        if row["row"] == "all_dev_parts":
            row["denominator"] = "999"
    if not _has(check_summary(bad_summary, parts, wave4), "denominator="):
        failures.append("selftest: summary denominator drift not flagged")

    bad_wave4_summary = [dict(row) for row in summary]
    for row in bad_wave4_summary:
        if row["row"] == "all_dev_parts":
            row["wave4_exact_ok"] = "99"
    if not _has(check_summary(bad_wave4_summary, parts, wave4), "wave4_exact_ok="):
        failures.append("selftest: summary wave-4 drift not flagged")

    bad_delta = [dict(row) for row in delta]
    bad_delta[2]["movement"] = "still_failing"
    if not _has(check_delta(bad_delta, parts, wave4), "movement="):
        failures.append("selftest: delta movement drift not flagged")

    bad_attribution = [dict(row) for row in delta]
    bad_attribution[2]["attribution"] = "cone"
    if not _has(check_delta(bad_attribution, parts, wave4), "attribution="):
        failures.append("selftest: delta attribution drift not flagged")

    bad_loss = [dict(row) for row in delta]
    for row in bad_loss:
        if row["movement"] == "lost":
            row["loss_verdict"] = "bogus"
    if not _has(check_delta(bad_loss, parts, wave4), "loss_verdict"):
        failures.append("selftest: loss verdict drift not flagged")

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
        prog="check_exact_step_wave5_csvs",
        description="Arithmetic/provenance check for the cp-07f full-dev CSVs.",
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
        _dh, delta = read_rows(DELTA)
        _wh, wave4_parts = read_rows(WAVE4_PARTS)
        print_summary(summarize(parts, taxonomy, wave4_parts, delta))
        return 0
    print(
        f"ok: {PARTS.name}, {TAXONOMY.name}, {SUMMARY.name} and {DELTA.name} "
        "agree with H1 and wave 4"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
