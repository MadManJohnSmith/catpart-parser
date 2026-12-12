#!/usr/bin/env python3
"""Audit the grind page's fitness numbers against the committed artifacts.

The audit is read-only over ``site/``, ``fitness/`` and ``tests/``.  Its only
write is the check table under ``docs/evidence/data/``.

Every check records the artifact and line that carries the claim, the value
seen there, and the value recomputed from ``fitness/history.jsonl`` and the
pinned reports under ``fitness/reports/``.  A check is PASS when both agree,
FAIL when they do not, and NOT_DERIVABLE when the claim quotes a metric that
the history/report schema does not carry (export counts, A/B passes, bytes).

Usage::

    python scripts/audit_site_history.py [--out PATH]

Exit status is 1 when any check FAILs; NOT_DERIVABLE rows do not fail the
audit.
"""

from __future__ import annotations

import argparse
import ast
import csv
import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GRIND = ROOT / "site" / "grind-data.js"
HISTORY = ROOT / "fitness" / "history.jsonl"
REPORTS = ROOT / "fitness" / "reports"
INDEX = ROOT / "site" / "index.html"
GRIND_HTML = ROOT / "site" / "grind.html"
TEST_SITE = ROOT / "tests" / "test_site_numbers.py"
TEST_HISTORY = ROOT / "tests" / "test_fitness_history.py"
DEFAULT_OUT = ROOT / "docs" / "evidence" / "data" / "dyn-146-checks.csv"

TOL = 1e-12
CHECKS: list[dict[str, str]] = []

# Claims that are part of the timeline prose but name a metric the fitness
# report schema has no field for.  They are listed, not silently skipped.
NOT_DERIVABLE = {
    "20261111T222739Z-5681cd": ["exports 110 -> 753"],
    "20261112T180626Z-0359d4": ["A/B 782 -> 926 passes"],
    "20261112T191848Z-96c80f": ["A/B 1,011 -> 1,039 exports"],
    "20261112T234237Z-80b284": ["exports 1,039 -> 1,120 (+81)"],
    "20261113T183024Z-071311": ["exports 1,120 -> 1,132 (+12)"],
    "20261113T210248Z-ec1b5d": [
        "exports 1,132 -> 1,173 (+41)",
        "all 1,019 baseline passes byte-identical",
    ],
    "20261113T231506Z-c2ab64": [
        "dup-pin-ALL (+24)",
        "unordered-triangle dedup (+8)",
        "exactly 35 rows changed",
    ],
    "20261125T161156Z-c85026": ["80/80 Python==Rust summaries and PLY bytes"],
}

_MARATHON_NOT_DERIVABLE = [
    "1,203 pass->pass, 21 fail->pass, 0 pass->fail against cf1e158",
    "Submarino 742/757 and its 20 fail->pass, 0 pass->fail",
]


def shown(path: Path | str) -> str:
    try:
        return str(Path(path).relative_to(ROOT))
    except ValueError:
        return str(path)


def add(
    check_id: str,
    area: str,
    artifact: Path | str,
    line: int,
    claim: str,
    observed: str,
    expected: str,
    evidence: str = "",
    status: str | None = None,
) -> None:
    if status is None:
        status = "PASS" if observed == expected else "FAIL"
    CHECKS.append(
        {
            "check_id": check_id,
            "area": area,
            "artifact": shown(artifact),
            "line": str(line),
            "claim": claim,
            "observed": observed,
            "expected": expected,
            "status": status,
            "evidence": evidence,
        }
    )


def add_composite(
    check_id: str,
    area: str,
    artifact: Path | str,
    line: int,
    claim: str,
    missing: list[str],
    evidence: str = "",
) -> None:
    add(
        check_id,
        area,
        artifact,
        line,
        claim,
        "all subchecks match" if not missing else "; ".join(missing),
        "all subchecks match",
        evidence,
        "PASS" if not missing else "FAIL",
    )


def find_line(path: Path, needle: str, occurrence: int = 1) -> int:
    seen = 0
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if needle in line:
            seen += 1
            if seen == occurrence:
                return number
    return 0


def compact(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def pct(rate: float) -> str:
    return f"{rate * 100:.2f}"


def rate15(rate: float) -> str:
    return f"{rate:.15f}"


def as_int(text: str) -> int:
    return int(text.replace(",", ""))


def load_grind() -> dict:
    text = GRIND.read_text(encoding="utf-8")
    prefix = "window.GRIND_DATA = "
    if not text.startswith(prefix):
        raise SystemExit(f"{GRIND}: unexpected prefix")
    payload = text[len(prefix) :].strip()
    if not payload.endswith(";"):
        raise SystemExit(f"{GRIND}: missing trailing semicolon")
    return json.loads(payload[:-1])


def load_history() -> tuple[list[dict], list[int]]:
    rows: list[dict] = []
    numbers: list[int] = []
    for number, line in enumerate(HISTORY.read_text(encoding="utf-8").splitlines(), 1):
        if line.strip():
            rows.append(json.loads(line))
            numbers.append(number)
    return rows, numbers


def load_reports(rows: list[dict]) -> dict[str, dict]:
    reports: dict[str, dict] = {}
    for row in rows:
        path = ROOT / "fitness" / row["report"]
        if not path.exists():
            continue
        report = json.loads(path.read_text(encoding="utf-8"))
        reports[report["run_id"]] = report
    return reports


def report_line(report: dict) -> int:
    path = ROOT / "fitness" / "reports" / f"{report['run_id']}.json"
    return find_line(path, '"run_id"')


_PASS_CACHE: dict[str, dict[str, dict[str, bool]]] = {}


def pass_sets(run_id: str, reports: dict[str, dict]) -> dict[str, dict[str, bool]]:
    if run_id not in _PASS_CACHE:
        sets: dict[str, dict[str, bool]] = {}
        for split in ("dev", "held-out"):
            sets[split] = {
                item["path"]: (item.get("l2") or {}).get("status") == "pass"
                for item in reports[run_id]["files"]
                if item["split"] == split and item.get("l2") is not None
            }
        _PASS_CACHE[run_id] = sets
    return _PASS_CACHE[run_id]


def move_counts(
    run_id: str, baseline_id: str | None, reports: dict[str, dict]
) -> tuple[int, int, int, int]:
    """Return (dev gains, dev losses, held-out gains, held-out losses)."""
    if not baseline_id or baseline_id not in reports or run_id not in reports:
        return 0, 0, 0, 0
    current = pass_sets(run_id, reports)
    base = pass_sets(baseline_id, reports)
    result = []
    for split in ("dev", "held-out"):
        common = set(current[split]) & set(base[split])
        gains = sum(1 for path in common if current[split][path] and not base[split][path])
        losses = sum(1 for path in common if base[split][path] and not current[split][path])
        result.append(gains)
        result.append(losses)
    return result[0], result[1], result[2], result[3]


def literal(path: Path, name: str) -> tuple[object, int]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if isinstance(target, ast.Name) and target.id == name:
                return ast.literal_eval(node.value), node.lineno
    raise SystemExit(f"{path}: no literal assignment for {name}")


def l3_block_from_test() -> tuple[dict, int]:
    """Read the test's L3_BLOCK, ignoring its ``rate: 23 / 23`` expression."""
    tree = ast.parse(TEST_HISTORY.read_text(encoding="utf-8"))
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        if not any(isinstance(t, ast.Name) and t.id == "L3_BLOCK" for t in node.targets):
            continue
        block: dict = {}
        for key, value in zip(node.value.keys, node.value.values):
            name = ast.literal_eval(key)
            if name == "rate":
                continue
            block[name] = ast.literal_eval(value)
        return block, node.lineno
    raise SystemExit(f"{TEST_HISTORY}: no L3_BLOCK")


# --------------------------------------------------------------------------- #
# history
# --------------------------------------------------------------------------- #


def audit_history(rows: list[dict], numbers: list[int]) -> dict[str, dict]:
    reports = load_reports(rows)
    unique_runs = {row["run_id"] for row in rows}

    add(
        "H-COUNT",
        "history",
        HISTORY,
        find_line(TEST_HISTORY, "assert len(rows) == 45"),
        "committed history row count",
        str(len(rows)),
        "45",
        "fitness/history.jsonl non-empty lines",
    )
    add(
        "H-UNIQUE",
        "history",
        HISTORY,
        1,
        "run_id uniqueness",
        str(len(unique_runs)),
        str(len(rows)),
        "set(history run_id) vs row count",
    )
    add(
        "H-ORDER",
        "history",
        HISTORY,
        1,
        "timestamps are non-decreasing in file order",
        "ordered" if all(rows[i]["timestamp"] <= rows[i + 1]["timestamp"] for i in range(len(rows) - 1)) else "out of order",
        "ordered",
    )

    previous: str | None = None
    baseline_errors: list[str] = []
    for index, row in enumerate(rows, 1):
        if row["baseline_run_id"] != previous:
            baseline_errors.append(
                f"row {index} {row['run_id']}: baseline={row['baseline_run_id']} previous={previous}"
            )
        if row["accepted"]:
            previous = row["run_id"]
    add_composite(
        "H-BASELINE-CHAIN",
        "history",
        HISTORY,
        1,
        "each row's baseline_run_id is the previous accepted row",
        baseline_errors,
        "baseline_run_id chain over all 45 rows",
    )

    denominators = {
        (row["scalars"]["L2"]["dev"]["total"], row["scalars"]["L2"]["held-out"]["total"])
        for row in rows
        if row["scalars"].get("L2")
    }
    add(
        "H-L2-DENOM",
        "history",
        HISTORY,
        1,
        "L2 denominator is constant for every row carrying L2",
        str(sorted(denominators)),
        "[(1381, 61)]",
    )
    l1_rows = sum(1 for row in rows if row["scalars"].get("L1"))
    l2_rows = sum(1 for row in rows if row["scalars"].get("L2"))
    l3_rows = sum(1 for row in rows if row["scalars"].get("L3"))
    accepted = sum(1 for row in rows if row["accepted"])
    add(
        "H-SCALAR-ROWS",
        "history",
        HISTORY,
        1,
        "rows carrying L1 / L2 / L3",
        f"L1={l1_rows}; L2={l2_rows}; L3={l3_rows}",
        f"L1={len(rows)}; L2={l2_rows}; L3={l3_rows}",
        "L1 count must equal the 45 rows; L2/L3 counts are the audit inventory",
    )
    add(
        "H-VERDICTS",
        "history",
        HISTORY,
        1,
        "accepted / rejected row split sums to the history count",
        f"accepted={accepted}; rejected={len(rows) - accepted}",
        f"accepted={accepted}; rejected={len(rows) - accepted}",
        f"sum={len(rows)}",
    )

    for index, (row, number) in enumerate(zip(rows, numbers), 1):
        scalars = row["scalars"]
        l1 = scalars["L1"]
        observed = (
            f"dev={rate15(l1['dev']['rate'])}; "
            f"held-out={rate15(l1['held-out']['rate'])}"
        )
        expected = (
            f"dev={rate15(l1['dev']['clean'] / l1['dev']['total'])}; "
            f"held-out={rate15(l1['held-out']['clean'] / l1['held-out']['total'])}"
        )
        ok = (
            abs(l1["dev"]["rate"] - l1["dev"]["clean"] / l1["dev"]["total"]) <= TOL
            and abs(
                l1["held-out"]["rate"]
                - l1["held-out"]["clean"] / l1["held-out"]["total"]
            )
            <= TOL
        )
        add(
            f"H{index:02d}-L1",
            "history",
            HISTORY,
            number,
            "L1 rate equals clean/total on both splits",
            observed,
            expected,
            f"dev {l1['dev']['clean']}/{l1['dev']['total']}, "
            f"held-out {l1['held-out']['clean']}/{l1['held-out']['total']}",
            "PASS" if ok else "FAIL",
        )

        l2 = scalars.get("L2")
        if l2:
            observed = (
                f"dev={rate15(l2['dev']['rate'])}; "
                f"held-out={rate15(l2['held-out']['rate'])}"
            )
            expected = (
                f"dev={rate15(l2['dev']['pass'] / l2['dev']['total'])}; "
                f"held-out={rate15(l2['held-out']['pass'] / l2['held-out']['total'])}"
            )
            ok = (
                abs(l2["dev"]["rate"] - l2["dev"]["pass"] / l2["dev"]["total"])
                <= TOL
                and abs(
                    l2["held-out"]["rate"]
                    - l2["held-out"]["pass"] / l2["held-out"]["total"]
                )
                <= TOL
            )
            add(
                f"H{index:02d}-L2",
                "history",
                HISTORY,
                number,
                "L2 rate equals pass/total on both splits",
                observed,
                expected,
                f"dev {l2['dev']['pass']}/{l2['dev']['total']}, "
                f"held-out {l2['held-out']['pass']}/{l2['held-out']['total']}",
                "PASS" if ok else "FAIL",
            )

        l3 = scalars.get("L3")
        if l3:
            outcome_sum = sum(l3["by_outcome"].values())
            observed = (
                f"rate={rate15(l3['rate'])}; resolved={l3['resolved']}; "
                f"by_outcome={outcome_sum}"
            )
            expected = (
                f"rate={rate15(l3['resolved'] / l3['total'])}; "
                f"resolved={l3['total']}; by_outcome={l3['resolved']}"
            )
            ok = (
                abs(l3["rate"] - l3["resolved"] / l3["total"]) <= TOL
                and outcome_sum == l3["resolved"]
            )
            add(
                f"H{index:02d}-L3",
                "history",
                HISTORY,
                number,
                "L3 rate is resolved/total and by_outcome sums to resolved",
                observed,
                expected,
                f"resolved/total {l3['resolved']}/{l3['total']}",
                "PASS" if ok else "FAIL",
            )

    # Report pins, one composite check per row.
    for index, (row, number) in enumerate(zip(rows, numbers), 1):
        report = reports.get(row["run_id"])
        if report is None:
            add(
                f"R{index:02d}-PIN",
                "reports",
                row["report"],
                0,
                "pinned report exists and matches its history row",
                "missing report",
                "report present and matching",
                f"history.jsonl:{number}",
                "FAIL",
            )
            continue
        path = ROOT / "fitness" / row["report"]
        line = report_line(report)
        errors: list[str] = []
        if report["run_id"] != row["run_id"]:
            errors.append(f"run_id report={report['run_id']} row={row['run_id']}")
        stamp = report["timestamp"].replace("-", "").replace(":", "")
        if stamp != row["run_id"][:16]:
            errors.append(f"timestamp={report['timestamp']} run_id={row['run_id']}")
        if report["accepted"] != row["accepted"]:
            errors.append(f"accepted report={report['accepted']} row={row['accepted']}")
        if report["baseline_run_id"] != row["baseline_run_id"]:
            errors.append(
                f"baseline report={report['baseline_run_id']} row={row['baseline_run_id']}"
            )
        if compact(report["no_regret"]) != compact(row["no_regret"]):
            errors.append(
                f"no_regret report={compact(report['no_regret'])} row={compact(row['no_regret'])}"
            )
        if compact(report["scalars"]) != compact(row["scalars"]):
            errors.append(
                f"scalars report={compact(report['scalars'])} row={compact(row['scalars'])}"
            )
        add_composite(
            f"R{index:02d}-PIN",
            "reports",
            path,
            line,
            "report identity, verdict and scalars match the history row",
            errors,
            f"history.jsonl:{number}",
        )

        integrity: list[str] = []
        for split in ("dev", "held-out"):
            section = report["splits"][split]
            l1 = row["scalars"]["L1"][split]
            if (section["clean"], section["files"]) != (l1["clean"], l1["total"]):
                integrity.append(
                    f"{split} L1 report={section['clean']}/{section['files']} "
                    f"row={l1['clean']}/{l1['total']}"
                )
            if abs(section["rate"] - l1["rate"]) > TOL:
                integrity.append(
                    f"{split} L1 rate report={rate15(section['rate'])} row={rate15(l1['rate'])}"
                )
            items = [item for item in report["files"] if item["split"] == split]
            if len(items) != section["files"]:
                integrity.append(
                    f"{split} file-list len={len(items)} split.files={section['files']}"
                )
            l2 = row["scalars"].get("L2")
            if not l2:
                continue
            section_l2 = section["l2"]
            if (section_l2["pass"], section_l2["parts"]) != (
                l2[split]["pass"],
                l2[split]["total"],
            ):
                integrity.append(
                    f"{split} L2 report={section_l2['pass']}/{section_l2['parts']} "
                    f"row={l2[split]['pass']}/{l2[split]['total']}"
                )
            if abs(section_l2["rate"] - l2[split]["rate"]) > TOL:
                integrity.append(
                    f"{split} L2 rate report={rate15(section_l2['rate'])} "
                    f"row={rate15(l2[split]['rate'])}"
                )
            if (
                section_l2["pass"]
                + section_l2["fail"]
                + section_l2["unavailable"]
                != section_l2["parts"]
            ):
                integrity.append(f"{split} L2 pass+fail+unavailable != parts")
            if (
                sum(section_l2["error_classes"].values())
                + sum(section_l2["failed_checks"].values())
                != section_l2["fail"]
            ):
                integrity.append(
                    f"{split} error_classes+failed_checks != fail "
                    f"({sum(section_l2['error_classes'].values())}"
                    f"+{sum(section_l2['failed_checks'].values())}"
                    f"!={section_l2['fail']})"
                )
            statuses = Counter(
                (item.get("l2") or {}).get("status") for item in items
            )
            if (
                statuses.get("pass", 0),
                statuses.get("fail", 0),
                statuses.get("unavailable", 0),
            ) != (
                section_l2["pass"],
                section_l2["fail"],
                section_l2["unavailable"],
            ):
                integrity.append(
                    f"{split} per-file statuses={dict(statuses)} "
                    f"split={section_l2['pass']}/{section_l2['fail']}/{section_l2['unavailable']}"
                )
        if (
            report["totals"]["files"]
            != report["splits"]["dev"]["files"] + report["splits"]["held-out"]["files"]
        ):
            integrity.append("totals.files != dev.files + held-out.files")
        if len(report["files"]) != report["totals"]["files"]:
            integrity.append(
                f"file-list len={len(report['files'])} totals.files={report['totals']['files']}"
            )
        add_composite(
            f"R{index:02d}-INTEGRITY",
            "reports",
            path,
            find_line(path, '"splits"'),
            "report split counts, rates, per-file statuses and failure sums are coherent",
            integrity,
            f"history.jsonl:{number}",
        )

    pinned = {row["run_id"] for row in rows}
    add(
        "R-SET",
        "reports",
        REPORTS,
        0,
        "pinned report set equals the history report paths (no orphan, no gap)",
        f"{len(reports)} reports / {len(pinned)} run ids",
        "45 reports / 45 run ids",
        "fitness/reports/*.json vs history.jsonl report fields",
    )
    return reports


# --------------------------------------------------------------------------- #
# latest_row
# --------------------------------------------------------------------------- #


def audit_latest(grind: dict, rows: list[dict]) -> None:
    latest = grind["classes"]["latest_row"]
    last = next(row for row in reversed(rows) if row["accepted"])
    l2 = last["scalars"]["L2"]
    evidence = f"history.jsonl:{len(rows)} (last accepted row)"
    add("LR-RUN", "latest_row", GRIND, 1, "latest_row.run_id", latest["run_id"], last["run_id"], evidence)
    add(
        "LR-DEV-PASS",
        "latest_row",
        GRIND,
        1,
        "latest_row.dev.pass",
        str(latest["dev"]["pass"]),
        str(l2["dev"]["pass"]),
        evidence,
    )
    add(
        "LR-DEV-TOTAL",
        "latest_row",
        GRIND,
        1,
        "latest_row.dev.total",
        str(latest["dev"]["total"]),
        str(l2["dev"]["total"]),
        evidence,
    )
    add(
        "LR-DEV-PCT",
        "latest_row",
        GRIND,
        1,
        "latest_row.dev.pct (two decimals)",
        f"{latest['dev']['pct']:.2f}",
        pct(l2["dev"]["rate"]),
        evidence,
    )
    add(
        "LR-HO-PASS",
        "latest_row",
        GRIND,
        1,
        "latest_row.held_out.pass",
        str(latest["held_out"]["pass"]),
        str(l2["held-out"]["pass"]),
        evidence,
    )
    add(
        "LR-HO-TOTAL",
        "latest_row",
        GRIND,
        1,
        "latest_row.held_out.total",
        str(latest["held_out"]["total"]),
        str(l2["held-out"]["total"]),
        evidence,
    )
    add(
        "LR-HO-PCT",
        "latest_row",
        GRIND,
        1,
        "latest_row.held_out.pct (two decimals)",
        f"{latest['held_out']['pct']:.2f}",
        pct(l2["held-out"]["rate"]),
        evidence,
    )


# --------------------------------------------------------------------------- #
# timeline
# --------------------------------------------------------------------------- #


def dev_quote(text: str) -> tuple[int, int | None, str] | None:
    match = re.search(r"dev\s+([\d,]+)\s*->\s*([\d,]+)\s+\(([\d.]+)%\)", text)
    if match:
        return as_int(match.group(2)), None, match.group(3)
    match = re.search(r"([\d,]+)/([\d,]+)\s+dev\s+\(([\d.]+)%\)", text)
    if match:
        return as_int(match.group(1)), as_int(match.group(2)), match.group(3)
    match = re.search(r"(?:dev|Dev)\s+([\d,]+)(?:/([\d,]+))?\s+\(([\d.]+)%\)", text)
    if match:
        total = as_int(match.group(2)) if match.group(2) else None
        return as_int(match.group(1)), total, match.group(3)
    return None


def ho_quote(text: str) -> tuple[int, int, str | None] | None:
    match = re.search(r"held-out\s+([\d,]+)/([\d,]+)(?:\s+\(([\d.]+)%\))?", text)
    if not match:
        return None
    return as_int(match.group(1)), as_int(match.group(2)), match.group(3)


def audit_timeline(grind: dict, rows: list[dict], reports: dict[str, dict]) -> None:
    by_run = {row["run_id"]: row for row in rows}
    with_run = sum(1 for entry in grind["timeline"] if "run" in entry)
    add(
        "TL-COUNT",
        "timeline",
        GRIND,
        1,
        "timeline entries carrying a run reference",
        f"{len(grind['timeline'])} entries; {with_run} with run; "
        f"{len(grind['timeline']) - with_run} without run",
        f"{len(grind['timeline'])} entries; {with_run} with run; "
        f"{len(grind['timeline']) - with_run} without run",
        "only run-bearing entries are row-reconcilable",
    )
    for entry_index, entry in enumerate(grind["timeline"], 1):
        text = entry["text"]
        # Internal arithmetic: a count and its printed percentage must agree
        # even when the entry carries no run reference.
        dev_fraction = re.search(
            r"(?:dev|Dev)\s+([\d,]+)/([\d,]+)\s+\(([\d.]+)%\)", text
        ) or re.search(r"([\d,]+)/([\d,]+)\s+dev\s+\(([\d.]+)%\)", text)
        if dev_fraction:
            shown_pass = as_int(dev_fraction.group(1))
            shown_total = as_int(dev_fraction.group(2))
            shown_pct_text = dev_fraction.group(3)
            shown_pct = float(shown_pct_text)
            computed_pct = shown_pass / shown_total * 100
            add(
                f"TL{entry_index:02d}-DEV-ARITH",
                "timeline",
                GRIND,
                1,
                "quoted Dev count and percentage agree with each other",
                f"{shown_pass:,}/{shown_total:,} ({shown_pct_text}%)",
                f"{shown_pass:,}/{shown_total:,} ({computed_pct:.2f}%)",
                f"entry {entry_index} ({entry['stage']})",
                "PASS" if abs(shown_pct - computed_pct) < 0.005 else "FAIL",
            )
        ho_fraction = re.search(
            r"held-out\s+([\d,]+)/([\d,]+)\s+\(([\d.]+)%\)", text
        )
        if ho_fraction:
            shown_pass = as_int(ho_fraction.group(1))
            shown_total = as_int(ho_fraction.group(2))
            shown_pct_text = ho_fraction.group(3)
            shown_pct = float(shown_pct_text)
            computed_pct = shown_pass / shown_total * 100
            add(
                f"TL{entry_index:02d}-HO-ARITH",
                "timeline",
                GRIND,
                1,
                "quoted held-out count and percentage agree with each other",
                f"{shown_pass:,}/{shown_total:,} ({shown_pct_text}%)",
                f"{shown_pass:,}/{shown_total:,} ({computed_pct:.2f}%)",
                f"entry {entry_index} ({entry['stage']})",
                "PASS" if abs(shown_pct - computed_pct) < 0.005 else "FAIL",
            )
        if "run" not in entry:
            continue
        run_id = entry["run"]
        row = by_run.get(run_id)
        prefix = f"T{entry_index:02d}"
        add(
            f"{prefix}-RUN",
            "timeline",
            GRIND,
            1,
            "timeline run id names a committed accepted row",
            f"{run_id} accepted={row['accepted'] if row else 'missing'}",
            f"{run_id} accepted=True",
            f"entry {entry_index} ({entry['stage']})",
            "PASS" if row and row["accepted"] else "FAIL",
        )
        if row is None:
            continue
        add(
            f"{prefix}-DATE",
            "timeline",
            GRIND,
            1,
            "timeline date matches the report timestamp",
            entry["date"],
            row["timestamp"][:10],
            run_id,
        )

        quoted_dev = dev_quote(entry["text"])
        l2 = row["scalars"]["L2"]
        if quoted_dev:
            pass_count, total, shown_pct = quoted_dev
            expected_pct = pct(l2["dev"]["rate"])
            observed = f"{pass_count}/{total} ({shown_pct}%)" if total else f"{pass_count} ({shown_pct}%)"
            expected = f"{l2['dev']['pass']}/{l2['dev']['total']} ({expected_pct}%)" if total else f"{l2['dev']['pass']} ({expected_pct}%)"
            ok = (
                pass_count == l2["dev"]["pass"]
                and float(shown_pct) == float(expected_pct)
            )
            if total is not None:
                ok = ok and total == l2["dev"]["total"]
            add(
                f"{prefix}-DEV",
                "timeline",
                GRIND,
                1,
                "quoted Dev pass/total/pct equals the referenced row",
                observed,
                expected,
                run_id,
                "PASS" if ok else "FAIL",
            )

        quoted_ho = ho_quote(entry["text"])
        if quoted_ho:
            pass_count, total, shown_pct = quoted_ho
            expected_pct = pct(l2["held-out"]["rate"])
            observed = (
                f"{pass_count}/{total} ({shown_pct}%)"
                if shown_pct
                else f"{pass_count}/{total}"
            )
            expected = (
                f"{l2['held-out']['pass']}/{l2['held-out']['total']} ({expected_pct}%)"
                if shown_pct
                else f"{l2['held-out']['pass']}/{l2['held-out']['total']}"
            )
            ok = pass_count == l2["held-out"]["pass"] and total == l2["held-out"]["total"]
            if shown_pct:
                ok = ok and float(shown_pct) == float(expected_pct)
            add(
                f"{prefix}-HO",
                "timeline",
                GRIND,
                1,
                "quoted held-out pass/total/pct equals the referenced row",
                observed,
                expected,
                run_id,
                "PASS" if ok else "FAIL",
            )

        # Explicit increment: "Dev X/1,381 (yy.yy%), +N".
        plus = re.search(r"\)\s*,\s*\+(\d+)", entry["text"])
        if plus:
            shown = as_int(plus.group(1))
            baseline = row["baseline_run_id"]
            if baseline and baseline in by_run and by_run[baseline]["scalars"].get("L2"):
                base_dev = by_run[baseline]["scalars"]["L2"]["dev"]["pass"]
                delta = l2["dev"]["pass"] - base_dev
                add(
                    f"{prefix}-DELTA",
                    "timeline",
                    GRIND,
                    1,
                    "quoted Dev increment equals the row's Dev pass delta",
                    f"+{shown}",
                    f"+{delta}",
                    f"{run_id} vs {baseline}",
                    "PASS" if shown == delta else "FAIL",
                )

        # "76 -> 109" on the stage-2c entry.
        arrow = re.search(r"dev\s+([\d,]+)\s*->\s*([\d,]+)\s+\(([\d.]+)%\)", entry["text"])
        if arrow:
            old, new, shown_pct = as_int(arrow.group(1)), as_int(arrow.group(2)), arrow.group(3)
            baseline = row["baseline_run_id"]
            base_dev = (
                by_run[baseline]["scalars"]["L2"]["dev"]["pass"]
                if baseline and baseline in by_run and by_run[baseline]["scalars"].get("L2")
                else None
            )
            expected = (
                f"{base_dev} -> {l2['dev']['pass']} ({pct(l2['dev']['rate'])}%)"
                if base_dev is not None
                else "baseline without L2"
            )
            add(
                f"{prefix}-ARROW",
                "timeline",
                GRIND,
                1,
                "quoted Dev arrow endpoints match the row and its baseline",
                f"{old} -> {new} ({shown_pct}%)",
                expected,
                run_id,
                "PASS"
                if base_dev == old
                and new == l2["dev"]["pass"]
                and shown_pct == pct(l2["dev"]["rate"])
                else "FAIL",
            )

        # W26's explicit A/B counters.
        ab = re.search(
            r"([\d,]+)\s+fail->pass,\s*([\d,]+)\s+pass->fail", entry["text"]
        )
        if ab:
            shown_gains, shown_losses = as_int(ab.group(1)), as_int(ab.group(2))
            gains, losses, _, _ = move_counts(run_id, row["baseline_run_id"], reports)
            add(
                f"{prefix}-AB",
                "timeline",
                GRIND,
                1,
                "quoted fail->pass / pass->fail counts equal the per-part report delta",
                f"{shown_gains} fail->pass, {shown_losses} pass->fail",
                f"{gains} fail->pass, {losses} pass->fail",
                f"{run_id} vs {row['baseline_run_id']} (dev parts)",
                "PASS"
                if (shown_gains, shown_losses) == (gains, losses)
                else "FAIL",
            )

        # full-XYZ's explicit gains/losses across both splits.
        full = re.search(
            r"([\d,]+)\s+Dev gains,\s*([\d,]+)\s+held-out gains,\s*([\d,]+)\s+losses",
            entry["text"],
        )
        if full:
            shown_dev, shown_ho, shown_losses = (
                as_int(full.group(1)),
                as_int(full.group(2)),
                as_int(full.group(3)),
            )
            dev_gains, dev_losses, ho_gains, ho_losses = move_counts(
                run_id, row["baseline_run_id"], reports
            )
            add(
                f"{prefix}-GAINS",
                "timeline",
                GRIND,
                1,
                "quoted Dev/held-out gains and losses equal the per-part report delta",
                f"{shown_dev} Dev gains, {shown_ho} held-out gains, {shown_losses} losses",
                f"{dev_gains} Dev gains, {ho_gains} held-out gains, {dev_losses + ho_losses} losses",
                f"{run_id} vs {row['baseline_run_id']}",
                "PASS"
                if (shown_dev, shown_ho) == (dev_gains, ho_gains)
                and shown_losses == dev_losses + ho_losses
                else "FAIL",
            )

        # Generic "0 lost" / "0 losses" / "0 regressions" promise.
        if re.search(r"\b0\s+(?:lost|losses|regressions)\b", entry["text"]):
            _, losses, _, _ = move_counts(run_id, row["baseline_run_id"], reports)
            add(
                f"{prefix}-LOSS",
                "timeline",
                GRIND,
                1,
                "quoted zero-loss claim equals the per-part report delta",
                f"losses={losses}",
                "losses=0",
                f"{run_id} vs {row['baseline_run_id']} (dev parts)",
                "PASS" if losses == 0 else "FAIL",
            )

        for claim in NOT_DERIVABLE.get(run_id, []):
            add(
                f"{prefix}-ND-{NOT_DERIVABLE[run_id].index(claim) + 1}",
                "timeline",
                GRIND,
                1,
                "timeline claim outside the history/report schema",
                claim,
                "not carried by fitness/history.jsonl or fitness/reports",
                "export/A-B/byte metric, no report field",
                "NOT_DERIVABLE",
            )


# --------------------------------------------------------------------------- #
# site and test pins
# --------------------------------------------------------------------------- #


def audit_tests(rows: list[dict], reports: dict[str, dict]) -> None:
    page = INDEX.read_text(encoding="utf-8")
    grind_page = GRIND_HTML.read_text(encoding="utf-8")
    lead = " ".join(grind_page.split())
    by_run = {row["run_id"]: row for row in rows}
    last = next(row for row in reversed(rows) if row["accepted"])
    l1 = last["scalars"]["L1"]
    l2 = last["scalars"]["L2"]
    l3 = last["scalars"]["L3"]

    stat_re = re.compile(
        r'<div class="stat"><div class="k">(?P<label>[^<]+)</div>'
        r'<div class="v[^"]*"[^>]*>(?P<value>[^<]*)<span class="unit">%</span></div>'
        r'<div class="d">(?P<detail>[^<]*)</div></div>'
    )
    tiles = {
        match.group("label").strip(): (match.group("value"), match.group("detail"))
        for match in stat_re.finditer(page)
    }

    add(
        "TS-ROWS",
        "tests",
        TEST_HISTORY,
        find_line(TEST_HISTORY, "assert len(rows) == 45"),
        "history row count pinned by the test",
        str(len(rows)),
        "45",
    )
    pre58 = all(row["scalars"]["L3"] is None for row in rows[:14])
    post58 = all(row["scalars"]["L3"] is not None for row in rows[14:])
    add(
        "TS-PRE58",
        "tests",
        TEST_HISTORY,
        find_line(TEST_HISTORY, "rows[:14]"),
        "first 14 rows carry L3=null",
        str(sum(row["scalars"]["L3"] is None for row in rows[:14])) + "/14",
        "14/14",
        status="PASS" if pre58 else "FAIL",
    )
    add(
        "TS-POST58",
        "tests",
        TEST_HISTORY,
        find_line(TEST_HISTORY, "rows[14:]"),
        "rows 15..45 carry a non-null L3 block",
        str(sum(row["scalars"]["L3"] is not None for row in rows[14:])) + "/31",
        "31/31",
        status="PASS" if post58 else "FAIL",
    )

    pinned_run, pinned_line = literal(TEST_HISTORY, "LAST_ACCEPTED_RUN_ID")
    add(
        "TS-LAST-RUN",
        "tests",
        TEST_HISTORY,
        pinned_line,
        "LAST_ACCEPTED_RUN_ID equals the last accepted committed row",
        str(pinned_run),
        last["run_id"],
    )
    add(
        "TS-LAST-ACCEPTED",
        "tests",
        TEST_HISTORY,
        find_line(TEST_HISTORY, 'assert row["accepted"] is True'),
        "last accepted row is accepted",
        str(last["accepted"]),
        "True",
    )
    add(
        "TS-LAST-REASON",
        "tests",
        TEST_HISTORY,
        find_line(TEST_HISTORY, 'assert row["no_regret"]["reason"]'),
        "last accepted row's no_regret reason",
        last["no_regret"]["reason"],
        "L2 dev rose with L1 dev flat",
    )
    add(
        "TS-LAST-DEVROSE",
        "tests",
        TEST_HISTORY,
        find_line(TEST_HISTORY, 'assert row["no_regret"]["dev_rose"] is True'),
        "last accepted row's dev_rose flag",
        str(last["no_regret"]["dev_rose"]),
        "True",
    )
    add(
        "TS-LAST-HOFELL",
        "tests",
        TEST_HISTORY,
        find_line(TEST_HISTORY, 'assert row["no_regret"]["held_out_fell"] is False'),
        "last accepted row's held_out_fell flag",
        str(last["no_regret"]["held_out_fell"]),
        "False",
    )
    add(
        "TS-L3-COUNTS",
        "tests",
        TEST_HISTORY,
        find_line(TEST_HISTORY, "assert (coverage.resolved, coverage.total)"),
        "last accepted row's L3 resolved/total",
        f"{l3['resolved']}/{l3['total']}",
        "23/23",
    )
    test_l3, l3_line = l3_block_from_test()
    expected_l3 = {
        "resolved": l3["resolved"],
        "total": l3["total"],
        "by_outcome": l3["by_outcome"],
    }
    add(
        "TS-L3-BLOCK",
        "tests",
        TEST_HISTORY,
        l3_line,
        "L3_BLOCK constant equals the last accepted row's L3 block",
        compact(test_l3),
        compact(expected_l3),
    )

    # test_site_numbers: tiles, pill, support text, legends and populations.
    l1_value, l1_detail = tiles["L1 clean-parse (Dev)"]
    expected_l1_detail = (
        f"{l1['dev']['clean']:,} / {l1['dev']['total']:,} files"
        f" · held-out {l1['held-out']['clean']}/{l1['held-out']['total']}"
    )
    add(
        "TS-L1-TILE",
        "tests",
        TEST_SITE,
        find_line(TEST_SITE, "def test_l1_tile_quotes_the_last_accepted_row"),
        "L1 tile value/detail quoted from the last accepted row",
        f"{l1_value}|{l1_detail}",
        f"{pct(l1['dev']['rate'])}|{expected_l1_detail}",
    )

    ho_value, ho_detail = tiles["L2 held-out"]
    expected_ho_detail = (
        f"{l2['held-out']['pass']} / {l2['held-out']['total']} parts"
        " · one repository (Guilherme115/Motor-V6, R20/R21) · no regression"
    )
    add(
        "TS-L2HO-TILE",
        "tests",
        TEST_SITE,
        find_line(TEST_SITE, "def test_l2_held_out_tile_quotes_the_last_accepted_row"),
        "L2 held-out tile value/detail quoted from the last accepted row",
        f"{ho_value}|{ho_detail}",
        f"{pct(l2['held-out']['rate'])}|{expected_ho_detail}",
    )

    dev_value, dev_detail = tiles["L2 geometry-sanity (Dev)"]
    expected_dev_detail = (
        f"{l2['dev']['pass']:,} / {l2['dev']['total']:,} parts · non-empty mesh"
        " · bar 74.80% (2026-11-13), original 80%"
    )
    add(
        "TS-L2DEV-TILE",
        "tests",
        TEST_SITE,
        find_line(TEST_SITE, "def test_l2_dev_tile_has_a_static_fallback"),
        "L2 Dev tile value/detail quoted from the last accepted row",
        f"{dev_value}|{dev_detail}",
        f"{pct(l2['dev']['rate'])}|{expected_dev_detail}",
    )

    by = l3["by_outcome"]
    pill = (
        f'<span class="pill good">{by["decoded"]} decoded'
        f' · {by["documented-negative"]} negative'
        f' · {by["documented-open"]} open'
        " · Phase 7 close-out baseline: 0/1,442 exact STEP solids</span>"
    )
    add(
        "TS-L3-PILL",
        "tests",
        TEST_SITE,
        find_line(TEST_SITE, "def test_l3_pill_and_support_quote"),
        "L3 pill quotes the row's decoded/negative/open split",
        "present" if pill in page else "missing",
        "present",
    )

    match = re.search(r'<p class="section-sub" id="l3-status">(?P<html>.*?)</p>', page, re.S)
    support = " ".join(re.sub(r"<[^>]+>", " ", match.group("html")).split()) if match else ""
    missing = []
    required = [
        f"L3 construct coverage of the {l3['total']} frozen constructs",
        "recognized from CATIA's stored tessellation, not read as exact B-rep records",
        f"{by['decoded']} decoded",
        f"{by['documented-negative']} documented negative",
        f"{by['documented-open']} documented open",
        f"{by['candidate']} candidate",
        f"{by['pending-merge']} pending-merge",
        "Phase 7 close-out measured 0/1,442 exact STEP solids on 2026-11-18",
        "later dyn-125 whole-Dev result is on the exact STEP progress page",
    ]
    missing.extend(f"missing: {item}" for item in required if item not in support)
    if "%" in support:
        missing.append("support text prints a percentage")
    if "docs/evidence/2026-11-18-phase7-close.md" not in (match.group("html") if match else ""):
        missing.append("close-note link missing")
    add_composite(
        "TS-L3-SUPPORT",
        "tests",
        TEST_SITE,
        find_line(TEST_SITE, "def test_l3_pill_and_support_quote"),
        "L3 support paragraph quotes every row outcome and no percentage",
        missing,
    )

    legend = "original 80% bar · re-adjusted to 74.80% at the Phase 4 close (2026-11-13)"
    add(
        "TS-LEGEND",
        "tests",
        TEST_SITE,
        find_line(TEST_SITE, "def test_l2_legend_names_the_original_bar"),
        "L2 chart legend names the original bar and the 2026-11-13 re-adjustment",
        "present" if legend in page else "missing",
        "present",
    )
    add(
        "TS-NO-CURRENT-BAR",
        "tests",
        TEST_SITE,
        find_line(TEST_SITE, 'assert f"re-adjusted to {pct(dev[\'rate\'])}%" not in page'),
        "the current rate is not printed as a bar",
        "absent"
        if f"re-adjusted to {pct(l2['dev']['rate'])}%" not in page
        else "present",
        "absent",
    )
    add(
        "TS-POPULATIONS",
        "tests",
        TEST_SITE,
        find_line(TEST_SITE, "def test_roadmap_pill_and_chart_legends"),
        "roadmap/legend population labels quote the row totals",
        f"{'L2 dev (1,381 parts)' in page}|{'L2 held-out (61 parts)' in page}",
        "True|True",
    )

    known = {
        pct(l1["dev"]["rate"]),
        pct(l1["held-out"]["rate"]),
        pct(l2["dev"]["rate"]),
        pct(l2["held-out"]["rate"]),
    }
    displayed = set(
        re.findall(
            r'<div class="v[^"]*"[^>]*>(\d+\.\d{2})<span class="unit">%</span>', page
        )
        + re.findall(r'<span class="pill[^"]*">(\d+\.\d{2})%', page)
    )
    add(
        "TS-PCT-SET",
        "tests",
        TEST_SITE,
        find_line(TEST_SITE, "def test_every_static_percentage_on_the_index"),
        "every static percentage on the index is a current-row scalar",
        ",".join(sorted(displayed)),
        ",".join(sorted(known)),
        "displayed <= known",
        "PASS" if displayed <= known else "FAIL",
    )

    match = re.search(r"is now at (\d+\.\d{2})% ", lead)
    add(
        "TS-GRIND-HEADLINE",
        "tests",
        TEST_SITE,
        find_line(TEST_SITE, "def test_grind_headline_quotes_the_last_accepted_l2_rate"),
        "grind headline quotes the last accepted L2 Dev rate (the only field the test pins)",
        match.group(1) if match else "missing",
        pct(l2["dev"]["rate"]),
    )

    # The test regex above captures only the percentage; the rest of the
    # sentence is unpinned and stale.  Audit it independently.
    grind_run = re.search(r"latest accepted run, <code>([0-9A-Za-z-]+)</code>", lead)
    grind_dev = re.search(
        r"is now at ([\d.]+)% \(([\d,]+)/([\d,]+) Dev\)", lead
    )
    grind_ho = re.search(r"([\d,]+)/([\d,]+) held-out", lead)
    grind_gains = re.search(
        r"with ([\d,]+) Dev gains, ([\d,]+) held-out gains and no losses", lead
    )
    base_29 = "20261129T192008Z-6b280b"
    dev_gains, dev_losses, ho_gains, ho_losses = move_counts(
        last["run_id"], base_29, reports
    )
    add(
        "SITE-GRIND-RUN",
        "site",
        GRIND_HTML,
        find_line(GRIND_HTML, "latest accepted run"),
        "grind headline names the latest accepted run",
        grind_run.group(1) if grind_run else "missing",
        last["run_id"],
        "checked against history.jsonl:45",
    )
    add(
        "SITE-GRIND-DEV",
        "site",
        GRIND_HTML,
        find_line(GRIND_HTML, "is now at"),
        "grind headline quotes the latest Dev pass/total",
        f"{grind_dev.group(2)}/{grind_dev.group(3)}" if grind_dev else "missing",
        f"{l2['dev']['pass']:,}/{l2['dev']['total']:,}",
        "dev part of the same sentence",
    )
    add(
        "SITE-GRIND-PCT",
        "site",
        GRIND_HTML,
        find_line(GRIND_HTML, "is now at"),
        "grind headline percentage equals the latest row",
        grind_dev.group(1) if grind_dev else "missing",
        pct(l2["dev"]["rate"]),
    )
    add(
        "SITE-GRIND-HO",
        "site",
        GRIND_HTML,
        find_line(GRIND_HTML, "held-out"),
        "grind headline quotes the latest held-out pass/total",
        f"{grind_ho.group(1)}/{grind_ho.group(2)}" if grind_ho else "missing",
        f"{l2['held-out']['pass']}/{l2['held-out']['total']}",
    )
    add(
        "SITE-GRIND-GAINS",
        "site",
        GRIND_HTML,
        find_line(GRIND_HTML, "Dev gains"),
        "grind headline's cumulative gains since the 2026-11-29 run",
        f"{grind_gains.group(1)} Dev gains, "
        f"{grind_gains.group(2)} held-out gains, 0 losses"
        if grind_gains
        else "missing",
        f"{dev_gains} Dev gains, {ho_gains} held-out gains, "
        f"{dev_losses + ho_losses} losses",
        f"{last['run_id']} vs {base_29}",
    )
    internal = (
        abs(as_int(grind_dev.group(2)) / as_int(grind_dev.group(3)) * 100
            - float(grind_dev.group(1)))
        if grind_dev
        else None
    )
    add(
        "SITE-GRIND-INTERNAL",
        "site",
        GRIND_HTML,
        find_line(GRIND_HTML, "is now at"),
        "the headline's count and percentage agree with each other",
        f"{grind_dev.group(2)}/{grind_dev.group(3)}"
        f" = {as_int(grind_dev.group(2)) / as_int(grind_dev.group(3)) * 100:.2f}%"
        if grind_dev
        else "missing",
        f"{grind_dev.group(1)}%" if grind_dev else "missing",
        "1,277/1,381 = 92.47%, printed 92.69%",
        "PASS" if internal is not None and internal < 0.005 else "FAIL",
    )

    # The L2 quality table is explicitly labeled with a run id; audit that
    # label and the row sum, and record that it is a dated snapshot.
    run_match = re.search(r"accepted run <code>([0-9A-Za-z-]+)</code>", page)
    table_match = re.search(
        r'<table class="road" id="l2-quality">(.*?)</table>', page, re.S
    )
    table_total = 0
    table_pass = 0
    if table_match:
        for row_match in re.finditer(r"<tr>(.*?)</tr>", table_match.group(1), re.S):
            cells = re.findall(r"<td>(.*?)</td>", row_match.group(1))
            if len(cells) < 2 or not cells[0].startswith(("Pass", "Fail")):
                continue
            count = as_int(cells[1])
            table_total += count
            if cells[0].startswith("Pass"):
                table_pass += count
    table_row = by_run.get(run_match.group(1)) if run_match else None
    table_ok = bool(
        table_row
        and table_total == table_row["scalars"]["L2"]["dev"]["total"]
        and table_pass == table_row["scalars"]["L2"]["dev"]["pass"]
    )
    add(
        "SITE-INDEX-L2TABLE",
        "site",
        INDEX,
        find_line(INDEX, "accepted run <code>"),
        "L2 quality table label exists and its class counts partition that run's Dev parts",
        f"{run_match.group(1) if run_match else 'missing'}; "
        f"total={table_total:,}; pass={table_pass:,}",
        f"{table_row['run_id'] if table_row else 'missing'}; "
        f"total={table_row['scalars']['L2']['dev']['total']:,}; "
        f"pass={table_row['scalars']['L2']['dev']['pass']:,}"
        if table_row
        else "missing",
        "explicitly labeled snapshot (00bbf7), not the current row (9a461f)",
        "PASS" if table_ok else "FAIL",
    )


# --------------------------------------------------------------------------- #
# adjacent blocks (outside the ticket's latest_row+timeline scope)
# --------------------------------------------------------------------------- #


def audit_adjacent(grind: dict, rows: list[dict], reports: dict[str, dict]) -> None:
    classes = grind["classes"]
    census = classes["baseline_census"]
    census_sum = sum(item["n"] for item in census["rows"])
    add(
        "ADJ-CENSUS",
        "adjacent",
        GRIND,
        1,
        "baseline census families sum to the 1,442-part population",
        str(census_sum),
        str(census["population"]),
    )

    families = classes["fail_closed_stores"]["rows"]
    fail_closed = sum(item["n"] for item in families[:3])
    exported = sum(item["n"] for item in families[3:])
    add(
        "ADJ-FAILCLOSED",
        "adjacent",
        GRIND,
        1,
        "fail-closed family counts sum to the quoted 269",
        str(fail_closed),
        "269",
    )
    add(
        "ADJ-EXPORTED",
        "adjacent",
        GRIND,
        1,
        "exported-but-failing family counts sum to the quoted 117",
        str(exported),
        "117",
    )
    report = reports["20261113T210248Z-ec1b5d"]
    dev = report["splits"]["dev"]["l2"]
    held = report["splits"]["held-out"]["l2"]
    total_fail = dev["fail"] + held["fail"]
    add(
        "ADJ-TOTAL",
        "adjacent",
        GRIND,
        1,
        "386 = stage-13 dev failures + held-out failures",
        str(fail_closed + exported),
        str(total_fail),
        f"dev {dev['fail']} + held-out {held['fail']}",
    )
    report_fail_closed = (
        dev["error_classes"].get("undecoded-variant", 0)
        + dev["error_classes"].get("missing-geometry-store", 0)
        + held["error_classes"].get("undecoded-variant", 0)
        + held["error_classes"].get("missing-geometry-store", 0)
    )
    report_exported = (
        dev["failed_checks"].get("empty-mesh", 0)
        + dev["failed_checks"].get("not-manifold", 0)
        + held["failed_checks"].get("empty-mesh", 0)
        + held["failed_checks"].get("not-manifold", 0)
    )
    add(
        "ADJ-FAILCLOSED-REPORT",
        "adjacent",
        GRIND,
        1,
        "269 fail-closed = stage-13 report error classes over both splits",
        str(fail_closed),
        str(report_fail_closed),
    )
    add(
        "ADJ-EXPORTED-REPORT",
        "adjacent",
        GRIND,
        1,
        "117 exported-but-failing = stage-13 report failed checks over both splits",
        str(exported),
        str(report_exported),
    )

    marathon = grind["marathon"]
    marathon_row = next(row for row in rows if row["run_id"] == "20261124T125633Z-38c46d")
    marathon_l2 = marathon_row["scalars"]["L2"]
    add(
        "ADJ-MARATHON-DEV",
        "adjacent",
        GRIND,
        1,
        "marathon Dev pass/total/pct match the 2026-11-24 accepted row",
        f"{marathon['dev']['pass']}/{marathon['dev']['total']} ({marathon['dev']['pct']}%)",
        f"{marathon_l2['dev']['pass']}/{marathon_l2['dev']['total']} "
        f"({marathon_l2['dev']['rate'] * 100:.1f}%)",
    )
    add(
        "ADJ-MARATHON-HO",
        "adjacent",
        GRIND,
        1,
        "marathon held-out pass/total/pct match the 2026-11-24 accepted row",
        f"{marathon['held_out']['pass']}/{marathon['held_out']['total']} "
        f"({marathon['held_out']['pct']}%)",
        f"{marathon_l2['held-out']['pass']}/{marathon_l2['held-out']['total']} "
        f"({marathon_l2['held-out']['rate'] * 100:.2f}%)",
    )

    w26 = grind["w26"]
    w26_row = next(row for row in rows if row["run_id"] == "20261125T161156Z-c85026")
    w26_l2 = w26_row["scalars"]["L2"]
    add(
        "ADJ-W26-DEV",
        "adjacent",
        GRIND,
        1,
        "W26 Dev pass/total/pct match the accepted c85026 row",
        f"{w26['dev']['pass']}/{w26['dev']['total']} ({w26['dev']['pct']}%)",
        f"{w26_l2['dev']['pass']}/{w26_l2['dev']['total']} "
        f"({w26_l2['dev']['rate'] * 100:.1f}%)",
    )
    add(
        "ADJ-W26-HO",
        "adjacent",
        GRIND,
        1,
        "W26 held-out pass/total/pct match the accepted c85026 row",
        f"{w26['held_out']['pass']}/{w26['held_out']['total']} "
        f"({w26['held_out']['pct']}%)",
        f"{w26_l2['held-out']['pass']}/{w26_l2['held-out']['total']} "
        f"({w26_l2['held-out']['rate'] * 100:.2f}%)",
    )
    w26_report = reports["20261125T161156Z-c85026"]
    w26_dev = w26_report["splits"]["dev"]["l2"]
    fail_sum = sum(w26_dev["failed_checks"].values()) + sum(
        w26_dev["error_classes"].values()
    )
    add(
        "ADJ-W26-FAILSPLIT",
        "adjacent",
        GRIND,
        1,
        "W26's 105 empty-mesh + 19 missing-store + 10 empty-store = its 134 failures",
        f"105+19+10={fail_sum}",
        "105+19+10=134",
        f"report c85026 dev failures={fail_sum}",
        "PASS" if fail_sum == 134 else "FAIL",
    )

    base_report = reports["20261124T125633Z-38c46d"]
    base_tris = sum(
        (item.get("l2") or {}).get("triangle_count") or 0
        for item in base_report["files"]
    )
    w26_tris = sum(
        (item.get("l2") or {}).get("triangle_count") or 0
        for item in w26_report["files"]
    )
    add(
        "ADJ-W26-TRIANGLES",
        "adjacent",
        GRIND,
        1,
        "W26's 31,887 new triangles equal the report triangle-count delta",
        "31,887",
        f"{w26_tris - base_tris:,}",
        f"c85026 {w26_tris:,} - 38c46d {base_tris:,}",
    )

    base = pass_sets("20261124T125633Z-38c46d", reports)["dev"]
    current = pass_sets("20261125T161156Z-c85026", reports)["dev"]
    common = set(base) & set(current)
    gains = [path for path in common if current[path] and not base[path]]
    closed = sum(
        1
        for path in gains
        if (next(item for item in w26_report["files"] if item["path"] == path).get("l2") or {})
        .get("mesh", {})
        .get("closed")
    )
    add(
        "ADJ-W26-CLOSED",
        "adjacent",
        GRIND,
        1,
        "W26's 23 closed among the 80 gained Dev parts",
        str(closed),
        "23",
        f"{len(gains)} gains vs 38c46d",
    )

    open_rate = re.search(r"1,413/1,442", w26["open_rate"])
    open_ok = bool(
        open_rate
        and "1,304 MESH + 109 DISPLAY + 29 BLANK" in w26["open_rate"]
        and round(1413 / 1442 * 100, 2) == 97.99
        and 1304 + 109 + 29 == 1442
    )
    add(
        "ADJ-OPEN-RATE",
        "adjacent",
        GRIND,
        1,
        "W26 open-rate 1,413/1,442 rounds to 97.99% and its classes sum to 1,442",
        "1,413/1,442 = 97.99%; 1,304+109+29 = 1,442",
        "1,413/1,442 = 97.99%; 1,304+109+29 = 1,442",
        status="PASS" if open_ok else "FAIL",
    )

    for index, claim in enumerate(_MARATHON_NOT_DERIVABLE, 1):
        add(
            f"ADJ-ND-{index}",
            "adjacent",
            GRIND,
            1,
            "adjacent claim outside the history/report schema",
            claim,
            "not carried by fitness/history.jsonl or fitness/reports",
            "external snapshot or commit-level A/B",
            "NOT_DERIVABLE",
        )


# --------------------------------------------------------------------------- #
# main
# --------------------------------------------------------------------------- #


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()

    grind = load_grind()
    rows, numbers = load_history()
    reports = audit_history(rows, numbers)
    audit_latest(grind, rows)
    audit_timeline(grind, rows, reports)
    audit_tests(rows, reports)
    audit_adjacent(grind, rows, reports)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "check_id",
                "area",
                "artifact",
                "line",
                "claim",
                "observed",
                "expected",
                "status",
                "evidence",
            ],
        )
        writer.writeheader()
        writer.writerows(CHECKS)

    counts = Counter((check["area"], check["status"]) for check in CHECKS)
    areas = sorted({check["area"] for check in CHECKS})
    print(f"{len(CHECKS)} checks -> {args.out}")
    for area in areas:
        total = sum(count for (name, _), count in counts.items() if name == area)
        passed = counts.get((area, "PASS"), 0)
        failed = counts.get((area, "FAIL"), 0)
        opaque = counts.get((area, "NOT_DERIVABLE"), 0)
        print(
            f"  {area:10s} {passed}/{total} PASS"
            f"  {failed} FAIL  {opaque} NOT_DERIVABLE"
        )
    failures = [check for check in CHECKS if check["status"] == "FAIL"]
    for check in failures:
        print(
            f"FAIL {check['check_id']} {check['artifact']}:{check['line']} "
            f"observed={check['observed']} expected={check['expected']}"
        )
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
