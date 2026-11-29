#!/usr/bin/env python3
"""Run any in-process measurement with the dup-pin weld disabled
(honesty audit 2026-11-29, Phase 3.1).

The weld (:func:`catpart.geometry.composite._e0b_dup_pin`) infers
connectivity for curve-entry loops whose skip slots it pins to a preceding
written element. To measure what it is worth — and what it costs — this
wrapper replaces it, for the duration of one process, with the
conservative rule it relaxes: every dropped loop stays dropped
(``loops = 0``, ``refused = len(dropped)``, no triangle). No file under
``src/`` changes, so the ablated run is the same commit as its baseline.

Usage::

    ablate_dup_pin.py {baseline,ablated} fitness <manifest> <corpus-root> <fitness-dir>
    ablate_dup_pin.py {baseline,ablated} script <path.py> [args...]

``fitness`` runs :func:`catpart.fitness.runner.run_fitness` (engine
``python``, the only in-process engine) into ``<fitness-dir>`` — never the
repository's own ``fitness/`` — and prints the history row. ``script``
executes another in-process harness (e.g. the external-benchmark
``bench_pairs.py``) under the same switch. ``baseline`` runs unpatched
through the identical path, so the two outputs differ only by the weld.
"""

from __future__ import annotations

import json
import runpy
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from catpart.geometry import composite  # noqa: E402


def _no_weld(elements, points, written_rank, dropped, triangles):
    del elements, points, written_rank, triangles
    return {
        "triangles": [],
        "degenerate": 0,
        "split_skips": 0,
        "loops": 0,
        "refused": len(dropped),
    }


def main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[0] not in ("baseline", "ablated"):
        print(__doc__, file=sys.stderr)
        return 2
    mode, action, rest = argv[0], argv[1], argv[2:]
    if mode == "ablated":
        composite._e0b_dup_pin = _no_weld
    print(f"[ablate_dup_pin] mode={mode}", file=sys.stderr)
    if action == "fitness" and len(rest) == 3:
        from catpart.fitness.runner import run_fitness

        manifest, corpus_root, fitness_dir = map(Path, rest)
        fitness_dir.mkdir(parents=True, exist_ok=True)
        (fitness_dir / "history.jsonl").touch()
        row = run_fitness(manifest, corpus_root=corpus_root, fitness_dir=fitness_dir)
        print(json.dumps(row))
        return 0
    if action == "script" and rest:
        sys.argv = rest
        runpy.run_path(rest[0], run_name="__main__")
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
