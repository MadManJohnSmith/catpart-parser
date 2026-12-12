#!/usr/bin/env python3
"""Independent recount of dyn-154 from the committed dyn-142 CSV and source.

dyn-154 pinned the sole dyn-142 L1 crash: an 11-byte ``b"placeholder"``
stub for ``templates/AssemblyTemplate.CATProduct``, classified ``crash``
and dispositioned ``honest-limit``. This script takes no dyn-154
aggregate as an input to its derivation: it locates the crash row in the
committed dyn-142 per-file CSV, rebuilds the stub identity (sha256, size,
magic) from the bytes, exercises the documented refusal at HEAD, and
derives every raising frame from source -- both at HEAD and at the
``9c4704f`` commit dyn-154 cites. Only then does it compare, read-only,
against dyn-154's published CSV row and report. No dyn-142 or dyn-154
artifact is edited; no corpus payload, STEP file, runtime JSONL or
held-out v2 data is read. The only write is
``docs/evidence/data/dyn-284-dyn154-recount-checks.csv``.

Rows whose dyn-154 value was later superseded at HEAD by another ticket
are recorded with result ``SUPERSEDED`` (expected: dyn-154's published
value, observed: HEAD's value); every other row is ``MATCH`` or
``MISMATCH``.
"""

from __future__ import annotations

import argparse
import ast
import csv
import hashlib
import io
import re
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs/evidence/data"
DYN142_CSV = DATA / "dyn-142-l1-fails.csv"
DYN154_CSV = DATA / "dyn-154-l1-crash.csv"
DYN154_REPORT = ROOT / "docs/evidence/2026-12-12-dyn-154-l1-crash.md"
DYN154_TEST = ROOT / "tests/test_dyn154_l1_crash_repro.py"
OUT = DATA / "dyn-284-dyn154-recount-checks.csv"
FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]
STUB = b"placeholder"
CITED_COMMIT = "9c4704f"
EXPECTED_MESSAGE = "not a CATIA V5 container: header needs 32 bytes, got 11"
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
# Pins derived by reading HEAD source (see the ``*_line`` helpers).
HEAD_FRAMES = {
    "header": "src/catpart/header.py:75",
    "cli": "src/catpart/cli.py:77",
    "runner_not_container": "src/catpart/fitness/runner.py:263",
    "runner_crash": "src/catpart/fitness/runner.py:265",
}

sys.path.insert(0, str(ROOT / "src"))
from catpart.cli import build_inspect_report  # noqa: E402
from catpart.fitness.runner import (  # noqa: E402
    CLASS_CRASH,
    CLASS_NOT_CATIA_CONTAINER,
    _classify_file,
)
from catpart.header import parse_header  # noqa: E402

checks: list[dict[str, str]] = []


def check(
    category: str,
    description: str,
    expected: object,
    observed: object,
    superseded: bool = False,
) -> None:
    expected_text = "" if expected is None else str(expected)
    observed_text = "" if observed is None else str(observed)
    if superseded:
        result = "SUPERSEDED"
    else:
        result = "MATCH" if expected_text == observed_text else "MISMATCH"
    checks.append(
        {
            "check_id": f"C{len(checks) + 1:04d}",
            "category": category,
            "description": description,
            "expected": expected_text,
            "observed": observed_text,
            "result": result,
        }
    )


def parse_csv(text: str) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(text)))


def git_text(ref: str, rel: str) -> str | None:
    proc = subprocess.run(
        ["git", "show", f"{ref}:{rel}"], cwd=ROOT, capture_output=True, text=True
    )
    return proc.stdout if proc.returncode == 0 else None


def source_line(ref: str | None, rel: str, needle: str, occurrence: int = 0) -> str:
    if ref is None:
        text = (ROOT / rel).read_text(encoding="utf-8")
    else:
        text = git_text(ref, rel) or ""
    hits = [n for n, line in enumerate(text.splitlines(), 1) if needle in line]
    if len(hits) <= occurrence:
        return f"{rel}:missing"
    return f"{rel}:{hits[occurrence]}"


def raising_frame(exc: BaseException) -> str:
    last = traceback.extract_tb(exc.__traceback__)[-1]
    path = Path(last.filename).resolve()
    try:
        rel = path.relative_to(ROOT)
    except ValueError:
        rel = path
    return f"{rel}:{last.lineno}"


def capture(fn) -> BaseException | None:
    try:
        fn()
    except BaseException as exc:  # noqa: BLE001 - record whatever the seam raises
        return exc
    return None


def refusal_type_at(ref: str) -> str:
    header = git_text(ref, "src/catpart/header.py") or ""
    return "NotACatiaContainerError" if "raise NotACatiaContainerError(" in header else "ValueError"


def classification_at(ref: str) -> str:
    runner = git_text(ref, "src/catpart/fitness/runner.py") or ""
    if "except NotACatiaContainerError" in runner:
        return CLASS_NOT_CATIA_CONTAINER
    if "except Exception" in runner:
        return CLASS_CRASH
    return "unknown"


def frames_in(text: str) -> str:
    found = re.findall(r"(src/[A-Za-z0-9_./-]+\.py):(\d+)", text)
    return "; ".join(f"{path}:{line}" for path, line in found)


def first_paragraph(text: str, heading: str) -> str:
    start = text.find(heading)
    if start < 0:
        return ""
    start = text.find("\n\n", start)
    if start < 0:
        return ""
    rest = text[start:].lstrip("\n")
    end = rest.find("\n\n")
    return rest if end < 0 else rest[:end]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--build", action="store_true", help="write the checks CSV")
    mode.add_argument("--check", action="store_true", help="compare against the checks CSV")
    args = parser.parse_args()

    dyn142 = parse_csv(DYN142_CSV.read_text(encoding="utf-8"))
    crash_rows = [row for row in dyn142 if row["classification"] == "crash"]
    source_row = crash_rows[0]

    # --- dyn-142 source population and stub identity -------------------------
    check("source", "dyn-142 non-clean rows", 6, len(dyn142))
    check("source", "dyn-142 crash rows", 1, len(crash_rows))
    check("source", "dyn-142 rows with magic_ok=no", 6, sum(r["magic_ok"] == "no" for r in dyn142))
    check(
        "source",
        "dyn-142 rows dispositioned honest-limit",
        6,
        sum(r["disposition"] == "honest-limit" for r in dyn142),
    )
    stub_sha = hashlib.sha256(STUB).hexdigest()
    check("identity", "sha256 of b'placeholder' equals the source row", source_row["sha256"], stub_sha)
    check("identity", "source row size_bytes", 11, len(STUB))
    check("identity", "source row size_bytes field", source_row["size_bytes"], len(STUB))
    check("identity", "source row magic", source_row["magic"], STUB[:8].decode("latin-1"))
    check("identity", "source row path", "templates/AssemblyTemplate.CATProduct", source_row["path"])
    check("identity", "source row magic_ok", "no", source_row["magic_ok"])
    check(
        "identity",
        "stub magic is not V5_CFV2 (magic-v5-cfv2 honest denominator)",
        "not-V5_CFV2",
        "not-V5_CFV2" if STUB[:8] != b"V5_CFV2" else "V5_CFV2",
    )

    # --- documented refusal at HEAD -----------------------------------------
    header_exc = capture(lambda: parse_header(STUB))
    check("head", "parse_header refusal type", "NotACatiaContainerError", type(header_exc).__name__)
    check("head", "parse_header refusal is a ValueError", True, isinstance(header_exc, ValueError))
    check("head", "parse_header refusal message", EXPECTED_MESSAGE, str(header_exc))
    check("head", "parse_header raising frame", HEAD_FRAMES["header"], raising_frame(header_exc))
    check(
        "head",
        "parse_header source frame",
        HEAD_FRAMES["header"],
        source_line(None, "src/catpart/header.py", "raise NotACatiaContainerError("),
    )

    with tempfile.TemporaryDirectory(
        dir="/tmp/opencode" if Path("/tmp/opencode").is_dir() else None
    ) as tmp:
        path = Path(tmp) / "AssemblyTemplate.CATProduct"
        path.write_bytes(STUB)
        inspect_exc = capture(lambda: build_inspect_report(path))
        classification, error, output = _classify_file(path)

    check("head", "inspect refusal type", "NotACatiaContainerError", type(inspect_exc).__name__)
    check("head", "inspect refusal message", EXPECTED_MESSAGE, str(inspect_exc))
    check("head", "inspect raising frame", HEAD_FRAMES["cli"], raising_frame(inspect_exc))
    check(
        "head",
        "inspect source frame",
        HEAD_FRAMES["cli"],
        source_line(None, "src/catpart/cli.py", "raise NotACatiaContainerError("),
    )
    check("head", "runner classification", CLASS_NOT_CATIA_CONTAINER, classification)
    check(
        "head",
        "runner error string",
        f"NotACatiaContainerError: {EXPECTED_MESSAGE}",
        error,
    )
    check("head", "runner inspect output", None, output)
    check(
        "head",
        "runner non-container branch",
        HEAD_FRAMES["runner_not_container"],
        source_line(None, "src/catpart/fitness/runner.py", "return CLASS_NOT_CATIA_CONTAINER"),
    )
    check(
        "head",
        "runner crash branch",
        HEAD_FRAMES["runner_crash"],
        source_line(None, "src/catpart/fitness/runner.py", "return CLASS_CRASH"),
    )

    # --- dyn-154 CSV, compared read-only at the commit it cites -------------
    dyn154_rows = parse_csv(DYN154_CSV.read_text(encoding="utf-8"))
    check("dyn-154", "published CSV rows", 1, len(dyn154_rows))
    row = dyn154_rows[0]
    check("dyn-154", "published CSV columns", ",".join(DYN154_COLUMNS), ",".join(row.keys()))
    check("dyn-154", "published sha256", stub_sha, row["sha256"])
    check("dyn-154", "published sha256 equals dyn-142 crash row", source_row["sha256"], row["sha256"])
    check("dyn-154", "published path", source_row["path"], row["path"])
    check("dyn-154", "published size_bytes", len(STUB), row["size_bytes"])
    check("dyn-154", "published magic_prefix", STUB[:8].decode("latin-1"), row["magic_prefix"])
    check("dyn-154", "published repro_bytes decode to the stub", STUB, row["repro_bytes"].encode("ascii"))
    check("dyn-154", "published classification at its base commit", classification_at(CITED_COMMIT), row["classification"])
    check(
        "dyn-154",
        "published error type at its base commit",
        f"{refusal_type_at(CITED_COMMIT)}: {EXPECTED_MESSAGE}",
        row["error"],
    )
    cited_frames = frames_in(row["raising_frames"])
    check(
        "dyn-154",
        "published raising frames at its base commit",
        "; ".join(
            [
                source_line(CITED_COMMIT, "src/catpart/cli.py", "raise ValueError("),
                source_line(CITED_COMMIT, "src/catpart/header.py", "raise ValueError("),
                source_line(CITED_COMMIT, "src/catpart/fitness/runner.py", "return CLASS_CRASH"),
            ]
        ),
        cited_frames,
    )
    check(
        "dyn-154",
        "published root_cause is non-catia-container",
        "non-catia-container",
        row["root_cause"].split(" (")[0],
    )
    check("dyn-154", "published disposition", "honest-limit", row["disposition"])

    # --- dyn-154 report, read-only ------------------------------------------
    report = DYN154_REPORT.read_text(encoding="utf-8")
    check("report", "evidence note exists", True, DYN154_REPORT.is_file())
    check("report", "note names the stub bytes", True, 'b"placeholder"' in report)
    check("report", "note cites its base commit", True, CITED_COMMIT in report)
    check("report", "note states the honest-limit verdict", True, "honest limit" in report)
    check("report", "note points at the dyn-154 CSV", True, "docs/evidence/data/dyn-154-l1-crash.csv" in report)
    check(
        "report",
        "note raising frames at its base commit",
        cited_frames,
        frames_in(first_paragraph(report, "Exact raising frames")),
    )
    test_tree = ast.parse(DYN154_TEST.read_text(encoding="utf-8"))
    test_count = sum(
        isinstance(node, ast.FunctionDef) and node.name.startswith("test_")
        for node in test_tree.body
    )
    claimed_tests = re.search(r"\((\d+) tests?", report)
    check("report", "note test count", claimed_tests.group(1) if claimed_tests else "missing", test_count)

    # --- drift at HEAD (superseded by another ticket, not a recount failure) -
    check(
        "drift",
        "CSV classification: dyn-154 crash vs HEAD not-catia-container",
        row["classification"],
        classification,
        superseded=row["classification"] != classification,
    )
    check(
        "drift",
        "CSV error type: dyn-154 ValueError vs HEAD NotACatiaContainerError",
        row["error"].split(":")[0],
        error.split(":")[0],
        superseded=row["error"].split(":")[0] != error.split(":")[0],
    )
    head_frames = "; ".join(
        [
            HEAD_FRAMES["cli"],
            HEAD_FRAMES["header"],
            HEAD_FRAMES["runner_not_container"],
        ]
    )
    check(
        "drift",
        "raising frames: dyn-154 base vs HEAD",
        cited_frames,
        head_frames,
        superseded=cited_frames != head_frames,
    )

    if args.check:
        if not OUT.exists():
            print(f"missing checks CSV: {OUT}", file=sys.stderr)
            return 1
        if parse_csv(OUT.read_text(encoding="utf-8")) != checks:
            print(f"checks differ from {OUT}; run with --build to refresh", file=sys.stderr)
            return 1
    else:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        with OUT.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(checks)

    failures = [r for r in checks if r["result"] == "MISMATCH"]
    superseded = [r for r in checks if r["result"] == "SUPERSEDED"]
    matches = sum(r["result"] == "MATCH" for r in checks)
    print(
        f"dyn-154 recount: {len(checks)} checks, {matches} MATCH, "
        f"{len(superseded)} SUPERSEDED, {len(failures)} MISMATCH"
    )
    for r in checks:
        if r["result"] != "MATCH":
            print(f"{r['check_id']} [{r['result']}] {r['description']}: "
                  f"expected {r['expected']}, observed {r['observed']}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
