#!/usr/bin/env python3
"""Frozen dyn-266 cProfile A/B harness for generic LM residual reuse.

Runs the five dyn-143 timeout parts, 300 s per part per arm, in fresh child
processes. Runtime profiles/STEP text stay under the user's state directory.
"""

from __future__ import annotations

import argparse
import cProfile
import csv
import hashlib
import importlib
import json
import os
import pstats
import resource
import signal
import subprocess
import sys
import time
import traceback
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
TRIAGE = ROOT / "scripts" / "triage"
PARTS = {
    "086a4effaab797795c9f52501173a8fd985ba251e8f66cc8696534cb5b3aeede": "corpus/Apoloo13/ASE_III/diseño_3d/modelos_originales/head.CATPart",
    "13bb5c0c49616ade04195bfe65e94473ef0e28eb8d3106a58dab8ada465b0e6f": "corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/SYSTEM/LedStrips_Smooth.CATPart",
    "34aebc45ad63927d75a8f6e93aa39d79fbf4f7316cefba91333fb3aa59f4d0fd": "corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/SYSTEM/LedStrips_GND_final.CATPart",
    "41e4f9c9cd83780a9464b459cecd62c9e1de68f2cda0241262eb9bac8bfca838": "corpus/Apoloo13/ASE_III/diseño_3d/frente/frente_&_cachetes.CATPart",
    "4d1b6c35efc860a1a9d3c3da1c3c0b9b07c7f52e5786074bbe05e0644fd39f23": "corpus/hssnadr/HTBX_01Ressources/02_MakingRessources/_CAO/SYSTEM/LedStrips_WorkFile.CATPart",
}
TIMEOUT_S = 300
MEM_LIMIT_KB = 8_000_000
DEFAULT_STATE = Path.home() / ".local/state/catpart-parser/dyn-266"


class HarnessTimeout(BaseException):
    """Unswallowable child timeout so cProfile and counters reach finally."""


def _write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    columns = list(rows[0]) if rows else []
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _child(args: argparse.Namespace) -> int:
    sys.path.insert(0, str(TRIAGE))
    memory_bytes = MEM_LIMIT_KB * 1024
    resource.setrlimit(resource.RLIMIT_AS, (memory_bytes, memory_bytes))
    import exact_step_emitter as emitter
    import catpart.brep.surface_fit as fit

    counters: dict[str, Any] = Counter()
    counters.update({"group_calls": 0, "triangles": 0, "unique_points": 0,
                     "seed_attempts": 0, "seeds": 0, "lm_calls": 0,
                     "lm_iterations": 0, "residual_evaluations": 0,
                     "group_rows": []})
    if args.patch:
        module_name, function_name = args.patch.split(":", 1)
        getattr(importlib.import_module(module_name), function_name)(
            fit, counters, reuse=args.reuse
        )

    stage_totals: Counter[str] = Counter()
    stage_calls: Counter[str] = Counter()
    stage_stack: list[str] = []
    def wrap_stage(module: Any, name: str, stage: str) -> None:
        original = getattr(module, name)
        def wrapped(*a, **kw):
            started = time.perf_counter()
            stage_stack.append(stage)
            try:
                return original(*a, **kw)
            finally:
                stage_stack.pop()
                stage_totals[stage] += time.perf_counter() - started
                stage_calls[stage] += 1
        setattr(module, name, wrapped)
    for module, name, stage in (
        (emitter, "export_mesh_with_faces", "mesh-export"),
        (emitter, "close_shells", "shell-closure"),
        (emitter, "refine_face_groups", "refine-face-groups"),
    ):
        if hasattr(module, name):
            wrap_stage(module, name, stage)

    group_names = ("fit_plane_group", "fit_cylinder_group", "fit_cone_group",
                   "fit_sphere_group", "fit_torus_group", "fit_revolution_group",
                   "fit_bspline_surface_group")
    def counted_group(name: str, original):
        def wrapped(vertices, group, *a, **kw):
            tris = getattr(group, "triangles", ())
            ids = {int(index) for tri in tris for index in tri}
            counters["group_calls"] += 1
            counters["triangles"] += len(tris)
            counters["unique_points"] += len(ids)
            group_row = {"fit": name, "triangles": len(tris),
                         "unique_points": len(ids), "seed_attempts": 0,
                         "seeds": 0, "lm_calls": 0, "lm_iterations": 0,
                         "residual_evaluations": 0}
            counters["group_rows"].append(group_row)
            return original(vertices, group, *a, **kw)
        return wrapped
    for name in group_names:
        if hasattr(fit, name):
            setattr(fit, name, counted_group(name, getattr(fit, name)))
    original_seed = fit._seed_search_attempts
    def seed_count(selected, scored):
        attempts = original_seed(selected, scored)
        counters["seed_attempts"] += len(attempts)
        counters["seeds"] += sum(map(len, attempts))
        if counters["group_rows"]:
            counters["group_rows"][-1]["seed_attempts"] += len(attempts)
            counters["group_rows"][-1]["seeds"] += sum(map(len, attempts))
        return attempts
    fit._seed_search_attempts = seed_count

    row: dict[str, Any] = {"part_id": args.part_id, "arm": args.arm,
                           "status": "error", "timeout_stage": "",
                           "wall_s": 0.0, "emit_s": 0.0, "step_sha256": "",
                           "step_bytes": 0, "faces": 0, "surfaces_json": "",
                           "counters_json": "", "stages_json": "", "groups_json": "[]",
        "functions_json": "", "error": "", "exact_validation": "",
        "provenance_json": ""}
    profiler = cProfile.Profile()
    started = time.perf_counter()
    def timeout(_signum, _frame): raise HarnessTimeout(f"capped at {TIMEOUT_S}s")
    signal.signal(signal.SIGALRM, timeout)
    signal.alarm(TIMEOUT_S)
    profiler.enable()
    try:
        export, vertices, triangles = emitter.emit_exact_step(Path(args.part_path))
        row["emit_s"] = time.perf_counter() - started
        signal.alarm(0)
        profiler.disable()
        row["status"] = "exact_ok" if export.refusal is None else "emitter_refused"
        step = export.step_text or ""
        row["step_sha256"] = hashlib.sha256(step.encode()).hexdigest() if step else ""
        row["step_bytes"] = len(step.encode())
        row["faces"] = len(export.faces)
        row["provenance_json"] = json.dumps(Counter(face.provenance for face in export.faces),
                                             sort_keys=True, separators=(",", ":"))
        if export.refusal is None and step:
            validate = emitter._load_validate_module()
            import tempfile
            validator = validate.PersistentOCCTValidator(
                occ_python=os.environ.get("CATPART_OCC_PYTHON")
            )
            try:
                with tempfile.TemporaryDirectory(prefix="dyn266-exact-") as directory:
                    step_path = Path(directory) / "part.stp"
                    step_path.write_text(step, encoding="utf-8")
                    with validator:
                        metric = validate.validate_exact_step(
                            validator, step_path,
                            vertices=[list(point) for point in vertices],
                            triangles=[list(triangle) for triangle in triangles],
                        )
                row["exact_validation"] = json.dumps(metric.to_dict(), sort_keys=True)
                row["status"] = "exact_ok" if metric.ok else "validation_failed"
            finally:
                validator.close()
        row["surfaces_json"] = json.dumps([
            {"entity": face.entity, "params": face.params,
             "provenance": face.provenance, "rms_mm": face.rms_mm,
             "max_mm": face.max_mm, "same_sense": face.same_sense}
            for face in export.faces
        ], sort_keys=True, separators=(",", ":"))
    except HarnessTimeout as exc:
        row["status"] = "timeout"
        row["error"] = str(exc)
        row["timeout_stage"] = stage_stack[-1] if stage_stack else ""
    except BaseException as exc:  # captured per-part to keep all five rows
        row["error"] = f"{type(exc).__name__}: {exc}"
        row["traceback"] = traceback.format_exc(limit=8)
    finally:
        signal.alarm(0)
        profiler.disable()
        row["wall_s"] = time.perf_counter() - started
        row["stages_json"] = json.dumps({k: {"calls": stage_calls[k], "seconds": stage_totals[k]}
                                           for k in sorted(stage_totals)}, sort_keys=True)
        row["counters_json"] = json.dumps(dict(counters), sort_keys=True)
        row["groups_json"] = json.dumps(counters.get("group_rows", []), sort_keys=True,
                                        separators=(",", ":"))
        stats = pstats.Stats(profiler)
        functions = []
        for (filename, line, name), values in stats.stats.items():
            cc, nc, tt, ct, _callers = values
            if any(token in filename for token in (
                "surface_fit.py", "exact_step_emitter.py", "shell_closure.py",
                "exact_solid.py", "geometry/export.py",
            )):
                functions.append({"function": name, "file": Path(filename).name,
                                  "line": line, "calls": nc, "self_s": tt, "cum_s": ct})
        functions.sort(key=lambda item: (-item["cum_s"], item["function"]))
        row["functions_json"] = json.dumps(functions, separators=(",", ":"))
        state = Path(args.state_dir)
        state.mkdir(parents=True, exist_ok=True)
        profiler.dump_stats(str(state / f"{args.part_id[:12]}-{args.arm}.prof"))
        with Path(args.row_out).open("w", encoding="utf-8") as handle:
            json.dump(row, handle, sort_keys=True)
            handle.write("\n")
    return 0


def _run(args: argparse.Namespace) -> int:
    root = Path(args.corpus_root)
    state = Path(args.state_dir)
    row_dir = state / "rows"
    row_dir.mkdir(parents=True, exist_ok=True)
    output: dict[str, dict[str, Any]] = {}
    for arm, reuse in (("baseline", "0"), ("variant", "1")):
        for index, (part_id, relative) in enumerate(PARTS.items(), 1):
            row_path = row_dir / f"{part_id[:12]}-{arm}.json"
            if row_path.exists() and not args.force:
                row = json.loads(row_path.read_text(encoding="utf-8"))
            else:
                command = [sys.executable, str(Path(__file__).resolve()), "--child",
                           "--part-id", part_id, "--part-path", str(root / relative),
                           "--arm", arm, "--patch", args.variant_patch, "--reuse", reuse,
                           "--state-dir", str(state),
                           "--row-out", str(row_path)]
                print(f"[{arm} {index}/5] {part_id[:12]}", flush=True)
                process = subprocess.Popen(command, cwd=ROOT, text=True,
                                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                           start_new_session=True)
                try:
                    stdout, _ = process.communicate(timeout=TIMEOUT_S + 30)
                    if stdout:
                        print(stdout, end="", flush=True)
                except subprocess.TimeoutExpired:
                    import signal as signal_module
                    os.killpg(process.pid, signal_module.SIGKILL)
                    stdout, _ = process.communicate()
                    if stdout:
                        print(stdout, end="", flush=True)
                    row = {"part_id": part_id, "arm": arm, "status": "timeout",
                           "timeout_stage": "watchdog", "wall_s": TIMEOUT_S + 30,
                           "step_sha256": "", "step_bytes": 0, "faces": 0,
                           "surfaces_json": "", "exact_validation": "",
                           "stages_json": "{}", "functions_json": "[]",
                           "counters_json": "{}", "groups_json": "[]",
                           "error": "parent watchdog killed child after 300 s + 30 s grace"}
                    row_path.write_text(json.dumps(row, sort_keys=True) + "\n", encoding="utf-8")
                if not row_path.exists():
                    row = {"part_id": part_id, "arm": arm, "status": "child-error",
                           "error": f"child exit {process.returncode}; no row"}
                else:
                    row = json.loads(row_path.read_text(encoding="utf-8"))
            output.setdefault(part_id, {})[arm] = row
    stage_rows = []
    function_rows = []
    counter_rows = []
    group_rows = []
    comparison_rows = []
    for part_id, arms in output.items():
        for arm, row in arms.items():
            stages = json.loads(row.get("stages_json", "{}"))
            for stage, data in stages.items():
                stage_rows.append({"part_id": part_id, "arm": arm, "stage": stage,
                                   "calls": data["calls"], "seconds": f'{data["seconds"]:.6f}'})
            for fn in json.loads(row.get("functions_json", "[]")):
                function_rows.append({"part_id": part_id, "arm": arm, **fn})
            counters = json.loads(row.get("counters_json", "{}"))
            counter_rows.append({"part_id": part_id, "arm": arm,
                                 **{key: value for key, value in counters.items()
                                    if key != "group_rows"}})
            for index, group in enumerate(json.loads(row.get("groups_json", "[]"))):
                group_rows.append({"part_id": part_id, "arm": arm,
                                   "group_index": index, **group})
        before, after = arms.get("baseline", {}), arms.get("variant", {})
        complete = before.get("status") == after.get("status") == "exact_ok"
        equal = complete and before.get("surfaces_json") == after.get("surfaces_json") \
            and before.get("step_sha256") == after.get("step_sha256") \
            and before.get("step_bytes") == after.get("step_bytes")
        comparison_rows.append({"part_id": part_id,
                                "baseline_status": before.get("status", "missing"),
                                "variant_status": after.get("status", "missing"),
                                "both_complete": str(complete).lower(),
                                "entities_params_provenance_metrics_equal": str(
                                    complete and before.get("surfaces_json") == after.get("surfaces_json")).lower(),
                                "step_exact_equal": str(complete and before.get("step_sha256") == after.get("step_sha256")
                                                        and before.get("step_bytes") == after.get("step_bytes")).lower(),
                                "equivalent": str(bool(equal)).lower(),
                                "equivalence_claim": "proven" if complete and equal else
                                    "not-proven-timeout" if before.get("status") == "timeout" or after.get("status") == "timeout"
                                    else "not-proven-incomplete"})
    data = ROOT / "docs/evidence/data"
    _write_csv(data / "dyn-266-refine-ab-stages.csv", stage_rows)
    _write_csv(data / "dyn-266-refine-ab-functions.csv", function_rows)
    _write_csv(data / "dyn-266-refine-ab-counters.csv", counter_rows)
    _write_csv(data / "dyn-266-refine-ab-groups.csv", group_rows)
    _write_csv(data / "dyn-266-refine-ab-equivalence.csv", comparison_rows)
    print(f"wrote dyn-266 CSVs under {data}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--corpus-root", default="/home/alan/dev/catpart-corpus")
    parser.add_argument("--state-dir", default=str(DEFAULT_STATE))
    parser.add_argument("--variant-patch", default="dyn266_reuse_residuals_patch:install")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--child", action="store_true")
    parser.add_argument("--part-id")
    parser.add_argument("--part-path")
    parser.add_argument("--arm")
    parser.add_argument("--patch", default="")
    parser.add_argument("--reuse", type=lambda value: value == "1", default=False)
    parser.add_argument("--row-out")
    args = parser.parse_args()
    if args.child:
        return _child(args)
    return _run(args)


if __name__ == "__main__":
    raise SystemExit(main())
