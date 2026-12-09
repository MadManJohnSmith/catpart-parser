"""Build the dyn-74 cap-opens before/after CSVs from the two runner JSONLs.

The population is pre-registered by the committed dyn-28 diagnosis CSV:
every ``dev`` row with at least one open component and no non-planar
boundary loop (``open_components > 0`` and ``nonplanar_loops == 0``) is
in the cohort.  The builder refuses a run that missed a cohort part or
that mixed in a part outside it, so the committed before/after CSVs are
exactly the measured population.

Both arms use the corpus runner with the cap emitter
(``exact_step_emitter:emit_exact_step_with_closure``); the ``before``
arm runs the pre-dyn-74 tree and the ``after`` arm runs this tree.

Artifacts (``docs/evidence/data``):

* ``dyn-74-cap-opens-before-after.csv`` -- one row per cohort part;
* ``dyn-74-cap-opens-summary.csv`` -- cohort aggregates.

Runtime JSONL files are not committed.  ``--selftest`` builds both CSVs
from synthetic JSONL in a temporary directory and checks the arithmetic.
"""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any, Iterable, Sequence

ROOT = Path(__file__).resolve().parents[2]
DIAG_CSV = ROOT / "docs" / "evidence" / "data" / "no-closed-shell-diag.csv"
DATA_DIR = ROOT / "docs" / "evidence" / "data"
BEFORE_AFTER_CSV = DATA_DIR / "dyn-74-cap-opens-before-after.csv"
SUMMARY_CSV = DATA_DIR / "dyn-74-cap-opens-summary.csv"

BEFORE_AFTER_COLUMNS = (
    "source",
    "part_id",
    "rel_path",
    "root_cause_class",
    "before_status",
    "before_refusal",
    "after_status",
    "after_refusal",
    "rel_volume_err_before",
    "rel_volume_err_after",
    "max_vertex_dist_mm_before",
    "max_vertex_dist_mm_after",
    "changed",
    "gained",
    "regressed",
)

SUMMARY_COLUMNS = ("row", "value", "definition")

_STATUSES = ("exact_ok", "emitter_refused", "validation_failed", "error")


def _fmt(value: Any) -> Any:
    if isinstance(value, float):
        return f"{value:.9g}"
    if value is None:
        return ""
    return value


def cohort_rows(diag_csv: Path = DIAG_CSV) -> list[dict[str, str]]:
    """The pre-registered cohort, straight from the committed diagnosis."""
    with diag_csv.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    selected = [
        row
        for row in rows
        if row["source"] == "dev"
        and int(float(row["open_components"] or 0)) > 0
        and int(float(row["nonplanar_loops"] or 0)) == 0
    ]
    selected.sort(key=lambda row: (row["root_cause_class"], row["rel_path"]))
    return selected


def _read_jsonl(path: Path) -> dict[str, dict[str, Any]]:
    rows: dict[str, dict[str, Any]] = {}
    with path.open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            line = line.strip()
            if not line:
                continue
            record = json.loads(line)
            part_id = str(record.get("part_id") or "")
            if not part_id:
                raise ValueError(f"{path}:{line_number} has no part_id")
            if part_id in rows:
                raise ValueError(f"{path}:{line_number} duplicates {part_id}")
            rows[part_id] = record
    return rows


def _status(row: dict[str, Any] | None) -> str:
    return str((row or {}).get("status", "missing"))


def _refusal(row: dict[str, Any] | None) -> str:
    return str((row or {}).get("refusal") or "")


def _write_csv(path: Path, columns: Sequence[str], rows: Iterable[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(columns)
        for row in rows:
            writer.writerow([_fmt(row.get(column)) for column in columns])


def build(
    before_jsonl: Path = Path("~/.local/state/catpart-parser/coding-plan/runs/dyn-74/before.jsonl"),
    after_jsonl: Path = Path("~/.local/state/catpart-parser/coding-plan/runs/dyn-74/after.jsonl"),
    before_after_csv: Path = BEFORE_AFTER_CSV,
    summary_csv: Path = SUMMARY_CSV,
    *,
    cohort: Sequence[dict[str, str]] | None = None,
) -> dict[str, Any]:
    """Join the two arms into the committed CSVs and return the aggregates."""
    cohort = list(cohort if cohort is not None else cohort_rows())
    if not cohort:
        raise ValueError("the pre-registered cohort is empty")
    before = _read_jsonl(Path(before_jsonl).expanduser())
    after = _read_jsonl(Path(after_jsonl).expanduser())
    expected = {row["part_id"] for row in cohort}
    for label, arm in (("before", before), ("after", after)):
        missing = expected - set(arm)
        extra = set(arm) - expected
        if missing:
            raise ValueError(
                f"{label} arm missed {len(missing)} cohort parts: {sorted(missing)[:3]}"
            )
        if extra:
            raise ValueError(
                f"{label} arm has {len(extra)} parts outside the cohort: {sorted(extra)[:3]}"
            )

    rows: list[dict[str, Any]] = []
    for cohort_row in cohort:
        part_id = cohort_row["part_id"]
        old, new = before[part_id], after[part_id]
        old_status, new_status = _status(old), _status(new)
        rows.append(
            {
                "source": cohort_row["source"],
                "part_id": part_id,
                "rel_path": cohort_row["rel_path"],
                "root_cause_class": cohort_row["root_cause_class"],
                "before_status": old_status,
                "before_refusal": _refusal(old),
                "after_status": new_status,
                "after_refusal": _refusal(new),
                "rel_volume_err_before": old.get("rel_volume_err"),
                "rel_volume_err_after": new.get("rel_volume_err"),
                "max_vertex_dist_mm_before": old.get("max_vertex_dist_mm"),
                "max_vertex_dist_mm_after": new.get("max_vertex_dist_mm"),
                "changed": int(old_status != new_status),
                "gained": int(old_status != "exact_ok" and new_status == "exact_ok"),
                "regressed": int(old_status == "exact_ok" and new_status != "exact_ok"),
            }
        )

    _write_csv(before_after_csv, BEFORE_AFTER_COLUMNS, rows)
    aggregates = _aggregate(rows)
    _write_csv(summary_csv, SUMMARY_COLUMNS, _summary_rows(aggregates))
    return aggregates


def _aggregate(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    before = Counter(row["before_status"] for row in rows)
    after = Counter(row["after_status"] for row in rows)
    classes = sorted({row["root_cause_class"] for row in rows})
    exact_before_by_class = {
        name: sum(
            1
            for row in rows
            if row["root_cause_class"] == name and row["before_status"] == "exact_ok"
        )
        for name in classes
    }
    exact_after_by_class = {
        name: sum(
            1
            for row in rows
            if row["root_cause_class"] == name and row["after_status"] == "exact_ok"
        )
        for name in classes
    }
    cohort_by_class = Counter(row["root_cause_class"] for row in rows)
    return {
        "cohort_parts": len(rows),
        "exact_before": before["exact_ok"],
        "exact_after": after["exact_ok"],
        "emitter_refused_before": before["emitter_refused"],
        "emitter_refused_after": after["emitter_refused"],
        "validation_failed_before": before["validation_failed"],
        "validation_failed_after": after["validation_failed"],
        "error_before": before["error"],
        "error_after": after["error"],
        "changed": sum(int(row["changed"]) for row in rows),
        "gained": sum(int(row["gained"]) for row in rows),
        "regressed": sum(int(row["regressed"]) for row in rows),
        "cohort_by_class": dict(sorted(cohort_by_class.items())),
        "exact_before_by_class": exact_before_by_class,
        "exact_after_by_class": exact_after_by_class,
    }


def _summary_rows(aggregates: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = [
        {
            "row": "cohort_parts",
            "value": aggregates["cohort_parts"],
            "definition": "dev rows of no-closed-shell-diag.csv with open_components>0 and nonplanar_loops==0",
        },
        {
            "row": "exact_before",
            "value": aggregates["exact_before"],
            "definition": "cohort parts with before_status == exact_ok",
        },
        {
            "row": "exact_after",
            "value": aggregates["exact_after"],
            "definition": "cohort parts with after_status == exact_ok",
        },
        {
            "row": "emitter_refused_before",
            "value": aggregates["emitter_refused_before"],
            "definition": "cohort parts with before_status == emitter_refused",
        },
        {
            "row": "emitter_refused_after",
            "value": aggregates["emitter_refused_after"],
            "definition": "cohort parts with after_status == emitter_refused",
        },
        {
            "row": "validation_failed_before",
            "value": aggregates["validation_failed_before"],
            "definition": "cohort parts with before_status == validation_failed",
        },
        {
            "row": "validation_failed_after",
            "value": aggregates["validation_failed_after"],
            "definition": "cohort parts with after_status == validation_failed",
        },
        {
            "row": "error_before",
            "value": aggregates["error_before"],
            "definition": "cohort parts with before_status == error",
        },
        {
            "row": "error_after",
            "value": aggregates["error_after"],
            "definition": "cohort parts with after_status == error",
        },
        {
            "row": "changed",
            "value": aggregates["changed"],
            "definition": "before_status != after_status",
        },
        {
            "row": "gained",
            "value": aggregates["gained"],
            "definition": "before_status != exact_ok and after_status == exact_ok",
        },
        {
            "row": "regressed",
            "value": aggregates["regressed"],
            "definition": "before_status == exact_ok and after_status != exact_ok",
        },
    ]
    for name, count in aggregates["cohort_by_class"].items():
        rows.append(
            {
                "row": f"cohort_parts:{name}",
                "value": count,
                "definition": f"cohort parts with root_cause_class == {name}",
            }
        )
    for name, count in aggregates["exact_before_by_class"].items():
        rows.append(
            {
                "row": f"exact_before:{name}",
                "value": count,
                "definition": f"exact_before rows with root_cause_class == {name}",
            }
        )
    for name, count in aggregates["exact_after_by_class"].items():
        rows.append(
            {
                "row": f"exact_after:{name}",
                "value": count,
                "definition": f"exact_after rows with root_cause_class == {name}",
            }
        )
    return rows


def _selftest() -> int:
    cohort = [
        {
            "source": "dev",
            "part_id": "a" * 64,
            "rel_path": "corpus/a.CATPart",
            "root_cause_class": "planar-cap-hole",
        },
        {
            "source": "dev",
            "part_id": "b" * 64,
            "rel_path": "corpus/b.CATPart",
            "root_cause_class": "open-nonplanar",
        },
    ]
    before = [
        {"part_id": "a" * 64, "status": "emitter_refused", "refusal": "no-closed-shell"},
        {"part_id": "b" * 64, "status": "exact_ok", "refusal": None},
    ]
    after = [
        {"part_id": "a" * 64, "status": "exact_ok", "refusal": None,
         "rel_volume_err": 1e-9, "max_vertex_dist_mm": 1e-6},
        {"part_id": "b" * 64, "status": "exact_ok", "refusal": None},
    ]
    with tempfile.TemporaryDirectory(prefix="dyn74-selftest-") as directory:
        root = Path(directory)
        (root / "before.jsonl").write_text(
            "\n".join(json.dumps(row) for row in before) + "\n", encoding="utf-8"
        )
        (root / "after.jsonl").write_text(
            "\n".join(json.dumps(row) for row in after) + "\n", encoding="utf-8"
        )
        aggregates = build(
            root / "before.jsonl",
            root / "after.jsonl",
            root / "before-after.csv",
            root / "summary.csv",
            cohort=cohort,
        )
        assert aggregates["cohort_parts"] == 2, aggregates
        assert aggregates["exact_before"] == 1, aggregates
        assert aggregates["exact_after"] == 2, aggregates
        assert aggregates["gained"] == 1, aggregates
        assert aggregates["regressed"] == 0, aggregates
        with (root / "before-after.csv").open(newline="", encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
        assert [row["part_id"] for row in rows] == ["a" * 64, "b" * 64], rows
        assert rows[0]["gained"] == "1" and rows[0]["changed"] == "1", rows
        assert rows[1]["gained"] == "0" and rows[1]["changed"] == "0", rows
        with (root / "summary.csv").open(newline="", encoding="utf-8") as handle:
            summary = {row["row"]: row["value"] for row in csv.DictReader(handle)}
        assert summary["exact_after:planar-cap-hole"] == "1", summary
        # A run that misses a cohort part is refused, not silently shrunk.
        try:
            build(
                root / "before.jsonl",
                root / "after.jsonl",
                root / "unused.csv",
                root / "unused-summary.csv",
                cohort=cohort + [
                    {
                        "source": "dev",
                        "part_id": "c" * 64,
                        "rel_path": "corpus/c.CATPart",
                        "root_cause_class": "t-junction",
                    }
                ],
            )
        except ValueError as exc:
            assert "missed 1 cohort parts" in str(exc), exc
        else:  # pragma: no cover - the refusal is the assertion
            raise AssertionError("missing cohort part was not refused")
    print("selftest ok")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before-jsonl", type=Path, default=Path(
        "~/.local/state/catpart-parser/coding-plan/runs/dyn-74/before.jsonl"
    ))
    parser.add_argument("--after-jsonl", type=Path, default=Path(
        "~/.local/state/catpart-parser/coding-plan/runs/dyn-74/after.jsonl"
    ))
    parser.add_argument("--before-after-csv", type=Path, default=BEFORE_AFTER_CSV)
    parser.add_argument("--summary-csv", type=Path, default=SUMMARY_CSV)
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)
    if args.selftest:
        return _selftest()
    aggregates = build(
        args.before_jsonl,
        args.after_jsonl,
        args.before_after_csv,
        args.summary_csv,
    )
    print(json.dumps(aggregates, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
