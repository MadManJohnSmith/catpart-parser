#!/usr/bin/env python3
"""Profile the exact-STEP emitter and prove equivalence (dyn-40).

Problem the script measures: the wave-5 full-``dev`` run
(``docs/evidence/2026-12-07-exact-step-wave5-dev-run.md``) recorded four
emitter timeouts (300 s cap) and three OCCT-worker timeouts (60 s worker
cap), a runtime regression on large open meshes.  This tool isolates the
stage and the function responsible, and later re-runs part sets to prove
that a change kept the emitted output identical.

Subcommands
-----------

``select``
    Print the deterministic part selections (timeout parts, slow sample,
    equivalence sample) derived from a wave parts CSV.

``run``
    Run one selection through the production emitter adapter
    (``exact_step_emitter:emit_exact_step``) one part at a time, holding
    the machine-wide corpus lock (``/tmp/catpart-corpus-run.lock``) unless
    ``--no-lock`` is given (the fleet policy allows skipping it for runs
    of at most 40 parts), with ``RLIMIT_AS`` set to the documented
    8,000,000 KiB cap in the child.  Each part runs in a fresh child with
    ``SIGALRM`` timeouts and writes one JSON row (stage timers + optional
    cProfile/py-spy data) to the output JSONL.

``aggregate``
    Turn run JSONL rows into the committed CSVs
    (``emitter-timeouts-stage-times.csv``, ``emitter-timeouts-hotspots.csv``).

``equivalence``
    Compare two run JSONLs (before/after arms) on part status, face count
    and STEP-text SHA-256 and write ``emitter-timeouts-equivalence.csv``.

Profiling modes (``--profiler``): ``stages`` (wall-clock stage timers
only), ``cprofile`` (stage timers + cProfile function table), ``pyspy``
(stage timers, with the child launched under ``py-spy record``; the
speedscope file is parsed at aggregation time) and ``auto`` (py-spy when
the recorded wave emit time is above ``--pyspy-above-s``, cProfile
otherwise).  Every mode records the same stage timers, so the stage-time
CSV is comparable across modes; the hotspot CSV labels each row's
source.

Stage attribution is done by wrapping the module-level callables the
production pipeline dispatches through (``export_mesh_with_faces``,
``close_shells``, ``refine_face_groups``, each ``fit_*_group`` family,
``_split_components``, ``_merge_groups``, ``extract_closed_components``,
``render_exact_solid_step`` and the OCCT validator).  Family timers are
inclusive: the torus fitter calls the cone/sphere fits on the same group,
so a torus call also counts inside cone/sphere.  That nesting is stated
in the note; the stage totals are not summed into a single number.
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import fcntl
import hashlib
import json
import math
import os
import random
import resource
import signal
import subprocess
import sys
import time
import traceback
from pathlib import Path
from typing import Any, Iterable, Iterator, Sequence

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
DEFAULT_PARTS_CSV = DATA / "exact-step-wave5-dev-parts.csv"
DEFAULT_CORPUS_ROOT = Path("/home/alan/dev/catpart-corpus")
DEFAULT_STATE_DIR = Path.home() / ".local" / "state" / "catpart-parser" / "dyn-40"
DEFAULT_LOCK = Path("/tmp/catpart-corpus-run.lock")
DEFAULT_SEED = 20261207
DEFAULT_MEM_KB = 8_000_000
DEFAULT_TIMEOUT_S = 600.0
SLOW_SAMPLE_SIZE = 25
EQUIVALENCE_SAMPLE_SIZE = 60
P95_METHOD = "nearest-rank"

#: Stages attributed in the child.  ``(stage, module, attribute)`` and the
#: module of the production adapter is imported by its file name.
STAGE_TARGETS: tuple[tuple[str, str, str], ...] = (
    ("mesh-export", "exact_step_emitter", "export_mesh_with_faces"),
    ("shell-closure", "exact_step_emitter", "close_shells"),
    ("refine-face-groups", "exact_step_emitter", "refine_face_groups"),
    ("fit:plane", "catpart.brep.surface_fit", "fit_plane_group"),
    ("fit:cylinder", "catpart.brep.surface_fit", "fit_cylinder_group"),
    ("fit:cone", "catpart.brep.surface_fit", "fit_cone_group"),
    ("fit:sphere", "catpart.brep.surface_fit", "fit_sphere_group"),
    ("fit:torus", "catpart.brep.surface_fit", "fit_torus_group"),
    ("fit:bspline-match", "catpart.brep.surface_fit", "match_decoded_bspline_group"),
    ("split-components", "catpart.brep.surface_fit", "_split_components"),
    ("merge-groups", "catpart.brep.surface_fit", "_merge_groups"),
    ("exact-solid-build", "catpart.brep.exact_solid", "extract_closed_components"),
    ("step-render", "catpart.brep.exact_solid", "render_exact_solid_step"),
)

STAGE_COLUMNS = (
    "part_id",
    "selection",
    "profiler",
    "status",
    "refusal",
    "timed_out",
    "timeout_stage",
    "stage",
    "calls",
    "total_ms",
)

HOTSPOT_COLUMNS = (
    "rank",
    "kind",
    "hotspot",
    "file",
    "line",
    "stage",
    "sources",
    "parts",
    "inclusive_s",
    "self_s",
    "note",
)

EQUIVALENCE_COLUMNS = (
    "part_id",
    "selection",
    "status_before",
    "status_after",
    "faces_before",
    "faces_after",
    "step_sha256_before",
    "step_sha256_after",
    "identical",
    "detail",
)


class PartTimeout(TimeoutError):
    """The child exceeded its per-part wall-clock cap."""


# ---------------------------------------------------------------------------
# Small shared helpers
# ---------------------------------------------------------------------------


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _fmt(value: float | None) -> str:
    if value is None:
        return ""
    return f"{value:.6f}"


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if not path.is_file():
        return rows
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def _append_jsonl(path: Path, row: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, sort_keys=True) + "\n")
        handle.flush()


def _write_csv(
    path: Path, header: Sequence[str], rows: Sequence[Sequence[Any]]
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)


def _mem_available_mb() -> int | None:
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) // 1024
    except OSError:
        return None
    return None


@contextlib.contextmanager
def _corpus_lock(path: Path | None) -> Iterator[None]:
    if path is None:
        yield
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


# ---------------------------------------------------------------------------
# Selection
# ---------------------------------------------------------------------------


def _read_parts(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _float_cell(row: dict[str, str], key: str) -> float | None:
    value = (row.get(key) or "").strip()
    if not value:
        return None
    try:
        return float(value)
    except ValueError:
        return None


def _is_timeout_row(row: dict[str, str]) -> bool:
    return (row.get("primary_cause") or "").strip() in {"timeout", "worker"}


def _is_passing_row(row: dict[str, str]) -> bool:
    """A part the runner completed (no harness timeout / worker restart)."""
    return not _is_timeout_row(row) and (row.get("status") or "") != "error"


def nearest_rank_p95(values: Sequence[float]) -> float:
    """Nearest-rank 95th percentile (the convention of the wave notes)."""
    ordered = sorted(values)
    if not ordered:
        return math.nan
    rank = max(1, math.ceil(0.95 * len(ordered)))
    return ordered[rank - 1]


def _seeded_sample(
    rows: list[dict[str, str]], count: int, seed: int
) -> list[dict[str, str]]:
    ordered = sorted(rows, key=lambda row: row["sha256"])
    if count >= len(ordered):
        return ordered
    picked = random.Random(seed).sample(ordered, count)
    return sorted(picked, key=lambda row: row["sha256"])


def select_parts(
    rows: list[dict[str, str]],
    selection: str,
    *,
    seed: int = DEFAULT_SEED,
    limit: int | None = None,
    offset: int = 0,
    part_ids: Sequence[str] = (),
) -> list[dict[str, str]]:
    """Deterministic part selection over a wave parts CSV."""
    if selection == "timeouts":
        chosen = [row for row in rows if _is_timeout_row(row)]
        chosen.sort(key=lambda row: (row["primary_cause"], row["sha256"]))
    elif selection == "slow-sample":
        emits = [
            value
            for value in (_float_cell(row, "emit_ms") for row in rows)
            if value is not None
        ]
        cutoff = nearest_rank_p95(emits)
        pool = [
            row
            for row in rows
            if _is_passing_row(row) and (_float_cell(row, "emit_ms") or 0.0) >= cutoff
        ]
        chosen = _seeded_sample(pool, SLOW_SAMPLE_SIZE, seed)
    elif selection == "equivalence-sample":
        pool = [row for row in rows if _is_passing_row(row)]
        chosen = _seeded_sample(pool, EQUIVALENCE_SAMPLE_SIZE, seed)
    elif selection == "all-passing":
        chosen = sorted(
            (row for row in rows if _is_passing_row(row)), key=lambda row: row["sha256"]
        )
    elif selection == "manual":
        wanted = {part_id[:12] for part_id in part_ids}
        by_prefix = {row["sha256"][:12]: row for row in rows}
        missing = sorted(wanted - set(by_prefix))
        if missing:
            raise SystemExit(f"unknown part id prefixes: {missing}")
        chosen = [by_prefix[prefix] for prefix in sorted(wanted)]
    else:
        raise SystemExit(f"unknown selection {selection!r}")
    if offset:
        chosen = chosen[offset:]
    if limit is not None:
        chosen = chosen[:limit]
    return chosen


def _selection_rows(args: argparse.Namespace) -> list[dict[str, str]]:
    rows = _read_parts(Path(args.parts_csv))
    if args.selection == "manual" and not args.part_id:
        raise SystemExit("--selection manual needs at least one --part-id")
    chosen = select_parts(
        rows,
        args.selection,
        seed=args.seed,
        limit=args.limit,
        offset=args.offset,
        part_ids=args.part_id,
    )
    for row in chosen:
        row["_selection"] = args.selection
    return chosen


# ---------------------------------------------------------------------------
# Child: stage timers + profilers
# ---------------------------------------------------------------------------


class _StageRecorder:
    def __init__(self) -> None:
        self.totals: dict[str, float] = {}
        self.calls: dict[str, int] = {}
        self.stack: list[str] = []

    def wrap(self, module: Any, attribute: str, stage: str) -> None:
        original = getattr(module, attribute)

        def wrapper(*args: Any, **kwargs: Any) -> Any:
            self.stack.append(stage)
            started = time.perf_counter()
            try:
                return original(*args, **kwargs)
            finally:
                elapsed = time.perf_counter() - started
                self.totals[stage] = self.totals.get(stage, 0.0) + elapsed
                self.calls[stage] = self.calls.get(stage, 0) + 1
                self.stack.pop()

        wrapper.__name__ = getattr(original, "__name__", attribute)
        wrapper.__doc__ = getattr(original, "__doc__", None)
        setattr(module, attribute, wrapper)

    def rows(self) -> list[dict[str, Any]]:
        return [
            {
                "stage": stage,
                "calls": self.calls[stage],
                "total_ms": self.totals[stage] * 1000.0,
            }
            for stage in sorted(
                self.totals, key=lambda name: (-self.totals[name], name)
            )
        ]


def _cprofile_rows(profile_path: Path) -> list[dict[str, Any]]:
    import pstats

    stats = pstats.Stats(str(profile_path))
    entries: list[dict[str, Any]] = []
    for (filename, line, name), (
        _cc,
        ncalls,
        _tt,
        cumtime,
        _callers,
    ) in stats.stats.items():
        tottime = stats.stats[(filename, line, name)][2]
        entries.append(
            {
                "function": name,
                "file": filename,
                "line": line,
                "ncalls": ncalls,
                "cum_s": cumtime,
                "self_s": tottime,
            }
        )
    entries.sort(key=lambda item: (-item["cum_s"], item["function"], item["file"]))
    return entries[:80]


def _child(args: argparse.Namespace) -> int:
    script_dir = Path(__file__).resolve().parent
    if str(script_dir) not in sys.path:
        sys.path.insert(0, str(script_dir))

    # RLIMIT_AS first: every later allocation is capped.
    mem_bytes = int(args.mem_limit_kb) * 1024
    resource.setrlimit(resource.RLIMIT_AS, (mem_bytes, mem_bytes))

    import exact_step_emitter as emitter
    import catpart.brep.exact_solid as exact_solid
    import catpart.brep.surface_fit as surface_fit
    import catpart.brep.shell_closure as shell_closure
    import catpart.geometry.export as geometry_export

    recorder = _StageRecorder()
    modules = {
        "exact_step_emitter": emitter,
        "catpart.brep.surface_fit": surface_fit,
        "catpart.brep.exact_solid": exact_solid,
        "catpart.brep.shell_closure": shell_closure,
        "catpart.geometry.export": geometry_export,
    }
    # Import exact_types so the adapter's dataclasses are loaded before wrapping.
    for stage, module_name, attribute in STAGE_TARGETS:
        module = modules[module_name]
        if hasattr(module, attribute):
            recorder.wrap(module, attribute, stage)

    def _raise(_signum: int, _frame: Any) -> None:
        raise PartTimeout(f"exceeded {args.timeout_s:g}s")

    signal.signal(signal.SIGALRM, _raise)
    signal.setitimer(signal.ITIMER_REAL, float(args.timeout_s), 5.0)

    row: dict[str, Any] = {
        "part_id": args.part_id,
        "rel_path": args.rel_path,
        "selection": args.selection,
        "profiler": args.profiler,
        "timeout_s": args.timeout_s,
        "timed_out": False,
        "timeout_stage": None,
        "status": "error",
        "refusal": None,
        "wall_ms": None,
        "emit_ms": None,
        "validate_ms": None,
        "n_faces": None,
        "by_surface": {},
        "step_bytes": None,
        "step_sha256": None,
        "stages": [],
    }
    profiler = None
    if args.profiler == "cprofile":
        import cProfile

        profiler = cProfile.Profile()
        profiler.enable()
    started = time.perf_counter()
    try:
        export, vertices, triangles = emitter.emit_exact_step(
            Path(args.part_path),
            **(
                {}
                if args.fit_budget_triangles is None
                else {"fit_budget_triangles": args.fit_budget_triangles}
            ),
        )
        row["emit_ms"] = (time.perf_counter() - started) * 1000.0
        row["refusal"] = export.refusal
        row["n_faces"] = len(export.faces)
        by_surface: dict[str, int] = {}
        for face in export.faces:
            entity = getattr(face, "entity", None) or "unknown"
            by_surface[entity] = by_surface.get(entity, 0) + 1
        row["by_surface"] = by_surface
        step_text = export.step_text or ""
        row["step_bytes"] = len(step_text)
        row["step_sha256"] = _sha256_text(step_text) if step_text else None
        row["status"] = "exact_ok" if export.refusal is None else "emitter_refused"
        if args.validate and export.refusal is None and step_text:
            validation, validate_ms = _validate_in_child(
                emitter, export, vertices, triangles, args.occ_python
            )
            row["validate_ms"] = validate_ms
            row["validation"] = validation
    except PartTimeout:
        row["timed_out"] = True
        row["timeout_stage"] = recorder.stack[-1] if recorder.stack else None
        row["status"] = "timeout"
        row["wall_ms"] = (time.perf_counter() - started) * 1000.0
    except Exception as exc:  # noqa: BLE001 - a child failure is a row, not a crash
        row["status"] = "child-error"
        row["refusal"] = f"{type(exc).__name__}: {exc}"
        row["traceback"] = traceback.format_exc(limit=6)
        row["wall_ms"] = (time.perf_counter() - started) * 1000.0
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0.0)
        if profiler is not None:
            profiler.disable()
            profile_path = (
                Path(args.state_dir) / "profiles" / f"{args.part_id[:12]}-cprofile.prof"
            )
            profile_path.parent.mkdir(parents=True, exist_ok=True)
            profiler.dump_stats(str(profile_path))
            row["cprofile_path"] = str(profile_path)
            row["functions"] = _cprofile_rows(profile_path)
        if row["wall_ms"] is None:
            row["wall_ms"] = (time.perf_counter() - started) * 1000.0
        stages = recorder.rows()
        if row.get("validate_ms") is not None:
            stages.append(
                {"stage": "occt-validate", "calls": 1, "total_ms": row["validate_ms"]}
            )
        row["stages"] = stages
        try:
            row["max_rss_mb"] = (
                resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0
            )
        except Exception:  # noqa: BLE001 - best effort
            row["max_rss_mb"] = None
        _append_jsonl(Path(args.row_out), row)
    return 0


def _validate_in_child(
    emitter: Any,
    export: Any,
    vertices: Any,
    triangles: Any,
    occ_python: str | None,
) -> tuple[dict[str, Any], float]:
    """Run the production OCCT metric and time the worker round-trip."""
    validate = emitter._load_validate_module()
    try:
        validator = validate.PersistentOCCTValidator(occ_python=occ_python)
    except Exception as exc:  # noqa: BLE001 - missing OCCT is a reported skip
        return {"ok": False, "refusal": f"occt-unavailable: {exc}"}, 0.0
    import tempfile

    started = time.perf_counter()
    try:
        with tempfile.TemporaryDirectory(prefix="dyn40-profile-") as directory:
            step_path = Path(directory) / "part.stp"
            step_path.write_text(export.step_text, encoding="utf-8")
            with validator:
                result = validate.validate_exact_step(
                    validator,
                    step_path,
                    vertices=[list(vertex) for vertex in vertices],
                    triangles=[list(triangle) for triangle in triangles],
                )
    except Exception as exc:  # noqa: BLE001 - validation defects are rows
        return (
            {"ok": False, "refusal": f"validation-failed:{type(exc).__name__}: {exc}"},
            (time.perf_counter() - started) * 1000.0,
        )
    finally:
        validator.close()
    return result.to_dict(), (time.perf_counter() - started) * 1000.0


# ---------------------------------------------------------------------------
# Parent: run one selection
# ---------------------------------------------------------------------------


def _child_command(
    args: argparse.Namespace,
    row: dict[str, str],
    profiler: str,
    row_out: Path,
    state_dir: Path,
) -> list[str]:
    part_path = Path(args.corpus_root) / row["local_path"]
    command = [
        sys.executable,
        str(Path(__file__).resolve()),
        "_child",
        "--part-id",
        row["sha256"],
        "--rel-path",
        row["local_path"],
        "--part-path",
        str(part_path),
        "--selection",
        row.get("_selection", args.selection),
        "--profiler",
        profiler,
        "--timeout-s",
        str(args.timeout_s),
        "--mem-limit-kb",
        str(args.mem_limit_kb),
        "--row-out",
        str(row_out),
        "--state-dir",
        str(state_dir),
    ]
    if args.validate:
        command.append("--validate")
    if args.occ_python:
        command.extend(["--occ-python", args.occ_python])
    if args.fit_budget_triangles is not None:
        command.extend(["--fit-budget-triangles", str(args.fit_budget_triangles)])
    if profiler == "pyspy":
        speedscope = state_dir / "profiles" / f"{row['sha256'][:12]}-pyspy.json"
        speedscope.parent.mkdir(parents=True, exist_ok=True)
        command = [
            str(Path(sys.executable).with_name("py-spy")),
            "record",
            "--format",
            "speedscope",
            "--rate",
            str(args.pyspy_rate),
            "-o",
            str(speedscope),
            "--",
        ] + command
    return command


def _choose_profiler(args: argparse.Namespace, row: dict[str, str]) -> str:
    if args.profiler != "auto":
        return args.profiler
    emit = _float_cell(row, "emit_ms")
    if emit is not None and emit >= args.pyspy_above_s * 1000.0:
        return "pyspy"
    return "cprofile"


def _run_selection(args: argparse.Namespace) -> int:
    rows = _selection_rows(args)
    state_dir = Path(args.state_dir)
    out_jsonl = Path(args.out_jsonl)
    out_jsonl.parent.mkdir(parents=True, exist_ok=True)
    log_dir = state_dir / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    failures = 0
    for index, row in enumerate(rows, start=1):
        profiler = _choose_profiler(args, row)
        row_out = state_dir / "rows" / f"{row['sha256'][:12]}-{args.arm}.jsonl"
        row_out.parent.mkdir(parents=True, exist_ok=True)
        if row_out.exists():
            row_out.unlink()
        command = _child_command(args, row, profiler, row_out, state_dir)
        log_path = log_dir / f"{row['sha256'][:12]}-{args.arm}.log"
        print(
            f"[{index}/{len(rows)}] {row['sha256'][:12]} "
            f"{row.get('status', '')}/{row.get('primary_cause', '')} "
            f"emit={row.get('emit_ms', '')} ms profiler={profiler}",
            flush=True,
        )
        returncode = 0
        with _corpus_lock(None if args.no_lock else Path(args.lock)):
            with log_path.open("w", encoding="utf-8") as log:
                process = subprocess.Popen(
                    command,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
                try:
                    returncode = process.wait(timeout=args.timeout_s + args.grace_s)
                except subprocess.TimeoutExpired:
                    # The child's SIGALRM can be swallowed by a broad
                    # ``except Exception`` inside the pipeline; the parent
                    # is the authority and kills the whole session (the
                    # py-spy wrapper and the emitter child included).
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
                    returncode = -signal.SIGKILL
        if returncode != 0:
            failures += 1
        if row_out.is_file():
            for child_row in _read_jsonl(row_out):
                child_row["arm"] = args.arm
                child_row["wave_status"] = row.get("status")
                child_row["wave_cause"] = row.get("primary_cause")
                _append_jsonl(out_jsonl, child_row)
        else:
            _append_jsonl(
                out_jsonl,
                {
                    "part_id": row["sha256"],
                    "rel_path": row["local_path"],
                    "selection": row.get("_selection", args.selection),
                    "profiler": profiler,
                    "arm": args.arm,
                    "status": "child-missing-row",
                    "refusal": f"child exited {returncode}; see {log_path}",
                    "stages": [],
                },
            )
            failures += 1
        print(
            f"    -> rows written, MemAvailable {_mem_available_mb()} MB, "
            f"failures {failures}",
            flush=True,
        )
    return 1 if failures else 0


def merge(args: argparse.Namespace) -> int:
    """Concatenate run JSONLs, relabel selections and mirror the runner status.

    Each ``--input`` is ``PATH`` or ``PATH=OLD:NEW[,OLD:NEW]``.  Multiple
    arms (baseline, post-fix, patch, no-budget) share one CSV, so the
    relabel map keeps ``(part_id, selection, stage)`` unique per arm.  A
    row whose OCCT metric failed is written as the runner's
    ``validation_failed`` with the worker refusal, so the CSV is
    self-describing.
    """
    out_rows: list[dict[str, Any]] = []
    for spec in args.input:
        path_text, _, relabel = spec.partition("=")
        mapping: dict[str, str] = {}
        for item in relabel.split(","):
            if not item:
                continue
            old, _, new = item.partition(":")
            if not old or not new:
                raise SystemExit(f"--input relabel wants OLD:NEW, got {item!r}")
            mapping[old] = new
        for row in _read_jsonl(Path(path_text)):
            original = row.get("selection") or ""
            row["selection"] = mapping.get(original, original)
            validation = row.get("validation")
            if (
                row.get("refusal") is None
                and isinstance(validation, dict)
                and validation.get("ok") is not True
            ):
                row["status"] = "validation_failed"
                row["refusal"] = validation.get("refusal") or "validation-failed"
            out_rows.append(row)
    out = Path(args.out)
    if out.exists():
        out.unlink()
    for row in out_rows:
        _append_jsonl(out, row)
    print(f"merged {len(out_rows)} rows into {out}")
    return 0


# ---------------------------------------------------------------------------
# Aggregation
# ---------------------------------------------------------------------------


def _pyspy_frames(path: Path) -> list[dict[str, Any]]:
    """Self-time per frame from a py-spy speedscope file (sampled profile)."""
    if not path.is_file():
        return []
    payload = json.loads(path.read_text(encoding="utf-8"))
    shared = payload.get("shared", {}).get("frames", [])
    totals: dict[int, float] = {}
    for profile in payload.get("profiles", []):
        if profile.get("type") != "sampled":
            continue
        samples = profile.get("samples", [])
        weights = profile.get("weights") or [1.0] * len(samples)
        for stack, weight in zip(samples, weights):
            if stack:
                totals[stack[-1]] = totals.get(stack[-1], 0.0) + float(weight)
    rows: list[dict[str, Any]] = []
    for index, seconds in totals.items():
        frame = shared[index] if index < len(shared) else {}
        rows.append(
            {
                "function": frame.get("name", "?"),
                "file": frame.get("file", ""),
                "line": frame.get("line", 0),
                "cum_s": seconds,
                "self_s": seconds,
                "ncalls": None,
            }
        )
    rows.sort(key=lambda item: -item["self_s"])
    return rows[:80]


def _stage_to_function(stage: str) -> str:
    return {
        "mesh-export": "export_mesh_with_faces",
        "shell-closure": "close_shells",
        "refine-face-groups": "refine_face_groups",
        "exact-solid-build": "extract_closed_components",
        "step-render": "render_exact_solid_step",
    }.get(stage, stage)


def aggregate(args: argparse.Namespace) -> int:
    rows = _read_jsonl(Path(args.run_jsonl))
    hotspot_selections = {
        item.strip()
        for item in (args.hotspot_selections or "").split(",")
        if item.strip()
    }
    if not rows:
        raise SystemExit(f"no rows in {args.run_jsonl}")
    stage_rows: list[list[Any]] = []
    stage_totals: dict[str, dict[str, Any]] = {}
    function_totals: dict[tuple[str, str, int], dict[str, Any]] = {}
    for row in rows:
        part_id = row.get("part_id", "")
        in_hotspots = (
            not hotspot_selections or row.get("selection") in hotspot_selections
        )
        for stage in row.get("stages", []):
            stage_rows.append(
                [
                    part_id,
                    row.get("selection", ""),
                    row.get("profiler", ""),
                    row.get("status", ""),
                    row.get("refusal") or "",
                    "1" if row.get("timed_out") else "0",
                    row.get("timeout_stage") or "",
                    stage["stage"],
                    stage["calls"],
                    _fmt(stage["total_ms"]),
                ]
            )
            if not in_hotspots:
                continue
            bucket = stage_totals.setdefault(
                stage["stage"], {"parts": set(), "total_ms": 0.0, "calls": 0}
            )
            bucket["parts"].add(part_id)
            bucket["total_ms"] += stage["total_ms"]
            bucket["calls"] += stage["calls"]
        if not in_hotspots:
            continue
        functions: list[dict[str, Any]] = []
        source = row.get("profiler", "")
        if row.get("functions"):
            functions = row["functions"]
            source = "cprofile"
        elif source == "pyspy":
            speedscope = (
                Path(args.state_dir) / "profiles" / f"{part_id[:12]}-pyspy.json"
            )
            functions = _pyspy_frames(speedscope)
            source = "pyspy"
        for function in functions:
            if (
                Path(str(function.get("file") or "")).resolve()
                == Path(__file__).resolve()
            ):
                # The profiling wrapper itself is instrumentation, not a
                # production hot spot.
                continue
            # One row per (function, profiler source): cProfile cumulative
            # seconds are inflated by instrumentation while py-spy rows are
            # sampled self time, so mixing them in one cell would be wrong.
            key = (
                source,
                function["function"],
                function.get("file", ""),
                int(function.get("line") or 0),
            )
            bucket = function_totals.setdefault(
                key,
                {
                    "sources": set(),
                    "parts": set(),
                    "cum_s": 0.0,
                    "self_s": 0.0,
                },
            )
            bucket["sources"].add(source)
            bucket["parts"].add(part_id)
            bucket["cum_s"] += float(function.get("cum_s") or 0.0)
            bucket["self_s"] += float(function.get("self_s") or 0.0)
    _write_csv(Path(args.stage_out), STAGE_COLUMNS, stage_rows)

    hotspots: list[tuple[Any, ...]] = []
    for stage, bucket in stage_totals.items():
        hotspots.append(
            (
                "stage",
                stage,
                "",
                0,
                stage,
                "stage-timer",
                len(bucket["parts"]),
                bucket["total_ms"] / 1000.0,
                "",
                f"inclusive wall clock, {bucket['calls']} calls",
            )
        )
    for (source, function, filename, line), bucket in function_totals.items():
        stage = ""
        for candidate in stage_totals:
            if _stage_to_function(candidate) == function:
                stage = candidate
                break
        hotspots.append(
            (
                "function",
                function,
                filename,
                line,
                stage,
                source,
                len(bucket["parts"]),
                bucket["cum_s"],
                bucket["self_s"],
                "inclusive over parts" if source == "cprofile" else "sampled self time",
            )
        )

    def _sort_key(item: tuple[Any, ...]) -> tuple[float, float, str]:
        self_value = float(item[8]) if item[8] != "" else 0.0
        return (-float(item[7]), -self_value, str(item[1]))

    hotspots.sort(key=_sort_key)
    ranked = [[rank, *entry] for rank, entry in enumerate(hotspots, start=1)]
    _write_csv(Path(args.hotspot_out), HOTSPOT_COLUMNS, ranked)
    print(
        f"wrote {len(stage_rows)} stage rows and {len(ranked)} hotspot rows "
        f"from {len(rows)} part rows"
    )
    return 0


def equivalence(args: argparse.Namespace) -> int:
    before_rows = _read_jsonl(Path(args.before_jsonl))
    after_rows = _read_jsonl(Path(args.after_jsonl))
    before = {row["part_id"]: row for row in before_rows}
    after = {row["part_id"]: row for row in after_rows}
    rows: list[list[Any]] = []
    identical = 0
    for part_id in sorted(set(before) | set(after)):
        left = before.get(part_id)
        right = after.get(part_id)
        if left is None or right is None:
            rows.append(
                [
                    part_id,
                    "",
                    left and left.get("status"),
                    right and right.get("status"),
                    "",
                    "",
                    "",
                    "",
                    0,
                    "missing arm",
                ]
            )
            continue
        same = (
            left.get("status") == right.get("status")
            and left.get("n_faces") == right.get("n_faces")
            and left.get("step_sha256") == right.get("step_sha256")
        )
        identical += int(same)
        detail = ""
        if not same:
            detail = (
                f"status {left.get('status')}->{right.get('status')}; "
                f"faces {left.get('n_faces')}->{right.get('n_faces')}; "
                f"step {str(left.get('step_sha256'))[:12]}->{str(right.get('step_sha256'))[:12]}"
            )
        rows.append(
            [
                part_id,
                left.get("selection", ""),
                left.get("status", ""),
                right.get("status", ""),
                left.get("n_faces", ""),
                right.get("n_faces", ""),
                left.get("step_sha256") or "",
                right.get("step_sha256") or "",
                int(same),
                detail,
            ]
        )
    _write_csv(Path(args.out), EQUIVALENCE_COLUMNS, rows)
    print(f"equivalence: {identical}/{len(rows)} identical -> {args.out}")
    return 0 if identical == len(rows) else 1


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--parts-csv", default=str(DEFAULT_PARTS_CSV))
    parser.add_argument("--corpus-root", default=str(DEFAULT_CORPUS_ROOT))
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--selection", default="timeouts")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--part-id", action="append", default=[])


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    select = sub.add_parser("select", help="print deterministic selections")
    _add_common(select)
    select.add_argument("--json", action="store_true")

    run = sub.add_parser("run", help="profile a selection through the emitter")
    _add_common(run)
    run.add_argument("--out-jsonl", required=True)
    run.add_argument("--state-dir", default=str(DEFAULT_STATE_DIR))
    run.add_argument("--lock", default=str(DEFAULT_LOCK))
    run.add_argument(
        "--no-lock",
        action="store_true",
        help="skip the machine-wide corpus lock (only for runs of <= 40 parts)",
    )
    run.add_argument("--timeout-s", type=float, default=DEFAULT_TIMEOUT_S)
    run.add_argument("--grace-s", type=float, default=120.0)
    run.add_argument("--mem-limit-kb", type=int, default=DEFAULT_MEM_KB)
    run.add_argument(
        "--profiler", choices=("auto", "stages", "cprofile", "pyspy"), default="auto"
    )
    run.add_argument("--pyspy-above-s", type=float, default=30.0)
    run.add_argument("--pyspy-rate", type=int, default=20)
    run.add_argument("--arm", default="run")
    run.add_argument("--validate", action="store_true")
    run.add_argument(
        "--fit-budget-triangles",
        type=int,
        default=None,
        help="forwarded fit-work cap (0 disables; default: emitter default)",
    )
    run.add_argument("--occ-python", default=None)

    merged = sub.add_parser("merge", help="concatenate run JSONLs for aggregation")
    merged.add_argument(
        "--input",
        action="append",
        required=True,
        help="PATH or PATH=OLD:NEW[,OLD:NEW]",
    )
    merged.add_argument("--out", required=True)

    agg = sub.add_parser("aggregate", help="build the committed CSVs")
    agg.add_argument("--run-jsonl", required=True)
    agg.add_argument("--state-dir", default=str(DEFAULT_STATE_DIR))
    agg.add_argument(
        "--stage-out", default=str(DATA / "emitter-timeouts-stage-times.csv")
    )
    agg.add_argument(
        "--hotspot-out", default=str(DATA / "emitter-timeouts-hotspots.csv")
    )
    agg.add_argument(
        "--hotspot-selections",
        default="",
        help="comma-separated selection labels to rank hotspots over (default all)",
    )

    eq = sub.add_parser("equivalence", help="compare before/after arms")
    eq.add_argument("--before-jsonl", required=True)
    eq.add_argument("--after-jsonl", required=True)
    eq.add_argument("--out", default=str(DATA / "emitter-timeouts-equivalence.csv"))

    child = sub.add_parser("_child")
    child.add_argument("--part-id", required=True)
    child.add_argument("--rel-path", required=True)
    child.add_argument("--part-path", required=True)
    child.add_argument("--selection", default="")
    child.add_argument("--profiler", default="stages")
    child.add_argument("--timeout-s", type=float, default=DEFAULT_TIMEOUT_S)
    child.add_argument("--mem-limit-kb", type=int, default=DEFAULT_MEM_KB)
    child.add_argument("--row-out", required=True)
    child.add_argument("--state-dir", default=str(DEFAULT_STATE_DIR))
    child.add_argument("--validate", action="store_true")
    child.add_argument("--fit-budget-triangles", type=int, default=None)
    child.add_argument("--occ-python", default=None)
    return parser


def main(argv: Iterable[str] | None = None) -> int:
    args = build_parser().parse_args(list(argv) if argv is not None else None)
    if args.command == "_child":
        return _child(args)
    if args.command == "select":
        rows = _selection_rows(args)
        if args.json:
            print(
                json.dumps(
                    [
                        {
                            "part_id": row["sha256"],
                            "rel_path": row["local_path"],
                            "status": row["status"],
                            "primary_cause": row["primary_cause"],
                            "emit_ms": row["emit_ms"],
                        }
                        for row in rows
                    ],
                    indent=2,
                )
            )
        else:
            for row in rows:
                print(
                    f"{row['sha256'][:12]} {row['status']:18s} "
                    f"{row['primary_cause']:28s} emit={row['emit_ms']:>12s} "
                    f"{row['local_path']}"
                )
        return 0
    if args.command == "run":
        return _run_selection(args)
    if args.command == "merge":
        return merge(args)
    if args.command == "aggregate":
        return aggregate(args)
    if args.command == "equivalence":
        return equivalence(args)
    raise SystemExit(f"unknown command {args.command}")


if __name__ == "__main__":
    sys.exit(main())
