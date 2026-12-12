#!/usr/bin/env python3
"""dyn-678: independent recount of dyn-662's recount of dyn-634's recount.

Every value on the ``observed`` side is derived here from loose primary
artifacts, never from a published aggregate:

- the committed ``crash`` row of ``docs/evidence/data/dyn-142-l1-fails.csv``;
- the 11-byte ``b"placeholder"`` stub;
- dyn-154's CSV, note and test as committed at ``f253aeb``, after asserting
  ``f253aeb^ == 9c4704f``;
- the HEAD source of this checkout;
- ``9c4704f`` executed from a ``git archive`` extraction (no checkout).

dyn-662's note and CSV are opened only at the end, as the object under
recount: its CSV is compared against dyn-634's byte for byte and its note
claims are checked against the source at its stated base (``a342e4f2``).

Usage:
    python3 scripts/triage/recount_dyn678_dyn662_from_primaries.py --build
    python3 scripts/triage/recount_dyn678_dyn662_from_primaries.py --check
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
OUT_CSV = ROOT / "docs" / "evidence" / "data" / "dyn-678-dyn662-recount-checks.csv"

STUB = b"placeholder"
V5_MAGIC = b"V5_CFV2"
DYN154_COMMIT = "f253aeb"
BASE_COMMIT = "9c4704f"
DYN154_CSV = "docs/evidence/data/dyn-154-l1-crash.csv"
DYN154_NOTE = "docs/evidence/2026-12-12-dyn-154-l1-crash.md"
DYN154_TEST = "tests/test_dyn154_l1_crash_repro.py"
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
FRAME_RE = r"src/[A-Za-z0-9_./-]+\.py:\d+"

# dyn-662's published recount: read-only object of this recount.
DYN662_REFS = (
    "origin/fleet/dyn-662-dyn634-recount",
    "fleet/dyn-662-dyn634-recount",
)
DYN662_NOTE = "docs/evidence/2026-12-13-dyn-662-dyn634-recount.md"
DYN662_CSV = "docs/evidence/data/dyn-662-dyn634-recount-checks.csv"
DYN662_SCRIPT = "scripts/triage/recount_dyn662_dyn634_from_primaries.py"
DYN662_NOTE_BASE = "a342e4f2"
DYN662_SUMMARY = "48 checks: 45 MATCH, 3 SUPERSEDED, 0 MISMATCH"
DYN662_CSV_SHA256 = "eefa1c9fd05336d6451d0f19f07741bd2897f61d5fc853c5de56512d4c55542a"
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


def require_text(ref: str, path: str) -> str:
    text = git_text(ref, path)
    if text is None:
        raise RuntimeError(f"{path} missing at {ref}")
    return text


def csv_rows_text(text: str) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(text)))


def csv_rows_file(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def flat(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, (list, tuple)):
        return "; ".join(str(item) for item in value)
    return str(value)


def line_of_text(text: str, needle: str, before: int | None = None) -> int:
    hits = [
        number
        for number, line in enumerate(text.splitlines(), 1)
        if needle in line and (before is None or number <= before)
    ]
    if not hits:
        raise LookupError(f"{needle!r} not found before {before}")
    return hits[-1] if before is not None else hits[0]


def line_of_file(path: Path, needle: str) -> int:
    return line_of_text(path.read_text(encoding="utf-8"), needle)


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
    with tempfile.TemporaryDirectory(prefix="dyn678-base-") as directory:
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
        runner_crash = line_of_file(source / "fitness" / "runner.py", "return CLASS_CRASH")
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
            "package_from_archive": True,
            "parse_type": data["parse"]["type"],
            "parse_message": data["parse"]["message"],
            "classification": data["classification"],
            "error": data["error"],
            "output": data["output"],
            "frames": [
                data["inspect"]["frame"],
                data["parse"]["frame"],
                f"src/catpart/fitness/runner.py:{runner_crash}",
            ],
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


def drift_commits() -> list[str]:
    result = git(
        "log", "-S", "NotACatiaContainerError", "--abbrev=7", "--format=%h", "--",
        "src/catpart/fitness/runner.py", check=True,
    )
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def make_rows(entries: list[tuple[str, str, object, object]]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for category, description, expected, observed in entries:
        left, right = flat(expected), flat(observed)
        if left == right:
            result = "MATCH"
        elif category == "drift":
            result = "SUPERSEDED"
        else:
            result = "MISMATCH"
        rows.append(
            {
                "check_id": f"C{len(rows) + 1:04d}",
                "category": category,
                "description": description,
                "expected": left,
                "observed": right,
                "result": result,
            }
        )
    return rows


def summarize(rows: list[dict[str, str]]) -> str:
    counts = {name: 0 for name in ("MATCH", "SUPERSEDED", "MISMATCH")}
    for row in rows:
        counts[row["result"]] += 1
    return (
        f"{len(rows)} checks: {counts['MATCH']} MATCH, "
        f"{counts['SUPERSEDED']} SUPERSEDED, {counts['MISMATCH']} MISMATCH"
    )


def derive() -> tuple[list[dict[str, str]], dict[str, object]]:
    source_rows = csv_rows_file(DYN142_CSV)

    published_rows = csv_rows_text(require_text(DYN154_COMMIT, DYN154_CSV))
    published = published_rows[0]
    published_note = require_text(DYN154_COMMIT, DYN154_NOTE)
    published_test = require_text(DYN154_COMMIT, DYN154_TEST)

    crash_rows = [row for row in source_rows if row["classification"] == "crash"]
    if len(crash_rows) != 1:
        raise RuntimeError(f"expected one dyn-142 crash row, got {len(crash_rows)}")
    crash = crash_rows[0]

    with tempfile.TemporaryDirectory(prefix="dyn678-head-") as directory:
        head = head_state(Path(directory))
    base = base_state()
    drifts = drift_commits()
    if len(drifts) != 1:
        raise RuntimeError(f"expected one drift commit, got {drifts}")
    drift = drifts[0]
    header_message = crash["error"].split(": ", 1)[1]

    header = (SRC / "catpart" / "header.py").read_text(encoding="utf-8")
    cli = (SRC / "catpart" / "cli.py").read_text(encoding="utf-8")
    runner = (SRC / "catpart" / "fitness" / "runner.py").read_text(encoding="utf-8")
    header_guard = line_of_text(header, "if len(head) < HEADER_SIZE:")
    header_raise = line_of_text(header, "raise NotACatiaContainerError")
    cli_guard = line_of_text(cli, "if file_size < HEADER_SIZE:")
    cli_raise = line_of_text(cli, "raise NotACatiaContainerError")
    runner_refusal = line_of_text(runner, "return CLASS_NOT_CATIA_CONTAINER")
    runner_crash = line_of_text(runner, "return CLASS_CRASH")
    runner_catch = line_of_text(runner, "except Exception", before=runner_crash)

    base_frames = [str(frame) for frame in base["frames"]]
    head_frames = [
        str(head["inspect_frame"]),
        str(head["parse_frame"]),
        f"src/catpart/fitness/runner.py:{runner_refusal}",
    ]
    published_frames = re.findall(FRAME_RE, published["raising_frames"])
    test_count = len(re.findall(r"^def test_", published_test, re.MULTILINE))
    note_test_count = int(re.search(r"\((\d+) tests", published_note).group(1))
    stub_sha = hashlib.sha256(STUB).hexdigest()

    entries: list[tuple[str, str, object, object]] = []

    # dyn-142 committed source rows
    entries.append(("source", "dyn-142 fail rows committed", 6, len(source_rows)))
    entries.append(
        ("source", "dyn-142 rows classified clean", 0,
         sum(row["classification"] == "clean" for row in source_rows)),
    )
    entries.append(
        ("source", "dyn-142 rows with the V5 magic", 0,
         sum(row["magic_ok"] == "yes" for row in source_rows)),
    )
    entries.append(
        ("source", "dyn-142 rows not marked honest-limit", 0,
         sum(row["disposition"] != "honest-limit" for row in source_rows)),
    )
    entries.append(("source", "dyn-142 crash rows", 1, len(crash_rows)))
    entries.append(("source", "dyn-154 published rows", len(published_rows), len(crash_rows)))
    entries.append(("source", "crash row path", published["path"], crash["path"]))

    # stub identity against the committed crash row
    entries.append(("identity", "stub sha256 vs source row", crash["sha256"], stub_sha))
    entries.append(("identity", "stub length vs source row", int(crash["size_bytes"]), len(STUB)))
    entries.append(
        ("identity", "stub prefix vs source row magic", crash["magic"],
         STUB[:8].decode("latin-1")),
    )
    entries.append(("identity", "source row magic_ok", "no", crash["magic_ok"]))
    entries.append(("identity", "stub carries the V5 magic", False, STUB[:8] == V5_MAGIC))
    entries.append(
        ("identity", "published repro_bytes sha256", crash["sha256"],
         hashlib.sha256(published["repro_bytes"].encode("latin-1")).hexdigest()),
    )

    # HEAD behaviour, derived from this checkout's source
    entries.append(("head", "parse_header refusal type", "NotACatiaContainerError", head["parse_type"]))
    entries.append(("head", "parse_header refusal is ValueError", True, head["parse_is_value_error"]))
    entries.append(
        ("head", "parse_header refusal message", header_message, head["parse_message"]),
    )
    entries.append(
        ("head", "parse_header raising frame", f"src/catpart/header.py:{header_raise}",
         head["parse_frame"]),
    )
    entries.append(("head", "parse_header raise follows guard", header_guard + 1, header_raise))
    entries.append(
        ("head", "inspect refusal type", "NotACatiaContainerError", head["inspect_type"]),
    )
    entries.append(
        ("head", "inspect refusal message", header_message, head["inspect_message"]),
    )
    entries.append(
        ("head", "inspect raising frame", f"src/catpart/cli.py:{cli_raise}", head["inspect_frame"]),
    )
    entries.append(("head", "inspect raise follows guard", cli_guard + 1, cli_raise))
    entries.append(("head", "runner classification", "not-catia-container", head["classification"]))
    entries.append(
        ("head", "runner error string",
         f"NotACatiaContainerError: {header_message}", head["error"]),
    )
    entries.append(("head", "runner inspect output", None, head["output"]))
    entries.append(
        ("head", "refusal branch precedes crash branch", True, runner_refusal < runner_crash),
    )
    entries.append(("head", "crash branch is inside the generic catch", True, runner_catch < runner_crash))

    # dyn-154's published CSV against its base commit
    entries.append(
        ("dyn-154", "f253aeb parent", git("rev-parse", BASE_COMMIT, check=True).stdout.strip(),
         git("rev-parse", f"{DYN154_COMMIT}^", check=True).stdout.strip()),
    )
    entries.append(("dyn-154", "published CSV row count", 1, len(published_rows)))
    entries.append(("dyn-154", "published CSV columns", DYN154_COLUMNS, list(published)))
    entries.append(("dyn-154", "published sha256", stub_sha, published["sha256"]))
    entries.append(("dyn-154", "published path", crash["path"], published["path"]))
    entries.append(("dyn-154", "published size_bytes", len(STUB), int(published["size_bytes"])))
    entries.append(
        ("dyn-154", "published magic_prefix", STUB[:8].decode("latin-1"), published["magic_prefix"]),
    )
    entries.append(
        ("dyn-154", "published repro_bytes decode to the stub", repr(STUB),
         repr(published["repro_bytes"].encode("latin-1"))),
    )
    entries.append(
        ("dyn-154", "published classification at its base", base["classification"],
         published["classification"]),
    )
    entries.append(
        ("dyn-154", "published error at its base",
         f"{base['parse_type']}: {base['parse_message']}", published["error"]),
    )
    entries.append(("dyn-154", "published raising frames at its base", base_frames, published_frames))
    entries.append(
        ("dyn-154", "published root_cause prefix", "non-catia-container",
         published["root_cause"].split(" (", 1)[0]),
    )
    entries.append(("dyn-154", "published disposition", "honest-limit", published["disposition"]))

    # dyn-154's committed note and test
    entries.append(("report", "note names the stub bytes", True, 'b"placeholder"' in published_note))
    entries.append(("report", "note cites the base commit", True, BASE_COMMIT in published_note))
    entries.append(("report", "note states the honest-limit verdict", True, "honest limit" in published_note))
    entries.append(
        ("report", "note points at the dyn-154 CSV", True, "dyn-154-l1-crash.csv" in published_note),
    )
    entries.append(("report", "note raising frames at its base", base_frames, frames_in_note(published_note)))
    entries.append(("report", "test functions vs note test count", test_count, note_test_count))

    # 9c4704f executed from the archive, against dyn-154's committed claim
    entries.append(("base", "probe imported the archive package", True, base["package_from_archive"]))
    entries.append(
        ("base", "parse_header refusal type",
         published["error"].split(":", 1)[0], base["parse_type"]),
    )
    entries.append(
        ("base", "parse_header refusal message",
         published["error"].split(":", 1)[1].strip(), base["parse_message"]),
    )
    entries.append(
        ("base", "runner classification", published["classification"], base["classification"]),
    )
    entries.append(("base", "runner error string", published["error"], base["error"]))
    entries.append(("base", "runner inspect output", None, base["output"]))

    # drift: dyn-154's committed state versus HEAD
    entries.append(
        ("drift", "classification: dyn-154 crash vs HEAD not-catia-container",
         published["classification"], head["classification"]),
    )
    entries.append(
        ("drift", "error type: dyn-154 ValueError vs HEAD NotACatiaContainerError",
         published["error"].split(":", 1)[0], head["parse_type"]),
    )
    entries.append(("drift", "raising frames: dyn-154 base vs HEAD", base_frames, head_frames))

    # provenance of the drift
    entries.append(("provenance", "commits introducing NotACatiaContainerError", 1, len(drifts)))
    entries.append(
        ("provenance", "drift commit is an ancestor of HEAD", True,
         git("merge-base", "--is-ancestor", drift, "HEAD").returncode == 0),
    )

    facts: dict[str, object] = {
        "base_frames": base_frames,
        "head_frames": head_frames,
        "drift_commit": drift,
        "stub_sha": stub_sha,
    }
    return make_rows(entries), facts


def note_lines_at(ref: str) -> dict[str, int]:
    header = require_text(ref, "src/catpart/header.py")
    cli = require_text(ref, "src/catpart/cli.py")
    runner = require_text(ref, "src/catpart/fitness/runner.py")
    crash = line_of_text(runner, "return CLASS_CRASH")
    return {
        "header guard": line_of_text(header, "if len(head) < HEADER_SIZE:"),
        "header raise": line_of_text(header, "raise NotACatiaContainerError"),
        "cli guard": line_of_text(cli, "if file_size < HEADER_SIZE:"),
        "cli raise": line_of_text(cli, "raise NotACatiaContainerError"),
        "runner refusal": line_of_text(runner, "return CLASS_NOT_CATIA_CONTAINER"),
        "runner crash": crash,
        "runner catch": line_of_text(runner, "except Exception", before=crash),
    }


def verify_dyn662(facts: dict[str, object]) -> bool:
    ok = True

    def claim(name: str, condition: bool, detail: object = "") -> None:
        nonlocal ok
        if condition:
            print(f"ok   dyn-662: {name}")
        else:
            ok = False
            print(f"FAIL dyn-662: {name} ({detail})")

    blob = first_available(DYN662_CSV, DYN662_REFS)
    if blob is None:
        claim("CSV available", False, DYN662_CSV)
        return ok
    ref, text = blob
    rows = csv_rows_text(text)

    claim("CSV sha256", hashlib.sha256(text.encode("utf-8")).hexdigest() == DYN662_CSV_SHA256,
          hashlib.sha256(text.encode("utf-8")).hexdigest())
    claim("CSV summary", summarize(rows) == DYN662_SUMMARY, summarize(rows))
    published_counts = {name: sum(row["result"] == name for row in rows)
                        for name in ("MATCH", "SUPERSEDED", "MISMATCH")}
    claim("three superseded rows", published_counts["SUPERSEDED"] == 3, published_counts)
    claim("no mismatch row", published_counts["MISMATCH"] == 0, published_counts)
    claim(
        "every MATCH row has equal cells",
        all(row["expected"] == row["observed"] for row in rows if row["result"] == "MATCH"),
    )
    claim(
        "every SUPERSEDED row is drift",
        all(row["category"] == "drift" for row in rows if row["result"] == "SUPERSEDED"),
    )
    dyn634 = require_text("HEAD", DYN634_CSV)
    claim("CSV byte-identical to dyn-634", text == dyn634)

    note = first_available(DYN662_NOTE, DYN662_REFS)
    if note is None:
        claim("note available", False, DYN662_NOTE)
        return ok
    flat_note = " ".join(note[1].split())
    lines = note_lines_at(DYN662_NOTE_BASE)
    claims = {
        "summary": DYN662_SUMMARY,
        "CSV sha256": DYN662_CSV_SHA256,
        "stub bytes": 'b"placeholder"',
        "base commit": BASE_COMMIT,
        "dyn-154 parent": f"{DYN154_COMMIT}^",
        "drift commit": str(facts["drift_commit"]),
        "own script": DYN662_SCRIPT,
        "own CSV": Path(DYN662_CSV).name,
        "dyn-634 script": DYN634_SCRIPT,
        "own base": DYN662_NOTE_BASE,
        "header guard line": f"línea {lines['header guard']}",
        "header raise frame": f"src/catpart/header.py:{lines['header raise']}",
        "cli guard line": f"guard en {lines['cli guard']}",
        "cli raise frame": f"src/catpart/cli.py:{lines['cli raise']}",
        "runner refusal line": f"la rama de la línea {lines['runner refusal']}",
        "runner crash line": f"queda en la {lines['runner crash']}",
        "runner catch line": f"catch en la {lines['runner catch']}",
    }
    for name, needle in claims.items():
        claim(f"note names the {name}", needle in flat_note, needle)
    return ok


def render_csv(rows: list[dict[str, str]]) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=CHECK_COLUMNS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--build", action="store_true", help="rewrite the committed checks CSV")
    mode.add_argument("--check", action="store_true", help="compare against the committed checks CSV")
    args = parser.parse_args()

    if git("rev-parse", f"{DYN154_COMMIT}^", check=True).stdout.strip() != git(
        "rev-parse", BASE_COMMIT, check=True
    ).stdout.strip():
        raise RuntimeError(f"{DYN154_COMMIT}^ is not {BASE_COMMIT}")

    rows, facts = derive()
    summary = summarize(rows)
    mismatches = sum(row["result"] == "MISMATCH" for row in rows)
    published_ok = verify_dyn662(facts)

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
