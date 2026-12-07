#!/usr/bin/env python3
"""A/B evaluation of sliver absorption on the ``dev`` split (dyn-45).

Two populations are run through the production emitter adapter
(``exact_step_emitter:emit_exact_step``) via the cp-07b corpus runner,
once with ``CATPART_ABSORB_SLIVERS`` unset (arm ``off``) and once with it
set to ``1`` (arm ``on``):

* **sliver parts** -- every part of the dyn-31 per-part diagnosis whose
  ``classes`` column contains ``b_sliver`` (133 of the 254 diagnosed
  parts).  ``part_set`` separates the 59 whose ONLY none-face class is
  ``b_sliver`` from the 74 mixed parts.
* **regression sample** -- a deterministic 80-part stride over the
  ``exact_ok`` rows of ``exact-step-wave5-dev-parts.csv``: previously
  exact parts that absorption must never break.

Runtime contract (the dyn-31 corpus discipline):

* ``dev`` split only; any path carrying a held-out v2 marker is refused;
* chunks of ``--chunk-size`` (default 40) parts, one chunk process at a
  time, ``--batch-size`` 5, ``--part-timeout-s`` 300, under an 8 GiB
  ``RLIMIT_AS`` (the caller's ``ulimit -Sv 8000000`` made explicit);
* ``--resume`` semantics: the per-arm JSONL is appended and re-running a
  finished chunk is a no-op;
* raw JSONL and logs stay under
  ``~/.local/state/catpart-parser/coding-plan/runs/dyn-45/`` and are
  never committed.

Modes::

    eval_sliver_absorption.py --run     # both arms over the 213 parts
    eval_sliver_absorption.py --build   # the three committed CSVs
    eval_sliver_absorption.py --selftest  # CI-safe row-building check

Import discipline: stdlib at module level; ``exact_step_corpus_run`` (a
sibling script, stdlib-only at import) is loaded lazily for its row
helpers.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import resource
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Iterable, Sequence

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
DATA = ROOT / "docs" / "evidence" / "data"
MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
CORPUS_ROOT = Path("/home/alan/dev/catpart-corpus")
OCC_PYTHON = Path.home() / ".local/share/catpart-occ/bin/python"

NONE_FACES_CSV = DATA / "none-faces-per-part.csv"
WAVE5_CSV = DATA / "exact-step-wave5-dev-parts.csv"

BEFORE_AFTER_CSV = DATA / "sliver-absorption-before-after.csv"
REGRESSION_CSV = DATA / "sliver-absorption-regression-sample.csv"
CLASSES_CSV = DATA / "sliver-absorption-classes.csv"

RUN_DIR = (
    Path.home()
    / ".local"
    / "state"
    / "catpart-parser"
    / "coding-plan"
    / "runs"
    / "dyn-45"
)
SELECTED_MANIFEST = RUN_DIR / "selected-manifest.csv"

REGRESSION_SAMPLE_SIZE = 80
DEFAULT_CHUNK_SIZE = 40
DEFAULT_BATCH_SIZE = 5
DEFAULT_PART_TIMEOUT_S = 300
ADDRESS_SPACE_LIMIT_BYTES = 8_000_000 * 1024  # ulimit -Sv 8000000

HELDOUT_V2_MARKERS = ("heldout-v2", "heldout_v2")

PART_SET_SLIVER_ONLY = "sliver-only"
PART_SET_SLIVER_MIXED = "sliver-mixed"
PART_SET_REGRESSION = "regression-exact"

BEFORE_AFTER_HEADER = (
    "sha256",
    "part_set",
    "wave5_status",
    "dyn31_classes",
    "before_status",
    "before_refusal",
    "before_rule1_ok",
    "before_rule2_ok",
    "before_rule3_ok",
    "after_status",
    "after_refusal",
    "after_rule1_ok",
    "after_rule2_ok",
    "after_rule3_ok",
    "after_occt_statuses",
    "after_primary_cause",
)
REGRESSION_HEADER = (
    "sha256",
    "wave5_status",
    "before_status",
    "before_refusal",
    "after_status",
    "after_refusal",
    "after_primary_cause",
    "regressed",
    "baseline_lost",
)
CLASSES_HEADER = ("class", "kind", "count", "pct", "sample_part_ids")

KIND_AFTER_RUN = "after-run"
KIND_DYN31_REMAINING = "dyn31-remaining"
NO_REMAINING = "(no-remaining-none-face)"

SAMPLE_LIMIT = 5
EXACT_OK = "exact_ok"


# ---------------------------------------------------------------------------
# Small CSV/JSON helpers
# ---------------------------------------------------------------------------


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _write_csv(path: Path, header: Sequence[str], rows: Sequence[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=list(header), extrasaction="ignore", lineterminator="\n"
        )
        writer.writeheader()
        for row in rows:
            writer.writerow({key: _fmt(row.get(key)) for key in header})


def _fmt(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(int(value))
    if isinstance(value, float):
        return f"{value:.9g}"
    return str(value)


def _guard_heldout(paths: Iterable[object]) -> None:
    for path in paths:
        text = str(path).lower()
        if any(marker in text for marker in HELDOUT_V2_MARKERS):
            raise SystemExit(f"refusing held-out v2 path: {path}")


def _load_rows(path: Path) -> dict[str, dict[str, Any]]:
    rows: dict[str, dict[str, Any]] = {}
    if not path.is_file():
        return rows
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            rows[str(row["part_id"])] = row
    return rows


# ---------------------------------------------------------------------------
# Deterministic selection
# ---------------------------------------------------------------------------


def _regression_indices(total: int, size: int) -> list[int]:
    """Evenly spread ``size`` indices over ``range(total)``, deduplicated."""
    if total <= 0:
        return []
    if total <= size:
        return list(range(total))
    return sorted({round(i * (total - 1) / (size - 1)) for i in range(size)})


def select_parts() -> list[dict[str, str]]:
    """The evaluated population, in run order, with its set labels."""
    none_rows = _read_csv(NONE_FACES_CSV)
    wave5 = {
        row["sha256"]: row
        for row in _read_csv(WAVE5_CSV)
        if row.get("sha256")
    }
    sliver_only: list[dict[str, str]] = []
    sliver_mixed: list[dict[str, str]] = []
    for row in sorted(none_rows, key=lambda item: item["sha256"]):
        classes = [name for name in (row.get("classes") or "").split(";") if name]
        if "b_sliver" not in classes:
            continue
        record = {
            "sha256": row["sha256"],
            "part_set": (
                PART_SET_SLIVER_ONLY if len(classes) == 1 else PART_SET_SLIVER_MIXED
            ),
            "dyn31_classes": ";".join(classes),
            "wave5_status": wave5.get(row["sha256"], {}).get("status", ""),
        }
        (sliver_only if len(classes) == 1 else sliver_mixed).append(record)
    exact = sorted(
        (row for row in wave5.values() if row.get("status") == EXACT_OK),
        key=lambda row: row["sha256"],
    )
    regression = [
        {
            "sha256": exact[index]["sha256"],
            "part_set": PART_SET_REGRESSION,
            "dyn31_classes": "",
            "wave5_status": EXACT_OK,
        }
        for index in _regression_indices(len(exact), REGRESSION_SAMPLE_SIZE)
    ]
    return sliver_only + sliver_mixed + regression


def _manifest_rows(selection: Sequence[dict[str, str]]) -> list[dict[str, str]]:
    manifest = {
        row["sha256"]: row
        for row in _read_csv(MANIFEST)
        if row.get("split") == "dev" and row.get("kind") == "part"
    }
    rows: list[dict[str, str]] = []
    for item in selection:
        source = manifest.get(item["sha256"])
        if source is None:
            raise SystemExit(f"selected part {item['sha256']} is not in the dev manifest")
        _guard_heldout([source["local_path"], source.get("path", "")])
        rows.append(source)
    return rows


def write_selected_manifest(selection: Sequence[dict[str, str]]) -> Path:
    rows = _manifest_rows(selection)
    header = (
        "sha256",
        "kind",
        "size_bytes",
        "split",
        "reported_version",
        "detected_version",
        "repo",
        "path",
        "local_path",
        "source_url",
        "copies",
        "magic_ok",
    )
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    with SELECTED_MANIFEST.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=list(header), extrasaction="ignore", lineterminator="\n"
        )
        writer.writeheader()
        writer.writerows(rows)
    return SELECTED_MANIFEST


# ---------------------------------------------------------------------------
# Run both arms through the production corpus runner
# ---------------------------------------------------------------------------


def _address_space_limit() -> None:
    resource.setrlimit(
        resource.RLIMIT_AS,
        (ADDRESS_SPACE_LIMIT_BYTES, ADDRESS_SPACE_LIMIT_BYTES),
    )


def _runner_environment(arm: str) -> dict[str, str]:
    environment = dict(os.environ)
    existing = environment.get("PYTHONPATH")
    environment["PYTHONPATH"] = (
        f"scripts/triage{os.pathsep}{existing}" if existing else "scripts/triage"
    )
    environment.pop("CATPART_ABSORB_SLIVERS", None)
    if arm == "on":
        environment["CATPART_ABSORB_SLIVERS"] = "1"
    return environment


def run_arm(
    arm: str,
    selection: Sequence[dict[str, str]],
    *,
    chunk_size: int,
    batch_size: int,
    part_timeout_s: int,
) -> Path:
    out_jsonl = RUN_DIR / f"{arm}.jsonl"
    runner = ROOT / "scripts" / "triage" / "exact_step_corpus_run.py"
    total = len(selection)
    for start in range(0, total, chunk_size):
        limit = min(chunk_size, total - start)
        command = [
            sys.executable,
            str(runner),
            "--split",
            "dev",
            "--manifest",
            str(SELECTED_MANIFEST),
            "--corpus-root",
            str(CORPUS_ROOT),
            "--batch-size",
            str(batch_size),
            "--part-timeout-s",
            str(part_timeout_s),
            "--resume",
            "--out-jsonl",
            str(out_jsonl),
            "--emitter",
            "exact_step_emitter:emit_exact_step",
            "--occ-python",
            str(OCC_PYTHON),
        ]
        if start:
            command.extend(["--offset", str(start)])
        command.extend(["--limit", str(limit)])
        print(
            f"[{arm}] chunk {start}-{start + limit - 1} of {total}",
            file=sys.stderr,
            flush=True,
        )
        started = time.perf_counter()
        completed = subprocess.run(
            command,
            cwd=ROOT,
            env=_runner_environment(arm),
            preexec_fn=_address_space_limit,
            check=False,
        )
        elapsed = time.perf_counter() - started
        print(
            f"[{arm}] chunk {start}: exit {completed.returncode} in {elapsed:.1f}s",
            file=sys.stderr,
            flush=True,
        )
        if completed.returncode != 0:
            raise SystemExit(
                f"corpus runner failed for arm {arm} chunk {start} "
                f"(exit {completed.returncode})"
            )
    return out_jsonl


# ---------------------------------------------------------------------------
# Row building (also exercised by --selftest)
# ---------------------------------------------------------------------------


def _primary_cause(row: dict[str, Any]) -> str:
    """The corpus runner's primary-cause priority, mirrored for the CSV."""
    status = row.get("status", "error")
    refusal = row.get("refusal")
    if status == "emitter_refused":
        return str(refusal or "unknown-refusal")
    if status == "error":
        message = str(refusal or "unknown-error")
        return message.split(":", 1)[0].strip() or "unknown-error"
    statuses = row.get("occt_statuses") or []
    if statuses:
        return str(statuses[0])
    if refusal:
        text = str(refusal)
        if text.startswith("read failed"):
            return "read_failed"
        for prefix in ("rule1", "rule2", "rule3", "worker"):
            if text.startswith(prefix):
                return prefix
        return text
    if row.get("rule1_ok") is False:
        return "rule1"
    if row.get("rule2_ok") is False:
        return "rule2"
    if row.get("rule3_ok") is False:
        return "rule3"
    return status


def _status_flags(row: dict[str, Any] | None, prefix: str) -> dict[str, Any]:
    row = row or {}
    return {
        f"{prefix}_status": row.get("status", ""),
        f"{prefix}_refusal": row.get("refusal", ""),
        f"{prefix}_rule1_ok": row.get("rule1_ok"),
        f"{prefix}_rule2_ok": row.get("rule2_ok"),
        f"{prefix}_rule3_ok": row.get("rule3_ok"),
    }


def build_before_after_rows(
    selection: Sequence[dict[str, str]],
    off: dict[str, dict[str, Any]],
    on: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for item in selection:
        if item["part_set"] == PART_SET_REGRESSION:
            continue
        sha = item["sha256"]
        after = on.get(sha)
        row: dict[str, Any] = {
            "sha256": sha,
            "part_set": item["part_set"],
            "wave5_status": item["wave5_status"],
            "dyn31_classes": item["dyn31_classes"],
            **_status_flags(off.get(sha), "before"),
            **_status_flags(after, "after"),
            "after_occt_statuses": ";".join(
                str(status) for status in (after or {}).get("occt_statuses") or []
            ),
            "after_primary_cause": _primary_cause(after) if after else "missing",
        }
        rows.append(row)
    return rows


def build_regression_rows(
    selection: Sequence[dict[str, str]],
    off: dict[str, dict[str, Any]],
    on: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for item in selection:
        if item["part_set"] != PART_SET_REGRESSION:
            continue
        sha = item["sha256"]
        before = off.get(sha)
        after = on.get(sha)
        before_status = (before or {}).get("status", "")
        after_status = (after or {}).get("status", "")
        rows.append(
            {
                "sha256": sha,
                "wave5_status": item["wave5_status"],
                "before_status": before_status,
                "before_refusal": (before or {}).get("refusal", ""),
                "after_status": after_status,
                "after_refusal": (after or {}).get("refusal", ""),
                "after_primary_cause": _primary_cause(after) if after else "missing",
                "regressed": int(
                    before_status == EXACT_OK and after_status != EXACT_OK
                ),
                "baseline_lost": int(before_status != EXACT_OK),
            }
        )
    return rows


def _samples(
    parts: Sequence[str], limit: int = SAMPLE_LIMIT
) -> str:
    return ";".join(sorted(parts)[:limit])


def build_class_rows(
    before_after: Sequence[dict[str, Any]],
    selection: Sequence[dict[str, str]],
) -> list[dict[str, Any]]:
    total = len(before_after)
    after_buckets: dict[str, list[str]] = {}
    for row in before_after:
        after_buckets.setdefault(str(row["after_primary_cause"]), []).append(
            row["sha256"]
        )
    remaining_buckets: dict[str, list[str]] = {}
    for row in before_after:
        if row["after_status"] == EXACT_OK:
            continue
        remaining = [
            name
            for name in str(row["dyn31_classes"]).split(";")
            if name and name != "b_sliver"
        ]
        if not remaining:
            remaining_buckets.setdefault(NO_REMAINING, []).append(row["sha256"])
        for name in remaining:
            remaining_buckets.setdefault(name, []).append(row["sha256"])
    rows: list[dict[str, Any]] = []
    for kind, buckets in (
        (KIND_AFTER_RUN, after_buckets),
        (KIND_DYN31_REMAINING, remaining_buckets),
    ):
        for name in sorted(buckets):
            count = len(buckets[name])
            rows.append(
                {
                    "class": name,
                    "kind": kind,
                    "count": count,
                    "pct": f"{100.0 * count / total:.4f}" if total else "0.0000",
                    "sample_part_ids": _samples(buckets[name]),
                }
            )
    return rows


# ---------------------------------------------------------------------------
# Modes
# ---------------------------------------------------------------------------


def run_mode(args: argparse.Namespace) -> int:
    selection = select_parts()
    write_selected_manifest(selection)
    arms = [arm for arm in args.arms.split(",") if arm]
    unknown = [arm for arm in arms if arm not in ("off", "on")]
    if unknown:
        raise SystemExit(f"unknown arms: {unknown}")
    for arm in arms:
        run_arm(
            arm,
            selection,
            chunk_size=args.chunk_size,
            batch_size=args.batch_size,
            part_timeout_s=args.part_timeout_s,
        )
    return 0


def build_mode(_args: argparse.Namespace) -> int:
    selection = select_parts()
    off = _load_rows(RUN_DIR / "off.jsonl")
    on = _load_rows(RUN_DIR / "on.jsonl")
    missing = [
        item["sha256"]
        for item in selection
        if item["sha256"] not in off or item["sha256"] not in on
    ]
    if missing:
        raise SystemExit(
            f"{len(missing)} selected part(s) have no row in both arms; run --run first"
        )
    before_after = build_before_after_rows(selection, off, on)
    regression = build_regression_rows(selection, off, on)
    classes = build_class_rows(before_after, selection)
    _write_csv(BEFORE_AFTER_CSV, BEFORE_AFTER_HEADER, before_after)
    _write_csv(REGRESSION_CSV, REGRESSION_HEADER, regression)
    _write_csv(CLASSES_CSV, CLASSES_HEADER, classes)
    exact_before = sum(1 for row in before_after if row["before_status"] == EXACT_OK)
    exact_after = sum(1 for row in before_after if row["after_status"] == EXACT_OK)
    regressions = sum(int(row["regressed"]) for row in regression)
    print(
        f"sliver parts: {len(before_after)}  exact {exact_before} -> {exact_after}  "
        f"regression sample: {len(regression)}  regressions: {regressions}"
    )
    return 0


# ---------------------------------------------------------------------------
# Selftest: synthetic rows, no corpus
# ---------------------------------------------------------------------------


def _selftest_rows() -> tuple[
    list[dict[str, str]], dict[str, dict[str, Any]], dict[str, dict[str, Any]]
]:
    selection = [
        {
            "sha256": "a" * 64,
            "part_set": PART_SET_SLIVER_ONLY,
            "dyn31_classes": "b_sliver",
            "wave5_status": "emitter_refused",
        },
        {
            "sha256": "b" * 64,
            "part_set": PART_SET_SLIVER_MIXED,
            "dyn31_classes": "b_sliver;c_fillet_blend",
            "wave5_status": "emitter_refused",
        },
        {
            "sha256": "c" * 64,
            "part_set": PART_SET_SLIVER_MIXED,
            "dyn31_classes": "b_sliver;d_freeform",
            "wave5_status": "validation_failed",
        },
        {
            "sha256": "d" * 64,
            "part_set": PART_SET_REGRESSION,
            "dyn31_classes": "",
            "wave5_status": EXACT_OK,
        },
    ]
    off = {
        "a" * 64: {"status": "emitter_refused", "refusal": "unfitted-faces"},
        "b" * 64: {"status": "emitter_refused", "refusal": "unfitted-faces"},
        "c" * 64: {
            "status": "validation_failed",
            "refusal": "rule3: max_vertex_dist_mm=0.5",
            "rule3_ok": False,
        },
        "d" * 64: {"status": EXACT_OK, "rule1_ok": True, "rule2_ok": True, "rule3_ok": True},
    }
    on = {
        "a" * 64: {
            "status": EXACT_OK,
            "rule1_ok": True,
            "rule2_ok": True,
            "rule3_ok": True,
        },
        "b" * 64: {"status": "emitter_refused", "refusal": "sliver-unabsorbable"},
        "c" * 64: {
            "status": "validation_failed",
            "refusal": "rule3: max_vertex_dist_mm=0.5",
            "rule3_ok": False,
        },
        "d" * 64: {
            "status": EXACT_OK,
            "rule1_ok": True,
            "rule2_ok": True,
            "rule3_ok": True,
        },
    }
    return selection, off, on


def selftest() -> list[str]:
    failures: list[str] = []
    selection, off, on = _selftest_rows()
    before_after = build_before_after_rows(selection, off, on)
    if len(before_after) != 3:
        failures.append(f"before/after rows: {len(before_after)} != 3")
    exact_before = sum(1 for row in before_after if row["before_status"] == EXACT_OK)
    exact_after = sum(1 for row in before_after if row["after_status"] == EXACT_OK)
    if (exact_before, exact_after) != (0, 1):
        failures.append(f"exact counts: {exact_before} -> {exact_after} != 0 -> 1")
    regression = build_regression_rows(selection, off, on)
    if len(regression) != 1 or regression[0]["regressed"] != 0:
        failures.append(f"regression rows: {regression}")
    classes = build_class_rows(before_after, selection)
    after = {
        row["class"]: int(row["count"]) for row in classes if row["kind"] == KIND_AFTER_RUN
    }
    if after != {EXACT_OK: 1, "sliver-unabsorbable": 1, "rule3": 1}:
        failures.append(f"after-run classes: {after}")
    remaining = {
        row["class"]: int(row["count"])
        for row in classes
        if row["kind"] == KIND_DYN31_REMAINING
    }
    if remaining != {"c_fillet_blend": 1, "d_freeform": 1}:
        failures.append(f"remaining classes: {remaining}")
    if not any(
        row["kind"] == KIND_AFTER_RUN and abs(float(row["pct"]) - 100.0 / 3.0) < 1e-6
        for row in classes
    ):
        failures.append("after-run pct is not count/3")
    # Negative case: a lost baseline must count as regressed.
    broken = dict(on["d" * 64], status="emitter_refused", refusal="unfitted-faces")
    regression = build_regression_rows(selection, off, {**on, "d" * 64: broken})
    if regression[0]["regressed"] != 1:
        failures.append("a lost exact baseline was not flagged regressed")
    return failures


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="A/B evaluate sliver absorption on the dev split (dyn-45)."
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--run", action="store_true", help="run both arms through the corpus runner")
    mode.add_argument("--build", action="store_true", help="aggregate the JSONL into the committed CSVs")
    mode.add_argument("--selftest", action="store_true", help="CI-safe row-building check")
    parser.add_argument("--arms", default="off,on", help="comma-separated arms to run")
    parser.add_argument("--chunk-size", type=int, default=DEFAULT_CHUNK_SIZE)
    parser.add_argument("--batch-size", type=int, default=DEFAULT_BATCH_SIZE)
    parser.add_argument("--part-timeout-s", type=int, default=DEFAULT_PART_TIMEOUT_S)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(list(argv) if argv is not None else None)
    if args.run:
        if args.chunk_size < 1 or args.batch_size < 1:
            raise SystemExit("--chunk-size and --batch-size must be >= 1")
        return run_mode(args)
    if args.build:
        return build_mode(args)
    failures = selftest()
    for failure in failures:
        print(f"selftest FAIL: {failure}")
    print("selftest ok" if not failures else f"selftest: {len(failures)} failure(s)")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
