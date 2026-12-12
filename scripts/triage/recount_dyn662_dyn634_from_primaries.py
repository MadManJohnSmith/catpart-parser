#!/usr/bin/env python3
"""dyn-662: independent recount of dyn-634's recount of dyn-618.

Every value on the ``observed`` side is re-derived here from loose
primary artifacts, never from a published aggregate:

- the committed ``crash`` row of ``docs/evidence/data/dyn-142-l1-fails.csv``;
- the 11-byte ``b"placeholder"`` stub;
- dyn-154's CSV, note and test as committed at ``f253aeb``, with
  ``f253aeb^ == 9c4704f`` asserted first;
- the HEAD source of this checkout;
- ``9c4704f`` executed from a ``git archive`` extraction.

dyn-634's note and CSV are opened only at the end: its CSV is the
``expected`` side of the comparison and the byte-identity target, and
nothing it published feeds a derived value.

Usage:
    python3 scripts/triage/recount_dyn662_dyn634_from_primaries.py --build
    python3 scripts/triage/recount_dyn662_dyn634_from_primaries.py --check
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
OUT_CSV = ROOT / "docs" / "evidence" / "data" / "dyn-662-dyn634-recount-checks.csv"

DYN154_COMMIT = "f253aeb"
DYN154_CSV = "docs/evidence/data/dyn-154-l1-crash.csv"
DYN154_NOTE = "docs/evidence/2026-12-12-dyn-154-l1-crash.md"
DYN154_TEST = "tests/test_dyn154_l1_crash_repro.py"

BASE_COMMIT = "9c4704f"
STUB = b"placeholder"
HEADER_MESSAGE = "not a CATIA V5 container: header needs 32 bytes, got 11"
V5_MAGIC = "V5_CFV2"
FRAME_RE = r"src/[A-Za-z0-9_./-]+\.py:\d+"
DYN154_COLUMNS = [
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
CHECK_COLUMNS = ["check_id", "category", "description", "expected", "observed", "result"]

# dyn-634's published recount: read-only comparison target.
DYN634_REFS = (
    "origin/fleet/dyn-634-dyn618-recount",
    "fleet/dyn-634-dyn618-recount",
)
DYN634_NOTE = "docs/evidence/2026-12-13-dyn-634-dyn618-recount.md"
DYN634_CSV = "docs/evidence/data/dyn-634-dyn618-recount-checks.csv"
DYN634_SCRIPT = "scripts/triage/recount_dyn634_dyn618_from_primaries.py"

# Probe executed inside the 9c4704f archive with the same stub and seams.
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


def capture(call):
    try:
        call()
    except Exception as exc:
        entry = traceback.extract_tb(exc.__traceback__)[-1]
        path = Path(entry.filename).resolve()
        tail = path.parts[path.parts.index("src"):] if "src" in path.parts else path.parts[-2:]
        return {
            "type": type(exc).__name__,
            "message": str(exc),
            "frame": "/".join(tail) + f":{entry.lineno}",
        }
    return {"type": "ok", "message": "", "frame": ""}


stub = Path(tempfile.mkdtemp()) / "AssemblyTemplate.CATProduct"
stub.write_bytes(STUB)
classification, error, output = _classify_file(stub)
print(json.dumps({
    "package": str(Path(catpart.__file__).resolve().parents[1]),
    "parse": capture(lambda: parse_header(STUB)),
    "inspect": capture(lambda: build_inspect_report(stub)),
    "classification": classification,
    "error": error,
    "output": output,
}))
"""


def git(*args: str, check: bool = False) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args], cwd=ROOT, check=check, capture_output=True, text=True
    )


def git_text(ref: str, path: str) -> str | None:
    result = git("show", f"{ref}:{path}")
    return result.stdout if result.returncode == 0 else None


def csv_rows_file(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def csv_rows_text(text: str) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(text)))


def flat(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, (list, tuple)):
        return "; ".join(str(item) for item in value)
    return str(value)


def line_of(path: Path, needle: str) -> int:
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if needle in line:
            return number
    raise LookupError(f"{needle!r} not found in {path}")


def last_line_upto(path: Path, needle: str, limit: int) -> int:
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


def frame_of(exc: BaseException) -> str:
    entry = traceback.extract_tb(exc.__traceback__)[-1]
    return f"{repo_relative(entry.filename)}:{entry.lineno}"


def raised(call) -> BaseException:
    try:
        call()
    except Exception as exc:
        return exc
    raise RuntimeError("call unexpectedly succeeded")


def head_state(scratch: Path) -> dict[str, object]:
    from catpart.cli import build_inspect_report
    from catpart.fitness.runner import _classify_file
    from catpart.header import parse_header

    stub = scratch / "AssemblyTemplate.CATProduct"
    stub.write_bytes(STUB)

    parse_exc = raised(lambda: parse_header(STUB))
    inspect_exc = raised(lambda: build_inspect_report(stub))
    classification, error, output = _classify_file(stub)
    return {
        "parse_type": type(parse_exc).__name__,
        "parse_is_value_error": isinstance(parse_exc, ValueError),
        "parse_message": str(parse_exc),
        "parse_frame": frame_of(parse_exc),
        "inspect_type": type(inspect_exc).__name__,
        "inspect_message": str(inspect_exc),
        "inspect_frame": frame_of(inspect_exc),
        "classification": classification,
        "error": error,
        "output": output,
    }


def base_state() -> dict[str, object]:
    with tempfile.TemporaryDirectory(prefix="dyn662-base-") as directory:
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
        runner_frame = (
            f"src/catpart/fitness/runner.py:"
            f"{line_of(source / 'fitness' / 'runner.py', 'return CLASS_CRASH')}"
        )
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
            "frames": [data["inspect"]["frame"], data["parse"]["frame"], runner_frame],
        }


def frames_in_note(text: str) -> list[str]:
    section = text.split("Exact raising frames", 1)[1].split("\n## ", 1)[0]
    frames: list[str] = []
    for line in section.splitlines():
        if line.startswith("- "):
            frames.extend(re.findall(FRAME_RE, line))
    return frames


def first_available(path: str, refs: tuple[str, ...]) -> tuple[str, str] | None:
    for ref in refs:
        text = git_text(ref, path)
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


class Checks:
    def __init__(self) -> None:
        self.rows: list[dict[str, str]] = []

    def add(self, category: str, description: str, expected: object, observed: object) -> None:
        left, right = flat(expected), flat(observed)
        if left == right:
            result = "MATCH"
        elif category == "drift":
            result = "SUPERSEDED"
        else:
            result = "MISMATCH"
        self.rows.append(
            {
                "check_id": f"C{len(self.rows) + 1:04d}",
                "category": category,
                "description": description,
                "expected": left,
                "observed": right,
                "result": result,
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
    source_rows = csv_rows_file(DYN142_CSV)

    published_csv = git_text(DYN154_COMMIT, DYN154_CSV)
    published_note = git_text(DYN154_COMMIT, DYN154_NOTE)
    published_test = git_text(DYN154_COMMIT, DYN154_TEST)
    if published_csv is None or published_note is None or published_test is None:
        raise RuntimeError(f"dyn-154 artifacts missing at {DYN154_COMMIT}")
    published_rows = csv_rows_text(published_csv)
    published = published_rows[0]

    crash_rows = [row for row in source_rows if row["classification"] == "crash"]
    if len(crash_rows) != 1:
        raise RuntimeError(f"expected one dyn-142 crash row, got {len(crash_rows)}")
    crash = crash_rows[0]

    with tempfile.TemporaryDirectory(prefix="dyn662-head-") as directory:
        head = head_state(Path(directory))
    base = base_state()

    header_guard = line_of(SRC / "catpart" / "header.py", "if len(head) < HEADER_SIZE:")
    header_raise = line_of(SRC / "catpart" / "header.py", "raise NotACatiaContainerError")
    cli_guard = line_of(SRC / "catpart" / "cli.py", "if file_size < HEADER_SIZE:")
    cli_raise = line_of(SRC / "catpart" / "cli.py", "raise NotACatiaContainerError")
    runner_refusal = line_of(
        SRC / "catpart" / "fitness" / "runner.py", "return CLASS_NOT_CATIA_CONTAINER"
    )
    runner_crash = line_of(SRC / "catpart" / "fitness" / "runner.py", "return CLASS_CRASH")
    runner_catch = last_line_upto(
        SRC / "catpart" / "fitness" / "runner.py", "except Exception", runner_crash
    )

    base_frames = [str(frame) for frame in base["frames"]]
    published_frames = re.findall(FRAME_RE, published["raising_frames"])
    head_frames = [
        str(head["inspect_frame"]),
        str(head["parse_frame"]),
        f"src/catpart/fitness/runner.py:{runner_refusal}",
    ]
    test_count = len(re.findall(r"^def test_", published_test, re.MULTILINE))
    note_test_count = int(re.search(r"\((\d+) tests", published_note).group(1))

    checks = Checks()

    # dyn-142 committed source rows
    checks.add(
        "source", "every dyn-142 fail row is non-clean", len(source_rows),
        sum(row["classification"] != "clean" for row in source_rows),
    )
    checks.add(
        "source", "one dyn-142 crash row per dyn-154 published row",
        len(published_rows), len(crash_rows),
    )
    checks.add(
        "source", "no dyn-142 row carries the V5 magic", len(source_rows),
        sum(row["magic_ok"] == "no" for row in source_rows),
    )
    checks.add(
        "source", "every dyn-142 row is honest-limit", len(source_rows),
        sum(row["disposition"] == "honest-limit" for row in source_rows),
    )
    checks.add(
        "source", "the crash row has no V5 magic", 1,
        sum(row["classification"] == "crash" and row["magic_ok"] == "no" for row in source_rows),
    )
    checks.add("source", "crash row path equals the published path", published["path"], crash["path"])

    # stub identity against the committed source row
    checks.add(
        "identity", "stub sha256 equals the source row sha256", crash["sha256"],
        hashlib.sha256(STUB).hexdigest(),
    )
    checks.add(
        "identity", "stub length equals the source row size", int(crash["size_bytes"]), len(STUB),
    )
    checks.add(
        "identity", "stub prefix equals the source row magic", crash["magic"],
        STUB[:8].decode("latin-1"),
    )
    checks.add("identity", "source row magic_ok", "no", crash["magic_ok"])
    checks.add(
        "identity", "stub magic differs from the V5 magic", True,
        STUB[:8].rstrip(b"\x00").decode("latin-1") != V5_MAGIC,
    )
    checks.add(
        "identity", "sha256 of published repro_bytes equals the source row sha256",
        crash["sha256"], hashlib.sha256(published["repro_bytes"].encode("latin-1")).hexdigest(),
    )

    # HEAD behaviour
    checks.add("head", "parse_header refusal type", "NotACatiaContainerError", head["parse_type"])
    checks.add("head", "parse_header refusal is a ValueError", True, head["parse_is_value_error"])
    checks.add("head", "parse_header refusal message", HEADER_MESSAGE, head["parse_message"])
    checks.add(
        "head", "parse_header raising frame is its raise",
        f"src/catpart/header.py:{header_raise}", head["parse_frame"],
    )
    checks.add("head", "parse_header raise follows its length guard", header_guard + 1, header_raise)
    checks.add("head", "inspect refusal type", "NotACatiaContainerError", head["inspect_type"])
    checks.add("head", "inspect refusal message", HEADER_MESSAGE, head["inspect_message"])
    checks.add(
        "head", "inspect raising frame is its raise",
        f"src/catpart/cli.py:{cli_raise}", head["inspect_frame"],
    )
    checks.add("head", "inspect raise follows its length guard", cli_guard + 1, cli_raise)
    checks.add("head", "runner classification", "not-catia-container", head["classification"])
    checks.add(
        "head", "runner error string", f"NotACatiaContainerError: {HEADER_MESSAGE}", head["error"],
    )
    checks.add("head", "runner returns no inspect output", None, head["output"])
    checks.add(
        "head", "runner refusal branch precedes the crash branch", True,
        runner_refusal < runner_crash,
    )
    checks.add(
        "head", "runner crash branch sits in the generic catch", True,
        runner_catch < runner_crash,
    )

    # dyn-154's published CSV against its base commit
    checks.add("dyn-154", "published CSV row count", 1, len(published_rows))
    checks.add("dyn-154", "published CSV columns", DYN154_COLUMNS, list(published))
    checks.add(
        "dyn-154", "published sha256", hashlib.sha256(STUB).hexdigest(), published["sha256"],
    )
    checks.add("dyn-154", "published path", crash["path"], published["path"])
    checks.add("dyn-154", "published size_bytes", len(STUB), int(published["size_bytes"]))
    checks.add(
        "dyn-154", "published magic_prefix", STUB[:8].decode("latin-1"),
        published["magic_prefix"],
    )
    checks.add(
        "dyn-154", "published repro_bytes decode to the stub", repr(STUB),
        repr(published["repro_bytes"].encode("latin-1")),
    )
    checks.add(
        "dyn-154", "published classification at its base commit",
        base["classification"], published["classification"],
    )
    checks.add(
        "dyn-154", "published error at its base commit",
        f"{base['parse_type']}: {base['parse_message']}", published["error"],
    )
    checks.add(
        "dyn-154", "published raising frames at its base commit", base_frames, published_frames,
    )
    checks.add(
        "dyn-154", "published root_cause names a non-catia container", "non-catia-container",
        published["root_cause"].split(" (", 1)[0],
    )
    checks.add("dyn-154", "published disposition", "honest-limit", published["disposition"])

    # dyn-154's committed note
    checks.add("report", "evidence note exists at the dyn-154 commit", True, published_note is not None)
    checks.add("report", "note names the stub bytes", True, 'b"placeholder"' in published_note)
    checks.add("report", "note cites its base commit", True, BASE_COMMIT in published_note)
    checks.add("report", "note states the honest-limit verdict", True, "honest limit" in published_note)
    checks.add(
        "report", "note points at the dyn-154 CSV", True, "dyn-154-l1-crash.csv" in published_note,
    )
    checks.add(
        "report", "note raising frames at its base commit", base_frames, frames_in_note(published_note),
    )
    checks.add("report", "note test count", test_count, note_test_count)

    # dyn-154's base-commit claims against HEAD
    checks.add(
        "drift", "classification: dyn-154 crash vs HEAD not-catia-container",
        published["classification"], head["classification"],
    )
    checks.add(
        "drift", "error type: dyn-154 ValueError vs HEAD NotACatiaContainerError",
        published["error"].split(":", 1)[0], head["parse_type"],
    )
    checks.add("drift", "raising frames: dyn-154 base vs HEAD", base_frames, head_frames)

    return checks.rows


def render_csv(rows: list[dict[str, str]]) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=CHECK_COLUMNS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue()


def compare_with_dyn634(rows: list[dict[str, str]], summary: str) -> bool:
    blob = first_available(DYN634_CSV, DYN634_REFS)
    if blob is None:
        print("dyn-634 CSV not available: nothing to compare")
        return False
    ref, text = blob
    published = csv_rows_text(text)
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
        print(f"{ref}:{DYN634_CSV} differs from this recount")
        for check_id, field, mine, theirs in differences[:10]:
            print(f"  {check_id} {field}: {mine!r} != {theirs!r}")
    else:
        print(f"published dyn-634 CSV reproduced row by row ({len(rows)} rows, from {ref})")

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
        print(f"dyn-634 summary {published_summary!r} != this recount {summary!r}")
    else:
        print(f"dyn-634 aggregate reproduced: {published_summary}")

    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    identical = text == render_csv(rows)
    if not identical:
        ok = False
        print(f"CSV text differs from dyn-634 (sha256 {digest})")
    else:
        print(f"CSV byte-identical to dyn-634 (sha256 {digest})")

    note_blob = first_available(DYN634_NOTE, DYN634_REFS)
    if note_blob is None:
        print("dyn-634 note not available: note not checked")
        return False
    flat_note = " ".join(note_blob[1].split())
    note_claims = {
        "summary": published_summary,
        "base commit": "509b0e22",
        "dyn-154 parent": f"{DYN154_COMMIT}^",
        "drift commit": drift_commit(),
        "stub bytes": 'b"placeholder"',
        "own CSV": "dyn-634-dyn618-recount-checks.csv",
        "own script": DYN634_SCRIPT,
    }
    for name, needle in note_claims.items():
        if needle not in flat_note:
            ok = False
            print(f"dyn-634 note lacks the {name}: {needle!r}")
    return ok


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
    recount = Checks()
    recount.rows = rows
    summary = recount.summary()
    mismatches = sum(row["result"] == "MISMATCH" for row in rows)
    published_ok = compare_with_dyn634(rows, summary)

    if args.build:
        OUT_CSV.write_text(render_csv(rows), encoding="utf-8")
        print(summary)
        return 1 if mismatches or not published_ok else 0

    committed = csv_rows_file(OUT_CSV)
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
