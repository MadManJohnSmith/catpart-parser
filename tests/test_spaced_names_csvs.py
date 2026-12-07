"""Corpus-free tests for the dyn-42 spaced-names CSV checker.

``scripts/triage/check_spaced_names_csvs.py`` validates the three committed
evidence CSVs.  These tests build a minimal synthetic set (a three-row dev
manifest, one before-after row per file, the declared classes and the seeded
regression sample) and pin every rule on it: headers, vocabularies,
uniqueness, the candidate partition, the admission contexts, the
additions-only before/after invariants, the regression identity and the
cross-file admitted-name total.  No corpus is read.
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "triage"))

import check_spaced_names_csvs as checker  # noqa: E402

MANIFEST_FIELDS = ["sha256", "kind", "path", "split"]

PARTS = [
    ("0018baa84f3bff6b", "part", "a/Part1.CATPart"),
    ("0018ec386764dcea", "product", "a/Product1.CATProduct"),
    ("0032f87d64e1bd78", "part", "b/Part2.CATPart"),
]


def _manifest(tmp_path: Path) -> Path:
    path = tmp_path / "manifest.csv"
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=MANIFEST_FIELDS, lineterminator="\n")
        writer.writeheader()
        for sha, kind, name in PARTS:
            writer.writerow(
                {"sha256": sha + "0" * 48, "kind": kind, "path": name, "split": "dev"}
            )
        writer.writerow(
            {
                "sha256": "f" * 64,
                "kind": "part",
                "path": "held/Out.CATPart",
                "split": "held-out",
            }
        )
    return path


def _before_after_rows():
    rows = []
    for sha, kind, name in PARTS:
        rows.append(
            {
                "sha16": sha,
                "path": name,
                "kind": kind,
                "size": "100",
                "framed_before": "10",
                "framed_after": "12",
                "features_before": "1",
                "features_after": "1",
                "parameters_before": "2",
                "parameters_after": "3",
                "constraints_before": "1" if kind == "product" else "0",
                "constraints_after": "2" if kind == "product" else "0",
                "unknown_before": "7",
                "unknown_after": "8",
                "widened_admitted": "2",
            }
        )
    return rows


def _class_rows():
    rows = []
    for index, name in enumerate(sorted(checker.CLASSES)):
        # Six admitted names in total: the cross-file rule ties the class
        # table to the widened items of the three before-after rows (2 each).
        admitted = 1 if index < 6 else 0
        values = {
            "items": admitted + 2,
            "admitted": admitted,
            "chain_next": admitted,
            "chain_prev": 0,
            "chain_fe": 0,
            "no_context": 1,
            "overlap": 1,
            "continuation": 0,
            "not_name": 0,
            "short_core": 0,
        }
        for metric, value in values.items():
            rows.append(
                {
                    "row_kind": "class",
                    "class": name,
                    "metric": metric,
                    "value": str(value),
                    "text": "",
                }
            )
        if admitted:
            rows.append(
                {
                    "row_kind": "class",
                    "class": name,
                    "metric": "example",
                    "value": str(admitted),
                    "text": f"Name {index}",
                }
            )
    for metric, value in (
        ("windows", "3"),
        ("bytes", "12288"),
        ("old_frames", "1"),
        ("widened_frames", "0"),
    ):
        rows.append(
            {
                "row_kind": "control",
                "class": checker.CONTROL_CLASS,
                "metric": metric,
                "value": value,
                "text": "",
            }
        )
    for metric, value in (
        ("parts", "60"),
        ("admitted", "2"),
        ("chain_next", "2"),
        ("chain_prev", "0"),
        ("chain_fe", "0"),
        ("distinct", "2"),
        ("periodic_flagged", "0"),
    ):
        rows.append(
            {
                "row_kind": "sample",
                "class": checker.SAMPLE_CLASS,
                "metric": metric,
                "value": value,
                "text": "",
            }
        )
    for text in ("Beam_315 SuperTrace", "Shape 1"):
        rows.append(
            {
                "row_kind": "sample",
                "class": checker.SAMPLE_CLASS,
                "metric": checker.SAMPLE_NAME_METRIC,
                "value": "1",
                "text": text,
            }
        )
    return rows


def _regression_rows():
    rows = []
    for sha, kind, name in PARTS:
        if kind != "part":
            continue
        rows.append(
            {
                "sha16": sha,
                "path": name,
                "old_items": "10",
                "new_items": "12",
                "added": "2",
                "removed": "0",
                "changed": "0",
                "identical": "10",
                "status": checker.PASS_STATUS,
            }
        )
    return rows


def _write(tmp_path: Path, name: str, fields, rows) -> None:
    with (tmp_path / name).open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


class Fixture:
    def __init__(self, tmp_path: Path):
        self.dir = tmp_path
        self.manifest = _manifest(tmp_path)
        self.classes = _class_rows()
        self.before_after = _before_after_rows()
        self.regression = _regression_rows()

    def write(self) -> None:
        _write(self.dir, checker.CLASSES_CSV, checker.CLASSES_FIELDS, self.classes)
        _write(
            self.dir,
            checker.BEFORE_AFTER_CSV,
            checker.BEFORE_AFTER_FIELDS,
            self.before_after,
        )
        _write(
            self.dir, checker.REGRESSION_CSV, checker.REGRESSION_FIELDS, self.regression
        )

    def errors(self):
        self.write()
        return checker.check_dir(self.dir, self.manifest)


def test_the_synthetic_set_is_valid(tmp_path):
    assert Fixture(tmp_path).errors() == []


def test_classes_header_is_pinned(tmp_path):
    fixture = Fixture(tmp_path)
    fixture.classes[0]["row_kind"] = "classes"
    assert any("row_kind" in error for error in fixture.errors())


def test_class_metric_is_declared(tmp_path):
    fixture = Fixture(tmp_path)
    fixture.classes[0]["metric"] = "guessed"
    assert any("metric" in error for error in fixture.errors())


def test_duplicate_class_metric_is_rejected(tmp_path):
    fixture = Fixture(tmp_path)
    fixture.classes.append(dict(fixture.classes[0]))
    assert any("duplicate" in error for error in fixture.errors())


def test_partition_must_add_up(tmp_path):
    fixture = Fixture(tmp_path)
    for row in fixture.classes:
        if (
            row["row_kind"] == "class"
            and row["class"] == "space"
            and row["metric"] == "items"
        ):
            row["value"] = str(int(row["value"]) + 1)
    assert any("items" in error for error in fixture.errors())


def test_admitted_must_equal_the_contexts(tmp_path):
    fixture = Fixture(tmp_path)
    for row in fixture.classes:
        if (
            row["row_kind"] == "class"
            and row["class"] == "space"
            and row["metric"] == "chain_next"
        ):
            row["value"] = str(int(row["value"]) + 1)
    assert any("contexts" in error for error in fixture.errors())


def test_a_class_with_admissions_needs_an_example(tmp_path):
    fixture = Fixture(tmp_path)
    fixture.classes = [row for row in fixture.classes if row["metric"] != "example"]
    assert any("example" in error for error in fixture.errors())


def test_before_after_rows_follow_the_dev_manifest(tmp_path):
    fixture = Fixture(tmp_path)
    fixture.before_after.reverse()
    assert any("dev manifest" in error for error in fixture.errors())


def test_held_out_rows_are_rejected(tmp_path):
    fixture = Fixture(tmp_path)
    fixture.before_after[-1]["sha16"] = "f" * 16
    assert any("dev manifest" in error for error in fixture.errors())


def test_the_widened_law_only_adds(tmp_path):
    fixture = Fixture(tmp_path)
    fixture.before_after[0]["framed_after"] = "9"
    assert any("shrinks" in error for error in fixture.errors())


def test_widened_admitted_reproduces_the_delta(tmp_path):
    fixture = Fixture(tmp_path)
    fixture.before_after[0]["widened_admitted"] = "3"
    assert any("widened_admitted" in error for error in fixture.errors())


def test_kinds_sum_to_framed(tmp_path):
    fixture = Fixture(tmp_path)
    fixture.before_after[0]["unknown_after"] = "99"
    assert any("sum to framed" in error for error in fixture.errors())


def test_regression_removed_items_fail(tmp_path):
    fixture = Fixture(tmp_path)
    fixture.regression[0]["removed"] = "1"
    fixture.regression[0]["old_items"] = "10"
    assert any("removed or changed" in error for error in fixture.errors())


def test_regression_changed_items_fail(tmp_path):
    fixture = Fixture(tmp_path)
    fixture.regression[0]["changed"] = "1"
    assert any("removed or changed" in error for error in fixture.errors())


def test_regression_added_must_match(tmp_path):
    fixture = Fixture(tmp_path)
    fixture.regression[0]["added"] = "1"
    assert any("added != new_items - old_items" in error for error in fixture.errors())


def test_regression_status_is_pinned(tmp_path):
    fixture = Fixture(tmp_path)
    fixture.regression[0]["status"] = "FAIL"
    assert any("status" in error for error in fixture.errors())


def test_regression_counts_come_from_before_after(tmp_path):
    fixture = Fixture(tmp_path)
    fixture.regression[0]["old_items"] = "9"
    fixture.regression[0]["identical"] = "9"
    assert any("old_items differs" in error for error in fixture.errors())


def test_cross_file_admitted_total(tmp_path):
    fixture = Fixture(tmp_path)
    for row in fixture.before_after:
        row["widened_admitted"] = "1"
        row["framed_after"] = str(int(row["framed_before"]) + 1)
    # keep the kind sums consistent: move one unknown to the widened side
    for row in fixture.before_after:
        row["unknown_after"] = str(int(row["unknown_after"]) - 1)
    assert any("admitted" in error for error in fixture.errors())


def test_control_metrics_are_required(tmp_path):
    fixture = Fixture(tmp_path)
    fixture.classes = [
        row
        for row in fixture.classes
        if not (row["row_kind"] == "control" and row["metric"] == "widened_frames")
    ]
    assert any("control" in error for error in fixture.errors())


def test_sample_size_is_pinned(tmp_path):
    fixture = Fixture(tmp_path)
    for row in fixture.classes:
        if row["row_kind"] == "sample" and row["metric"] == "parts":
            row["value"] = "59"
    assert any("parts" in error for error in fixture.errors())


def test_sample_admitted_equals_its_contexts(tmp_path):
    fixture = Fixture(tmp_path)
    for row in fixture.classes:
        if row["row_kind"] == "sample" and row["metric"] == "chain_next":
            row["value"] = "3"
    assert any("contexts" in error for error in fixture.errors())


def test_sample_names_sum_to_admitted(tmp_path):
    fixture = Fixture(tmp_path)
    for row in fixture.classes:
        if row["row_kind"] == "sample" and row["metric"] == checker.SAMPLE_NAME_METRIC:
            row["value"] = "2"
    assert any("sample names sum" in error for error in fixture.errors())
