#!/usr/bin/env python3
"""Diagnostic probe of ``surface_fit`` over the corpus ``split == "dev"`` parts (cp-04b).

For every ``kind=part`` row of ``manifests/corpus-manifest.csv`` with
``split == dev`` this script runs one export (``export_mesh_with_faces``)
and, on the closed, non-empty meshes, one ``refine_face_groups(...,
merge_cosurface=True)`` pass.  It streams one JSONL record per part to
``~/.local/state/catpart-parser/exact-step/surface_fit_dev_probe.jsonl``
(never committed) and aggregates the run into the committed CSV
``docs/evidence/data/surface-fit-dev-probe.csv``.

What is measured (closed parts only):

- face outcomes of the refined groups: planes ``decoded`` vs ``fitted``,
  cylinders ``decoded`` vs ``fitted``, other entities and unfitted;
- how many parts trigger ``record-subsplit`` / ``record-merged``;
- ``p50/p95/p99/max`` of the fitted ``rms_mm`` and ``max_mm``;
- total / per-part export and refine time;
- the ten worst unfitted parts (by unfitted face count, then part id);
- the triangle multiset preservation across refinement (lost/duplicated).

``--check-csv`` mechanically validates the committed CSV (constant
width, clean fields, no duplicate keys, required metrics present) and
``--selftest`` pins the discriminating edge of the checker plus the
aggregation arithmetic on synthetic records.  Neither touches the
corpus.  Only ``split == "dev"`` is ever read; ``heldout-v1`` and
``heldout-v2`` are never opened.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import math
import statistics
import sys
import time
from collections import Counter
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "src"))
MANIFEST = REPO_ROOT / "manifests" / "corpus-manifest.csv"
DEFAULT_CORPUS_ROOT = Path("/home/alan/dev/catpart-corpus")
STATE_DIR = Path.home() / ".local" / "state" / "catpart-parser" / "exact-step"
DEFAULT_JSONL = STATE_DIR / "surface_fit_dev_probe.jsonl"
DEFAULT_CSV = REPO_ROOT / "docs" / "evidence" / "data" / "surface-fit-dev-probe.csv"

CSV_HEADER = ("section", "key", "value")
REQUIRED_KEYS = (
    ("summary", "parts_total"),
    ("summary", "parts_closed"),
    ("summary", "parts_open"),
    ("summary", "parts_export_failed"),
    ("faces", "total"),
    ("faces", "unfitted"),
    ("faces", "fitted_pct"),
    ("splits", "parts_record_subsplit"),
    ("splits", "parts_record_merged"),
    ("distribution", "rms_mm_p50"),
    ("distribution", "rms_mm_p95"),
    ("distribution", "rms_mm_p99"),
    ("distribution", "rms_mm_max"),
    ("distribution", "max_mm_p50"),
    ("distribution", "max_mm_p95"),
    ("distribution", "max_mm_p99"),
    ("distribution", "max_mm_max"),
    ("timing", "total_s"),
    ("worst_unfitted", "1"),
)

#: Rows whose value must parse as a float (the distribution/timing/faces
#: arithmetic the evidence note quotes).
NUMERIC_SECTIONS = ("distribution", "timing")
NUMERIC_KEYS = {
    ("faces", "total"),
    ("faces", "plane_decoded"),
    ("faces", "plane_fitted"),
    ("faces", "cylinder_decoded"),
    ("faces", "cylinder_fitted"),
    ("faces", "other"),
    ("faces", "unfitted"),
    ("faces", "fitted_pct"),
    ("summary", "parts_total"),
    ("summary", "parts_closed"),
    ("summary", "parts_open"),
    ("summary", "parts_export_failed"),
}


# --------------------------------------------------------------------------
# small statistics helpers (deterministic, stdlib only)
# --------------------------------------------------------------------------


def percentile(values: list[float], q: float) -> float:
    """Linear-interpolated percentile (numpy's default method), q in 0..100."""

    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    rank = (len(ordered) - 1) * q / 100.0
    low = math.floor(rank)
    high = math.ceil(rank)
    if low == high:
        return ordered[int(rank)]
    weight = rank - low
    return ordered[low] * (1.0 - weight) + ordered[high] * weight


def _fmt(value: float) -> str:
    return f"{value:.6g}"


# --------------------------------------------------------------------------
# per-part probe
# --------------------------------------------------------------------------


def _empty_record(row: dict) -> dict:
    return {
        "part_id": row["sha256"][:16],
        "path": row["local_path"],
        "ok": False,
        "error": None,
        "seconds": 0.0,
        "export_seconds": 0.0,
        "refine_seconds": 0.0,
        "vertices": 0,
        "triangles": 0,
        "manifold": False,
        "closed_raw": False,
        "oriented": False,
        "boundary_edges": 0,
        "closed": False,
        "groups_in": 0,
        "groups_out": None,
        "provenance": {},
        "subsplit": False,
        "merged": False,
        "faces": {
            "plane_decoded": 0,
            "plane_fitted": 0,
            "cylinder_decoded": 0,
            "cylinder_fitted": 0,
            "other": 0,
            "unfitted": 0,
        },
        "rms_mm": [],
        "max_mm": [],
        "triangles_in": 0,
        "triangles_out": 0,
        "triangles_lost": 0,
        "triangles_duplicated": 0,
    }


def probe_part(path: Path, row: dict) -> dict:
    """Export and refine one part.  Never raises: failures land in ``error``."""

    from catpart.brep.surface_fit import refine_face_groups
    from catpart.geometry.export import export_mesh_with_faces

    record = _empty_record(row)
    start = time.perf_counter()
    try:
        data = path.read_bytes()
    except OSError as exc:
        record["error"] = f"read-error: {exc.__class__.__name__}: {exc}"
        record["seconds"] = time.perf_counter() - start
        return record
    try:
        export_start = time.perf_counter()
        summary, vertices, _triangles, groups = export_mesh_with_faces(data)
        record["export_seconds"] = time.perf_counter() - export_start
    except Exception as exc:  # one broken part never aborts the probe
        record["error"] = f"{exc.__class__.__name__}: {exc}"
        record["seconds"] = time.perf_counter() - start
        return record
    del data
    record["ok"] = True
    mesh = summary.get("mesh") or {}
    record["vertices"] = int(summary.get("vertex_count", 0))
    record["triangles"] = int(summary.get("triangle_count", 0))
    record["manifold"] = bool(mesh.get("manifold", False))
    record["closed_raw"] = bool(mesh.get("closed", False))
    record["oriented"] = bool(mesh.get("oriented", False))
    record["boundary_edges"] = int(mesh.get("boundary_edge_count", 0))
    record["groups_in"] = len(groups)
    record["closed"] = record["closed_raw"] and record["triangles"] > 0
    if not record["closed"]:
        record["seconds"] = time.perf_counter() - start
        return record

    refine_start = time.perf_counter()
    refined, surfaces = refine_face_groups(vertices, groups, merge_cosurface=True)
    record["refine_seconds"] = time.perf_counter() - refine_start
    record["seconds"] = time.perf_counter() - start

    record["groups_out"] = len(refined)
    record["provenance"] = dict(Counter(group.provenance for group in refined))
    record["subsplit"] = "record-subsplit" in record["provenance"]
    record["merged"] = "record-merged" in record["provenance"]

    faces = record["faces"]
    rms: list[float] = []
    maximum: list[float] = []
    for surface in surfaces.values():
        if surface is None:
            faces["unfitted"] += 1
            continue
        rms.append(float(surface.rms_mm))
        maximum.append(float(surface.max_mm))
        if surface.entity == "PLANE":
            key = "plane_decoded" if surface.provenance == "decoded" else "plane_fitted"
        elif surface.entity == "CYLINDRICAL_SURFACE":
            key = (
                "cylinder_decoded"
                if surface.provenance == "decoded"
                else "cylinder_fitted"
            )
        else:
            key = "other"
        faces[key] += 1
    record["rms_mm"] = rms
    record["max_mm"] = maximum

    incoming = Counter(
        tuple(triangle) for group in groups for triangle in group.triangles
    )
    outgoing = Counter(
        tuple(triangle) for group in refined for triangle in group.triangles
    )
    record["triangles_in"] = sum(incoming.values())
    record["triangles_out"] = sum(outgoing.values())
    record["triangles_lost"] = sum((incoming - outgoing).values())
    record["triangles_duplicated"] = sum((outgoing - incoming).values())
    return record


# --------------------------------------------------------------------------
# aggregation -> CSV rows
# --------------------------------------------------------------------------


def _add(rows: list[tuple[str, str, str]], section: str, key: str, value: object) -> None:
    rows.append((section, key, str(value)))


def build_rows(records: list[dict]) -> list[tuple[str, str, str]]:
    rows: list[tuple[str, str, str]] = []
    ok = [record for record in records if record["ok"]]
    failed = [record for record in records if not record["ok"]]
    closed = [record for record in ok if record["closed"]]
    opened = [record for record in ok if not record["closed"]]

    _add(rows, "summary", "parts_total", len(records))
    _add(rows, "summary", "parts_exported", len(ok))
    _add(rows, "summary", "parts_closed", len(closed))
    _add(rows, "summary", "parts_open", len(opened))
    _add(rows, "summary", "parts_export_failed", len(failed))
    _add(
        rows,
        "summary",
        "parts_closed_manifold",
        sum(1 for record in closed if record["manifold"]),
    )
    _add(
        rows,
        "summary",
        "parts_closed_oriented",
        sum(1 for record in closed if record["oriented"]),
    )
    _add(
        rows,
        "summary",
        "parts_with_triangle_loss",
        sum(1 for record in closed if record["triangles_lost"]),
    )
    _add(
        rows,
        "summary",
        "parts_with_triangle_duplication",
        sum(1 for record in closed if record["triangles_duplicated"]),
    )
    _add(
        rows,
        "summary",
        "triangles_lost",
        sum(record["triangles_lost"] for record in closed),
    )
    _add(
        rows,
        "summary",
        "triangles_duplicated",
        sum(record["triangles_duplicated"] for record in closed),
    )

    face_keys = (
        "plane_decoded",
        "plane_fitted",
        "cylinder_decoded",
        "cylinder_fitted",
        "other",
        "unfitted",
    )
    totals = {key: sum(record["faces"][key] for record in closed) for key in face_keys}
    face_total = sum(totals.values())
    fitted_total = face_total - totals["unfitted"]
    for key in face_keys:
        _add(rows, "faces", key, totals[key])
    _add(rows, "faces", "total", face_total)
    _add(rows, "faces", "fitted_total", fitted_total)
    _add(
        rows,
        "faces",
        "fitted_pct",
        _fmt(100.0 * fitted_total / face_total) if face_total else _fmt(0.0),
    )
    for key in ("plane", "cylinder"):
        count = totals[f"{key}_decoded"] + totals[f"{key}_fitted"]
        _add(rows, "faces", f"{key}_total", count)
        _add(rows, "faces", f"{key}_decoded_pct", _fmt(100.0 * totals[f"{key}_decoded"] / count) if count else _fmt(0.0))
        _add(
            rows,
            "faces",
            f"{key}_fitted_pct",
            _fmt(100.0 * totals[f"{key}_fitted"] / count) if count else _fmt(0.0),
        )

    rms = [value for record in closed for value in record["rms_mm"]]
    maximum = [value for record in closed for value in record["max_mm"]]
    for name, values in (("rms_mm", rms), ("max_mm", maximum)):
        for q in (50, 95, 99):
            _add(rows, "distribution", f"{name}_p{q}", _fmt(percentile(values, q)))
        _add(rows, "distribution", f"{name}_max", _fmt(max(values) if values else 0.0))
    _add(rows, "distribution", "rms_mm_samples", len(rms))
    _add(rows, "distribution", "max_mm_samples", len(maximum))
    _add(rows, "distribution", "rms_mm_mean", _fmt(statistics.fmean(rms) if rms else 0.0))

    _add(
        rows,
        "splits",
        "parts_record_subsplit",
        sum(1 for record in closed if record["subsplit"]),
    )
    _add(
        rows,
        "splits",
        "parts_record_merged",
        sum(1 for record in closed if record["merged"]),
    )
    _add(
        rows,
        "splits",
        "groups_in",
        sum(record["groups_in"] for record in closed),
    )
    _add(
        rows,
        "splits",
        "groups_out",
        sum(record["groups_out"] or 0 for record in closed),
    )

    export_seconds = [record["export_seconds"] for record in ok]
    refine_seconds = [record["refine_seconds"] for record in closed]
    part_seconds = [record["seconds"] for record in ok]
    _add(rows, "timing", "total_s", _fmt(sum(part_seconds)))
    _add(rows, "timing", "export_total_s", _fmt(sum(export_seconds)))
    _add(rows, "timing", "refine_total_s", _fmt(sum(refine_seconds)))
    for name, values in (
        ("part_s", part_seconds),
        ("export_s", export_seconds),
        ("refine_s", refine_seconds),
    ):
        for q in (50, 95, 99):
            _add(rows, "timing", f"{name}_p{q}", _fmt(percentile(values, q)))
        _add(rows, "timing", f"{name}_max", _fmt(max(values) if values else 0.0))

    worst = sorted(
        closed,
        key=lambda record: (-record["faces"]["unfitted"], record["part_id"], record["path"]),
    )[:10]
    for rank, record in enumerate(worst, start=1):
        faces = sum(record["faces"].values())
        _add(
            rows,
            "worst_unfitted",
            str(rank),
            f"{record['part_id']} unfitted={record['faces']['unfitted']} "
            f"faces={faces} path={record['path']}",
        )
    return rows


def rows_to_csv(rows: list[tuple[str, str, str]]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(CSV_HEADER)
    writer.writerows(rows)
    return buffer.getvalue()


# --------------------------------------------------------------------------
# CSV checker (the family's mechanical hygiene check)
# --------------------------------------------------------------------------


def check_csv_text(text: str) -> list[str]:
    failures: list[str] = []
    reader = csv.reader(io.StringIO(text))
    rows = list(reader)
    if not rows:
        return ["csv: empty"]
    header = rows[0]
    if tuple(header) != CSV_HEADER:
        failures.append(f"csv: header {header!r} != {CSV_HEADER!r}")
        return failures
    width = len(header)
    seen: set[tuple[str, str]] = set()
    present: set[tuple[str, str]] = set()
    for index, row in enumerate(rows[1:], start=1):
        if len(row) != width:
            failures.append(f"csv: row {index} has {len(row)} fields, header has {width}")
            continue
        for field in row:
            if field != field.strip():
                failures.append(f"csv: row {index} field has stray whitespace")
                break
        section, key, value = row
        if not section or not key or not value:
            failures.append(f"csv: row {index} has an empty field")
            continue
        if (section, key) in seen:
            failures.append(f"csv: duplicate key {section}/{key}")
        seen.add((section, key))
        present.add((section, key))
        if (section, key) in NUMERIC_KEYS or section in NUMERIC_SECTIONS:
            try:
                float(value)
            except ValueError:
                failures.append(f"csv: row {index} value {value!r} is not numeric")
    for section, key in REQUIRED_KEYS:
        if (section, key) not in present:
            failures.append(f"csv: required metric missing: {section}/{key}")
    return failures


def check_csv(path: Path) -> list[str]:
    return check_csv_text(path.read_text(encoding="utf-8"))


_SELFTEST_CSV = (
    "section,key,value\n"
    "faces,total,10\n"
    "worst_unfitted,1,abc unfitted=2 path=dir,name/file.CATPart\n"
    "faces,total,not-a-number\n"
    "faces,total,12\n"
)


def run_checker_selftest() -> list[str]:
    """Pin the discriminating edge: a quoted comma stays at width 3, the
    same value unquoted shifts to width 4, and a duplicate key is flagged.
    """

    failures: list[str] = []
    quoted = 'section,key,value\nworst_unfitted,1,"dir,name/file.CATPart"\n'
    rows = list(csv.reader(io.StringIO(quoted)))
    if len(rows[1]) != 3:
        failures.append("checker selftest: quoted comma row must parse at width 3")
    unquoted = "section,key,value\nworst_unfitted,1,dir,name/file.CATPart\n"
    rows = list(csv.reader(io.StringIO(unquoted)))
    if len(rows[1]) == 3:
        failures.append("checker selftest: unquoted comma row unexpectedly width 3")
    found = check_csv_text(_SELFTEST_CSV)
    if not any("duplicate key" in failure for failure in found):
        failures.append("checker selftest: duplicate key not flagged")
    if not any("not numeric" in failure for failure in found):
        failures.append("checker selftest: non-numeric value not flagged")
    # A well-formed minimal CSV must pass.
    good = rows_to_csv(
        [(section, key, "1") for section, key in REQUIRED_KEYS]
    )
    if check_csv_text(good):
        failures.append(f"checker selftest: well-formed CSV rejected: {check_csv_text(good)}")
    return failures


# --------------------------------------------------------------------------
# aggregation selftest (no corpus)
# --------------------------------------------------------------------------


def _synthetic_record(part_id: str, *, closed=True, faces=None, rms=(1.0,), maximum=(2.0,)) -> dict:
    record = _empty_record({"sha256": part_id * 8, "local_path": f"{part_id}.CATPart"})
    record["ok"] = True
    record["closed"] = closed
    record["manifold"] = closed
    record["oriented"] = closed
    record["groups_in"] = 1
    record["groups_out"] = 1
    record["provenance"] = {"record": 1}
    record["faces"] = {
        "plane_decoded": 0,
        "plane_fitted": 0,
        "cylinder_decoded": 0,
        "cylinder_fitted": 0,
        "other": 0,
        "unfitted": 0,
    }
    record["faces"].update(faces or {"plane_fitted": 1})
    record["rms_mm"] = list(rms)
    record["max_mm"] = list(maximum)
    return record


def run_aggregation_selftest() -> list[str]:
    failures: list[str] = []
    records = [
        _synthetic_record("a", faces={"plane_decoded": 2, "unfitted": 1}, rms=(1.0, 3.0), maximum=(2.0, 4.0)),
        _synthetic_record("b", faces={"cylinder_fitted": 1}, rms=(5.0,), maximum=(6.0,)),
        _synthetic_record("c", closed=False),
    ]
    rows = {(section, key): value for section, key, value in build_rows(records)}
    expected = {
        ("summary", "parts_total"): "3",
        ("summary", "parts_closed"): "2",
        ("summary", "parts_open"): "1",
        ("faces", "total"): "4",
        ("faces", "unfitted"): "1",
        ("faces", "plane_decoded"): "2",
        ("faces", "cylinder_fitted"): "1",
        ("faces", "fitted_pct"): "75",
        ("distribution", "rms_mm_max"): "5",
    }
    for (section, key), value in expected.items():
        got = rows.get((section, key))
        if got != value:
            failures.append(f"aggregation selftest: {section}/{key} = {got!r}, want {value!r}")
    if percentile([1.0, 3.0], 50) != 2.0:
        failures.append("aggregation selftest: percentile p50 of two values")
    csv_text = rows_to_csv(build_rows(records))
    checker = check_csv_text(csv_text)
    if checker:
        failures.append(f"aggregation selftest: generated CSV rejected: {checker[:3]}")
    return failures


# --------------------------------------------------------------------------
# corpus run
# --------------------------------------------------------------------------


def dev_part_rows(manifest: Path) -> list[dict]:
    with manifest.open(newline="", encoding="utf-8") as handle:
        return [
            row
            for row in csv.DictReader(handle)
            if row.get("split") == "dev" and row.get("kind") == "part"
        ]


def _load_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    records = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                records.append(json.loads(line))
    return records


def run_probe(
    *,
    corpus_root: Path,
    manifest: Path,
    jsonl: Path,
    csv_out: Path,
    limit: int | None = None,
    resume: bool = False,
) -> list[dict]:
    rows = dev_part_rows(manifest)
    jsonl.parent.mkdir(parents=True, exist_ok=True)
    records = _load_jsonl(jsonl) if resume else []
    done = {record["part_id"] for record in records}
    if not resume:
        jsonl.write_text("", encoding="utf-8")
    handle = jsonl.open("a", encoding="utf-8")
    started = time.perf_counter()
    try:
        for index, row in enumerate(rows):
            if limit is not None and index >= limit:
                break
            if row["sha256"][:16] in done:
                continue
            path = corpus_root / row["local_path"]
            record = probe_part(path, row)
            handle.write(json.dumps(record, sort_keys=True) + "\n")
            handle.flush()
            records.append(record)
            if (index + 1) % 25 == 0 or index == 0:
                elapsed = time.perf_counter() - started
                print(
                    f"probe: {index + 1}/{len(rows)} parts, {elapsed:.1f}s elapsed",
                    flush=True,
                )
    finally:
        handle.close()
    csv_out.parent.mkdir(parents=True, exist_ok=True)
    csv_out.write_text(rows_to_csv(build_rows(records)), encoding="utf-8")
    return records


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="probe_surface_fit_dev",
        description="surface_fit diagnostic probe over split == dev (cp-04b).",
    )
    parser.add_argument("--corpus-root", type=Path, default=DEFAULT_CORPUS_ROOT)
    parser.add_argument("--manifest", type=Path, default=MANIFEST)
    parser.add_argument("--jsonl", type=Path, default=DEFAULT_JSONL)
    parser.add_argument("--csv", type=Path, default=DEFAULT_CSV)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--aggregate-only", action="store_true")
    parser.add_argument("--check-csv", action="store_true")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)

    if args.selftest:
        failures = run_checker_selftest() + run_aggregation_selftest()
        if failures:
            for failure in failures:
                print(f"selftest FAIL: {failure}")
            return 1
        print("selftest ok")
        return 0

    if args.check_csv:
        failures = check_csv(args.csv)
        if failures:
            for failure in failures:
                print(f"FAIL: {failure}")
            return 1
        print(f"ok: {args.csv} parses at constant width with the required metrics")
        return 0

    records = (
        _load_jsonl(args.jsonl)
        if args.aggregate_only
        else run_probe(
            corpus_root=args.corpus_root,
            manifest=args.manifest,
            jsonl=args.jsonl,
            csv_out=args.csv,
            limit=args.limit,
            resume=args.resume,
        )
    )
    if args.aggregate_only:
        args.csv.parent.mkdir(parents=True, exist_ok=True)
        args.csv.write_text(rows_to_csv(build_rows(records)), encoding="utf-8")
    rows = {(section, key): value for section, key, value in build_rows(records)}
    print(
        f"probe done: {rows.get(('summary', 'parts_total'))} parts, "
        f"{rows.get(('summary', 'parts_closed'))} closed, "
        f"{rows.get(('faces', 'fitted_pct'))}% faces fitted"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
