#!/usr/bin/env python3
"""Check the cp-07c wave-3 pilot CSVs (arithmetic + provenance).

The pilot family is two committed CSVs:

* ``exact-step-wave3-pilot-parts.csv`` — one row per attempted part,
  derived from the runner's runtime JSONL (status, primary cause, OCCT
  status, face counts, timings) joined with the cp-03 H1 ceiling class.
* ``exact-step-wave3-pilot-taxonomy.csv`` — the runner's
  ``status,primary_cause,count,pct,sample_part_ids`` aggregation over
  the same JSONL.

This checker mechanically re-derives every aggregate from the parts
CSV, so no prose figure can drift from the data:

1. both files parse at a constant width with clean fields;
2. every part id is unique and every row has a known status/class;
3. the pilot covers exactly the cp-03 ceiling population
   (``planar_only`` + ``planar_cyl`` of ``exact-step-h1-ceiling.csv``
   ``dev_total``);
4. ``primary_cause`` reproduces the runner's documented priority
   (refusal label, first OCCT status, rule prefix, status);
5. face counts add up (``n_planes + n_cylinders + n_other`` equals
   ``n_faces``; ``n_decoded + n_fitted`` equals ``n_faces``);
6. taxonomy counts/pcts/sample ids equal the recomputation over the
   parts CSV, in the same order the runner sorts them.

``--summary`` prints the exact numbers quoted by the evidence note;
``--selftest`` pins each discriminating edge on a synthetic fixture
(duplicate id, cause drift, count/pct/sample drift, coverage drift).
"""

from __future__ import annotations

import argparse
import csv
import io
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
PARTS = DATA / "exact-step-wave3-pilot-parts.csv"
TAXONOMY = DATA / "exact-step-wave3-pilot-taxonomy.csv"
H1_CEILING = DATA / "exact-step-h1-ceiling.csv"

PARTS_HEADER = (
    "sha256",
    "ceiling_class",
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
    "local_path",
)
TAXONOMY_HEADER = ("status", "primary_cause", "count", "pct", "sample_part_ids")

STATUSES = ("exact_ok", "emitter_refused", "validation_failed", "error")
CEILING_CLASSES = ("planar_only", "planar_cyl")
_TAXONOMY_SAMPLE_LIMIT = 5


def read_rows(path: Path) -> tuple[tuple[str, ...], list[dict[str, str]]]:
    """Parse one CSV, returning its header and rows (no width checks)."""
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        header = tuple(reader.fieldnames or ())
        rows = [dict(row) for row in reader]
    return header, rows


def check_file(path: Path, header: tuple[str, ...] | None = None) -> list[str]:
    """Width/whitespace/header check shared by both pilot CSVs."""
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


def ceiling_counts(path: Path = H1_CEILING) -> dict[str, int]:
    """The pre-registered pilot population from the cp-03 ceiling CSV."""
    _header, rows = read_rows(path)
    by_name = {row["row"]: row for row in rows}
    total = by_name["dev_total"]
    return {name: int(total[name]) for name in CEILING_CLASSES}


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


def check_parts(
    rows: list[dict[str, str]],
    expected_classes: dict[str, int] | None = None,
) -> list[str]:
    """Every row-level invariant, including the cp-03 ceiling coverage."""
    failures: list[str] = []
    seen: set[str] = set()
    seen_paths: set[str] = set()
    class_counts: Counter[str] = Counter()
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
        if local_path:
            if local_path in seen_paths:
                failures.append(f"part {label}: duplicate local_path {local_path!r}")
            seen_paths.add(local_path)
        class_name = row.get("ceiling_class") or ""
        if class_name not in CEILING_CLASSES:
            failures.append(f"part {label}: unknown ceiling_class {class_name!r}")
        else:
            class_counts[class_name] += 1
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
            value = row.get(key, "")
            if value not in ("", "0", "1"):
                failures.append(f"part {label}: {key}={value!r} not 0/1/blank")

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

    if expected_classes is not None:
        for name in CEILING_CLASSES:
            want = expected_classes.get(name, 0)
            got = class_counts.get(name, 0)
            if got != want:
                failures.append(
                    f"coverage: {name} rows {got} != cp-03 ceiling {want}"
                )
        unexpected = set(class_counts) - set(CEILING_CLASSES)
        if unexpected:
            failures.append(f"coverage: unexpected ceiling classes {sorted(unexpected)}")
    return failures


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
        if len(bucket) < _TAXONOMY_SAMPLE_LIMIT:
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


def check_committed(data_dir: Path = DATA) -> list[str]:
    """Validate both pilot CSVs against each other and the H1 ceiling."""
    parts_path = data_dir / PARTS.name
    taxonomy_path = data_dir / TAXONOMY.name
    failures: list[str] = []
    for path in (parts_path, taxonomy_path):
        if not path.is_file():
            failures.append(f"missing {path}")
    if failures:
        return failures
    failures.extend(check_file(parts_path, PARTS_HEADER))
    failures.extend(check_file(taxonomy_path, TAXONOMY_HEADER))
    parts_header, parts = read_rows(parts_path)
    taxonomy_header, taxonomy = read_rows(taxonomy_path)
    if parts_header != PARTS_HEADER or taxonomy_header != TAXONOMY_HEADER:
        return failures
    failures.extend(check_parts(parts, ceiling_counts(H1_CEILING)))
    failures.extend(check_taxonomy(taxonomy, parts))
    return failures


def summarize(parts: list[dict[str, str]], taxonomy: list[dict[str, str]]) -> dict[str, Any]:
    """The exact figures quoted by the evidence note."""
    total = len(parts)
    exact = sum(1 for row in parts if row.get("status") == "exact_ok")
    per_class: dict[str, Any] = {}
    for name in CEILING_CLASSES:
        rows = [row for row in parts if row.get("ceiling_class") == name]
        passed = sum(1 for row in rows if row.get("status") == "exact_ok")
        per_class[name] = {
            "attempted": len(rows),
            "exact_ok": passed,
            "pct": (passed / len(rows) * 100.0) if rows else 0.0,
        }
    by_status = Counter(row.get("status", "") for row in parts)
    return {
        "attempted": total,
        "exact_ok": exact,
        "exact_ok_pct": (exact / total * 100.0) if total else 0.0,
        "per_class": per_class,
        "by_status": {status: by_status.get(status, 0) for status in STATUSES},
        "taxonomy": taxonomy,
    }


def print_summary(summary: dict[str, Any]) -> None:
    print(
        f"attempted {summary['attempted']}  exact_ok {summary['exact_ok']} "
        f"({summary['exact_ok_pct']:.2f}%)"
    )
    for name in CEILING_CLASSES:
        band = summary["per_class"][name]
        print(
            f"{name}: {band['exact_ok']}/{band['attempted']} "
            f"({band['pct']:.2f}%)"
        )
    for status, count in summary["by_status"].items():
        print(f"status {status}: {count}")
    print("taxonomy:")
    for row in summary["taxonomy"]:
        print(
            f"  {row['status']}/{row['primary_cause']}: {row['count']} "
            f"({row['pct']}%) e.g. {(row['sample_part_ids'] or '').split(';')[0]}"
        )


# ---------------------------------------------------------------------------
# Selftest: synthetic fixture + one mutation per discriminating edge
# ---------------------------------------------------------------------------


def _fixture_parts() -> list[dict[str, str]]:
    base = {
        "ceiling_class": "planar_only",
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
        "local_path": "corpus/selftest/a.CATPart",
    }
    rows = [
        {**base, "sha256": "a" * 64, "local_path": "corpus/selftest/a.CATPart"},
        {**base, "sha256": "b" * 64, "local_path": "corpus/selftest/b.CATPart"},
        {
            **base,
            "sha256": "c" * 64,
            "local_path": "corpus/selftest/c.CATPart",
            "ceiling_class": "planar_cyl",
            "status": "emitter_refused",
            "primary_cause": "corner-refit-exceeded",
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
            "refusal": "corner-refit-exceeded",
        },
    ]
    return rows


def _has(failures: list[str], needle: str) -> bool:
    return any(needle in failure for failure in failures)


def run_selftest() -> list[str]:
    failures: list[str] = []
    parts = _fixture_parts()
    expected = {"planar_only": 2, "planar_cyl": 1}
    if check_parts(parts, expected):
        failures.append(f"selftest: clean fixture rejected: {check_parts(parts, expected)}")
    taxonomy = taxonomy_from_parts(parts)
    if check_taxonomy(taxonomy, parts):
        failures.append(f"selftest: clean taxonomy rejected: {check_taxonomy(taxonomy, parts)}")

    duplicate = [dict(row) for row in parts]
    duplicate[1]["sha256"] = duplicate[0]["sha256"]
    if not _has(check_parts(duplicate, expected), "duplicate sha256"):
        failures.append("selftest: duplicate sha256 not flagged")

    cause = [dict(row) for row in parts]
    cause[2]["primary_cause"] = "bogus"
    if not _has(check_parts(cause, expected), "runner priority"):
        failures.append("selftest: cause drift not flagged")

    coverage = check_parts(parts, {"planar_only": 1, "planar_cyl": 2})
    if not _has(coverage, "coverage: planar_only rows 2 != cp-03 ceiling 1"):
        failures.append("selftest: coverage drift not flagged")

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
        prog="check_exact_step_wave3_csvs",
        description="Arithmetic/provenance check for the cp-07c pilot CSVs.",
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
        _parts_header, parts = read_rows(PARTS)
        _taxonomy_header, taxonomy = read_rows(TAXONOMY)
        print_summary(summarize(parts, taxonomy))
        return 0
    print(f"ok: {PARTS.name} and {TAXONOMY.name} agree with the cp-03 ceiling")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
