#!/usr/bin/env python3
"""Build and check the dyn-131 phase-2 target/regression CSV family.

Inputs are the committed dyn-131 residue census (the phase-1 cells) and
the dyn-125 per-part rows, plus three runtime JSONL arms produced by the
production emitter + independent OCCT validator:

* ``before-parts.jsonl`` -- the 13 designed-correctable targets with
  ``exact_solid.py`` pinned to the branch base (same-base control);
* ``after-parts.jsonl`` -- the same 13 targets on the phase-2 tree;
* ``p2-3-after.jsonl`` -- the single negative-volume outlier;
* ``regression-after.jsonl`` -- the first 150 dyn-125 ``exact_ok`` part
  ids sorted by SHA, on the phase-2 tree.

Outputs are four committed CSVs:

* ``dyn-131-phase2-parts.csv`` -- one row per target part: before/after
  status, route checks, rule 1/2/3 cells, volume/distance and the
  gain/loss flags;
* ``dyn-131-phase2-regression.csv`` -- one row per regression sample
  part with the retained flag;
* ``dyn-131-phase2-p23.csv`` -- the negative-volume outlier before/after
  cells and its recorded diagnosis (diagnose-only scope);
* ``dyn-131-phase2-summary.csv`` -- the metric cells recomputed from the
  three per-row files.

The script also writes the deterministic subset manifests used by the
build-VM arms (``--write-manifests``); ``.runtime/`` is not synced, so
the VM regenerates them from the committed census.

Usage::

    .venv/bin/python scripts/triage/build_dyn131_phase2_csvs.py \
        --write-manifests .runtime/dyn-131-p2-vm

    .venv/bin/python scripts/triage/build_dyn131_phase2_csvs.py \
        --build --run-dir .runtime/dyn-131-p2-vm

    .venv/bin/python scripts/triage/build_dyn131_phase2_csvs.py --check
    .venv/bin/python scripts/triage/build_dyn131_phase2_csvs.py --selftest
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Iterable, Sequence

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
DYN125_PARTS = DATA / "dyn-125-dev-parts.csv"
RESIDUE_PARTS = DATA / "dyn-131-residue-parts.csv"
CORPUS_MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
DEFAULT_RUN_DIR = ROOT / ".runtime" / "dyn-131-p2-vm"

PARTS_NAME = "dyn-131-phase2-parts.csv"
REGRESSION_NAME = "dyn-131-phase2-regression.csv"
P23_NAME = "dyn-131-phase2-p23.csv"
SUMMARY_NAME = "dyn-131-phase2-summary.csv"

TARGET_SUBCLUSTERS = ("rule3-valid-kernel-invalid", "open-shell-3-free-edges")
P23_SUBCLUSTER = "rule3-invalid-negative-volume"
TARGET_COUNT = 13
KERNEL_INVALID_COUNT = 11
OPEN_SHELL_COUNT = 2
REGRESSION_SAMPLE = 150

PARTS_HEADER = [
    "sha256",
    "local_path",
    "subcluster",
    "dyn125_status",
    "dyn125_occt_statuses",
    "same_base_before_status",
    "same_base_before_refusal",
    "same_base_rule1_ok",
    "same_base_rule2_ok",
    "same_base_rule3_ok",
    "after_status",
    "after_refusal",
    "after_rule1_ok",
    "after_rule2_ok",
    "after_rule3_ok",
    "after_n_solids",
    "after_n_faces",
    "after_volume_mm3",
    "after_mesh_volume_mm3",
    "after_rel_volume_err",
    "after_volume_tol_rel",
    "after_max_vertex_dist_mm",
    "gained_vs_same_base",
    "gained_vs_dyn125",
    "lost_vs_same_base",
]

REGRESSION_HEADER = [
    "sha256",
    "local_path",
    "dyn125_status",
    "after_status",
    "after_refusal",
    "after_rule1_ok",
    "after_rule2_ok",
    "after_rule3_ok",
    "after_max_vertex_dist_mm",
    "after_rel_volume_err",
    "retained",
]

P23_HEADER = [
    "sha256",
    "local_path",
    "dyn125_status",
    "dyn125_occt_statuses",
    "dyn125_volume_mm3",
    "dyn125_mesh_volume_mm3",
    "dyn125_occt_volume_negative",
    "same_base_before_status",
    "same_base_before_refusal",
    "after_status",
    "after_refusal",
    "after_n_solids",
    "after_volume_mm3",
    "after_mesh_volume_mm3",
    "after_rel_volume_err",
    "after_max_vertex_dist_mm",
    "diagnosis",
    "fix",
]

SUMMARY_HEADER = ["metric", "value"]

P23_DIAGNOSIS = (
    "two positive mesh components (signed volume 0.0472 mm3 each) emit "
    "two MANIFOLD_SOLID_BREPs whose OCCT per-solid volumes are negative "
    "(-2.8096 / -3.2127 mm3) against a 2.2606 mm3 mesh; the STEP also "
    "carries 48 bad wires and a 0.0900 mm conic-endpoint gap"
)
P23_FIX = (
    "none accepted: conic anchoring turns both per-solid volumes positive "
    "(0.040818 / 0.040876 mm3) and the shape total from -5.9832 to "
    "0.1003 mm3, but 33 wires stay invalid and Rule 2 still fails; "
    "recorded as a fail-closed negative, no orientation-only repair"
)


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _read_jsonl(path: Path) -> dict[str, dict[str, Any]]:
    rows: dict[str, dict[str, Any]] = {}
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            part_id = str(row["part_id"])
            if part_id in rows:
                raise SystemExit(f"{path}: duplicate part_id {part_id}")
            rows[part_id] = row
    return rows


def _num(value: Any) -> str:
    return "" if value is None else repr(float(value))


def _flag(value: Any) -> str:
    if value is None:
        return ""
    return "1" if bool(value) else "0"


def _write_csv(
    path: Path, header: Sequence[str], rows: Iterable[dict[str, str]]
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=list(header), lineterminator="\n"
        )
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def _residue() -> dict[str, dict[str, str]]:
    return {
        row["sha256"]: row for row in _read_csv(RESIDUE_PARTS)
    }


def target_ids() -> list[str]:
    residue = _residue()
    selected = sorted(
        row["sha256"]
        for row in residue.values()
        if row["subcluster"] in TARGET_SUBCLUSTERS
    )
    if len(selected) != TARGET_COUNT:
        raise SystemExit(
            f"target family is {len(selected)} parts, expected {TARGET_COUNT}"
        )
    kernel_invalid = sum(
        1
        for part_id in selected
        if residue[part_id]["subcluster"] == "rule3-valid-kernel-invalid"
    )
    open_shell = sum(
        1
        for part_id in selected
        if residue[part_id]["subcluster"] == "open-shell-3-free-edges"
    )
    if (kernel_invalid, open_shell) != (KERNEL_INVALID_COUNT, OPEN_SHELL_COUNT):
        raise SystemExit(
            "target subcluster split is "
            f"{kernel_invalid} kernel-invalid + {open_shell} open-shell, "
            f"expected {KERNEL_INVALID_COUNT} + {OPEN_SHELL_COUNT}"
        )
    return selected


def p23_id() -> str:
    selected = [
        row["sha256"]
        for row in _residue().values()
        if row["subcluster"] == P23_SUBCLUSTER
    ]
    if len(selected) != 1:
        raise SystemExit(f"negative-volume outlier is {len(selected)} parts")
    return selected[0]


def regression_ids() -> list[str]:
    exact = sorted(
        row["sha256"]
        for row in _read_csv(DYN125_PARTS)
        if row["status"] == "exact_ok"
    )
    if len(exact) < REGRESSION_SAMPLE:
        raise SystemExit("dyn-125 exact_ok population is below the sample")
    return exact[:REGRESSION_SAMPLE]


def _manifest_rows(ids: Sequence[str]) -> list[dict[str, str]]:
    by_id = {
        row["sha256"]: row for row in _read_csv(CORPUS_MANIFEST)
    }
    missing = [part_id for part_id in ids if part_id not in by_id]
    if missing:
        raise SystemExit(f"corpus manifest lacks {len(missing)} selected parts")
    return [by_id[part_id] for part_id in ids]


def write_manifests(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    for name, ids in (
        ("targets-manifest.csv", target_ids()),
        ("p2-3-manifest.csv", [p23_id()]),
        ("regression-manifest.csv", regression_ids()),
    ):
        rows = _manifest_rows(ids)
        _write_csv(directory / name, list(rows[0]), rows)
    print(
        f"wrote targets-manifest.csv ({TARGET_COUNT}), "
        f"p2-3-manifest.csv (1), "
        f"regression-manifest.csv ({REGRESSION_SAMPLE})"
    )


def _parts_rows(
    residue: dict[str, dict[str, str]],
    before: dict[str, dict[str, Any]],
    after: dict[str, dict[str, Any]],
    ids: Sequence[str],
) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for part_id in ids:
        old = residue[part_id]
        before_row = before[part_id]
        after_row = after[part_id]
        after_status = str(after_row["status"])
        before_status = str(before_row["status"])
        rows.append(
            {
                "sha256": part_id,
                "local_path": old["local_path"],
                "subcluster": old["subcluster"],
                "dyn125_status": old["status"],
                "dyn125_occt_statuses": old["occt_statuses"],
                "same_base_before_status": before_status,
                "same_base_before_refusal": str(
                    before_row.get("refusal") or ""
                ),
                "same_base_rule1_ok": _flag(before_row.get("rule1_ok")),
                "same_base_rule2_ok": _flag(before_row.get("rule2_ok")),
                "same_base_rule3_ok": _flag(before_row.get("rule3_ok")),
                "after_status": after_status,
                "after_refusal": str(after_row.get("refusal") or ""),
                "after_rule1_ok": _flag(after_row.get("rule1_ok")),
                "after_rule2_ok": _flag(after_row.get("rule2_ok")),
                "after_rule3_ok": _flag(after_row.get("rule3_ok")),
                "after_n_solids": str(after_row.get("n_solids") or 0),
                "after_n_faces": str(after_row.get("n_faces") or 0),
                "after_volume_mm3": _num(after_row.get("volume_mm3")),
                "after_mesh_volume_mm3": _num(
                    after_row.get("mesh_volume_mm3")
                ),
                "after_rel_volume_err": _num(after_row.get("rel_volume_err")),
                "after_volume_tol_rel": _num(after_row.get("volume_tol_rel")),
                "after_max_vertex_dist_mm": _num(
                    after_row.get("max_vertex_dist_mm")
                ),
                "gained_vs_same_base": str(
                    int(after_status == "exact_ok" and before_status != "exact_ok")
                ),
                "gained_vs_dyn125": str(
                    int(after_status == "exact_ok" and old["status"] != "exact_ok")
                ),
                "lost_vs_same_base": str(
                    int(before_status == "exact_ok" and after_status != "exact_ok")
                ),
            }
        )
    return rows


def _regression_rows(
    dyn125: dict[str, dict[str, str]],
    after: dict[str, dict[str, Any]],
    ids: Sequence[str],
) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for part_id in ids:
        old = dyn125[part_id]
        after_row = after[part_id]
        after_status = str(after_row["status"])
        rows.append(
            {
                "sha256": part_id,
                "local_path": old["local_path"],
                "dyn125_status": old["status"],
                "after_status": after_status,
                "after_refusal": str(after_row.get("refusal") or ""),
                "after_rule1_ok": _flag(after_row.get("rule1_ok")),
                "after_rule2_ok": _flag(after_row.get("rule2_ok")),
                "after_rule3_ok": _flag(after_row.get("rule3_ok")),
                "after_max_vertex_dist_mm": _num(
                    after_row.get("max_vertex_dist_mm")
                ),
                "after_rel_volume_err": _num(after_row.get("rel_volume_err")),
                "retained": "1" if after_status == "exact_ok" else "0",
            }
        )
    return rows


def _p23_row(
    residue: dict[str, dict[str, str]],
    before: dict[str, dict[str, Any]],
    after: dict[str, dict[str, Any]],
) -> dict[str, str]:
    part_id = p23_id()
    old = residue[part_id]
    before_row = before[part_id]
    after_row = after[part_id]
    return {
        "sha256": part_id,
        "local_path": old["local_path"],
        "dyn125_status": old["status"],
        "dyn125_occt_statuses": old["occt_statuses"],
        "dyn125_volume_mm3": old["volume_mm3"],
        "dyn125_mesh_volume_mm3": old["mesh_volume_mm3"],
        "dyn125_occt_volume_negative": old["occt_volume_negative"],
        "same_base_before_status": str(before_row["status"]),
        "same_base_before_refusal": str(before_row.get("refusal") or ""),
        "after_status": str(after_row["status"]),
        "after_refusal": str(after_row.get("refusal") or ""),
        "after_n_solids": str(after_row.get("n_solids") or 0),
        "after_volume_mm3": _num(after_row.get("volume_mm3")),
        "after_mesh_volume_mm3": _num(after_row.get("mesh_volume_mm3")),
        "after_rel_volume_err": _num(after_row.get("rel_volume_err")),
        "after_max_vertex_dist_mm": _num(
            after_row.get("max_vertex_dist_mm")
        ),
        "diagnosis": P23_DIAGNOSIS,
        "fix": P23_FIX,
    }


def _summary_rows(
    parts: Sequence[dict[str, str]],
    regression: Sequence[dict[str, str]],
    p23: dict[str, str],
) -> list[dict[str, str]]:
    after_status = Counter(row["after_status"] for row in parts)
    before_status = Counter(row["same_base_before_status"] for row in parts)
    gained = sum(int(row["gained_vs_same_base"]) for row in parts)
    lost = sum(int(row["lost_vs_same_base"]) for row in parts)
    gained_dyn125 = sum(int(row["gained_vs_dyn125"]) for row in parts)
    retained = sum(int(row["retained"]) for row in regression)
    p23_after = p23["after_status"]
    cells: list[tuple[str, str]] = [
        ("target_parts", str(len(parts))),
        ("target_kernel_invalid", str(
            sum(
                1
                for row in parts
                if row["subcluster"] == "rule3-valid-kernel-invalid"
            )
        )),
        ("target_open_shell", str(
            sum(
                1
                for row in parts
                if row["subcluster"] == "open-shell-3-free-edges"
            )
        )),
        ("dyn125_before_exact_ok", str(
            sum(1 for row in parts if row["dyn125_status"] == "exact_ok")
        )),
        ("same_base_before_exact_ok", str(before_status.get("exact_ok", 0))),
        ("after_exact_ok", str(after_status.get("exact_ok", 0))),
        ("gained_vs_same_base", str(gained)),
        ("lost_vs_same_base", str(lost)),
        ("gained_vs_dyn125", str(gained_dyn125)),
        ("gained_kernel_invalid", str(
            sum(
                1
                for row in parts
                if row["subcluster"] == "rule3-valid-kernel-invalid"
                and row["after_status"] == "exact_ok"
                and row["same_base_before_status"] != "exact_ok"
            )
        )),
        ("gained_open_shell", str(
            sum(
                1
                for row in parts
                if row["subcluster"] == "open-shell-3-free-edges"
                and row["after_status"] == "exact_ok"
                and row["same_base_before_status"] != "exact_ok"
            )
        )),
        ("after_emitter_refused", str(after_status.get("emitter_refused", 0))),
        ("after_validation_failed", str(
            after_status.get("validation_failed", 0)
        )),
        ("after_error", str(after_status.get("error", 0))),
        ("after_rule1_failed", str(
            sum(
                1
                for row in parts
                if row["after_status"] == "validation_failed"
                and row["after_refusal"].startswith("rule1:")
            )
        )),
        ("after_rule2_failed", str(
            sum(
                1
                for row in parts
                if row["after_status"] == "validation_failed"
                and row["after_refusal"].startswith("rule2:")
            )
        )),
        ("after_rule3_failed", str(
            sum(
                1
                for row in parts
                if row["after_status"] == "validation_failed"
                and row["after_refusal"].startswith("rule3:")
            )
        )),
        ("p23_before_status", p23["same_base_before_status"]),
        ("p23_after_status", p23_after),
        ("p23_after_n_solids", p23["after_n_solids"]),
        ("p23_after_volume_mm3", p23["after_volume_mm3"]),
        ("regression_sample_parts", str(len(regression))),
        ("regression_retained", str(retained)),
        ("regression_lost", str(len(regression) - retained)),
    ]
    return [{"metric": metric, "value": value} for metric, value in cells]


def build(run_dir: Path) -> None:
    residue = _residue()
    targets = target_ids()
    p23 = p23_id()
    ids = regression_ids()
    before = _read_jsonl(run_dir / "before-parts.jsonl")
    after = _read_jsonl(run_dir / "after-parts.jsonl")
    before_p23 = _read_jsonl(run_dir / "p2-3-before.jsonl")
    after_p23 = _read_jsonl(run_dir / "p2-3-after.jsonl")
    regression = _read_jsonl(run_dir / "regression-after.jsonl")
    missing_before = sorted(set(targets) - set(before))
    missing_after = sorted(set(targets) - set(after))
    missing_p23 = sorted(
        ({p23} - set(before_p23)) | ({p23} - set(after_p23))
    )
    missing_regression = sorted(set(ids) - set(regression))
    if missing_before or missing_after or missing_p23 or missing_regression:
        raise SystemExit(
            "run directory is incomplete: "
            f"before={len(missing_before)} after={len(missing_after)} "
            f"p23={len(missing_p23)} regression={len(missing_regression)}"
        )
    dyn125 = {row["sha256"]: row for row in _read_csv(DYN125_PARTS)}
    parts_rows = _parts_rows(residue, before, after, targets)
    regression_rows = _regression_rows(dyn125, regression, ids)
    p23_row = _p23_row(residue, before_p23, after_p23)
    summary_rows = _summary_rows(parts_rows, regression_rows, p23_row)

    _write_csv(DATA / PARTS_NAME, PARTS_HEADER, parts_rows)
    _write_csv(DATA / REGRESSION_NAME, REGRESSION_HEADER, regression_rows)
    _write_csv(DATA / P23_NAME, P23_HEADER, [p23_row])
    _write_csv(DATA / SUMMARY_NAME, SUMMARY_HEADER, summary_rows)
    print(
        f"wrote {PARTS_NAME} ({len(parts_rows)} parts), "
        f"{REGRESSION_NAME} ({len(regression_rows)} parts), "
        f"{P23_NAME} (1 part), {SUMMARY_NAME} ({len(summary_rows)} cells)"
    )


def check() -> list[str]:
    problems: list[str] = []
    parts = _read_csv(DATA / PARTS_NAME)
    regression = _read_csv(DATA / REGRESSION_NAME)
    p23_rows = _read_csv(DATA / P23_NAME)
    summary = {
        row["metric"]: row["value"]
        for row in _read_csv(DATA / SUMMARY_NAME)
    }
    targets = target_ids()
    if [row["sha256"] for row in parts] != targets:
        problems.append("parts rows are not the 13 targets sorted by sha256")
    if len(regression) != REGRESSION_SAMPLE:
        problems.append(f"regression rows {len(regression)} != {REGRESSION_SAMPLE}")
    expected_regression = regression_ids()
    if [row["sha256"] for row in regression] != expected_regression:
        problems.append("regression rows are not the deterministic 150 sample")
    if len(p23_rows) != 1 or p23_rows[0]["sha256"] != p23_id():
        problems.append("p2-3 CSV is not exactly the negative-volume outlier")
    if any(row["dyn125_status"] != "exact_ok" for row in regression):
        problems.append("a regression row was not exact_ok in dyn-125")
    for row in parts:
        if row["gained_vs_same_base"] not in {"0", "1"}:
            problems.append(f"{row['sha256']}: invalid gain flag")
        if row["after_status"] == "exact_ok" and (
            row["after_rule1_ok"] != "1"
            or row["after_rule2_ok"] != "1"
            or row["after_rule3_ok"] != "1"
        ):
            problems.append(f"{row['sha256']}: exact_ok without rules 1+2+3")
        if row["gained_vs_same_base"] == "1" and (
            row["after_status"] != "exact_ok"
            or row["same_base_before_status"] == "exact_ok"
        ):
            problems.append(f"{row['sha256']}: gain flag contradicts statuses")
        if row["lost_vs_same_base"] == "1" and (
            row["same_base_before_status"] != "exact_ok"
            or row["after_status"] == "exact_ok"
        ):
            problems.append(f"{row['sha256']}: loss flag contradicts statuses")

    after_status = Counter(row["after_status"] for row in parts)
    gained = sum(int(row["gained_vs_same_base"]) for row in parts)
    lost = sum(int(row["lost_vs_same_base"]) for row in parts)
    retained = sum(int(row["retained"]) for row in regression)
    expected = {
        "target_parts": str(len(parts)),
        "target_kernel_invalid": str(
            sum(
                1
                for row in parts
                if row["subcluster"] == "rule3-valid-kernel-invalid"
            )
        ),
        "target_open_shell": str(
            sum(
                1
                for row in parts
                if row["subcluster"] == "open-shell-3-free-edges"
            )
        ),
        "dyn125_before_exact_ok": str(
            sum(1 for row in parts if row["dyn125_status"] == "exact_ok")
        ),
        "same_base_before_exact_ok": str(
            sum(
                1
                for row in parts
                if row["same_base_before_status"] == "exact_ok"
            )
        ),
        "after_exact_ok": str(after_status.get("exact_ok", 0)),
        "gained_vs_same_base": str(gained),
        "lost_vs_same_base": str(lost),
        "gained_vs_dyn125": str(
            sum(int(row["gained_vs_dyn125"]) for row in parts)
        ),
        "gained_kernel_invalid": str(
            sum(
                1
                for row in parts
                if row["subcluster"] == "rule3-valid-kernel-invalid"
                and row["gained_vs_same_base"] == "1"
            )
        ),
        "gained_open_shell": str(
            sum(
                1
                for row in parts
                if row["subcluster"] == "open-shell-3-free-edges"
                and row["gained_vs_same_base"] == "1"
            )
        ),
        "after_emitter_refused": str(after_status.get("emitter_refused", 0)),
        "after_validation_failed": str(
            after_status.get("validation_failed", 0)
        ),
        "after_error": str(after_status.get("error", 0)),
        "p23_before_status": p23_rows[0]["same_base_before_status"],
        "p23_after_status": p23_rows[0]["after_status"],
        "p23_after_n_solids": p23_rows[0]["after_n_solids"],
        "p23_after_volume_mm3": p23_rows[0]["after_volume_mm3"],
        "regression_sample_parts": str(len(regression)),
        "regression_retained": str(retained),
        "regression_lost": str(len(regression) - retained),
    }
    for metric, value in expected.items():
        if summary.get(metric) != value:
            problems.append(
                f"summary {metric}={summary.get(metric)!r} != recomputed {value!r}"
            )
    if summary.get("target_kernel_invalid") != str(KERNEL_INVALID_COUNT):
        problems.append("summary target_kernel_invalid != the measured split")
    if summary.get("target_open_shell") != str(OPEN_SHELL_COUNT):
        problems.append("summary target_open_shell != the measured split")
    if summary.get("lost_vs_same_base") != "0":
        problems.append("same-base target arm lost a part")
    if summary.get("regression_lost") != "0":
        problems.append("regression sample lost a part")
    return problems


def _selftest() -> int:
    parts = [
        {
            "sha256": "a",
            "subcluster": "rule3-valid-kernel-invalid",
            "dyn125_status": "validation_failed",
            "same_base_before_status": "validation_failed",
            "after_status": "exact_ok",
            "after_refusal": "",
            "gained_vs_same_base": "1",
            "gained_vs_dyn125": "1",
            "lost_vs_same_base": "0",
        },
        {
            "sha256": "b",
            "subcluster": "open-shell-3-free-edges",
            "dyn125_status": "validation_failed",
            "same_base_before_status": "validation_failed",
            "after_status": "validation_failed",
            "after_refusal": "rule2: solids=0",
            "gained_vs_same_base": "0",
            "gained_vs_dyn125": "0",
            "lost_vs_same_base": "0",
        },
    ]
    regression = [{"retained": "1"}] * REGRESSION_SAMPLE
    p23 = {
        "same_base_before_status": "validation_failed",
        "after_status": "validation_failed",
        "after_n_solids": "2",
        "after_volume_mm3": "-6.0",
    }
    summary = {
        row["metric"]: row["value"]
        for row in _summary_rows(parts, regression, p23)
    }
    assert summary["target_parts"] == "2"
    assert summary["target_kernel_invalid"] == "1"
    assert summary["target_open_shell"] == "1"
    assert summary["after_exact_ok"] == "1"
    assert summary["gained_vs_same_base"] == "1"
    assert summary["lost_vs_same_base"] == "0"
    assert summary["gained_kernel_invalid"] == "1"
    assert summary["gained_open_shell"] == "0"
    assert summary["regression_retained"] == str(REGRESSION_SAMPLE)
    assert summary["p23_after_volume_mm3"] == "-6.0"
    print("selftest ok: target gain/loss flags and summary cells")
    return 0


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--build", action="store_true", help="write the committed CSV family"
    )
    parser.add_argument(
        "--check", action="store_true", help="check the committed family"
    )
    parser.add_argument(
        "--selftest", action="store_true", help="pure in-memory selftest"
    )
    parser.add_argument(
        "--write-manifests",
        type=Path,
        default=None,
        metavar="DIR",
        help="write the deterministic subset manifests to DIR",
    )
    parser.add_argument(
        "--run-dir",
        type=Path,
        default=DEFAULT_RUN_DIR,
        help="directory holding the runtime JSONL arms",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    if args.selftest:
        return _selftest()
    if args.write_manifests is not None:
        write_manifests(args.write_manifests)
    if args.build:
        build(args.run_dir.expanduser().resolve())
    if args.check:
        problems = check()
        if problems:
            for problem in problems:
                print(f"dyn-131 phase2 CSV check: {problem}", file=sys.stderr)
            return 1
        print("dyn-131 phase2 CSV check: ok")
    if not args.build and not args.check and not args.selftest and args.write_manifests is None:
        _parse_args(["--help"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
