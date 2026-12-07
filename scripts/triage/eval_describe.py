#!/usr/bin/env python3
"""Describe-coverage evaluation (dyn-35): 300 dev parts + 30 dev products.

Runs :func:`catpart.describe.describe` over one seeded random sample of the
**dev split only** (the held-out split is filtered out before any path is
built and is never opened), one file per child process so a defect or a
runaway file can never take the run down, with a per-file wall timeout and
a 4 GB address-space cap (the corpus-run convention:
``ulimit -Sv 4000000``).  Batches of 25 files are streamed to disk, so an
interrupted run keeps every finished row.

Outputs (``docs/evidence/data`` by default):

- ``describe-coverage.csv`` -- one row per file: which sections were
  populated (1/0), the inventory counts, the known-unknown byte fraction,
  the mesh counts, runtime, and the classified error (or empty columns on
  success);
- ``describe-summary.csv`` -- section population rates over the successful
  rows, median/p95/max runtime, and the error taxonomy; every number is
  recomputed from the coverage rows by
  ``scripts/triage/check_describe_csvs.py``.

Section population is defined as: ``file``/``units`` always populated;
``bbox``/``mesh``/``geometry``/``exact_step`` when the section is not null;
the inventory sections when their ``total`` is above zero; ``known_unknowns``
when it carries entries.  A timeout row keeps its runtime and error class.

The run is deterministic: the sample is ``random.Random(f"{seed}:{kind}")``
over manifest rows sorted by path, and the worker never randomises.

Usage (one chunk at a time; ``--resume`` keeps finished rows, so a long
shared-machine run can be split into 40-file chunks without the corpus
lock)::

    ulimit -Sv 4000000
    .venv/bin/python scripts/triage/eval_describe.py \\
        --corpus-root /path/to/corpus --resume --max-new 40 --batch 5
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import random
import resource
import statistics
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MANIFEST = REPO_ROOT / "manifests" / "corpus-manifest.csv"
DEFAULT_OUT_DIR = REPO_ROOT / "docs" / "evidence" / "data"
COVERAGE_NAME = "describe-coverage.csv"
SUMMARY_NAME = "describe-summary.csv"

DEFAULT_PARTS = 300
DEFAULT_PRODUCTS = 30
DEFAULT_SEED = 35
DEFAULT_TIMEOUT = 120.0
DEFAULT_BATCH = 25
#: ``ulimit -Sv 4000000`` is 4,000,000 KiB of address space.
MEMORY_BYTES = 4_000_000 * 1024

SECTION_COLUMNS = (
    "file",
    "units",
    "bbox",
    "mesh",
    "features",
    "parameters",
    "constraints",
    "instances",
    "geometry",
    "exact_step",
    "known_unknowns",
)

COVERAGE_HEADER = (
    "sha16",
    "path",
    "kind",
    "split",
    "ok",
    "error_class",
    "error_detail",
    *(f"{section}_section" for section in SECTION_COLUMNS),
    "feature_count",
    "parameter_count",
    "constraint_count",
    "instance_count",
    "face_group_count",
    "surface_family_count",
    "closed_shell",
    "known_unknown_count",
    "known_unknown_byte_fraction",
    "vertex_count",
    "triangle_count",
    "runtime_s",
)

SUMMARY_HEADER = ("metric", "value", "detail")


# ---------------------------------------------------------------------------
# one-file worker: a compact row, not the whole description


def _coverage_fields(document: dict) -> dict:
    """The per-file coverage fields of one schema-v1 description."""
    geometry = document["geometry"]
    mesh_block = None if geometry is None else geometry["mesh"]
    face_groups = None if geometry is None else geometry["face_groups"]
    closed = None if geometry is None else geometry["closed_shell"]
    return {
        "file_section": 1,
        "units_section": int(bool(document["units"])),
        "bbox_section": int(document["bbox"] is not None),
        "mesh_section": int(mesh_block is not None),
        "features_section": int(document["features"]["total"] > 0),
        "parameters_section": int(document["parameters"]["total"] > 0),
        "constraints_section": int(document["constraints"]["total"] > 0),
        "instances_section": int(document["instances"]["total"] > 0),
        "geometry_section": int(geometry is not None),
        "exact_step_section": int(document["exact_step"] is not None),
        "known_unknowns_section": int(len(document["known_unknowns"]["items"]) > 0),
        "feature_count": document["features"]["total"],
        "parameter_count": document["parameters"]["total"],
        "constraint_count": document["constraints"]["total"],
        "instance_count": document["instances"]["total"],
        "face_group_count": 0 if face_groups is None else face_groups["total"],
        "surface_family_count": 0 if face_groups is None else len(face_groups["by_family"]),
        "closed_shell": "" if closed is None else ("yes" if closed else "no"),
        "known_unknown_count": len(document["known_unknowns"]["items"]),
        "known_unknown_byte_fraction": (
            f"{document['known_unknowns']['unaccounted_byte_fraction']:.6f}"
        ),
        "vertex_count": "" if mesh_block is None else mesh_block["vertex_count"],
        "triangle_count": "" if mesh_block is None else mesh_block["triangle_count"],
    }


def _worker(path: Path) -> int:
    """Child entry point: describe one file and print one compact JSON row."""
    from catpart.describe import DescribeError, describe

    try:
        document = describe(path).to_dict()
    except DescribeError as exc:
        print(json.dumps({"ok": False, "error_class": exc.error_class, "detail": exc.detail}))
        return 1
    except Exception as exc:  # noqa: BLE001 - a crash is a classified row, never a lost run
        print(
            json.dumps(
                {
                    "ok": False,
                    "error_class": "unexpected-error",
                    "detail": f"{type(exc).__name__}: {exc}"[:500],
                }
            )
        )
        return 1
    print(json.dumps({"ok": True, **_coverage_fields(document)}))
    return 0


# ---------------------------------------------------------------------------
# parent: sample, run, stream


def _resolve(corpus_root: Path, local_path: str) -> Path | None:
    """Resolve a manifest ``local_path`` against the corpus root."""
    candidates = [corpus_root / local_path]
    if local_path.startswith("corpus/"):
        candidates.append(corpus_root / local_path[len("corpus/") :])
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def _select(rows: list[dict], kind: str, count: int, seed: int) -> list[dict]:
    """The seeded sample of one kind, in path order."""
    pool = sorted(
        (row for row in rows if row["split"] == "dev" and row["kind"] == kind),
        key=lambda row: row["path"],
    )
    rng = random.Random(f"{seed}:{kind}")
    return rng.sample(pool, min(count, len(pool)))


def _one_line(text: object, limit: int = 240) -> str:
    flat = " ".join(str(text).split())
    return flat if len(flat) <= limit else flat[: limit - 3] + "..."


def _run_one(path: Path, timeout: float) -> dict:
    """Run the worker on one file under the memory cap and wall timeout."""
    started = time.monotonic()
    command = [sys.executable, str(Path(__file__).resolve()), "--worker", str(path)]

    def _limit_memory() -> None:
        resource.setrlimit(resource.RLIMIT_AS, (MEMORY_BYTES, MEMORY_BYTES))

    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            preexec_fn=_limit_memory,
        )
    except subprocess.TimeoutExpired:
        return {
            "ok": "0",
            "error_class": "timeout",
            "error_detail": f"no result within {timeout:g}s",
            "runtime_s": f"{time.monotonic() - started:.6f}",
        }
    runtime = time.monotonic() - started
    payload = None
    for line in reversed(completed.stdout.splitlines()):
        try:
            payload = json.loads(line)
            break
        except json.JSONDecodeError:
            continue
    if payload is None:
        return {
            "ok": "0",
            "error_class": "crash",
            "error_detail": _one_line(
                f"exit {completed.returncode}: {completed.stderr.strip() or completed.stdout.strip()}"
            ),
            "runtime_s": f"{runtime:.6f}",
        }
    if not payload.get("ok"):
        return {
            "ok": "0",
            "error_class": _one_line(payload.get("error_class"), 60) or "worker-error",
            "error_detail": _one_line(payload.get("detail")),
            "runtime_s": f"{runtime:.6f}",
        }
    row = {"ok": "1", "error_class": "", "error_detail": ""}
    row.update({key: payload[key] for key in payload if key != "ok"})
    row["runtime_s"] = f"{runtime:.6f}"
    return row


def _empty_row(item: dict) -> dict:
    row = {"ok": "0", "error_class": "", "error_detail": "", "runtime_s": "0.000000"}
    row.update({f"{section}_section": "" for section in SECTION_COLUMNS})
    row.update(
        {
            "feature_count": "",
            "parameter_count": "",
            "constraint_count": "",
            "instance_count": "",
            "face_group_count": "",
            "surface_family_count": "",
            "closed_shell": "",
            "known_unknown_count": "",
            "known_unknown_byte_fraction": "",
            "vertex_count": "",
            "triangle_count": "",
        }
    )
    row.update({"sha16": item["sha256"][:16], "path": item["path"], "kind": item["kind"], "split": item["split"]})
    return row


def _p95(values: list[float]) -> float:
    """Nearest-rank 95th percentile of an already sorted non-empty list."""
    index = max(0, math.ceil(0.95 * len(values)) - 1)
    return values[index]


def _summary_rows(rows: list[dict]) -> list[tuple[str, str, str]]:
    """The summary rows, recomputed from the coverage rows."""
    total = len(rows)
    ok = [row for row in rows if row["ok"] == "1"]
    out: list[tuple[str, str, str]] = [
        ("files_total", str(total), "coverage rows"),
        ("files_ok", str(len(ok)), "ok=1"),
        ("files_error", str(total - len(ok)), "ok=0"),
    ]
    taxonomy = Counter(row["error_class"] for row in rows if row["ok"] == "0")
    for name in sorted(taxonomy):
        out.append((f"error_class:{name}", str(taxonomy[name]), "ok=0 rows"))
    for section in SECTION_COLUMNS:
        key = f"{section}_section"
        rate = (sum(int(row[key]) for row in ok) / len(ok)) if ok else 0.0
        out.append((f"section:{section}_rate", f"{rate:.6f}", f"n_ok={len(ok)}"))
    runtimes = sorted(float(row["runtime_s"]) for row in rows)
    if runtimes:
        out.append(("runtime_s_median", f"{statistics.median(runtimes):.6f}", f"n={len(runtimes)}"))
        out.append(("runtime_s_p95", f"{_p95(runtimes):.6f}", f"n={len(runtimes)}"))
        out.append(("runtime_s_max", f"{runtimes[-1]:.6f}", f"n={len(runtimes)}"))
    for column in ("feature_count", "parameter_count", "constraint_count", "instance_count", "face_group_count"):
        values = sorted(int(row[column]) for row in ok)
        if values:
            out.append((f"{column}_median", f"{statistics.median(values):.6f}", f"n_ok={len(values)}"))
    fractions = sorted(float(row["known_unknown_byte_fraction"]) for row in ok)
    if fractions:
        out.append(
            (
                "known_unknown_byte_fraction_median",
                f"{statistics.median(fractions):.6f}",
                f"n_ok={len(fractions)}",
            )
        )
    return out


def _write_summary(rows: list[dict], out_path: Path) -> None:
    with open(out_path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(SUMMARY_HEADER)
        for metric, value, detail in _summary_rows(rows):
            writer.writerow((metric, value, detail))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="eval_describe",
        description=(
            "Run catpart.describe over a seeded dev-split sample and write "
            "describe-coverage.csv + describe-summary.csv. Dev split only; "
            "the held-out split is filtered out before any path is built."
        ),
    )
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument(
        "--corpus-root",
        type=Path,
        default=REPO_ROOT,
        help="root the manifest's local_path entries resolve against "
        "(default: the repository root)",
    )
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--parts", type=int, default=DEFAULT_PARTS)
    parser.add_argument("--products", type=int, default=DEFAULT_PRODUCTS)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
    parser.add_argument("--batch", type=int, default=DEFAULT_BATCH)
    parser.add_argument(
        "--max-new",
        type=int,
        default=0,
        help="stop after this many newly described files (0 = all); with "
        "--resume this is one chunk of a larger run",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="keep rows already present in describe-coverage.csv and skip their sha16",
    )
    parser.add_argument("--worker", type=Path, default=None, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    if args.worker is not None:
        return _worker(args.worker)

    with open(args.manifest, newline="", encoding="utf-8") as handle:
        manifest_rows = list(csv.DictReader(handle))
    selected = []
    for kind, count in (("part", args.parts), ("product", args.products)):
        selected.extend((kind, row) for row in _select(manifest_rows, kind, count, args.seed))

    args.out_dir.mkdir(parents=True, exist_ok=True)
    coverage_path = args.out_dir / COVERAGE_NAME
    summary_path = args.out_dir / SUMMARY_NAME

    done: set[str] = set()
    existing: list[dict] = []
    mode = "w"
    if args.resume and coverage_path.is_file():
        with open(coverage_path, newline="", encoding="utf-8") as handle:
            existing = list(csv.DictReader(handle))
        done = {row["sha16"] for row in existing}
        mode = "a"

    rows: list[dict] = []
    started = time.monotonic()
    with open(coverage_path, mode, newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COVERAGE_HEADER)
        if mode == "w":
            writer.writeheader()
        for index, (kind, item) in enumerate(selected, start=1):
            sha16 = item["sha256"][:16]
            if sha16 in done:
                continue
            path = _resolve(args.corpus_root, item["local_path"])
            if path is None:
                row = _empty_row(item)
                row["error_class"] = "missing-file"
                row["error_detail"] = f"not found under {args.corpus_root}"
            else:
                row = {**_empty_row(item), **_run_one(path, args.timeout)}
                row.update({"sha16": sha16, "path": item["path"], "kind": item["kind"], "split": item["split"]})
            writer.writerow(row)
            rows.append(row)
            if index % max(1, args.batch) == 0 or index == len(selected):
                handle.flush()
                ok = sum(1 for entry in rows if entry["ok"] == "1")
                print(
                    f"[{index}/{len(selected)}] ok={ok} error={len(rows) - ok} "
                    f"elapsed={time.monotonic() - started:.0f}s",
                    file=sys.stderr,
                    flush=True,
                )
            if args.max_new and len(rows) >= args.max_new:
                break

    all_rows = existing + rows
    _write_summary(all_rows, summary_path)
    print(
        f"wrote {coverage_path} ({len(all_rows)} rows) and {summary_path}",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
