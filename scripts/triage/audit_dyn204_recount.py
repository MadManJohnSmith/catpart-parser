#!/usr/bin/env python3
"""dyn-204: independent recount of the dyn-193 review of dyn-169.

Re-derives the six points of
``docs/evidence/2026-12-12-dyn-193-dyn169-review.md`` from git objects and
committed files, for two snapshots:

* ``original``: the branch as reviewed, ``2410068`` (main then) vs ``16fc679``
  (the reviewed head, after ``162a43a`` + ``a936b78``);
* ``head``: the repaired branch, ``2df50cc`` (main now) vs ``2006cdc``.

Read-only: nothing under ``src/``, ``tests/``, the schema or the dyn-169 branch
is modified. Every check is written to
``docs/evidence/data/dyn-204-dyn193-recount-checks.csv``; a MISMATCH means the
recount contradicts the expected value recorded here (the dyn-193 claim for
``original``, the "still true at head" fact for ``head``). The script exits 1
when anything mismatches.
"""

from __future__ import annotations

import ast
import csv
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "evidence" / "data" / "dyn-204-dyn193-recount-checks.csv"

ORIGINAL_MAIN = "2410068"
ORIGINAL_HEAD = "16fc679"
ORIGINAL_FIX = "162a43a"
ORIGINAL_TEST = "a936b78"
CURRENT_MAIN = "2df50cc"
CURRENT_HEAD = "2006cdc"

HEADER_PATH = "src/catpart/header.py"
CLI_PATH = "src/catpart/cli.py"
RUNNER_PATH = "src/catpart/fitness/runner.py"
SCHEMA_PATH = "src/catpart/schema/fitness-report-v0.json"
DESCRIBE_PATH = "src/catpart/describe/describe.py"
DYN154_TEST = "tests/test_dyn154_l1_crash_repro.py"
SPEED_TEST = "tests/test_fitness_speed.py"
PORT_TEST = "tests/test_port_fidelity.py"
FIXTURES = "tests/fixtures_gen.py"
SCHEMA_TEST = "tests/test_schema_v0.py"
DYN169_NOTE = "docs/evidence/2026-12-12-dyn-169-crash-label.md"
DYN142_CSV = "docs/evidence/data/dyn-142-l1-fails.csv"
DYN154_CSV = "docs/evidence/data/dyn-154-l1-crash.csv"
DYN154_SHA = "4097889236a2af26c293033feb964c4cf118c0224e0d063fec0a89e9d0569ef2"

CHECKS: list[dict[str, str]] = []


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=ROOT, check=True, capture_output=True, text=True
    ).stdout


def show(ref: str, path: str) -> str:
    return git("show", f"{ref}:{path}")


def check(
    check_id: str,
    point: str,
    scope: str,
    description: str,
    expected: object,
    actual: object,
    evidence: str = "",
) -> None:
    verdict = "MATCH" if str(expected) == str(actual) else "MISMATCH"
    CHECKS.append(
        {
            "check_id": check_id,
            "point": point,
            "scope": scope,
            "check": description,
            "expected": str(expected),
            "actual": str(actual),
            "verdict": verdict,
            "evidence": evidence,
        }
    )


def class_bases(src: str, name: str) -> list[str]:
    for node in ast.parse(src).body:
        if isinstance(node, ast.ClassDef) and node.name == name:
            return [ast.unparse(base) for base in node.bases]
    return []


def raise_sites(src: str, exc_name: str) -> list[int]:
    lines = []
    for node in ast.walk(ast.parse(src)):
        if (
            isinstance(node, ast.Raise)
            and isinstance(node.exc, ast.Call)
            and isinstance(node.exc.func, ast.Name)
            and node.exc.func.id == exc_name
        ):
            lines.append(node.lineno)
    return sorted(lines)


def raise_guards(src: str, exc_name: str, func_name: str | None = None) -> list[str]:
    guards = []
    for func in ast.walk(ast.parse(src)):
        if not isinstance(func, ast.FunctionDef):
            continue
        if func_name is not None and func.name != func_name:
            continue
        for node in ast.walk(func):
            if not isinstance(node, ast.If):
                continue
            for inner in ast.walk(node):
                if (
                    isinstance(inner, ast.Raise)
                    and isinstance(inner.exc, ast.Call)
                    and isinstance(inner.exc.func, ast.Name)
                    and inner.exc.func.id == exc_name
                ):
                    guards.append(ast.unparse(node.test))
                    break
    return guards


def except_order(src: str, first: str, second: str) -> bool | None:
    for node in ast.walk(ast.parse(src)):
        if not isinstance(node, ast.Try):
            continue
        names = [ast.unparse(handler.type) if handler.type else "" for handler in node.handlers]
        if first in names and second in names:
            return names.index(first) < names.index(second)
    return None


def count_value_error_handlers(src: str) -> int:
    count = 0
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.ExceptHandler) and node.type is not None:
            if ast.unparse(node.type) == "ValueError":
                count += 1
    return count


def csv_rows(text: str) -> list[dict[str, str]]:
    return list(csv.DictReader(text.splitlines()))


def reports() -> list[dict]:
    return [
        json.loads(path.read_text(encoding="utf-8"))
        for path in sorted((ROOT / "fitness" / "reports").glob("*.json"))
    ]


def crash_rows(report: dict) -> list[dict]:
    return [row for row in report["files"] if row.get("classification") == "crash"]


def validate_reports(schema: dict) -> list[tuple[str, str]]:
    from catpart.schema.validate import ValidationError, validate

    failures = []
    for path in sorted((ROOT / "fitness" / "reports").glob("*.json")):
        try:
            validate(json.loads(path.read_text(encoding="utf-8")), schema)
        except ValidationError as exc:
            failures.append((path.name, str(exc)))
    return failures


def merge_conflict(main_ref: str, branch_ref: str, path: str) -> str:
    # merge-tree exits 1 when it reports a conflict; that is the case we probe.
    output = subprocess.run(
        ["git", "merge-tree", main_ref, branch_ref],
        cwd=ROOT,
        capture_output=True,
        text=True,
    ).stdout
    if f"CONFLICT (add/add): Merge conflict in {path}" in output:
        return "CONFLICT (add/add)"
    if "CONFLICT" in output and path in output:
        return "CONFLICT (other)"
    return "clean"


def main() -> int:
    # ---------------------------------------------------------------- point 1
    for scope, head_ref in (("original", ORIGINAL_HEAD), ("head", CURRENT_HEAD)):
        header = show(head_ref, HEADER_PATH)
        bases = class_bases(header, "NotACatiaContainerError")
        check(
            f"P1-1-{scope}",
            "1",
            scope,
            "NotACatiaContainerError is a direct ValueError subclass",
            "['ValueError']",
            bases,
            f"{head_ref}:{HEADER_PATH}",
        )
        runner = show(head_ref, RUNNER_PATH)
        check(
            f"P1-2-{scope}",
            "1",
            scope,
            "runner catches the subclass before the Exception catch-all",
            True,
            except_order(runner, "NotACatiaContainerError", "Exception"),
            f"{head_ref}:{RUNNER_PATH}::_classify_file",
        )
        try:
            order_ok = True
            for node in ast.walk(ast.parse(runner)):
                if not isinstance(node, ast.Try):
                    continue
                names = [ast.unparse(h.type) if h.type else "" for h in node.handlers]
                if "NotACatiaContainerError" in names and "ValueError" in names:
                    order_ok = order_ok and names.index("NotACatiaContainerError") < names.index(
                        "ValueError"
                    )
            check(
                f"P1-3-{scope}",
                "1",
                scope,
                "no ValueError handler shadows the subclass (all try blocks)",
                True,
                order_ok,
                f"{head_ref}:{RUNNER_PATH}",
            )
        except SyntaxError:
            check(f"P1-3-{scope}", "1", scope, "runner parses", True, False)
        value_error_handlers = sum(
            count_value_error_handlers(show(head_ref, path))
            for path in (
                "src/catpart/patch.py",
                "src/catpart/describe/describe.py",
                RUNNER_PATH,
            )
        )
        check(
            f"P1-4-{scope}",
            "1",
            scope,
            "pre-existing except ValueError handlers still capture the subclass (count > 0)",
            True,
            value_error_handlers > 0,
            f"patch.py + describe.py + runner.py handlers = {value_error_handlers}",
        )
        test_src = show(head_ref, DYN154_TEST)
        check(
            f"P1-5-{scope}",
            "1",
            scope,
            "test pins pytest.raises(ValueError) for the refusal",
            True,
            "pytest.raises(ValueError" in test_src,
            f"{head_ref}:{DYN154_TEST}",
        )

    # ---------------------------------------------------------------- point 2
    for scope, head_ref in (("original", ORIGINAL_HEAD), ("head", CURRENT_HEAD)):
        files_with_raise = []
        total_raises = 0
        for path in git("ls-tree", "-r", "--name-only", head_ref, "src").splitlines():
            if not path.endswith(".py"):
                continue
            try:
                sites = raise_sites(show(head_ref, path), "NotACatiaContainerError")
            except SyntaxError:
                continue
            if sites:
                files_with_raise.append(path)
                total_raises += len(sites)
        check(
            f"P2-1-{scope}",
            "2",
            scope,
            "exactly two raises of NotACatiaContainerError in src/",
            2,
            total_raises,
            f"{head_ref}",
        )
        check(
            f"P2-2-{scope}",
            "2",
            scope,
            "the raises live only in header.py and cli.py",
            [CLI_PATH, HEADER_PATH],
            sorted(files_with_raise),
            f"{head_ref}",
        )
        check(
            f"P2-3-{scope}",
            "2",
            scope,
            "parse_header raises only under len(head) < HEADER_SIZE",
            ["len(head) < HEADER_SIZE"],
            raise_guards(show(head_ref, HEADER_PATH), "NotACatiaContainerError", "parse_header"),
            f"{head_ref}:{HEADER_PATH}::parse_header",
        )
        check(
            f"P2-4-{scope}",
            "2",
            scope,
            "build_inspect_report raises only under file_size < HEADER_SIZE",
            ["file_size < HEADER_SIZE"],
            raise_guards(show(head_ref, CLI_PATH), "NotACatiaContainerError", "build_inspect_report"),
            f"{head_ref}:{CLI_PATH}::build_inspect_report",
        )
        describe = show(head_ref, DESCRIBE_PATH)
        check(
            f"P2-5-{scope}",
            "2",
            scope,
            "describe.py rejects <32 bytes with DescribeError, not the subclass",
            True,
            "raise DescribeError(" in describe and "raise NotACatiaContainerError(" not in describe,
            f"{head_ref}:{DESCRIBE_PATH}",
        )

    # ---------------------------------------------------------------- point 3
    for scope, head_ref in (("original", ORIGINAL_HEAD), ("head", CURRENT_HEAD)):
        runner = show(head_ref, RUNNER_PATH)
        check(
            f"P3-1-{scope}",
            "3",
            scope,
            "CLASSIFICATIONS lists all six classes with the new one",
            "CLASSIFICATIONS includes CLASS_NOT_CATIA_CONTAINER",
            "CLASSIFICATIONS includes CLASS_NOT_CATIA_CONTAINER"
            if "CLASS_NOT_CATIA_CONTAINER" in runner.split("CLASSIFICATIONS")[1].split(")")[0]
            else "missing",
            f"{head_ref}:{RUNNER_PATH}",
        )
        check(
            f"P3-2-{scope}",
            "3",
            scope,
            "_COUNTERS is CLASSIFICATIONS",
            True,
            "_COUNTERS = CLASSIFICATIONS" in runner,
            f"{head_ref}:{RUNNER_PATH}",
        )
        check(
            f"P3-3-{scope}",
            "3",
            scope,
            "the split aggregate emits the new counter",
            True,
            'CLASS_NOT_CATIA_CONTAINER: counters[CLASS_NOT_CATIA_CONTAINER]' in runner,
            f"{head_ref}:{RUNNER_PATH}",
        )
        check(
            f"P3-4-{scope}",
            "3",
            scope,
            "totals sum every counter in _COUNTERS",
            True,
            "for name in _COUNTERS:\n            totals[name] += splits[split][name]" in runner,
            f"{head_ref}:{RUNNER_PATH}",
        )
        check(
            f"P3-5-{scope}",
            "3",
            scope,
            "unavailable is decided by file absence, not by the classifier",
            True,
            "if file_path.is_file():\n                classification, error, output = classify_file(file_path)"
            in runner
            and "else:\n                classification, error, output = (\n                    CLASS_UNAVAILABLE"
            in runner,
            f"{head_ref}:{RUNNER_PATH}",
        )
        classify_body = runner.split("def _classify_file")[1].split("\ndef ")[0]
        check(
            f"P3-6-{scope}",
            "3",
            scope,
            "clean/schema-invalid are decided after a successful report",
            True,
            classify_body.index("report = build_inspect_report(file_path)")
            < classify_body.index("CLASS_SCHEMA_INVALID")
            and "CLASS_CLEAN" in classify_body,
            f"{head_ref}:{RUNNER_PATH}::_classify_file",
        )

    # ---------------------------------------------------------------- point 4
    all_reports = reports()
    check("P4-1-committed", "4", "committed", "committed fitness reports", 45, len(all_reports), "fitness/reports/*.json")
    for scope, schema_ref in (("original", ORIGINAL_HEAD), ("head", CURRENT_HEAD)):
        schema = json.loads(show(schema_ref, SCHEMA_PATH))
        split_props = schema["properties"]["splits"]["additionalProperties"]["properties"]
        totals_props = schema["properties"]["totals"]["properties"]
        split_required = schema["properties"]["splits"]["additionalProperties"]["required"]
        totals_required = schema["properties"]["totals"]["required"]
        check(
            f"P4-2-{scope}",
            "4",
            scope,
            "new property in the split aggregate schema",
            True,
            "not-catia-container" in split_props,
            f"{schema_ref}:{SCHEMA_PATH}",
        )
        check(
            f"P4-3-{scope}",
            "4",
            scope,
            "new property in the totals schema",
            True,
            "not-catia-container" in totals_props,
            f"{schema_ref}:{SCHEMA_PATH}",
        )
        check(
            f"P4-4-{scope}",
            "4",
            scope,
            "new value in the per-file classification enum",
            True,
            "not-catia-container"
            in schema["properties"]["files"]["items"]["properties"]["classification"]["enum"],
            f"{schema_ref}:{SCHEMA_PATH}",
        )
        required_count = int("not-catia-container" in split_required) + int(
            "not-catia-container" in totals_required
        )
        check(
            f"P4-5-{scope}",
            "4",
            scope,
            "new key listed in the required arrays (0 = optional/additive)",
            0 if scope == "head" else 2,
            required_count,
            f"{schema_ref}:{SCHEMA_PATH}",
        )
        failures = validate_reports(schema)
        check(
            f"P4-6-{scope}",
            "4",
            scope,
            "committed reports rejected by this schema",
            0 if scope == "head" else 45,
            len(failures),
            "; ".join(f"{name}: {error}" for name, error in failures[:2]),
        )
        check(
            f"P4-7-{scope}",
            "4",
            scope,
            "schema still states additive evolution",
            True,
            "Evolution is additive within a schema version" in schema["description"],
            f"{schema_ref}:{SCHEMA_PATH}",
        )
        schema_test = show(schema_ref, SCHEMA_TEST)
        check(
            f"P4-8-{scope}",
            "4",
            scope,
            "a test revalidates the committed reports",
            scope == "head",
            'fitness" / "reports' in schema_test,
            f"{schema_ref}:{SCHEMA_TEST}",
        )

    # ---------------------------------------------------------------- point 5
    crash_reports = [report for report in all_reports if crash_rows(report)]
    header_crash_reports = [
        report
        for report in all_reports
        if len(crash_rows(report)) == 1
        and "header needs 32 bytes" in (crash_rows(report)[0].get("error") or "")
    ]
    shas = {crash_rows(report)[0]["sha256"] for report in header_crash_reports}
    check(
        "P5-1-committed",
        "5",
        "committed",
        "reports with exactly one 'header needs 32 bytes' crash",
        44,
        len(header_crash_reports),
        "fitness/reports/*.json",
    )
    check(
        "P5-2-committed",
        "5",
        "committed",
        "distinct SHA among those crash rows",
        1,
        len(shas),
        ", ".join(sorted(shas)),
    )
    check(
        "P5-3-committed",
        "5",
        "committed",
        "that SHA is the dyn-142 stub",
        True,
        shas == {DYN154_SHA},
        DYN154_SHA,
    )
    missing = []
    for path in sorted((ROOT / "fitness" / "reports").glob("*.json")):
        report = json.loads(path.read_text(encoding="utf-8"))
        rows = crash_rows(report)
        if not (len(rows) == 1 and "header needs 32 bytes" in (rows[0].get("error") or "")):
            missing.append(f"{path.name} (crash rows: {len(rows)})")
    check(
        "P5-4-committed",
        "5",
        "committed",
        "the one report outside the 44",
        ["20261211T051024Z-d09dea.json (crash rows: 0)"],
        missing,
        "fitness/reports",
    )
    dyn142 = csv_rows((ROOT / DYN142_CSV).read_text(encoding="utf-8"))
    dyn142_crash = [row for row in dyn142 if row["classification"] == "crash"]
    check("P5-5-committed", "5", "committed", "dyn-142 CSV rows", 6, len(dyn142), DYN142_CSV)
    check(
        "P5-6-committed",
        "5",
        "committed",
        "dyn-142 crash rows",
        1,
        len(dyn142_crash),
        DYN142_CSV,
    )
    check(
        "P5-7-committed",
        "5",
        "committed",
        "dyn-142 crash row is the 11-byte placeholder stub",
        (DYN154_SHA, "11", "placehol"),
        (
            dyn142_crash[0]["sha256"],
            dyn142_crash[0]["size_bytes"],
            dyn142_crash[0]["magic"],
        ),
        DYN142_CSV,
    )
    dyn154 = csv_rows((ROOT / DYN154_CSV).read_text(encoding="utf-8"))
    check(
        "P5-8-head",
        "5",
        "head",
        "dyn-154 CSV still carries the old crash/ValueError label (finding persists)",
        ("crash", True),
        (dyn154[0]["classification"], dyn154[0]["error"].startswith("ValueError:")),
        DYN154_CSV,
    )
    for scope, note_ref in (("original", ORIGINAL_HEAD), ("head", CURRENT_HEAD)):
        note = show(note_ref, DYN169_NOTE)
        check(
            f"P5-9-{scope}",
            "5",
            scope,
            "dyn-169 note quantifies the 44 affected historical rows",
            scope == "head",
            "44 of the 45" in note or "44 of 45" in note,
            f"{note_ref}:{DYN169_NOTE}",
        )
    runner = show(CURRENT_HEAD, RUNNER_PATH)
    check(
        "P5-10-head",
        "5",
        "head",
        "both classes stay non-clean and the rate numerator is unchanged",
        True,
        'CLASS_CLEAN = "clean"' in runner
        and 'CLASS_NOT_CATIA_CONTAINER = "not-catia-container"' in runner
        and 'CLASS_CRASH = "crash"' in runner
        and '"rate": counters[CLASS_CLEAN] / len(rows)' in runner,
        f"{CURRENT_HEAD}:{RUNNER_PATH}",
    )

    # ---------------------------------------------------------------- point 6
    for scope, test_ref in (("original", ORIGINAL_TEST), ("head", CURRENT_HEAD)):
        speed = show(test_ref, SPEED_TEST)
        check(
            f"P6-1-{scope}",
            "6",
            scope,
            "fast engine has zero divergences",
            True,
            'assert count == 0, "fast engine should share the new label' in speed,
            f"{test_ref}:{SPEED_TEST}",
        )
        check(
            f"P6-2-{scope}",
            "6",
            scope,
            "rust port has exactly one divergence",
            True,
            "assert count == 1" in speed,
            f"{test_ref}:{SPEED_TEST}",
        )
        check(
            f"P6-3-{scope}",
            "6",
            scope,
            "the divergence is the short-file classification",
            True,
            '"short-file.CATPart: classification:" in divergences[0]' in speed,
            f"{test_ref}:{SPEED_TEST}",
        )
        check(
            f"P6-4-{scope}",
            "6",
            scope,
            "summary assertion discards the port crash count (self-referential)",
            scope == "original",
            'port_classifications.pop("crash", None)' in speed,
            f"{test_ref}:{SPEED_TEST}",
        )
    check(
        "P6-5-original",
        "6",
        "original",
        "merge-tree main..branch conflicts add/add on the dyn-154 test",
        "CONFLICT (add/add)",
        merge_conflict(ORIGINAL_MAIN, ORIGINAL_HEAD, DYN154_TEST),
        f"{ORIGINAL_MAIN} vs {ORIGINAL_HEAD}",
    )
    check(
        "P6-6-head",
        "6",
        "head",
        "the repaired branch merges cleanly with main",
        "clean",
        merge_conflict(CURRENT_MAIN, CURRENT_HEAD, DYN154_TEST),
        f"{CURRENT_MAIN} vs {CURRENT_HEAD}",
    )
    for scope, test_ref in (("original", ORIGINAL_MAIN), ("head", CURRENT_HEAD)):
        test_src = show(test_ref, DYN154_TEST)
        check(
            f"P6-7-{scope}",
            "6",
            scope,
            "the dyn-142 CSV pin from main is present",
            True,
            "def test_dyn154_csv_matches_dyn142_row" in test_src,
            f"{test_ref}:{DYN154_TEST}",
        )
    for scope, port_ref in (("original", ORIGINAL_HEAD), ("head", CURRENT_HEAD)):
        port = show(port_ref, PORT_TEST)
        check(
            f"P6-8-{scope}",
            "6",
            scope,
            "port-fidelity pins the short-file row instead of a lax pair set",
            scope == "head",
            'row["row_id"].startswith("short-file|")' in port,
            f"{port_ref}:{PORT_TEST}",
        )
    for scope, fix_ref in (("original", ORIGINAL_HEAD), ("head", CURRENT_HEAD)):
        fixtures = show(fix_ref, FIXTURES)
        check(
            f"P6-9-{scope}",
            "6",
            scope,
            "fixtures_gen documents short-file as the not-catia-container class",
            scope == "head",
            "not-catia-container" in fixtures.split("short-file")[1][:200],
            f"{fix_ref}:{FIXTURES}",
        )
    for scope, cli_ref in (("original", ORIGINAL_HEAD), ("head", CURRENT_HEAD)):
        cli = show(cli_ref, CLI_PATH)
        doc = cli.split("def build_inspect_report")[1].split('"""')[1]
        check(
            f"P6-10-{scope}",
            "6",
            scope,
            "cli docstring names the subclass",
            scope == "head",
            "NotACatiaContainerError" in doc,
            f"{cli_ref}:{CLI_PATH}",
        )

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(CHECKS[0]))
        writer.writeheader()
        writer.writerows(CHECKS)

    matches = sum(entry["verdict"] == "MATCH" for entry in CHECKS)
    mismatches = len(CHECKS) - matches
    print(f"{len(CHECKS)} checks, {matches} MATCH, {mismatches} MISMATCH -> {OUT}")
    for entry in CHECKS:
        if entry["verdict"] == "MISMATCH":
            print(f"MISMATCH {entry['check_id']}: expected {entry['expected']!r}, got {entry['actual']!r}")
    return 1 if mismatches else 0


if __name__ == "__main__":
    sys.exit(main())
