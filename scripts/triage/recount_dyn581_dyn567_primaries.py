#!/usr/bin/env python3
"""dyn-581: independent recount of dyn-567's recount (dyn-567 -> dyn-521 -> dyn-508).

Each check is rebuilt from loose primary artifacts, not from any aggregate:
the committed ``crash`` row of ``dyn-142-l1-fails.csv``, the 11-byte
``b"placeholder"`` stub, dyn-154's note/CSV/test as committed at
``f253aeb``, the HEAD source of this checkout, and the base commit
``9c4704f`` (``f253aeb^``) run from a ``git archive`` extraction.
dyn-567's published note and CSV are read only afterwards, to compare
what it reported; they never feed the derivation.

Usage:
    python3 scripts/triage/recount_dyn581_dyn567_primaries.py --build
    python3 scripts/triage/recount_dyn581_dyn567_primaries.py --check
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

DYN142_CSV = ROOT / "docs" / "evidence" / "data" / "dyn-142-l1-fails.csv"
OUT_CSV = ROOT / "docs" / "evidence" / "data" / "dyn-581-dyn567-recount-checks.csv"

DYN154_COMMIT = "f253aeb"
DYN154_CSV = "docs/evidence/data/dyn-154-l1-crash.csv"
DYN154_NOTE = "docs/evidence/2026-12-12-dyn-154-l1-crash.md"
DYN154_TEST = "tests/test_dyn154_l1_crash_repro.py"

BASE_COMMIT = "9c4704f"
STUB = b"placeholder"
HEADER_MESSAGE = "not a CATIA V5 container: header needs 32 bytes, got 11"
V5_MAGIC = "V5_CFV2"
FRAME_RE = r"src/[A-Za-z0-9_./-]+\.py:\d+"
CSV_COLUMNS = [
    "sha256",
    "path",
    "classification",
    "error",
    "size_bytes",
    "magic_prefix",
    "repro_bytes",
    "root_cause",
    "disposition",
    "raising_frames",
]

# dyn-567's published recount of dyn-521 (read-only comparison target).
DYN567_REFS = (
    "origin/fleet/dyn-567-dyn521-recount",
    "fleet/dyn-567-dyn521-recount",
)
DYN567_NOTE = "docs/evidence/2026-12-13-dyn-567-dyn521-recount.md"
DYN567_CSV = "docs/evidence/data/dyn-567-dyn521-recount-checks.csv"
DYN567_SCRIPT = "scripts/triage/recount_dyn567_dyn521_primaries.py"
DYN521_REF = "origin/fleet/dyn-521-dyn508-recount"
DYN521_SCRIPT = "scripts/triage/recount_dyn521_dyn508_primaries.py"
DYN508_REF = "origin/fleet/dyn-508-dyn468-recount"
DYN508_SCRIPT = "scripts/triage/recount_dyn468_primaries.py"
DYN468_REF = "origin/fleet/dyn-468-dyn437-recount"
DYN437_REF = "origin/fleet/dyn-437-dyn394-recount"

# Executed inside the 9c4704f archive with the same stub and the same seams.
BASE_PROBE = r"""
import json
import tempfile
import traceback
from pathlib import Path

import catpart
from catpart.cli import build_inspect_report
from catpart.fitness.runner import _classify_file
from catpart.header import parse_header

STUB = b"placeholder"
stub = Path(tempfile.mkdtemp()) / "AssemblyTemplate.CATProduct"
stub.write_bytes(STUB)


def frame(exc):
    entry = traceback.extract_tb(exc.__traceback__)[-1]
    parts = Path(entry.filename).resolve().parts
    if "src" in parts:
        return f"{Path(*parts[parts.index('src'):]).as_posix()}:{entry.lineno}"
    return f"{Path(entry.filename).as_posix()}:{entry.lineno}"


def probe(call):
    try:
        call()
    except Exception as exc:
        return {"type": type(exc).__name__, "message": str(exc), "frame": frame(exc)}
    return {}


classification, error, output = _classify_file(stub)
print(json.dumps({
    "package": str(Path(catpart.__file__).resolve().parents[1]),
    "parse": probe(lambda: parse_header(STUB)),
    "inspect": probe(lambda: build_inspect_report(stub)),
    "classification": classification,
    "error": error,
    "output": output,
}))
"""


def git(*args: str, check: bool = False) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args], cwd=ROOT, check=check, capture_output=True, text=True
    )


def git_show(ref: str, path: str) -> str | None:
    result = git("show", f"{ref}:{path}")
    return result.stdout if result.returncode == 0 else None


def read_csv_file(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def read_csv_text(text: str) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(text)))


def render(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, (list, tuple)):
        return "; ".join(str(item) for item in value)
    return str(value)


def line_containing(path: Path, needle: str) -> int:
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if needle in line:
            return number
    raise LookupError(f"{needle!r} not found in {path}")


def previous_line_containing(path: Path, needle: str, limit: int) -> int:
    hits = [
        number
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if number <= limit and needle in line
    ]
    if not hits:
        raise LookupError(f"{needle!r} not found in {path} before line {limit}")
    return hits[-1]


def repo_relative(path: str | Path) -> str:
    resolved = Path(path).resolve()
    try:
        return resolved.relative_to(ROOT).as_posix()
    except ValueError:
        return resolved.as_posix()


def raised_frame(exc: BaseException) -> str:
    entry = traceback.extract_tb(exc.__traceback__)[-1]
    return f"{repo_relative(entry.filename)}:{entry.lineno}"


def must_raise(call) -> BaseException:
    try:
        call()
    except Exception as exc:
        return exc
    raise RuntimeError("call unexpectedly succeeded")


def head_facts(tmp: Path) -> dict[str, object]:
    from catpart.cli import build_inspect_report
    from catpart.fitness.runner import _classify_file
    from catpart.header import parse_header

    stub = tmp / "AssemblyTemplate.CATProduct"
    stub.write_bytes(STUB)

    parse_exc = must_raise(lambda: parse_header(STUB))
    inspect_exc = must_raise(lambda: build_inspect_report(stub))
    classification, error, output = _classify_file(stub)
    return {
        "parse_type": type(parse_exc).__name__,
        "parse_is_value_error": isinstance(parse_exc, ValueError),
        "parse_message": str(parse_exc),
        "parse_frame": raised_frame(parse_exc),
        "inspect_type": type(inspect_exc).__name__,
        "inspect_message": str(inspect_exc),
        "inspect_frame": raised_frame(inspect_exc),
        "classification": classification,
        "error": error,
        "output": output,
    }


def base_facts() -> dict[str, object]:
    with tempfile.TemporaryDirectory(prefix="dyn581-base-") as directory:
        workdir = Path(directory)
        archive = subprocess.run(
            ["git", "archive", BASE_COMMIT, "src/catpart"],
            cwd=ROOT,
            check=True,
            capture_output=True,
        )
        with tarfile.open(fileobj=io.BytesIO(archive.stdout)) as tar:
            tar.extractall(workdir, filter="data")
        source = workdir / "src" / "catpart"
        frames = [
            f"src/catpart/cli.py:{line_containing(source / 'cli.py', 'raise ValueError')}",
            f"src/catpart/header.py:{line_containing(source / 'header.py', 'raise ValueError')}",
            f"src/catpart/fitness/runner.py:"
            f"{line_containing(source / 'fitness' / 'runner.py', 'return CLASS_CRASH')}",
        ]
        completed = subprocess.run(
            [sys.executable, "-c", BASE_PROBE],
            cwd=workdir,
            env=dict(os.environ, PYTHONPATH=str(workdir / "src")),
            check=True,
            capture_output=True,
            text=True,
        )
        data = json.loads(completed.stdout)
        package = Path(str(data["package"])).resolve()
        if workdir.resolve() not in package.parents:
            raise RuntimeError(f"base probe imported {package}, not the {BASE_COMMIT} archive")
        return {
            "parse_type": data["parse"]["type"],
            "parse_message": data["parse"]["message"],
            "classification": data["classification"],
            "error": data["error"],
            "frames": frames,
        }


def note_raising_frames(text: str) -> list[str]:
    section = text.split("Exact raising frames", 1)[1].split("\n## ", 1)[0]
    frames: list[str] = []
    for line in section.splitlines():
        if line.startswith("- "):
            frames.extend(re.findall(FRAME_RE, line))
    return frames


def fetch_published(path: str, refs: tuple[str, ...]) -> tuple[str, str] | None:
    for ref in refs:
        text = git_show(ref, path)
        if text is not None:
            return ref, text
    return None


def drift_commit() -> str:
    result = git(
        "log", "-S", "NotACatiaContainerError", "--abbrev=7", "--format=%h", "--",
        "src/catpart/fitness/runner.py", check=True,
    )
    commits = [line.strip() for line in result.stdout.splitlines() if line.strip()]
    if len(commits) != 1:
        raise RuntimeError(f"expected one drift commit, got {commits}")
    return commits[0]


class Recount:
    def __init__(self) -> None:
        self.rows: list[dict[str, str]] = []

    def check(self, category: str, description: str, expected: object, observed: object) -> None:
        left, right = render(expected), render(observed)
        if left == right:
            verdict = "MATCH"
        elif category == "drift":
            verdict = "SUPERSEDED"
        else:
            verdict = "MISMATCH"
        self.rows.append(
            {
                "check_id": f"C{len(self.rows) + 1:04d}",
                "category": category,
                "description": description,
                "expected": left,
                "observed": right,
                "result": verdict,
            }
        )

    def tally(self) -> dict[str, int]:
        counts = {name: 0 for name in ("MATCH", "SUPERSEDED", "MISMATCH")}
        for row in self.rows:
            counts[row["result"]] += 1
        return counts

    def summary(self) -> str:
        counts = self.tally()
        return (
            f"{len(self.rows)} checks: {counts['MATCH']} MATCH, "
            f"{counts['SUPERSEDED']} SUPERSEDED, {counts['MISMATCH']} MISMATCH"
        )


def derive() -> list[dict[str, str]]:
    source_rows = read_csv_file(DYN142_CSV)

    published_csv = git_show(DYN154_COMMIT, DYN154_CSV)
    published_note = git_show(DYN154_COMMIT, DYN154_NOTE)
    published_test = git_show(DYN154_COMMIT, DYN154_TEST)
    if published_csv is None or published_note is None or published_test is None:
        raise RuntimeError(f"dyn-154 artifacts missing at {DYN154_COMMIT}")
    published_rows = read_csv_text(published_csv)
    published = published_rows[0]

    crash_rows = [row for row in source_rows if row["classification"] == "crash"]
    if len(crash_rows) != 1:
        raise RuntimeError(f"expected one dyn-142 crash row, got {len(crash_rows)}")
    crash = crash_rows[0]

    with tempfile.TemporaryDirectory(prefix="dyn581-head-") as directory:
        head = head_facts(Path(directory))
    base = base_facts()

    header_guard = line_containing(SRC / "catpart" / "header.py", "if len(head) < HEADER_SIZE:")
    header_raise = line_containing(
        SRC / "catpart" / "header.py", "raise NotACatiaContainerError"
    )
    cli_guard = line_containing(SRC / "catpart" / "cli.py", "if file_size < HEADER_SIZE:")
    cli_raise = line_containing(SRC / "catpart" / "cli.py", "raise NotACatiaContainerError")
    runner_refusal = line_containing(
        SRC / "catpart" / "fitness" / "runner.py", "return CLASS_NOT_CATIA_CONTAINER"
    )
    runner_crash = line_containing(
        SRC / "catpart" / "fitness" / "runner.py", "return CLASS_CRASH"
    )
    runner_catch = previous_line_containing(
        SRC / "catpart" / "fitness" / "runner.py", "except Exception", runner_crash
    )

    base_frames = list(base["frames"])
    published_frames = re.findall(FRAME_RE, published["raising_frames"])
    head_frames = [
        str(head["inspect_frame"]),
        str(head["parse_frame"]),
        f"src/catpart/fitness/runner.py:{runner_refusal}",
    ]
    test_count = len(re.findall(r"^def test_", published_test, re.MULTILINE))
    note_test_count = int(re.search(r"\((\d+) tests", published_note).group(1))

    checks = Recount()

    # source: dyn-142's committed rows against dyn-154's published row
    checks.check(
        "source", "every dyn-142 fail row is non-clean", len(source_rows),
        sum(row["classification"] != "clean" for row in source_rows),
    )
    checks.check(
        "source", "one dyn-142 crash row per dyn-154 published row",
        len(published_rows), len(crash_rows),
    )
    checks.check(
        "source", "no dyn-142 row carries the V5 magic", len(source_rows),
        sum(row["magic_ok"] == "no" for row in source_rows),
    )
    checks.check(
        "source", "every dyn-142 row is honest-limit", len(source_rows),
        sum(row["disposition"] == "honest-limit" for row in source_rows),
    )
    checks.check(
        "source", "the crash row has no V5 magic", 1,
        sum(row["classification"] == "crash" and row["magic_ok"] == "no" for row in source_rows),
    )
    checks.check("source", "crash row path equals the published path", published["path"], crash["path"])

    # identity: the stub bytes reproduce the committed source row
    checks.check(
        "identity", "stub sha256 equals the source row sha256", crash["sha256"],
        hashlib.sha256(STUB).hexdigest(),
    )
    checks.check(
        "identity", "stub length equals the source row size", int(crash["size_bytes"]), len(STUB),
    )
    checks.check(
        "identity", "stub prefix equals the source row magic", crash["magic"],
        STUB[:8].decode("latin-1"),
    )
    checks.check("identity", "source row magic_ok", "no", crash["magic_ok"])
    checks.check(
        "identity", "stub magic differs from the V5 magic", True,
        STUB[:8].rstrip(b"\x00").decode("latin-1") != V5_MAGIC,
    )
    checks.check(
        "identity", "sha256 of published repro_bytes equals the source row sha256",
        crash["sha256"], hashlib.sha256(published["repro_bytes"].encode("latin-1")).hexdigest(),
    )

    # head: executed behaviour of the stub in this checkout
    checks.check("head", "parse_header refusal type", "NotACatiaContainerError", head["parse_type"])
    checks.check("head", "parse_header refusal is a ValueError", True, head["parse_is_value_error"])
    checks.check("head", "parse_header refusal message", HEADER_MESSAGE, head["parse_message"])
    checks.check(
        "head", "parse_header raising frame is its raise",
        f"src/catpart/header.py:{header_raise}", head["parse_frame"],
    )
    checks.check("head", "parse_header raise follows its length guard", header_guard + 1, header_raise)
    checks.check("head", "inspect refusal type", "NotACatiaContainerError", head["inspect_type"])
    checks.check("head", "inspect refusal message", HEADER_MESSAGE, head["inspect_message"])
    checks.check(
        "head", "inspect raising frame is its raise",
        f"src/catpart/cli.py:{cli_raise}", head["inspect_frame"],
    )
    checks.check("head", "inspect raise follows its length guard", cli_guard + 1, cli_raise)
    checks.check("head", "runner classification", "not-catia-container", head["classification"])
    checks.check(
        "head", "runner error string", f"NotACatiaContainerError: {HEADER_MESSAGE}", head["error"],
    )
    checks.check("head", "runner returns no inspect output", None, head["output"])
    checks.check(
        "head", "runner refusal branch precedes the crash branch", True,
        runner_refusal < runner_crash,
    )
    checks.check(
        "head", "runner crash branch sits in the generic catch", True,
        runner_catch < runner_crash,
    )

    # dyn-154: its published CSV against the base commit it cites
    checks.check("dyn-154", "published CSV row count", 1, len(published_rows))
    checks.check("dyn-154", "published CSV columns", CSV_COLUMNS, list(published))
    checks.check(
        "dyn-154", "published sha256", hashlib.sha256(STUB).hexdigest(), published["sha256"],
    )
    checks.check("dyn-154", "published path", crash["path"], published["path"])
    checks.check("dyn-154", "published size_bytes", len(STUB), int(published["size_bytes"]))
    checks.check(
        "dyn-154", "published magic_prefix", STUB[:8].decode("latin-1"),
        published["magic_prefix"],
    )
    checks.check(
        "dyn-154", "published repro_bytes decode to the stub", repr(STUB),
        repr(published["repro_bytes"].encode("latin-1")),
    )
    checks.check(
        "dyn-154", "published classification at its base commit",
        base["classification"], published["classification"],
    )
    checks.check(
        "dyn-154", "published error at its base commit",
        f"{base['parse_type']}: {base['parse_message']}", published["error"],
    )
    checks.check(
        "dyn-154", "published raising frames at its base commit", base_frames, published_frames,
    )
    checks.check(
        "dyn-154", "published root_cause names a non-catia container", "non-catia-container",
        published["root_cause"].split(" (", 1)[0],
    )
    checks.check("dyn-154", "published disposition", "honest-limit", published["disposition"])

    # report: dyn-154's committed note
    checks.check("report", "evidence note exists at the dyn-154 commit", True, published_note is not None)
    checks.check("report", "note names the stub bytes", True, 'b"placeholder"' in published_note)
    checks.check("report", "note cites its base commit", True, BASE_COMMIT in published_note)
    checks.check("report", "note states the honest-limit verdict", True, "honest limit" in published_note)
    checks.check(
        "report", "note points at the dyn-154 CSV", True, "dyn-154-l1-crash.csv" in published_note,
    )
    checks.check(
        "report", "note raising frames at its base commit", base_frames, note_raising_frames(published_note),
    )
    checks.check("report", "note test count", test_count, note_test_count)

    # drift: dyn-154's base-commit claims against HEAD
    checks.check(
        "drift", "classification: dyn-154 crash vs HEAD not-catia-container",
        published["classification"], head["classification"],
    )
    checks.check(
        "drift", "error type: dyn-154 ValueError vs HEAD NotACatiaContainerError",
        published["error"].split(":", 1)[0], head["parse_type"],
    )
    checks.check("drift", "raising frames: dyn-154 base vs HEAD", base_frames, head_frames)

    return checks.rows


def compare_published(rows: list[dict[str, str]], summary: str) -> bool:
    blob = fetch_published(DYN567_CSV, DYN567_REFS)
    if blob is None:
        print("dyn-567 CSV not available: nothing to compare")
        return False
    ref, text = blob
    published = read_csv_text(text)
    ok = True
    fields = ("category", "expected", "observed", "result")
    differences = [
        (mine["check_id"], field, mine[field], theirs[field])
        for mine, theirs in zip(rows, published)
        for field in fields
        if mine[field] != theirs[field]
    ]
    if len(rows) != len(published):
        differences.append(("rows", "count", len(rows), len(published)))
    if differences:
        ok = False
        print(f"{ref}:{DYN567_CSV} differs from this recount")
        for check_id, field, mine, theirs in differences[:10]:
            print(f"  {check_id} {field}: {mine!r} != {theirs!r}")
    else:
        print(f"published dyn-567 CSV reproduced row by row ({len(rows)} rows, from {ref})")

    counts = {name: 0 for name in ("MATCH", "SUPERSEDED", "MISMATCH")}
    for row in published:
        counts[row["result"]] = counts.get(row["result"], 0) + 1
        if row["result"] == "MATCH" and row["expected"] != row["observed"]:
            ok = False
            print(f"{row['check_id']} is MATCH with different cells")
    published_summary = (
        f"{len(published)} checks: {counts['MATCH']} MATCH, "
        f"{counts['SUPERSEDED']} SUPERSEDED, {counts['MISMATCH']} MISMATCH"
    )
    if published_summary != summary:
        ok = False
        print(f"dyn-567 summary {published_summary!r} != this recount {summary!r}")
    else:
        print(f"dyn-567 aggregate reproduced: {published_summary}")

    note_blob = fetch_published(DYN567_NOTE, DYN567_REFS)
    if note_blob is None:
        print("dyn-567 note not available: note not checked")
        return False
    flat = " ".join(note_blob[1].split())
    note_claims = {
        "summary": published_summary,
        "base commit": "9d3951ca",
        "dyn-154 parent": f"{DYN154_COMMIT}^",
        "drift commit": drift_commit(),
        "stub bytes": 'b"placeholder"',
        "own CSV": "dyn-567-dyn521-recount-checks.csv",
        "own script": DYN567_SCRIPT,
        "dyn-521 ref": DYN521_REF,
        "dyn-521 script": DYN521_SCRIPT,
        "dyn-508 ref": DYN508_REF,
        "dyn-508 script": DYN508_SCRIPT,
        "dyn-468 ref": DYN468_REF,
        "dyn-437 ref": DYN437_REF,
    }
    for name, needle in note_claims.items():
        if needle not in flat:
            ok = False
            print(f"dyn-567 note lacks the {name}: {needle!r}")
    return ok


def write_csv(rows: list[dict[str, str]]) -> None:
    with OUT_CSV.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["check_id", "category", "description", "expected", "observed", "result"],
            lineterminator="\n",
        )
        writer.writeheader()
        writer.writerows(rows)


def rev_parse(revision: str) -> str:
    return git("rev-parse", revision, check=True).stdout.strip()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--build", action="store_true", help="rewrite the committed checks CSV")
    mode.add_argument("--check", action="store_true", help="compare against the committed checks CSV")
    args = parser.parse_args()

    if rev_parse(f"{DYN154_COMMIT}^") != rev_parse(BASE_COMMIT):
        raise RuntimeError(f"{DYN154_COMMIT}^ is not {BASE_COMMIT}")

    rows = derive()
    recount = Recount()
    recount.rows = rows
    summary = recount.summary()
    mismatches = sum(row["result"] == "MISMATCH" for row in rows)
    published_ok = compare_published(rows, summary)

    if args.build:
        write_csv(rows)
        print(summary)
        return 1 if mismatches or not published_ok else 0

    committed = read_csv_file(OUT_CSV)
    if committed != rows:
        print(f"{OUT_CSV} does not match the recount")
        for left, right in zip(committed, rows):
            if left != right:
                print(f"  first difference: {left} != {right}")
                break
        if len(committed) != len(rows):
            print(f"  row count: {len(committed)} != {len(rows)}")
        return 1
    print(summary)
    return 1 if mismatches or not published_ok else 0


if __name__ == "__main__":
    raise SystemExit(main())
