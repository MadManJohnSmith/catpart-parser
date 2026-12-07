#!/usr/bin/env python3
"""Hygiene / arithmetic check for the dyn-40 emitter-timeout CSVs.

Checks the three committed evidence files:

* ``docs/evidence/data/emitter-timeouts-stage-times.csv`` - one row per
  (part, stage): id shape, known stage, call/time sanity, timeout rows
  consistent;
* ``docs/evidence/data/emitter-timeouts-hotspots.csv`` - the ranking is
  contiguous and monotone, every stage row's inclusive seconds equal the
  sum of that stage's rows in the stage-times CSV, and a function row
  never has self time above inclusive time;
* ``docs/evidence/data/emitter-timeouts-equivalence.csv`` - one row per
  sampled part, unique ids, and an ``identical`` claim that agrees with
  the recorded status/face-count/STEP-hash cells.  The gate requires all
  sampled parts identical (a regression is a red check, not a footnote).

``--selftest`` builds fixture rows in memory and proves the checks accept
the good shape and reject mutated rows; it needs no corpus and no OCCT.
"""

from __future__ import annotations

import argparse
import csv
import importlib.util
import math
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
STAGE_TIMES = DATA / "emitter-timeouts-stage-times.csv"
HOTSPOTS = DATA / "emitter-timeouts-hotspots.csv"
EQUIVALENCE = DATA / "emitter-timeouts-equivalence.csv"

_TOOL_PATH = Path(__file__).with_name("profile_emitter_timeouts.py")
_TOOL = None


def _tool():
    """The profiling script's format constants (stdlib-only module)."""
    global _TOOL
    if _TOOL is None:
        spec = importlib.util.spec_from_file_location(
            "profile_emitter_timeouts", _TOOL_PATH
        )
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        _TOOL = module
    return _TOOL


_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_TIME_TOL = 1e-3
#: Selections the hotspot ranking is built over.  The stage-times CSV also
#: carries the post-fix "timeouts-after" arm, which is deliberately not
#: ranked (mixing arms would double-count a part).
HOTSPOT_SELECTIONS = frozenset({"timeouts", "slow-sample"})


def read_rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or ()), list(reader)


def _number(
    value: str, label: str, failures: list[str], *, allow_zero: bool = True
) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        failures.append(f"{label}: not a number: {value!r}")
        return None
    if not math.isfinite(parsed):
        failures.append(f"{label}: not finite: {value!r}")
        return None
    if parsed < 0.0 or (parsed == 0.0 and not allow_zero):
        failures.append(f"{label}: out of range: {value!r}")
    return parsed


def _integer(value: str, label: str, failures: list[str]) -> int | None:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        failures.append(f"{label}: not an integer: {value!r}")
        return None
    if parsed < 0:
        failures.append(f"{label}: negative: {value!r}")
    return parsed


def known_stages() -> set[str]:
    return {stage for stage, _module, _attribute in _tool().STAGE_TARGETS} | {
        "occt-validate"
    }


def check_stage_times(rows: list[dict[str, str]]) -> list[str]:
    tool = _tool()
    failures: list[str] = []
    seen: set[tuple[str, str, str]] = set()
    for index, row in enumerate(rows, start=2):
        where = f"stage-times line {index}"
        part_id = row.get("part_id", "")
        if not _HEX64.match(part_id):
            failures.append(f"{where}: part_id is not a sha256: {part_id!r}")
        key = (part_id, row.get("selection", ""), row.get("stage", ""))
        if key in seen:
            failures.append(f"{where}: duplicate (part_id, selection, stage) {key}")
        seen.add(key)
        if not row.get("selection"):
            failures.append(f"{where}: empty selection")
        if row.get("profiler") not in {"stages", "cprofile", "pyspy"}:
            failures.append(f"{where}: unknown profiler {row.get('profiler')!r}")
        if not row.get("status"):
            failures.append(f"{where}: empty status")
        if row.get("timed_out") not in {"0", "1"}:
            failures.append(f"{where}: timed_out must be 0/1")
        if row.get("stage") not in known_stages():
            failures.append(f"{where}: unknown stage {row.get('stage')!r}")
        calls = _integer(row.get("calls", ""), f"{where} calls", failures)
        if calls == 0:
            failures.append(f"{where}: calls must be >= 1")
        _number(row.get("total_ms", ""), f"{where} total_ms", failures)
        if row.get("timed_out") == "1":
            # Empty is honest: the SIGALRM can land outside a wrapped call
            # (or the parent can kill a wedged child), so the stage is
            # unattributed.  A named stage must be one the harness wraps.
            timeout_stage = row.get("timeout_stage") or ""
            if timeout_stage and timeout_stage not in known_stages():
                failures.append(f"{where}: unknown timeout_stage {timeout_stage!r}")
    if not rows:
        failures.append("stage-times: no rows")
    return failures


def _stage_sums(
    rows: list[dict[str, str]], selections: frozenset[str] | None = None
) -> dict[str, tuple[float, int]]:
    chosen = HOTSPOT_SELECTIONS if selections is None else selections
    totals: dict[str, float] = {}
    parts: dict[str, set[str]] = {}
    for row in rows:
        if row.get("selection") not in chosen:
            continue
        stage = row["stage"]
        totals[stage] = totals.get(stage, 0.0) + float(row["total_ms"])
        parts.setdefault(stage, set()).add(row["part_id"])
    return {
        stage: (value / 1000.0, len(parts[stage])) for stage, value in totals.items()
    }


def check_hotspots(
    rows: list[dict[str, str]], stage_rows: list[dict[str, str]]
) -> list[str]:
    failures: list[str] = []
    if not rows:
        return ["hotspots: no rows"]
    sums = _stage_sums(stage_rows)
    previous: tuple[float, float] | None = None
    for index, row in enumerate(rows, start=1):
        where = f"hotspots rank {index}"
        rank = _integer(row.get("rank", ""), f"{where} rank", failures)
        if rank != index:
            failures.append(f"{where}: rank {rank} != {index}")
        kind = row.get("kind")
        if kind not in {"stage", "function"}:
            failures.append(f"{where}: unknown kind {kind!r}")
        if not row.get("hotspot"):
            failures.append(f"{where}: empty hotspot")
        inclusive = _number(
            row.get("inclusive_s", ""), f"{where} inclusive_s", failures
        )
        self_time = row.get("self_s", "")
        if self_time:
            parsed_self = _number(self_time, f"{where} self_s", failures)
            if (
                inclusive is not None
                and parsed_self is not None
                and parsed_self > inclusive + _TIME_TOL
            ):
                failures.append(
                    f"{where}: self_s {parsed_self} > inclusive_s {inclusive}"
                )
        else:
            parsed_self = 0.0
        if inclusive is not None:
            if previous is not None and inclusive > previous[0] + _TIME_TOL:
                failures.append(f"{where}: ranking not monotone in inclusive_s")
            previous = (inclusive, parsed_self or 0.0)
        sources = (row.get("sources") or "").split("+")
        if not sources or any(
            source not in {"stage-timer", "cprofile", "pyspy"} for source in sources
        ):
            failures.append(f"{where}: bad sources {row.get('sources')!r}")
        parts = _integer(row.get("parts", ""), f"{where} parts", failures)
        if kind == "stage":
            stage = row.get("stage", "")
            if stage not in known_stages():
                failures.append(f"{where}: stage row with unknown stage {stage!r}")
            if stage not in sums:
                failures.append(f"{where}: stage {stage!r} absent from stage-times CSV")
                continue
            expected, distinct_parts = sums[stage]
            if inclusive is not None and abs(inclusive - expected) > _TIME_TOL:
                failures.append(
                    f"{where}: inclusive_s {inclusive} != stage-times sum {expected:.6f}"
                )
            if parts is not None and parts != distinct_parts:
                failures.append(
                    f"{where}: parts {parts} != distinct parts {distinct_parts}"
                )
            if row.get("sources") != "stage-timer":
                failures.append(f"{where}: stage row sources must be stage-timer")
    stage_names = {row.get("stage") for row in rows if row.get("kind") == "stage"}
    for stage in sorted(set(sums) - stage_names):
        failures.append(f"hotspots: stage {stage!r} from stage-times is missing")
    return failures


def check_equivalence(
    rows: list[dict[str, str]], *, expected_rows: int | None = None
) -> list[str]:
    failures: list[str] = []
    if expected_rows is None:
        expected_rows = _tool().EQUIVALENCE_SAMPLE_SIZE
    if len(rows) != expected_rows:
        failures.append(f"equivalence: {len(rows)} rows != expected {expected_rows}")
    seen: set[str] = set()
    identical = 0
    for index, row in enumerate(rows, start=2):
        where = f"equivalence line {index}"
        part_id = row.get("part_id", "")
        if not _HEX64.match(part_id):
            failures.append(f"{where}: part_id is not a sha256: {part_id!r}")
        if part_id in seen:
            failures.append(f"{where}: duplicate part_id {part_id}")
        seen.add(part_id)
        claim = row.get("identical")
        if claim not in {"0", "1"}:
            failures.append(f"{where}: identical must be 0/1")
            continue
        same = (
            row.get("status_before") == row.get("status_after")
            and row.get("faces_before") == row.get("faces_after")
            and row.get("step_sha256_before") == row.get("step_sha256_after")
        )
        if bool(int(claim)) != same:
            failures.append(
                f"{where}: identical={claim} but status/faces/step-hash agree={same}"
            )
        if int(claim):
            identical += 1
            if row.get("detail"):
                failures.append(f"{where}: identical row carries a detail")
        elif not row.get("detail"):
            failures.append(f"{where}: non-identical row needs a detail")
        for column in ("step_sha256_before", "step_sha256_after"):
            value = row.get(column, "")
            if value and not _HEX64.match(value):
                failures.append(f"{where}: {column} is not a sha256: {value!r}")
    if identical != len(rows):
        failures.append(
            f"equivalence: {identical}/{len(rows)} identical (gate wants all)"
        )
    return failures


def check_files(
    stage_path: Path = STAGE_TIMES,
    hotspot_path: Path = HOTSPOTS,
    equivalence_path: Path = EQUIVALENCE,
) -> list[str]:
    tool = _tool()
    failures: list[str] = []
    for path, columns, label in (
        (stage_path, tool.STAGE_COLUMNS, "stage-times"),
        (hotspot_path, tool.HOTSPOT_COLUMNS, "hotspots"),
        (equivalence_path, tool.EQUIVALENCE_COLUMNS, "equivalence"),
    ):
        if not path.is_file():
            failures.append(f"{label}: missing {path}")
            continue
        header, _rows = read_rows(path)
        if tuple(header) != tuple(columns):
            failures.append(f"{label}: header {header} != {list(columns)}")
    if failures:
        return failures
    _header, stage_rows = read_rows(stage_path)
    _header, hotspot_rows = read_rows(hotspot_path)
    _header, equivalence_rows = read_rows(equivalence_path)
    failures.extend(check_stage_times(stage_rows))
    failures.extend(check_hotspots(hotspot_rows, stage_rows))
    failures.extend(check_equivalence(equivalence_rows))
    return failures


def summary(
    stage_path: Path = STAGE_TIMES,
    hotspot_path: Path = HOTSPOTS,
    equivalence_path: Path = EQUIVALENCE,
) -> str:
    _header, stage_rows = read_rows(stage_path)
    _header, hotspot_rows = read_rows(hotspot_path)
    _header, equivalence_rows = read_rows(equivalence_path)
    totals = _stage_sums(stage_rows)
    parts = {row["part_id"] for row in stage_rows}
    lines = [
        f"stage-times: {len(stage_rows)} rows over {len(parts)} parts",
        *[
            f"  {stage:26s} {value:12.3f} s  parts={count}"
            for stage, (value, count) in sorted(
                totals.items(), key=lambda item: -item[1][0]
            )
        ],
        f"hotspots: {len(hotspot_rows)} rows; top: "
        + ", ".join(
            f"{row['hotspot']}={float(row['inclusive_s']):.3f}s"
            for row in hotspot_rows[:5]
        ),
        f"equivalence: {sum(1 for row in equivalence_rows if row['identical'] == '1')}"
        f"/{len(equivalence_rows)} identical",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Selftest: fixtures in memory, no corpus
# ---------------------------------------------------------------------------


def _fixture() -> tuple[
    list[dict[str, str]], list[dict[str, str]], list[dict[str, str]]
]:
    stage_rows: list[dict[str, str]] = []
    for part, stages in (
        (
            "a" * 64,
            [
                ("mesh-export", 2, 100.0),
                ("shell-closure", 1, 900.0),
                ("fit:cone", 3, 30.0),
            ],
        ),
        (
            "b" * 64,
            [("mesh-export", 2, 50.0), ("fit:cone", 1, 20.0)],
        ),
    ):
        for stage, calls, total in stages:
            stage_rows.append(
                {
                    "part_id": part,
                    "selection": "timeouts",
                    "profiler": "cprofile",
                    "status": "exact_ok",
                    "refusal": "",
                    "timed_out": "0",
                    "timeout_stage": "",
                    "stage": stage,
                    "calls": str(calls),
                    "total_ms": f"{total:.6f}",
                }
            )
    sums: dict[str, list[float]] = {}
    for row in stage_rows:
        sums.setdefault(row["stage"], []).append(float(row["total_ms"]))
    hotspot_rows = [
        {
            "rank": str(rank),
            "kind": "stage",
            "hotspot": stage,
            "file": "",
            "line": "0",
            "stage": stage,
            "sources": "stage-timer",
            "parts": str(
                len({row["part_id"] for row in stage_rows if row["stage"] == stage})
            ),
            "inclusive_s": f"{sum(values) / 1000.0:.6f}",
            "self_s": "",
            "note": "inclusive wall clock",
        }
        for rank, (stage, values) in enumerate(
            sorted(sums.items(), key=lambda item: -sum(item[1])), start=1
        )
    ]
    equivalence_rows = [
        {
            "part_id": "a" * 64,
            "selection": "equivalence-sample",
            "status_before": "exact_ok",
            "status_after": "exact_ok",
            "faces_before": "12",
            "faces_after": "12",
            "step_sha256_before": "c" * 64,
            "step_sha256_after": "c" * 64,
            "identical": "1",
            "detail": "",
        },
        {
            "part_id": "b" * 64,
            "selection": "equivalence-sample",
            "status_before": "emitter_refused",
            "status_after": "emitter_refused",
            "faces_before": "0",
            "faces_after": "0",
            "step_sha256_before": "",
            "step_sha256_after": "",
            "identical": "1",
            "detail": "",
        },
    ]
    return stage_rows, hotspot_rows, equivalence_rows


def _has(failures: list[str], needle: str) -> bool:
    return any(needle in failure for failure in failures)


def selftest() -> int:
    stage_rows, hotspot_rows, equivalence_rows = _fixture()
    problems: list[str] = []
    problems.extend(check_stage_times(stage_rows))
    problems.extend(check_hotspots(hotspot_rows, stage_rows))
    problems.extend(check_equivalence(equivalence_rows, expected_rows=2))
    if problems:
        print(f"selftest FAIL: good fixture rejected: {problems}", file=sys.stderr)
        return 1

    mutations: list[tuple[str, list[str]]] = []
    duplicate = [dict(row) for row in stage_rows]
    duplicate[1]["part_id"] = duplicate[0]["part_id"]
    duplicate[1]["stage"] = duplicate[0]["stage"]
    mutations.append(("duplicate stage row", check_stage_times(duplicate)))

    bad_stage = [dict(row) for row in stage_rows]
    bad_stage[0]["stage"] = "made-up-stage"
    mutations.append(("unknown stage", check_stage_times(bad_stage)))

    bad_time = [dict(row) for row in stage_rows]
    bad_time[0]["total_ms"] = "nan"
    mutations.append(("non-finite time", check_stage_times(bad_time)))

    bad_sum = [dict(row) for row in hotspot_rows]
    bad_sum[0]["inclusive_s"] = "0.0"
    mutations.append(("hotspot sum drift", check_hotspots(bad_sum, stage_rows)))

    bad_rank = [dict(row) for row in hotspot_rows]
    bad_rank[0]["rank"] = "7"
    mutations.append(("rank gap", check_hotspots(bad_rank, stage_rows)))

    bad_claim = [dict(row) for row in equivalence_rows]
    bad_claim[0]["status_after"] = "emitter_refused"
    mutations.append(
        ("identical claim drift", check_equivalence(bad_claim, expected_rows=2))
    )

    bad_detail = [dict(row) for row in equivalence_rows]
    bad_detail[1]["identical"] = "0"
    mutations.append(
        ("non-identical without detail", check_equivalence(bad_detail, expected_rows=2))
    )

    bad_count = check_equivalence(equivalence_rows, expected_rows=3)
    mutations.append(("row count drift", bad_count))

    for label, failures in mutations:
        if not failures:
            print(f"selftest FAIL: mutation not caught: {label}", file=sys.stderr)
            return 1
        if label == "hotspot sum drift" and not _has(failures, "inclusive_s"):
            print(f"selftest FAIL: wrong reason: {label}: {failures}", file=sys.stderr)
            return 1
    print("selftest ok: dyn-40 CSV shapes accept the fixture and reject every mutation")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--summary", action="store_true")
    parser.add_argument("--stage-times", default=str(STAGE_TIMES))
    parser.add_argument("--hotspots", default=str(HOTSPOTS))
    parser.add_argument("--equivalence", default=str(EQUIVALENCE))
    args = parser.parse_args(argv)
    if args.selftest:
        return selftest()
    if args.summary:
        print(
            summary(Path(args.stage_times), Path(args.hotspots), Path(args.equivalence))
        )
        return 0
    failures = check_files(
        Path(args.stage_times), Path(args.hotspots), Path(args.equivalence)
    )
    if failures:
        for failure in failures:
            print(f"FAIL: {failure}", file=sys.stderr)
        return 1
    print("ok: dyn-40 emitter-timeout CSVs")
    return 0


if __name__ == "__main__":
    sys.exit(main())
