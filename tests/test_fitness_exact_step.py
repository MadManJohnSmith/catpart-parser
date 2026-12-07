"""The additive, NON-GATING ``exact_step`` block of the fitness report (cp-12).

Pinned contracts:

- the block is ``None`` (and no subprocess runs) when the measurement is
  disabled or the OCCT interpreter / validator script is absent;
- when enabled it emits exact STEP per eligible part and validates the
  whole batch through ONE ``exact_step_validate.py --batch-jsonl``
  subprocess, aggregating the per-part outcomes into a schema-valid block;
- it NEVER feeds ``scalars``, ``accepted`` or ``no_regret``: a block
  falling 5 -> 0, rising 0 -> 5 or turning ``None`` leaves the gate
  decisions identical;
- emitter exceptions and validator crashes/malformed output become clean
  ``refusals`` entries, never an aborted run;
- one OCCT-gated integration test drives a real planar exact STEP through
  the real validator via ``run_fitness``.

The fixture corpus and helpers are shared with ``test_fitness_runner``.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from catpart.brep.exact_types import ExactStepExport
from catpart.fitness.runner import run_fitness
from catpart.schema import load_schema
from catpart.schema.validate import validate
from test_fitness_runner import (
    clean_bytes,
    manifest_row,
    write_manifest,
    write_mini_corpus,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
VALIDATOR = REPO_ROOT / "scripts" / "triage" / "exact_step_validate.py"
REPORT_SCHEMA = load_schema("fitness-report-v0")


def occ_python() -> Path:
    return Path.home() / ".local" / "share" / "catpart-occ" / "bin" / "python"


def occ_available() -> bool:
    return occ_python().is_file()


requires_occt = pytest.mark.skipif(not occ_available(), reason="OCCT venv not installed")


def passing_l2() -> dict:
    """An L2-pass record with a non-null mesh (the exact-STEP eligibility gate)."""
    return {
        "status": "pass",
        "error_class": None,
        "error": None,
        "failed_check": None,
        "vertex_count": 8,
        "triangle_count": 12,
        "degenerate_triangle_count": 0,
        "mesh": {
            "manifold": True,
            "closed": True,
            "oriented": True,
            "boundary_edge_count": 0,
        },
        "bounding_box": {"min": [0.0, 0.0, 0.0], "max": [10.0, 10.0, 10.0]},
        "warnings": [],
        "quality": None,
    }


def full_block(parts_exact: int) -> dict:
    """A schema-valid ``exact_step`` block with a chosen exact-parts count."""
    dev_exact = min(parts_exact, 3)
    ho_exact = max(0, parts_exact - 3)
    return {
        "solids": parts_exact,
        "parts": 5,
        "parts_eligible": 5,
        "parts_exact": parts_exact,
        "by_split": {
            "dev": {
                "parts": 3,
                "parts_eligible": 3,
                "parts_exact": dev_exact,
                "solids": dev_exact,
            },
            "held-out": {
                "parts": 2,
                "parts_eligible": 2,
                "parts_exact": ho_exact,
                "solids": ho_exact,
            },
        },
        "by_surface": {"PLANE": 6 * parts_exact} if parts_exact else {},
        "by_provenance": {"decoded": 6 * parts_exact} if parts_exact else {},
        "refusals": {},
    }


def run_and_read_report(tmp_path: Path, **kwargs) -> tuple[dict, dict]:
    row = run_fitness(tmp_path / "manifests" / "corpus-manifest.csv", **kwargs)
    report = json.loads((tmp_path / "fitness" / row["report"]).read_text(encoding="utf-8"))
    return row, report


def fake_tools(tmp_path: Path) -> tuple[Path, Path]:
    """Existing dummy occ interpreter and validator script (existence only)."""
    occ = tmp_path / "occ-python"
    occ.write_text("#!/bin/sh\n", encoding="utf-8")
    script = tmp_path / "exact_step_validate.py"
    script.write_text("# fake validator\n", encoding="utf-8")
    return occ, script


# --- (a) missing OCCT interpreter -> null, no subprocess ---------------------


def test_missing_occ_python_records_null(
    tmp_path: Path, build_catpart, monkeypatch
) -> None:
    write_mini_corpus(tmp_path, build_catpart)

    def forbidden(*args, **kwargs):  # pragma: no cover - must not run
        raise AssertionError("no subprocess may run without an OCCT interpreter")

    monkeypatch.setattr("catpart.fitness.runner.subprocess.run", forbidden)
    _row, report = run_and_read_report(
        tmp_path, occ_python=tmp_path / "missing-occ", validator_script=VALIDATOR
    )
    assert report["exact_step"] is None
    validate(report, REPORT_SCHEMA)


# --- (b) explicitly disabled -> null ----------------------------------------


def test_include_exact_step_false_records_null(
    tmp_path: Path, build_catpart, monkeypatch
) -> None:
    write_mini_corpus(tmp_path, build_catpart)

    def forbidden(*args, **kwargs):  # pragma: no cover - must not run
        raise AssertionError("no subprocess may run when the block is disabled")

    monkeypatch.setattr("catpart.fitness.runner.subprocess.run", forbidden)
    _row, report = run_and_read_report(
        tmp_path,
        include_exact_step=False,
        occ_python=occ_python(),
        validator_script=VALIDATOR,
    )
    assert report["exact_step"] is None
    validate(report, REPORT_SCHEMA)


# --- (c) synthetic batch fully populates the block ---------------------------


def test_synthetic_batch_populates_the_block(
    tmp_path: Path, build_catpart, monkeypatch
) -> None:
    write_mini_corpus(tmp_path, build_catpart)
    occ, script = fake_tools(tmp_path)

    monkeypatch.setattr(
        "catpart.fitness.runner._measure_l2",
        lambda file_path, out_path: passing_l2(),
    )
    monkeypatch.setattr(
        "catpart.fitness.runner._exact_step_export",
        lambda file_path: (
            ExactStepExport("<STEP/>"),
            [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]],
            [[0, 1, 2]],
        ),
    )
    commands: list[list[str]] = []

    def fake_run(command, **kwargs):
        commands.append(command)
        batch = Path(command[command.index("--batch-jsonl") + 1])
        out = Path(command[command.index("--out-jsonl") + 1])
        ids = [json.loads(line)["id"] for line in batch.read_text().splitlines()]
        rows = []
        for position, item_id in enumerate(ids):
            if position < 3:
                rows.append(
                    {
                        "id": item_id,
                        "ok": True,
                        "n_solids": 1,
                        "by_surface": {"PLANE": 6},
                        "by_provenance": {"decoded": 6},
                        "refusal": None,
                    }
                )
            else:
                rows.append(
                    {
                        "id": item_id,
                        "ok": False,
                        "n_solids": 0,
                        "by_surface": {},
                        "by_provenance": {},
                        "refusal": "rule2: solids=0 valid=False",
                    }
                )
        out.write_text("\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8")
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr("catpart.fitness.runner.subprocess.run", fake_run)
    _row, report = run_and_read_report(
        tmp_path, occ_python=occ, validator_script=script
    )

    block = report["exact_step"]
    assert block["parts"] == 5
    assert block["parts_eligible"] == 5
    assert block["parts_exact"] == 3
    assert block["solids"] == 3
    assert block["by_split"]["dev"] == {
        "parts": 3,
        "parts_eligible": 3,
        "parts_exact": 3,
        "solids": 3,
    }
    assert block["by_split"]["held-out"] == {
        "parts": 2,
        "parts_eligible": 2,
        "parts_exact": 0,
        "solids": 0,
    }
    assert block["by_surface"] == {"PLANE": 18}
    assert block["by_provenance"] == {"decoded": 18}
    assert block["refusals"] == {"rule2": 2}
    validate(report, REPORT_SCHEMA)

    # Exactly ONE validator subprocess, carrying the interpreter explicitly.
    assert len(commands) == 1
    command = commands[0]
    assert "--batch-jsonl" in command and "--out-jsonl" in command
    assert command[command.index("--occ-python") + 1] == str(occ)


# --- (d) no-gate: exact_step never moves accepted/no_regret ------------------


def test_exact_step_is_never_a_gate(
    tmp_path: Path, build_catpart, monkeypatch
) -> None:
    write_mini_corpus(tmp_path, build_catpart)
    sequence = iter([5, 0, 5, None])

    def fake_block(results, corpus_root, *, occ_python, validator_script, include_exact_step):
        value = next(sequence)
        return None if value is None else full_block(value)

    monkeypatch.setattr("catpart.fitness.runner._exact_step_block", fake_block)

    rows = [
        run_fitness(tmp_path / "manifests" / "corpus-manifest.csv")
        for _ in range(4)
    ]
    blocks = [full_block(v) if v is not None else None for v in (5, 0, 5, None)]

    # The gate decisions are those of a flat L1/L2/L3 corpus: baseline
    # accepted, every later run rejected for "dev did not rise", no matter
    # what exact_step did (5 -> 0, 0 -> 5 or -> None).
    assert rows[0]["accepted"] is True
    for row in rows[1:]:
        assert row["accepted"] is False
        assert row["no_regret"]["reason"] == "dev did not rise"
        assert row["no_regret"]["dev_rose"] is False
        assert row["no_regret"]["held_out_fell"] is False

    # 0 -> 5 changed nothing: the run with exact_step=5 is as rejected as
    # the one with 0, and both carry the same scalars.
    assert rows[1]["no_regret"] == rows[2]["no_regret"]
    assert rows[1]["scalars"] == rows[2]["scalars"]
    assert rows[3]["no_regret"] == rows[1]["no_regret"]
    assert blocks[1] is not None and blocks[1]["parts_exact"] == 0


# --- (e) resilience: emitter exceptions and validator failures --------------


def test_emitter_exception_becomes_a_refusal(
    tmp_path: Path, build_catpart, monkeypatch
) -> None:
    write_mini_corpus(tmp_path, build_catpart)
    occ, script = fake_tools(tmp_path)

    monkeypatch.setattr(
        "catpart.fitness.runner._measure_l2",
        lambda file_path, out_path: passing_l2(),
    )

    def broken_export(file_path):
        raise RuntimeError("emitter exploded")

    monkeypatch.setattr("catpart.fitness.runner._exact_step_export", broken_export)

    def forbidden(*args, **kwargs):  # pragma: no cover - no item survives
        raise AssertionError("no subprocess may run when every emission failed")

    monkeypatch.setattr("catpart.fitness.runner.subprocess.run", forbidden)
    _row, report = run_and_read_report(
        tmp_path, occ_python=occ, validator_script=script
    )

    block = report["exact_step"]
    assert block["parts_eligible"] == 5
    assert block["parts_exact"] == 0
    assert block["refusals"] == {"emit-crash:RuntimeError": 5}
    validate(report, REPORT_SCHEMA)


def test_validator_crash_and_malformed_output_become_refusals(
    tmp_path: Path, build_catpart, monkeypatch
) -> None:
    write_mini_corpus(tmp_path, build_catpart)
    occ, script = fake_tools(tmp_path)

    monkeypatch.setattr(
        "catpart.fitness.runner._measure_l2",
        lambda file_path, out_path: passing_l2(),
    )
    monkeypatch.setattr(
        "catpart.fitness.runner._exact_step_export",
        lambda file_path: (ExactStepExport("<STEP/>"), [], []),
    )

    def crashing_run(command, **kwargs):
        out = Path(command[command.index("--out-jsonl") + 1])
        # A torn line plus a row with no id: both are malformed.
        out.write_text('{"id": 0, "ok": tr\n{"ok": true}\n', encoding="utf-8")
        return subprocess.CompletedProcess(command, 3, "", "boom")

    monkeypatch.setattr("catpart.fitness.runner.subprocess.run", crashing_run)
    _row, report = run_and_read_report(
        tmp_path, occ_python=occ, validator_script=script
    )

    block = report["exact_step"]
    assert block["parts_exact"] == 0
    assert block["refusals"]["validator-exit:3"] == 1
    assert block["refusals"]["validator-malformed"] == 2
    validate(report, REPORT_SCHEMA)


# --- (f) real OCCT integration over a planar exact STEP ---------------------


@requires_occt
def test_real_occt_validates_an_exact_planar_step(
    tmp_path: Path, build_catpart, monkeypatch
) -> None:
    from test_exact_step_validate import cube_mesh, cube_step

    entries = [
        ("dev-part", "dev", clean_bytes(build_catpart)),
        ("ho-part", "held-out", clean_bytes(build_catpart, payload=b"\x11\x22\x33\x44" * 8)),
    ]
    for name, _split, data in entries:
        target = tmp_path / "corpus" / "fixture" / "parts" / f"{name}.CATPart"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    manifest_path = write_manifest(
        tmp_path, [manifest_row(name, split, data) for name, split, data in entries]
    )

    monkeypatch.setattr(
        "catpart.fitness.runner._measure_l2",
        lambda file_path, out_path: passing_l2(),
    )

    def exact_export(file_path):
        vertices, triangles = cube_mesh()
        return ExactStepExport(cube_step()), vertices, triangles

    monkeypatch.setattr("catpart.fitness.runner._exact_step_export", exact_export)

    row = run_fitness(manifest_path, occ_python=occ_python(), validator_script=VALIDATOR)
    report = json.loads((tmp_path / "fitness" / row["report"]).read_text(encoding="utf-8"))
    block = report["exact_step"]
    assert block["parts"] == 2
    assert block["parts_eligible"] == 2
    assert block["parts_exact"] == 2
    assert block["solids"] == 2
    assert block["by_surface"] == {"PLANE": 12}
    assert block["by_provenance"] == {"decoded": 12}
    assert block["refusals"] == {}
    validate(report, REPORT_SCHEMA)
