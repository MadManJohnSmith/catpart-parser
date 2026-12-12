#!/usr/bin/env python3
"""dyn-214: independent recount of the dyn-204 recount of dyn-193's review.

Re-derives the six points of
``docs/evidence/2026-12-12-dyn-193-dyn169-review.md`` from git objects and
committed files, without reusing dyn-204's aggregates:

* ``original``: ``2410068`` (main before the change) vs ``16fc679`` (the
  branch head dyn-193 reviewed, ``162a43a`` + ``a936b78``);
* ``head``: ``2df50cc`` (main when dyn-204 ran) vs ``2006cdc`` (the repaired
  branch head).

The checks mix AST inspection of the source blobs, the project's own
JSON-schema validator (loaded from each snapshot's blob), row counting over
the committed fitness reports and CSVs, and ``git merge-tree``.

Read-only: nothing under ``src/``, ``tests/``, the schema or the dyn-169
branch is modified, and the dyn-193/dyn-204 artifacts are only read.
Results go to ``docs/evidence/data/dyn-214-dyn204-recount-checks.csv``;
the script exits 1 when any check mismatches its expected value.
"""

from __future__ import annotations

import ast
import csv
import io
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "evidence" / "data" / "dyn-214-dyn204-recount-checks.csv"

ORIGINAL_MAIN = "2410068"
ORIGINAL_HEAD = "16fc679"
HEAD_MAIN = "2df50cc"
HEAD_HEAD = "2006cdc"
SNAPSHOTS = (
    ("original", ORIGINAL_MAIN, ORIGINAL_HEAD),
    ("head", HEAD_MAIN, HEAD_HEAD),
)

HEADER_PATH = "src/catpart/header.py"
CLI_PATH = "src/catpart/cli.py"
RUNNER_PATH = "src/catpart/fitness/runner.py"
DESCRIBE_PATH = "src/catpart/describe/describe.py"
VALIDATOR_PATH = "src/catpart/schema/validate.py"
SCHEMA_PATH = "src/catpart/schema/fitness-report-v0.json"
DYN154_TEST = "tests/test_dyn154_l1_crash_repro.py"
SPEED_TEST = "tests/test_fitness_speed.py"
PORT_TEST = "tests/test_port_fidelity.py"
FIXTURES = "tests/fixtures_gen.py"
SCHEMA_TEST = "tests/test_schema_v0.py"
DYN169_NOTE = "docs/evidence/2026-12-12-dyn-169-crash-label.md"
DYN142_CSV = "docs/evidence/data/dyn-142-l1-fails.csv"
DYN154_CSV = "docs/evidence/data/dyn-154-l1-crash.csv"
REPORT_DIR = "fitness/reports"
NEW_CLASS = "not-catia-container"
STUB_SHA = "4097889236a2af26c293033feb964c4cf118c0224e0d063fec0a89e9d0569ef2"

CHECKS: list[dict[str, str]] = []


# --------------------------------------------------------------------------
# git and CSV plumbing


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=ROOT, check=True, capture_output=True, text=True
    ).stdout


def show(ref: str, path: str) -> str:
    return git("show", f"{ref}:{path}")


def merge_tree(base: str, branch: str) -> str:
    # merge-tree exits 1 on conflicts; the output carries the verdict.
    result = subprocess.run(
        ["git", "merge-tree", base, branch],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    return result.stdout


def tree_paths(ref: str, prefix: str) -> list[str]:
    return [
        path
        for path in git("ls-tree", "-r", "--name-only", ref, prefix).splitlines()
        if path
    ]


def csv_rows(ref: str, path: str) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(show(ref, path))))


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


# --------------------------------------------------------------------------
# AST helpers


def handler_types(handler: ast.ExceptHandler) -> list[str]:
    node = handler.type
    if node is None:
        return ["bare"]
    if isinstance(node, ast.Name):
        return [node.id]
    if isinstance(node, ast.Tuple):
        return [elt.id for elt in node.elts if isinstance(elt, ast.Name)]
    return [ast.unparse(node)]


def class_bases(source: str, name: str) -> list[str]:
    for node in ast.parse(source).body:
        if isinstance(node, ast.ClassDef) and node.name == name:
            return [ast.unparse(base) for base in node.bases]
    return []


def find_function(tree: ast.Module, name: str) -> ast.FunctionDef:
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise KeyError(name)


def raised_name(node: ast.expr) -> str | None:
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        return node.func.id
    if isinstance(node, ast.Name):
        return node.id
    return None


def exception_handlers(ref: str, exc_name: str) -> list[tuple[str, int]]:
    found = []
    for path in tree_paths(ref, "src"):
        if not path.endswith(".py"):
            continue
        tree = ast.parse(show(ref, path))
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler) and exc_name in handler_types(node):
                found.append((path, node.lineno))
    return found


def is_size_guard(test: ast.expr) -> bool:
    if not (
        isinstance(test, ast.Compare)
        and len(test.ops) == 1
        and isinstance(test.ops[0], ast.Lt)
    ):
        return False
    left, right = test.left, test.comparators[0]

    def header_side(node: ast.expr) -> bool:
        return isinstance(node, ast.Name) and node.id == "HEADER_SIZE"

    if not (header_side(left) or header_side(right)):
        return False
    other = right if header_side(left) else left
    if isinstance(other, ast.Call):
        return isinstance(other.func, ast.Name) and other.func.id == "len"
    return isinstance(other, ast.Name) and other.id in {"file_size", "size"}


def guarded_raises(tree: ast.Module, exc_name: str) -> list[dict[str, object]]:
    """Every raise of ``exc_name`` with the enclosing size guard, if any."""
    found: list[dict[str, object]] = []

    def walk(node: ast.AST, guards: list[str], function: str) -> None:
        if isinstance(node, ast.FunctionDef):
            for child in node.body:
                walk(child, guards, node.name)
            return
        if isinstance(node, ast.If):
            guard = ast.unparse(node.test)
            inner = guards + [guard] if is_size_guard(node.test) else guards
            for child in node.body:
                walk(child, inner, function)
            for child in node.orelse:
                walk(child, guards, function)
            return
        if isinstance(node, ast.Raise) and node.exc is not None:
            if raised_name(node.exc) == exc_name:
                found.append(
                    {
                        "function": function,
                        "line": node.lineno,
                        "guard": guards[-1] if guards else None,
                    }
                )
        for child in ast.iter_child_nodes(node):
            walk(child, guards, function)

    walk(tree, [], "<module>")
    return found


def module_strings(tree: ast.Module) -> dict[str, object]:
    values: dict[str, object] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
        elif isinstance(node, ast.AnnAssign):
            target = node.target
        else:
            continue
        if not isinstance(target, ast.Name) or node.value is None:
            continue
        name = target.id
        value = node.value
        if isinstance(value, ast.Constant) and isinstance(value.value, str):
            values[name] = value.value
        elif isinstance(value, ast.Name) and value.id in values:
            values[name] = values[value.id]
        elif isinstance(value, (ast.Tuple, ast.List)):
            items = []
            for element in value.elts:
                if isinstance(element, ast.Name) and element.id in values:
                    items.append(values[element.id])
                elif isinstance(element, ast.Constant):
                    items.append(element.value)
                else:
                    items.append(ast.unparse(element))
            values[name] = items
    return values


def unavailable_assignment_branches(tree: ast.Module) -> list[tuple[int, str | None]]:
    sites: list[tuple[int, str | None]] = []

    def walk(node: ast.AST, branch: str | None) -> None:
        if isinstance(node, ast.If):
            test = ast.unparse(node.test)
            absence = test.endswith(".is_file()")
            for child in node.body:
                walk(child, "if" if absence else branch)
            for child in node.orelse:
                walk(child, "else" if absence else branch)
            return
        if isinstance(node, ast.Assign):
            value = node.value
            assigns_unavailable = (
                isinstance(value, ast.Name) and value.id == "CLASS_UNAVAILABLE"
            ) or (
                isinstance(value, ast.Tuple)
                and bool(value.elts)
                and isinstance(value.elts[0], ast.Name)
                and value.elts[0].id == "CLASS_UNAVAILABLE"
            )
            if assigns_unavailable:
                sites.append((node.lineno, branch))
        for child in ast.iter_child_nodes(node):
            walk(child, branch)

    walk(tree, None)
    return sites


def returns_of(function: ast.FunctionDef) -> list[ast.Return]:
    return [node for node in ast.walk(function) if isinstance(node, ast.Return)]


def first_returned_name(node: ast.Return) -> str | None:
    value = node.value
    if isinstance(value, ast.Tuple) and value.elts:
        return raised_name(value.elts[0])
    return raised_name(value) if isinstance(value, ast.expr) else None


# --------------------------------------------------------------------------
# point 1: ValueError back-compat


def point1() -> None:
    for scope, main, head in SNAPSHOTS:
        bases = class_bases(show(head, HEADER_PATH), "NotACatiaContainerError")
        check(
            f"P1-01-{scope}",
            "1",
            scope,
            "NotACatiaContainerError is a direct ValueError subclass",
            ["ValueError"],
            bases,
            f"{head}:{HEADER_PATH}",
        )
        handlers = exception_handlers(head, "ValueError")
        main_handlers = exception_handlers(main, "ValueError")
        check(
            f"P1-02-{scope}",
            "1",
            scope,
            "pre-existing except ValueError handlers across src/",
            len(main_handlers),
            len(handlers),
            "AST walk over every src/*.py except handler",
        )
        check(
            f"P1-03-{scope}",
            "1",
            scope,
            "the change added no new except ValueError handler",
            0,
            len(handlers) - len(main_handlers),
            f"{main} -> {head}",
        )
        subclass = exception_handlers(head, "NotACatiaContainerError")
        check(
            f"P1-04-{scope}",
            "1",
            scope,
            "exactly one except NotACatiaContainerError, in the runner",
            [(RUNNER_PATH, subclass[0][1])] if len(subclass) == 1 else subclass,
            subclass,
            f"{head}:src/catpart",
        )
        tree = ast.parse(show(head, RUNNER_PATH))
        classify = find_function(tree, "_classify_file")
        order: list[str] = []
        for node in ast.walk(classify):
            if isinstance(node, ast.Try):
                names = [name for h in node.handlers for name in handler_types(h)]
                if "NotACatiaContainerError" in names:
                    order = names
                    break
        check(
            f"P1-05-{scope}",
            "1",
            scope,
            "the subclass handler precedes the Exception catch-all",
            True,
            "NotACatiaContainerError" in order
            and "Exception" in order
            and order.index("NotACatiaContainerError") < order.index("Exception"),
            f"{head}:{RUNNER_PATH}::_classify_file handlers={order}",
        )
        check(
            f"P1-06-{scope}",
            "1",
            scope,
            "no ValueError handler shadows the subclass in that try",
            True,
            "ValueError" not in order[: order.index("NotACatiaContainerError")]
            if "NotACatiaContainerError" in order
            else False,
            f"{head}:{RUNNER_PATH}::_classify_file",
        )
        test_source = show(head, DYN154_TEST)
        check(
            f"P1-07-{scope}",
            "1",
            scope,
            "the dyn-154 test still pins pytest.raises(ValueError)",
            True,
            re.search(r"pytest\.raises\(\s*ValueError", test_source) is not None,
            f"{head}:{DYN154_TEST}",
        )


# --------------------------------------------------------------------------
# point 2: raises only for <32-byte refusals


def point2() -> None:
    for scope, _main, head in SNAPSHOTS:
        sites: list[dict[str, object]] = []
        for path in tree_paths(head, "src"):
            if not path.endswith(".py"):
                continue
            tree = ast.parse(show(head, path))
            for site in guarded_raises(tree, "NotACatiaContainerError"):
                sites.append({**site, "path": path})
        check(
            f"P2-01-{scope}",
            "2",
            scope,
            "raise sites of NotACatiaContainerError in src/",
            2,
            len(sites),
            f"{head}:src/catpart",
        )
        check(
            f"P2-02-{scope}",
            "2",
            scope,
            "the raises live only in header.py and cli.py",
            [CLI_PATH, HEADER_PATH],
            sorted({str(site["path"]) for site in sites}),
            f"{head}:src/catpart",
        )
        check(
            f"P2-03-{scope}",
            "2",
            scope,
            "every raise sits under a < HEADER_SIZE guard",
            2,
            sum(1 for site in sites if site["guard"] is not None),
            "; ".join(
                f"{site['path']}:{site['line']} guard={site['guard']}"
                for site in sites
            ),
        )
        guards = {
            (str(site["function"]), str(site["guard"])) for site in sites
        }
        check(
            f"P2-04-{scope}",
            "2",
            scope,
            "parse_header guards on len(head) < HEADER_SIZE",
            True,
            ("parse_header", "len(head) < HEADER_SIZE") in guards,
            f"{head}:{HEADER_PATH}::parse_header",
        )
        check(
            f"P2-05-{scope}",
            "2",
            scope,
            "build_inspect_report guards on file_size < HEADER_SIZE",
            True,
            ("build_inspect_report", "file_size < HEADER_SIZE") in guards,
            f"{head}:{CLI_PATH}::build_inspect_report",
        )
        describe = ast.parse(show(head, DESCRIBE_PATH))
        describe_raises = guarded_raises(describe, "NotACatiaContainerError")
        describe_errors = guarded_raises(describe, "DescribeError")
        check(
            f"P2-06-{scope}",
            "2",
            scope,
            "describe.py rejects <32 bytes with DescribeError, not the subclass",
            True,
            not describe_raises
            and any(site["guard"] is not None for site in describe_errors),
            f"{head}:{DESCRIBE_PATH}",
        )


# --------------------------------------------------------------------------
# point 3: runner classification precedence


def point3() -> None:
    for scope, _main, head in SNAPSHOTS:
        tree = ast.parse(show(head, RUNNER_PATH))
        constants = module_strings(tree)
        classes = constants.get("CLASSIFICATIONS", [])
        check(
            f"P3-01-{scope}",
            "3",
            scope,
            "CLASSIFICATIONS lists six classes including the new one",
            True,
            isinstance(classes, list) and len(classes) == 6 and NEW_CLASS in classes,
            f"{head}:{RUNNER_PATH} CLASSIFICATIONS={classes}",
        )
        counters_is = any(
            isinstance(node, ast.Assign)
            and any(
                isinstance(target, ast.Name) and target.id == "_COUNTERS"
                for target in node.targets
            )
            and isinstance(node.value, ast.Name)
            and node.value.id == "CLASSIFICATIONS"
            for node in tree.body
        )
        check(
            f"P3-02-{scope}",
            "3",
            scope,
            "_COUNTERS is CLASSIFICATIONS",
            True,
            counters_is,
            f"{head}:{RUNNER_PATH}",
        )
        aggregate = find_function(tree, "_aggregate")
        split_emits = any(
            isinstance(node, ast.Dict)
            and any(
                isinstance(key, ast.Name) and key.id == "CLASS_NOT_CATIA_CONTAINER"
                for key in node.keys
            )
            for node in ast.walk(aggregate)
        )
        check(
            f"P3-03-{scope}",
            "3",
            scope,
            "the split aggregate emits the new counter",
            True,
            split_emits,
            f"{head}:{RUNNER_PATH}::_aggregate",
        )
        totals_sums = any(
            isinstance(node, ast.For)
            and isinstance(node.iter, ast.Name)
            and node.iter.id == "_COUNTERS"
            and any(
                isinstance(child, ast.AugAssign)
                and isinstance(child.target, ast.Subscript)
                and isinstance(child.target.value, ast.Name)
                and child.target.value.id == "totals"
                for child in ast.walk(node)
            )
            for node in ast.walk(aggregate)
        )
        check(
            f"P3-04-{scope}",
            "3",
            scope,
            "totals sum every counter in _COUNTERS",
            True,
            totals_sums,
            f"{head}:{RUNNER_PATH}::_aggregate",
        )
        branches = unavailable_assignment_branches(tree)
        check(
            f"P3-05-{scope}",
            "3",
            scope,
            "unavailable is assigned only in the file-absence branch",
            [("else", 1)],
            [(branch, 1) for _line, branch in branches],
            f"{head}:{RUNNER_PATH} sites={branches}",
        )
        classify = find_function(tree, "_classify_file")
        returned = [first_returned_name(node) for node in returns_of(classify)]
        check(
            f"P3-06-{scope}",
            "3",
            scope,
            "the classifier never returns unavailable",
            False,
            "CLASS_UNAVAILABLE" in returned,
            f"{head}:{RUNNER_PATH}::_classify_file returns={returned}",
        )
        tries = [node for node in ast.walk(classify) if isinstance(node, ast.Try)]
        schema_after_report = any(
            any(
                isinstance(call, ast.Call)
                and raised_name(call) == "validate"
                for statement in node.body
                for call in ast.walk(statement)
            )
            and any(
                "ValidationError" in handler_types(handler)
                and any(
                    first_returned_name(ret) == "CLASS_SCHEMA_INVALID"
                    for ret in ast.walk(handler)
                    if isinstance(ret, ast.Return)
                )
                for handler in node.handlers
            )
            for node in tries
        )
        final = classify.body[-1] if classify.body else None
        check(
            f"P3-07-{scope}",
            "3",
            scope,
            "schema-invalid follows a successful report and clean is the final return",
            True,
            schema_after_report
            and isinstance(final, ast.Return)
            and first_returned_name(final) == "CLASS_CLEAN",
            f"{head}:{RUNNER_PATH}::_classify_file",
        )
        rate_ok = any(
            isinstance(node, ast.Dict)
            and any(
                isinstance(key, ast.Constant)
                and key.value == "rate"
                and ast.unparse(value) == "counters[CLASS_CLEAN] / len(rows)"
                for key, value in zip(node.keys, node.values)
            )
            for node in ast.walk(aggregate)
        )
        check(
            f"P3-08-{scope}",
            "3",
            scope,
            "the rate numerator counts only clean rows",
            True,
            rate_ok,
            f"{head}:{RUNNER_PATH}::_aggregate",
        )


# --------------------------------------------------------------------------
# point 4: schema required arrays


def required_occurrences(schema: object, name: str) -> int:
    total = 0
    if isinstance(schema, dict):
        required = schema.get("required")
        if isinstance(required, list):
            total += sum(1 for entry in required if entry == name)
        for value in schema.values():
            total += required_occurrences(value, name)
    elif isinstance(schema, list):
        for value in schema:
            total += required_occurrences(value, name)
    return total


def load_validator(ref: str):
    namespace: dict[str, object] = {}
    source = show(ref, VALIDATOR_PATH)
    exec(compile(source, f"{ref}:{VALIDATOR_PATH}", "exec"), namespace)
    return namespace["validate"], namespace["ValidationError"]


def report_paths(ref: str) -> list[str]:
    return [path for path in tree_paths(ref, REPORT_DIR) if path.endswith(".json")]


def point4() -> None:
    check(
        "P4-00-committed",
        "4",
        "committed",
        "committed fitness reports",
        45,
        len(report_paths(ORIGINAL_HEAD)),
        f"{REPORT_DIR}/*.json",
    )
    trees = {
        ref: git("rev-parse", f"{ref}:{REPORT_DIR}").strip()
        for ref in (ORIGINAL_MAIN, ORIGINAL_HEAD, HEAD_MAIN, HEAD_HEAD)
    }
    check(
        "P4-01-committed",
        "4",
        "committed",
        "the report tree is identical at every snapshot",
        1,
        len(set(trees.values())),
        "; ".join(f"{ref}={value[:10]}" for ref, value in trees.items()),
    )
    for scope, _main, head in SNAPSHOTS:
        schema = json.loads(show(head, SCHEMA_PATH))
        splits = schema["properties"]["splits"]["additionalProperties"]["properties"]
        totals = schema["properties"]["totals"]["properties"]
        enum = schema["properties"]["files"]["items"]["properties"]["classification"][
            "enum"
        ]
        check(
            f"P4-02-{scope}",
            "4",
            scope,
            "the new counter is a split-aggregate property",
            True,
            NEW_CLASS in splits,
            f"{head}:{SCHEMA_PATH}",
        )
        check(
            f"P4-03-{scope}",
            "4",
            scope,
            "the new counter is a totals property",
            True,
            NEW_CLASS in totals,
            f"{head}:{SCHEMA_PATH}",
        )
        check(
            f"P4-04-{scope}",
            "4",
            scope,
            "the per-file classification enum includes the new value",
            True,
            NEW_CLASS in enum,
            f"{head}:{SCHEMA_PATH}",
        )
        check(
            f"P4-05-{scope}",
            "4",
            scope,
            "occurrences of the new key in required arrays (0 = optional)",
            2 if scope == "original" else 0,
            required_occurrences(schema, NEW_CLASS),
            f"{head}:{SCHEMA_PATH}",
        )
        validate, validation_error = load_validator(head)
        rejected = []
        for path in report_paths(head):
            try:
                validate(json.loads(show(head, path)), schema)
            except validation_error as exc:
                rejected.append((path, str(exc)))
        check(
            f"P4-06-{scope}",
            "4",
            scope,
            "committed reports rejected by this schema",
            45 if scope == "original" else 0,
            len(rejected),
            (
                f"{Path(rejected[0][0]).name}: {rejected[0][1]}"
                if rejected
                else ""
            ),
        )
        check(
            f"P4-07-{scope}",
            "4",
            scope,
            "the schema still states additive evolution",
            True,
            "Evolution is additive within a schema version"
            in schema.get("description", ""),
            f"{head}:{SCHEMA_PATH}",
        )
        schema_test = ast.parse(show(head, SCHEMA_TEST))
        revalidates = any(
            isinstance(node, ast.FunctionDef)
            and node.name == "test_committed_fitness_reports_validate_additively"
            for node in ast.walk(schema_test)
        )
        check(
            f"P4-08-{scope}",
            "4",
            scope,
            "a test revalidates the committed reports",
            scope == "head",
            revalidates,
            f"{head}:{SCHEMA_TEST}",
        )


# --------------------------------------------------------------------------
# point 5: historical rows


def crash_rows_by_report(ref: str) -> dict[str, list[dict[str, object]]]:
    per_report: dict[str, list[dict[str, object]]] = {}
    for path in report_paths(ref):
        report = json.loads(show(ref, path))
        per_report[path] = [
            entry
            for entry in report.get("files", [])
            if "header needs 32 bytes" in (entry.get("error") or "")
        ]
    return per_report


def point5() -> None:
    per_report = crash_rows_by_report(ORIGINAL_HEAD)
    rows = [entry for entries in per_report.values() for entry in entries]
    check(
        "P5-01-committed",
        "5",
        "committed",
        "reports with exactly one 'header needs 32 bytes' crash",
        44,
        sum(1 for entries in per_report.values() if len(entries) == 1),
        f"{REPORT_DIR}/*.json (both snapshots, identical tree)",
    )
    shas = {entry.get("sha256") for entry in rows}
    check(
        "P5-02-committed",
        "5",
        "committed",
        "distinct SHA among those crash rows",
        1,
        len(shas),
        ", ".join(sorted(str(sha) for sha in shas)),
    )
    dyn142 = csv_rows(ORIGINAL_HEAD, DYN142_CSV)
    crash = [row for row in dyn142 if row["classification"] == "crash"]
    check(
        "P5-03-committed",
        "5",
        "committed",
        "dyn-142 CSV rows",
        6,
        len(dyn142),
        DYN142_CSV,
    )
    check(
        "P5-04-committed",
        "5",
        "committed",
        "dyn-142 CSV crash rows",
        1,
        len(crash),
        DYN142_CSV,
    )
    stub = (
        (crash[0]["sha256"], crash[0]["size_bytes"], crash[0]["magic"])
        if crash
        else None
    )
    check(
        "P5-05-committed",
        "5",
        "committed",
        "the dyn-142 crash row is the 11-byte placeholder stub",
        (STUB_SHA, "11", "placehol"),
        stub,
        DYN142_CSV,
    )
    check(
        "P5-06-committed",
        "5",
        "committed",
        "the report SHA is the dyn-142 stub SHA",
        True,
        shas == {STUB_SHA},
        STUB_SHA,
    )
    others = sorted(
        f"{Path(path).name} ({len(entries)})"
        for path, entries in per_report.items()
        if len(entries) != 1
    )
    check(
        "P5-07-committed",
        "5",
        "committed",
        "the report outside the 44 has zero crash rows",
        ["20261211T051024Z-d09dea.json (0)"],
        others,
        REPORT_DIR,
    )
    check(
        "P5-08-committed",
        "5",
        "committed",
        "all 44 hit rows are classified crash in the committed reports",
        {"crash"},
        {entry.get("classification") for entry in rows},
        REPORT_DIR,
    )
    for scope, _main, head in SNAPSHOTS:
        note = show(head, DYN169_NOTE)
        check(
            f"P5-09-{scope}",
            "5",
            scope,
            "the dyn-169 note quantifies the 44 affected historical rows",
            scope == "head",
            "44 of the 45" in note,
            f"{head}:{DYN169_NOTE}",
        )
    dyn154 = csv_rows(HEAD_HEAD, DYN154_CSV)
    stale = (
        len(dyn154) == 1
        and dyn154[0]["classification"] == "crash"
        and dyn154[0]["error"].startswith("ValueError")
    )
    check(
        "P5-10-head",
        "5",
        "head",
        "dyn-154 CSV still carries the old crash/ValueError label",
        True,
        stale,
        f"{HEAD_HEAD}:{DYN154_CSV}",
    )
    tree = ast.parse(show(HEAD_HEAD, RUNNER_PATH))
    aggregate = find_function(tree, "_aggregate")
    rate_ok = any(
        isinstance(node, ast.Dict)
        and any(
            isinstance(key, ast.Constant)
            and key.value == "rate"
            and ast.unparse(value) == "counters[CLASS_CLEAN] / len(rows)"
            for key, value in zip(node.keys, node.values)
        )
        for node in ast.walk(aggregate)
    )
    check(
        "P5-11-head",
        "5",
        "head",
        "both classes stay non-clean, so the rate numerator is unchanged",
        True,
        rate_ok,
        f"{HEAD_HEAD}:{RUNNER_PATH}::_aggregate",
    )


# --------------------------------------------------------------------------
# point 6: tests and fixtures


def point6() -> None:
    original_merge = merge_tree(ORIGINAL_MAIN, ORIGINAL_HEAD)
    check(
        "P6-01-original",
        "6",
        "original",
        "merge-tree main..branch conflicts add/add on the dyn-154 test",
        True,
        "CONFLICT (add/add)" in original_merge and DYN154_TEST in original_merge,
        f"{ORIGINAL_MAIN} vs {ORIGINAL_HEAD}",
    )
    head_merge = merge_tree(HEAD_MAIN, HEAD_HEAD)
    check(
        "P6-02-head",
        "6",
        "head",
        "the repaired branch merges cleanly with main",
        True,
        "CONFLICT" not in head_merge,
        f"{HEAD_MAIN} vs {HEAD_HEAD}",
    )
    pin = "def test_dyn154_csv_matches_dyn142_row"
    check(
        "P6-03-original",
        "6",
        "original",
        "the dyn-142 CSV pin from main is absent from the reviewed branch",
        False,
        pin in show(ORIGINAL_HEAD, DYN154_TEST),
        f"{ORIGINAL_HEAD}:{DYN154_TEST}",
    )
    check(
        "P6-04-original",
        "6",
        "original",
        "main itself carries the dyn-142 CSV pin",
        True,
        pin in show(ORIGINAL_MAIN, DYN154_TEST),
        f"{ORIGINAL_MAIN}:{DYN154_TEST}",
    )
    check(
        "P6-05-head",
        "6",
        "head",
        "the repaired head keeps the dyn-142 CSV pin",
        True,
        pin in show(HEAD_HEAD, DYN154_TEST),
        f"{HEAD_HEAD}:{DYN154_TEST}",
    )
    for scope, _main, head in SNAPSHOTS:
        speed = show(head, SPEED_TEST)
        check(
            f"P6-06-{scope}",
            "6",
            scope,
            "fast engine has zero divergences",
            True,
            'assert count == 0, "fast engine' in speed,
            f"{head}:{SPEED_TEST}",
        )
        check(
            f"P6-07-{scope}",
            "6",
            scope,
            "rust port has exactly one divergence",
            True,
            'assert count == 1, "expected only' in speed,
            f"{head}:{SPEED_TEST}",
        )
        check(
            f"P6-08-{scope}",
            "6",
            scope,
            "the divergence is the short-file classification",
            True,
            'assert "short-file.CATPart: classification:" in divergences[0]' in speed,
            f"{head}:{SPEED_TEST}",
        )
        check(
            f"P6-09-{scope}",
            "6",
            scope,
            "the summary assertion discards the port crash count",
            scope == "original",
            'port_classifications.pop("crash", None)' in speed,
            f"{head}:{SPEED_TEST}",
        )
        port = show(head, PORT_TEST)
        check(
            f"P6-10-{scope}",
            "6",
            scope,
            "port fidelity pins the short-file row instead of a lax pair set",
            scope == "head",
            'row["row_id"].startswith("short-file|")' in port,
            f"{head}:{PORT_TEST}",
        )
        fixtures = show(head, FIXTURES)
        check(
            f"P6-11-{scope}",
            "6",
            scope,
            "fixtures_gen documents short-file as the not-catia-container class",
            scope == "head",
            "``not-catia-container`` class" in fixtures,
            f"{head}:{FIXTURES}",
        )
        cli = ast.parse(show(head, CLI_PATH))
        docstring = ast.get_docstring(find_function(cli, "build_inspect_report")) or ""
        check(
            f"P6-12-{scope}",
            "6",
            scope,
            "the cli docstring names the subclass",
            scope == "head",
            "NotACatiaContainerError" in docstring,
            f"{head}:{CLI_PATH}::build_inspect_report",
        )


# --------------------------------------------------------------------------


def main() -> int:
    point1()
    point2()
    point3()
    point4()
    point5()
    point6()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(CHECKS[0]))
        writer.writeheader()
        writer.writerows(CHECKS)
    matches = sum(1 for row in CHECKS if row["verdict"] == "MATCH")
    mismatches = [row for row in CHECKS if row["verdict"] != "MATCH"]
    print(f"{len(CHECKS)} checks, {matches} MATCH, {len(mismatches)} MISMATCH")
    for row in mismatches:
        print(
            f"MISMATCH {row['check_id']}: expected {row['expected']!r},"
            f" got {row['actual']!r} ({row['check']})"
        )
    return 1 if mismatches else 0


if __name__ == "__main__":
    sys.exit(main())
