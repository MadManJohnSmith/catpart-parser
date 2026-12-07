#!/usr/bin/env python3
"""Build the dyn-28 before/after re-check (selection + CSV).

The diagnosis (``diag_no_closed_shell.py``) measures which parts the
closure pipeline can close *topologically*.  This script selects the
re-run subset:

* every diagnosed part with ``closable=1`` (the expected gains);
* a deterministic ``--negatives`` sample of honest negatives (sheet
  bodies / non-planar open shells), so the re-run also shows that they
  still refuse;
* 60 previously exact parts (30 ``dev`` + 30 TR-1700) as the mandated
  regression sample.

It writes the absolute-path manifest the corpus runner consumes, then
joins the ``--before`` (closure off) and ``--after`` (closure on) runs
into ``docs/evidence/data/no-closed-shell-before-after.csv``.

Usage::

    python scripts/triage/build_shell_closure_recheck.py --select
    # run exact_step_corpus_run twice with --emitter ...
    python scripts/triage/build_shell_closure_recheck.py --build \
        --before-jsonl .../before.jsonl --after-jsonl .../after.jsonl
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Iterable

_REPO_ROOT = Path(__file__).resolve().parents[2]
_CORPUS_ROOT = Path("/home/alan/dev/catpart-corpus")
_TR_SNAPSHOT = (
    Path.home()
    / ".local/state/catpart-parser/w9-sub/"
    "submarine-ssk-tr-1700-s42-ara-san-juan-1.snapshot.20/"
    "Submarine-Tr-1700-S42-Catia"
)
_DIAG = _REPO_ROOT / "docs/evidence/data/no-closed-shell-diag.csv"
_WAVE4 = _REPO_ROOT / "docs/evidence/data/exact-step-wave4-dev-parts.csv"
_RUNTIME = (
    Path.home() / ".local/state/catpart-parser/coding-plan/runs/dyn-28"
)
_MANIFEST = _RUNTIME / "recheck-manifest.csv"
_SELECTION = _RUNTIME / "recheck-selection.csv"
_OUT = _REPO_ROOT / "docs/evidence/data/no-closed-shell-before-after.csv"

SELECTION_COLUMNS = (
    "source",
    "part_id",
    "rel_path",
    "cohort",
    "previously_exact",
    "local_path",
)
BEFORE_AFTER_COLUMNS = (
    "source",
    "part_id",
    "rel_path",
    "cohort",
    "previously_exact",
    "before_status",
    "before_refusal",
    "after_status",
    "after_refusal",
    "changed",
    "gained",
    "regressed",
)


def _dyn26_path() -> Path:
    return Path.home() / (
        ".local/state/catpart-parser/coding-plan/runs/dyn-26/parts.jsonl"
    )


def _resolve(rel_path: str) -> Path:
    if rel_path.startswith("tr1700/"):
        return _TR_SNAPSHOT / rel_path.split("/", 1)[1]
    return _CORPUS_ROOT / rel_path


def _read_diag(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _exact_parts() -> list[dict[str, str]]:
    """30 dev + 30 TR-1700 previously exact parts, deterministic order."""
    output: list[dict[str, str]] = []
    with _WAVE4.open(newline="", encoding="utf-8") as handle:
        dev = sorted(
            (
                row
                for row in csv.DictReader(handle)
                if row.get("status") == "exact_ok"
            ),
            key=lambda row: row["sha256"],
        )[:30]
    for row in dev:
        rel = row["local_path"]
        output.append(
            {
                "source": "dev",
                "part_id": row["sha256"],
                "rel_path": rel,
                "cohort": "previously-exact",
                "previously_exact": "1",
                "local_path": str(_CORPUS_ROOT / rel),
            }
        )
    dyn26 = _dyn26_path()
    if dyn26.is_file():
        exported = sorted(
            (
                json.loads(line)
                for line in dyn26.open(encoding="utf-8")
                if line.strip()
            ),
            key=lambda row: row["stem"],
        )
        exported = [row for row in exported if row.get("status") == "exported"][:30]
        for row in exported:
            stem = row["stem"]
            path = _TR_SNAPSHOT / f"{stem}.CATPart"
            if not path.is_file():
                continue
            output.append(
                {
                    "source": "tr1700",
                    "part_id": _file_sha(path),
                    "rel_path": f"tr1700/{stem}.CATPart",
                    "cohort": "previously-exact",
                    "previously_exact": "1",
                    "local_path": str(path),
                }
            )
    return output


def _file_sha(path: Path) -> str:
    import hashlib

    return hashlib.sha256(path.read_bytes()).hexdigest()


def select(
    diag_csv: Path = _DIAG,
    *,
    negatives: int = 10,
) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    seen: set[str] = set()
    for row in _exact_parts():
        if row["part_id"] in seen:
            continue
        seen.add(row["part_id"])
        rows.append(row)
    diagnosed = _read_diag(diag_csv)
    closable = [row for row in diagnosed if row.get("closable") == "1"]
    for row in closable:
        if row["part_id"] in seen:
            continue
        seen.add(row["part_id"])
        rows.append(
            {
                "source": row["source"],
                "part_id": row["part_id"],
                "rel_path": row["rel_path"],
                "cohort": row["root_cause_class"],
                "previously_exact": "0",
                "local_path": str(_resolve(row["rel_path"])),
            }
        )
    negatives_rows = [
        row
        for row in diagnosed
        if row.get("closable") != "1"
        and row.get("root_cause_class") in {"sheet-body-not-solid", "open-nonplanar"}
    ]
    dev_negatives = [row for row in negatives_rows if row["source"] == "dev"][: negatives // 2]
    tr_negatives = [row for row in negatives_rows if row["source"] == "tr1700"][: negatives - len(dev_negatives)]
    for row in dev_negatives + tr_negatives:
        if row["part_id"] in seen:
            continue
        seen.add(row["part_id"])
        rows.append(
            {
                "source": row["source"],
                "part_id": row["part_id"],
                "rel_path": row["rel_path"],
                "cohort": row["root_cause_class"],
                "previously_exact": "0",
                "local_path": str(_resolve(row["rel_path"])),
            }
        )
    rows.sort(key=lambda row: (row["source"], row["rel_path"]))
    return rows


def write_selection(rows: list[dict[str, str]]) -> None:
    _RUNTIME.mkdir(parents=True, exist_ok=True)
    with _SELECTION.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(SELECTION_COLUMNS)
        for row in rows:
            writer.writerow([row[column] for column in SELECTION_COLUMNS])
    with _MANIFEST.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(("sha256", "kind", "split", "local_path"))
        for row in rows:
            writer.writerow((row["part_id"], "part", "dev", row["local_path"]))


def _read_runner(jsonl: Path) -> dict[str, dict]:
    output: dict[str, dict] = {}
    with jsonl.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            output[str(row["part_id"])] = row
    return output


def build(before_jsonl: Path, after_jsonl: Path) -> None:
    selection = list(csv.DictReader(_SELECTION.open(encoding="utf-8")))
    before = _read_runner(before_jsonl)
    after = _read_runner(after_jsonl)
    with _OUT.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(BEFORE_AFTER_COLUMNS)
        for row in selection:
            part_id = row["part_id"]
            old = before.get(part_id, {})
            new = after.get(part_id, {})
            old_status = str(old.get("status", "missing"))
            new_status = str(new.get("status", "missing"))
            old_refusal = str(old.get("refusal") or "")
            new_refusal = str(new.get("refusal") or "")
            writer.writerow(
                [
                    row["source"],
                    part_id,
                    row["rel_path"],
                    row["cohort"],
                    row["previously_exact"],
                    old_status,
                    old_refusal,
                    new_status,
                    new_refusal,
                    int(old_status != new_status),
                    int(old_status != "exact_ok" and new_status == "exact_ok"),
                    int(old_status == "exact_ok" and new_status != "exact_ok"),
                ]
            )
    rows = list(csv.DictReader(_OUT.open(encoding="utf-8")))
    counts = Counter(row["after_status"] for row in rows)
    before_counts = Counter(row["before_status"] for row in rows)
    print(f"rows: {len(rows)}")
    print(f"before: {dict(sorted(before_counts.items()))}")
    print(f"after:  {dict(sorted(counts.items()))}")
    print(f"gained: {sum(int(row['gained']) for row in rows)}")
    print(f"regressed: {sum(int(row['regressed']) for row in rows)}")


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--select", action="store_true")
    parser.add_argument("--build", action="store_true")
    parser.add_argument("--diag-csv", type=Path, default=_DIAG)
    parser.add_argument("--negatives", type=int, default=10)
    parser.add_argument("--before-jsonl", type=Path)
    parser.add_argument("--after-jsonl", type=Path)
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.build:
        if args.before_jsonl is None or args.after_jsonl is None:
            parser.error("--build needs --before-jsonl and --after-jsonl")
        build(args.before_jsonl, args.after_jsonl)
        return 0
    rows = select(args.diag_csv, negatives=args.negatives)
    write_selection(rows)
    print(f"selected {len(rows)} parts")
    print(f"cohorts: {dict(Counter(row['cohort'] for row in rows))}")
    print(f"manifest: {_MANIFEST}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
