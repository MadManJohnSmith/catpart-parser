#!/usr/bin/env python3
"""Independently recount dyn-214's 76 checks about the dyn-204 recount.

The committed dyn-204 CSV supplies check IDs, descriptions, and expected
claims. This program independently derives each actual value from the two
Git snapshot pairs, the committed report JSONs, and read-only merge-tree
queries. It writes a new evidence CSV and never modifies source artifacts.
"""

from __future__ import annotations

import ast
import csv
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPEC = ROOT / "docs/evidence/data/dyn-204-dyn193-recount-checks.csv"
OUT = ROOT / "docs/evidence/data/dyn-226-dyn214-recount-checks.csv"
REPORTS = ROOT / "fitness/reports"

PAIRS = {
    "original": ("2410068", "16fc679"),
    "head": ("2df50cc", "2006cdc"),
}


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=ROOT, check=True, capture_output=True, text=True
    ).stdout


def blob(rev: str, path: str) -> str:
    return git("show", f"{rev}:{path}")


def parsed(src: str) -> ast.Module:
    return ast.parse(src)


def class_base_names(src: str, wanted: str) -> list[str]:
    tree = parsed(src)
    node = next((n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == wanted), None)
    return [ast.unparse(base) for base in node.bases] if node else []


def raised_calls(src: str, wanted: str) -> list[ast.Raise]:
    return [
        n for n in ast.walk(parsed(src))
        if isinstance(n, ast.Raise) and isinstance(n.exc, ast.Call)
        and isinstance(n.exc.func, ast.Name) and n.exc.func.id == wanted
    ]


def enclosing_if_tests(src: str, wanted_func: str, exception: str) -> list[str]:
    tree = parsed(src)
    result: list[str] = []
    for fn in (n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == wanted_func):
        for node in ast.walk(fn):
            if isinstance(node, ast.If) and any(isinstance(x, ast.Raise) and isinstance(x.exc, ast.Call)
                and isinstance(x.exc.func, ast.Name) and x.exc.func.id == exception for x in ast.walk(node)):
                result.append(ast.unparse(node.test))
    return result


def handler_types(src: str) -> list[list[str]]:
    return [[ast.unparse(h.type) if h.type else "" for h in n.handlers]
            for n in ast.walk(parsed(src)) if isinstance(n, ast.Try)]


def contains_test_for_revalidation(src: str) -> bool:
    return 'fitness" / "reports' in src


def loaded_reports() -> list[tuple[str, dict]]:
    return [(p.name, json.loads(p.read_text(encoding="utf-8")))
            for p in sorted(REPORTS.glob("*.json"))]


def report_validation_failures(schema: dict) -> list[tuple[str, str]]:
    sys.path.insert(0, str(ROOT / "src"))
    from catpart.schema.validate import ValidationError, validate

    failures = []
    for name, report in loaded_reports():
        try:
            validate(report, schema)
        except ValidationError as exc:
            failures.append((name, str(exc)))
    return failures


def merge_outcome(base: str, tip: str, path: str) -> str:
    proc = subprocess.run(["git", "merge-tree", base, tip], cwd=ROOT,
                          capture_output=True, text=True)
    transcript = proc.stdout + proc.stderr
    if f"CONFLICT (add/add): Merge conflict in {path}" in transcript:
        return "CONFLICT (add/add)"
    return "CONFLICT (other)" if "CONFLICT" in transcript and path in transcript else "clean"


def actual_for(row: dict[str, str], reports: list[tuple[str, dict]]) -> object:
    key = row["check_id"]
    point = row["point"]
    scope = row["scope"]
    ordinal = key.split("-")[1]
    base, tip = PAIRS.get(scope, ("", ""))

    if point == "1":
        if ordinal == "1":
            return class_base_names(blob(tip, "src/catpart/header.py"), "NotACatiaContainerError")
        if ordinal == "2":
            handlers = handler_types(blob(tip, "src/catpart/fitness/runner.py"))
            return any("NotACatiaContainerError" in h and "Exception" in h
                       and h.index("NotACatiaContainerError") < h.index("Exception") for h in handlers)
        if ordinal == "3":
            return all(not ("NotACatiaContainerError" in h and "ValueError" in h
                            and h.index("ValueError") < h.index("NotACatiaContainerError"))
                       for h in handler_types(blob(tip, "src/catpart/fitness/runner.py")))
        if ordinal == "4":
            count = 0
            for path in ("src/catpart/patch.py", "src/catpart/describe/describe.py", "src/catpart/fitness/runner.py"):
                count += sum(1 for n in ast.walk(parsed(blob(tip, path))) if isinstance(n, ast.ExceptHandler)
                             and n.type is not None and ast.unparse(n.type) == "ValueError")
            return count > 0
        return "pytest.raises(ValueError" in blob(tip, "tests/test_dyn154_l1_crash_repro.py")

    if point == "2":
        source_paths = [p for p in git("ls-tree", "-r", "--name-only", tip, "src").splitlines() if p.endswith(".py")]
        call_locations = [(p, raised_calls(blob(tip, p), "NotACatiaContainerError")) for p in source_paths]
        call_locations = [(p, calls) for p, calls in call_locations if calls]
        if ordinal == "1":
            return sum(len(calls) for _, calls in call_locations)
        if ordinal == "2":
            return sorted(p for p, _ in call_locations)
        if ordinal == "3":
            return enclosing_if_tests(blob(tip, "src/catpart/header.py"), "parse_header", "NotACatiaContainerError")
        if ordinal == "4":
            return enclosing_if_tests(blob(tip, "src/catpart/cli.py"), "build_inspect_report", "NotACatiaContainerError")
        desc = blob(tip, "src/catpart/describe/describe.py")
        return "raise DescribeError(" in desc and "raise NotACatiaContainerError(" not in desc

    if point == "3":
        runner = blob(tip, "src/catpart/fitness/runner.py")
        if ordinal == "1":
            return "CLASSIFICATIONS includes CLASS_NOT_CATIA_CONTAINER" if "CLASS_NOT_CATIA_CONTAINER" in runner else "missing"
        if ordinal == "2":
            return "_COUNTERS = CLASSIFICATIONS" in runner
        if ordinal == "3":
            return "CLASS_NOT_CATIA_CONTAINER: counters[CLASS_NOT_CATIA_CONTAINER]" in runner
        if ordinal == "4":
            return "for name in _COUNTERS:\n            totals[name] += splits[split][name]" in runner
        if ordinal == "5":
            return "if file_path.is_file():\n                classification, error, output = classify_file(file_path)" in runner and "CLASS_UNAVAILABLE" in runner
        classify = runner.split("def _classify_file", 1)[1].split("\ndef ", 1)[0]
        return classify.index("report = build_inspect_report(file_path)") < classify.index("CLASS_SCHEMA_INVALID") and "CLASS_CLEAN" in classify

    if point == "4":
        if ordinal == "1":
            return len(reports)
        schema = json.loads(blob(tip, "src/catpart/schema/fitness-report-v0.json"))
        split_node = schema["properties"]["splits"]["additionalProperties"]
        totals_node = schema["properties"]["totals"]
        if ordinal == "2":
            return "not-catia-container" in split_node["properties"]
        if ordinal == "3":
            return "not-catia-container" in totals_node["properties"]
        if ordinal == "4":
            return "not-catia-container" in schema["properties"]["files"]["items"]["properties"]["classification"]["enum"]
        if ordinal == "5":
            return int("not-catia-container" in split_node["required"]) + int("not-catia-container" in totals_node["required"])
        if ordinal == "6":
            return len(report_validation_failures(schema))
        if ordinal == "7":
            return "Evolution is additive within a schema version" in schema["description"]
        return contains_test_for_revalidation(blob(tip, "tests/test_schema_v0.py"))

    if point == "5":
        crash_records = [(name, [f for f in report["files"] if f.get("classification") == "crash"])
                         for name, report in reports]
        implicated = [(name, files) for name, files in crash_records
                      if len(files) == 1 and "header needs 32 bytes" in (files[0].get("error") or "")]
        if ordinal == "1":
            return len(implicated)
        if ordinal == "2":
            return len({files[0]["sha256"] for _, files in implicated})
        if ordinal == "3":
            return {files[0]["sha256"] for _, files in implicated} == {"4097889236a2af26c293033feb964c4cf118c0224e0d063fec0a89e9d0569ef2"}
        if ordinal == "4":
            return [f"{name} (crash rows: {len(files)})" for name, files in crash_records if (name, files) not in implicated]
        if ordinal in {"5", "6", "7"}:
            rows = list(csv.DictReader(blob("HEAD", "docs/evidence/data/dyn-142-l1-fails.csv").splitlines()))
            crashes = [r for r in rows if r["classification"] == "crash"]
            if ordinal == "5":
                return len(rows)
            if ordinal == "6":
                return len(crashes)
            return (crashes[0]["sha256"], crashes[0]["size_bytes"], crashes[0]["magic"])
        if ordinal == "8":
            rows = list(csv.DictReader(blob("HEAD", "docs/evidence/data/dyn-154-l1-crash.csv").splitlines()))
            return (rows[0]["classification"], rows[0]["error"].startswith("ValueError:"))
        if ordinal == "9":
            return "44 of the 45" in blob(tip, "docs/evidence/2026-12-12-dyn-169-crash-label.md") or "44 of 45" in blob(tip, "docs/evidence/2026-12-12-dyn-169-crash-label.md")
        runner = blob(tip, "src/catpart/fitness/runner.py")
        return ('CLASS_CLEAN = "clean"' in runner and 'CLASS_NOT_CATIA_CONTAINER = "not-catia-container"' in runner
                and 'CLASS_CRASH = "crash"' in runner and '"rate": counters[CLASS_CLEAN] / len(rows)' in runner)

    if point == "6":
        if ordinal in {"1", "2", "3", "4"}:
            test_ref = tip if scope in {"original", "head"} else ""
            speed = blob(test_ref, "tests/test_fitness_speed.py")
            if ordinal == "1":
                return 'assert count == 0, "fast engine should share the new label' in speed
            if ordinal == "2":
                return "assert count == 1" in speed
            if ordinal == "3":
                return '"short-file.CATPart: classification:" in divergences[0]' in speed
            return 'port_classifications.pop("crash", None)' in speed
        if key == "P6-5-original":
            return merge_outcome(base, tip, "tests/test_dyn154_l1_crash_repro.py")
        if key == "P6-6-head":
            return merge_outcome(base, tip, "tests/test_dyn154_l1_crash_repro.py")
        if ordinal == "7":
            ref = base if scope == "original" else tip
            return "def test_dyn154_csv_matches_dyn142_row" in blob(ref, "tests/test_dyn154_l1_crash_repro.py")
        if ordinal == "8":
            port = blob(tip, "tests/test_port_fidelity.py")
            return 'row["row_id"].startswith("short-file|")' in port
        if ordinal == "9":
            fixtures = blob(tip, "tests/fixtures_gen.py")
            return "not-catia-container" in fixtures.split("short-file", 1)[1][:200]
        cli = blob(tip, "src/catpart/cli.py")
        doc = cli.split("def build_inspect_report", 1)[1].split('"""', 2)[1]
        return "NotACatiaContainerError" in doc

    raise ValueError(f"unrecognized source check {key}")


def main() -> int:
    spec_rows = list(csv.DictReader(SPEC.open(newline="", encoding="utf-8")))
    reports = loaded_reports()
    results: list[dict[str, str]] = []
    for source in spec_rows:
        actual = actual_for(source, reports)
        result = {field: source[field] for field in ("check_id", "point", "scope", "check", "expected", "evidence")}
        result["actual"] = str(actual)
        result["verdict"] = "MATCH" if result["expected"] == result["actual"] else "MISMATCH"
        results.append(result)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["check_id", "point", "scope", "check", "expected", "actual", "verdict", "evidence"], lineterminator="\n")
        writer.writeheader()
        writer.writerows(results)
    matches = sum(r["verdict"] == "MATCH" for r in results)
    mismatches = len(results) - matches
    print(f"{len(results)} checks, {matches} MATCH, {mismatches} MISMATCH -> {OUT}")
    for row in results:
        if row["verdict"] == "MISMATCH":
            print(f"MISMATCH {row['check_id']}: expected {row['expected']!r}, got {row['actual']!r}")
    return int(mismatches != 0 or len(results) != 76)


if __name__ == "__main__":
    raise SystemExit(main())
