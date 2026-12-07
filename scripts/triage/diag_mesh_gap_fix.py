#!/usr/bin/env python3
"""dyn-30 mesh-gap diagnosis: before/after export of the 32 gap parts.

The 32-part population is ``docs/evidence/data/mesh-gap-parts.csv`` (the
dyn-29 ``mesh-records-undecoded`` + ``see-body-records-unanchored``
classes, dev + TR-1700 only).  ``--run`` exports every part with the
shipped ``export_mesh_with_faces`` seam and writes one JSONL row per
part (triangles, face groups, closed shell, warnings, stage, error
class, seconds); the run is meant to be executed once on the pre-fix
tree and once on the fixed tree.  ``--build-gap`` joins the two JSONLs
into ``docs/evidence/data/mesh-gap-before-after.csv`` and
``--build-regression`` joins the seeded 40-part sample of
currently-exporting dev parts into
``docs/evidence/data/mesh-gap-regression-sample.csv``.

The regression sample is the fail-closed guard: a part that exported
before must export the same triangle and face-group counts after.

Usage::

    ulimit -Sv 6000000
    .venv/bin/python scripts/triage/diag_mesh_gap_fix.py --run \\
        --out /tmp/mesh-gap-before.jsonl
    .venv/bin/python scripts/triage/diag_mesh_gap_fix.py --run \\
        --population regression --sample-size 40 --seed 30 \\
        --out /tmp/mesh-gap-reg-before.jsonl
    .venv/bin/python scripts/triage/diag_mesh_gap_fix.py --build-gap \\
        --before /tmp/mesh-gap-before.jsonl --after /tmp/mesh-gap-after.jsonl
    .venv/bin/python scripts/triage/diag_mesh_gap_fix.py --build-regression \\
        --before /tmp/mesh-gap-reg-before.jsonl \\
        --after /tmp/mesh-gap-reg-after.jsonl

CATIA binaries and the runtime JSONL are never committed; only the
joined CSVs are.

Per-part isolation: each part runs in its own child process
(``--timeout`` seconds, default 300) so one crash or OOM cannot take the
run down and the 6 GB address-space cap stays per part.
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import subprocess
import sys
import time
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CORPUS_ROOT = Path("/home/alan/dev/catpart-corpus")
DEFAULT_PARTS = _REPO_ROOT / "docs/evidence/data/mesh-gap-parts.csv"
DEFAULT_MANIFEST = _REPO_ROOT / "manifests/corpus-manifest.csv"
DEFAULT_TR1700 = Path(
    "~/.local/state/catpart-parser/w9-sub/"
    "submarine-ssk-tr-1700-s42-ara-san-juan-1.snapshot.20/"
    "Submarine-Tr-1700-S42-Catia"
).expanduser()
DEFAULT_GAP_OUT = _REPO_ROOT / "docs/evidence/data/mesh-gap-before-after.csv"
DEFAULT_REG_OUT = _REPO_ROOT / "docs/evidence/data/mesh-gap-regression-sample.csv"

GAP_COLUMNS = (
    "source",
    "part_id",
    "rel_path",
    "structural_class",
    "triangles_before",
    "triangles_after",
    "face_groups_before",
    "face_groups_after",
    "closed_shell_before",
    "closed_shell_after",
    "outcome",
    "before_detail",
    "after_detail",
)
REG_COLUMNS = (
    "source",
    "part_id",
    "rel_path",
    "seed",
    "triangles_before",
    "triangles_after",
    "face_groups_before",
    "face_groups_after",
    "identical",
)


def part_path(source: str, rel_path: str, corpus_root: Path, tr1700_root: Path) -> Path:
    if source == "tr1700":
        return tr1700_root / Path(rel_path).name
    return corpus_root / rel_path


def export_one(path: Path) -> dict:
    """Export one part through the shipped seam; never raises."""
    import mmap

    from catpart.geometry import export
    from catpart.geometry.errors import ExportError

    row: dict = {
        "part_id": path.stem,
        "error_class": "",
        "vertices": 0,
        "triangles": 0,
        "face_groups": 0,
        "closed": "",
        "warnings": [],
        "stage": "",
        "detail": "",
    }
    try:
        with open(path, "rb") as fh:
            data = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
        try:
            summary, vertices, triangles, groups = export.export_mesh_with_faces(data)
        finally:
            data.close()
    except ExportError as exc:
        row["error_class"] = exc.error_class
        row["detail"] = exc.detail[:400]
        return row
    except (OSError, MemoryError) as exc:  # unreadable / over the memory cap
        row["error_class"] = type(exc).__name__
        row["detail"] = str(exc)[:400]
        return row
    row.update(
        vertices=len(vertices),
        triangles=len(triangles),
        face_groups=len(groups),
        closed=bool(summary["mesh"]["closed"]),
        warnings=[w["class"] for w in summary["warnings"]],
        stage=(summary.get("composite") or {}).get("stage", ""),
    )
    return row


def _child(path: Path) -> dict:
    """Run export_one in this process (the child of --run)."""
    started = time.monotonic()
    row = export_one(path)
    row["seconds"] = round(time.monotonic() - started, 3)
    return row


def run_children(args: argparse.Namespace, paths: list[tuple[str, str, str]]) -> list[dict]:
    """Export every ``(source, part_id, rel_path)`` in its own child."""
    rows = []
    script = Path(__file__).resolve()
    for index, (source, part_id, rel_path) in enumerate(paths, start=1):
        path = part_path(source, rel_path, args.corpus_root, args.tr1700_root)
        print(f"[{index}/{len(paths)}] {source} {part_id[:12]} {path}", file=sys.stderr)
        if not path.exists():
            rows.append(
                {
                    "source": source,
                    "part_id": part_id,
                    "rel_path": rel_path,
                    "error_class": "missing-file",
                    "detail": str(path),
                    "vertices": 0,
                    "triangles": 0,
                    "face_groups": 0,
                    "closed": "",
                    "warnings": [],
                    "stage": "",
                    "seconds": 0.0,
                }
            )
            continue
        # The per-part child: this script with --child-export, so the
        # 6 GB ulimit and the timeout apply to one part at a time.
        try:
            proc = subprocess.run(
                [
                    sys.executable,
                    str(script),
                    "--child-export",
                    str(path),
                ],
                capture_output=True,
                text=True,
                timeout=args.timeout,
            )
            payload = proc.stdout.strip().splitlines()[-1] if proc.stdout.strip() else ""
            row = json.loads(payload) if payload else {}
        except subprocess.TimeoutExpired:
            row = {
                "error_class": "timeout",
                "detail": f"exceeded {args.timeout}s",
                "vertices": 0,
                "triangles": 0,
                "face_groups": 0,
                "closed": "",
                "warnings": [],
                "stage": "",
                "seconds": args.timeout,
            }
        row.setdefault("error_class", "")
        row.setdefault("detail", "")
        row.setdefault("vertices", 0)
        row.setdefault("triangles", 0)
        row.setdefault("face_groups", 0)
        row.setdefault("closed", "")
        row.setdefault("warnings", [])
        row.setdefault("stage", "")
        row.setdefault("seconds", 0.0)
        row.update(source=source, part_id=part_id, rel_path=rel_path)
        rows.append(row)
    return rows


def read_parts(path: Path) -> list[tuple[str, str, str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        return [
            (r["source"], r["part_id"], r["rel_path"], r["structural_class"])
            for r in reader
        ]


def regression_candidates(
    args: argparse.Namespace,
) -> list[tuple[str, str]]:
    """The manifest's dev parts in seeded order (size-capped)."""
    rows = []
    with args.manifest.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if row.get("split") != "dev" or row.get("kind") != "part":
                continue
            try:
                size = int(row.get("size_bytes") or 0)
            except ValueError:
                continue
            if size <= 0 or size > args.max_bytes:
                continue
            rows.append((row["sha256"], row["local_path"]))
    rng = random.Random(args.seed)
    rng.shuffle(rows)
    return rows


def run_regression(args: argparse.Namespace) -> list[dict]:
    """The seeded sample of the first ``--sample-size`` exporting parts."""
    rows = []
    tried = 0
    for sha, rel_path in regression_candidates(args):
        if len(rows) >= args.sample_size or tried >= args.max_tries:
            break
        tried += 1
        path = args.corpus_root / rel_path
        print(
            f"[try {tried}] {sha[:12]} {rel_path}",
            file=sys.stderr,
        )
        if not path.exists():
            continue
        path_id = sha
        exported = run_children(args, [("dev", path_id, rel_path)])
        row = exported[0]
        if row["triangles"] <= 0:
            continue
        rows.append(row)
    return rows


def write_jsonl(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, sort_keys=True) + "\n")


def read_jsonl(path: Path) -> dict[str, dict]:
    out = {}
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            out[row["part_id"]] = row
    return out


def _closed(row: dict, triangles: int):
    """The shell verdict, or ``n/a`` for an empty mesh (a 0-triangle
    export is trivially "closed" in mesh_stats; that is not a shell)."""
    if not row or triangles == 0:
        return "n/a"
    return bool(row.get("closed"))


def _detail(row: dict) -> str:
    """One short cell naming why a run exported nothing (or how it did)."""
    if not row:
        return "missing-run"
    if row.get("error_class"):
        return row["error_class"]
    if row.get("stage"):
        return row["stage"]
    warnings = row.get("warnings") or []
    return "warn:" + ",".join(warnings) if warnings else ""


def _int(value) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def build_gap(args: argparse.Namespace) -> int:
    before = read_jsonl(args.before)
    after = read_jsonl(args.after)
    parts = read_parts(args.parts_csv)
    rows = []
    for source, part_id, rel_path, structural_class in parts:
        b = before.get(part_id) or {}
        a = after.get(part_id) or {}
        tb, ta = _int(b.get("triangles")), _int(a.get("triangles"))
        gb, ga = _int(b.get("face_groups")), _int(a.get("face_groups"))
        if ta > tb:
            outcome = "fixed"
        elif ta == tb == 0:
            outcome = "open"
        elif ta == tb:
            outcome = "unchanged"
        else:
            outcome = "regressed"
        rows.append(
            {
                "source": source,
                "part_id": part_id,
                "rel_path": rel_path,
                "structural_class": structural_class,
                "triangles_before": tb,
                "triangles_after": ta,
                "face_groups_before": gb,
                "face_groups_after": ga,
                "closed_shell_before": _closed(b, tb),
                "closed_shell_after": _closed(a, ta),
                "outcome": outcome,
                "before_detail": _detail(b),
                "after_detail": _detail(a),
            }
        )
    with args.gap_out.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=GAP_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    fixed = sum(1 for r in rows if r["outcome"] == "fixed")
    print(f"wrote {args.gap_out}: {len(rows)} rows, {fixed} fixed")
    return 0


def build_regression(args: argparse.Namespace) -> int:
    before = read_jsonl(args.before)
    after = read_jsonl(args.after)
    rows = []
    for part_id, b in before.items():
        a = after.get(part_id) or {}
        tb, ta = _int(b.get("triangles")), _int(a.get("triangles"))
        gb, ga = _int(b.get("face_groups")), _int(a.get("face_groups"))
        rows.append(
            {
                "source": b.get("source", "dev"),
                "part_id": part_id,
                "rel_path": b.get("rel_path", ""),
                "seed": args.seed,
                "triangles_before": tb,
                "triangles_after": ta,
                "face_groups_before": gb,
                "face_groups_after": ga,
                "identical": bool(b) and bool(a) and tb == ta and gb == ga,
            }
        )
    with args.reg_out.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=REG_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    identical = sum(1 for r in rows if r["identical"])
    print(f"wrote {args.reg_out}: {len(rows)} rows, {identical} identical")
    return 0


def selftest() -> int:
    """The CSV builders on synthetic JSONL rows (no corpus)."""
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        (tmp / "parts.csv").write_text(
            "source,part_id,rel_path,structural_class\n"
            "dev,p1,corpus/a.CATPart,mesh-records-undecoded\n"
            "tr1700,p2,tr1700/b.CATPart,see-body-records-unanchored\n",
            encoding="utf-8",
        )
        (tmp / "before.jsonl").write_text(
            json.dumps({"part_id": "p1", "triangles": 0, "face_groups": 0})
            + "\n"
            + json.dumps({"part_id": "p2", "triangles": 0, "face_groups": 0})
            + "\n",
            encoding="utf-8",
        )
        (tmp / "after.jsonl").write_text(
            json.dumps(
                {
                    "part_id": "p1",
                    "triangles": 12,
                    "face_groups": 3,
                    "closed": True,
                    "stage": "identity-attribute-table",
                }
            )
            + "\n"
            + json.dumps({"part_id": "p2", "triangles": 0, "face_groups": 0})
            + "\n",
            encoding="utf-8",
        )
        args = argparse.Namespace(
            before=tmp / "before.jsonl",
            after=tmp / "after.jsonl",
            parts_csv=tmp / "parts.csv",
            gap_out=tmp / "gap.csv",
        )
        assert build_gap(args) == 0
        with (tmp / "gap.csv").open(newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        assert [r["outcome"] for r in rows] == ["fixed", "open"], rows
        assert rows[0]["triangles_after"] == "12"
        args.seed = 30
        args.reg_out = tmp / "reg.csv"
        (tmp / "reg-before.jsonl").write_text(
            json.dumps({"part_id": "r1", "triangles": 100, "face_groups": 9, "rel_path": "corpus/r.CATPart"})
            + "\n",
            encoding="utf-8",
        )
        (tmp / "reg-after.jsonl").write_text(
            json.dumps({"part_id": "r1", "triangles": 100, "face_groups": 9, "rel_path": "corpus/r.CATPart"})
            + "\n",
            encoding="utf-8",
        )
        args.before = tmp / "reg-before.jsonl"
        args.after = tmp / "reg-after.jsonl"
        assert build_regression(args) == 0
        with (tmp / "reg.csv").open(newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        assert rows and rows[0]["identical"] == "True", rows
    print("selftest ok")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--run", action="store_true", help="export the population")
    parser.add_argument(
        "--population", choices=("gap", "regression"), default="gap"
    )
    parser.add_argument("--parts-csv", type=Path, default=DEFAULT_PARTS)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--corpus-root", type=Path, default=DEFAULT_CORPUS_ROOT)
    parser.add_argument("--tr1700-root", type=Path, default=DEFAULT_TR1700)
    parser.add_argument("--out", type=Path, help="the run's JSONL output")
    parser.add_argument("--limit", type=int, default=0, help="0 = all")
    parser.add_argument("--reuse-run", type=Path, help="re-export exactly an earlier run's parts")
    parser.add_argument("--timeout", type=int, default=300, help="per part, seconds")
    parser.add_argument("--sample-size", type=int, default=40)
    parser.add_argument("--seed", type=int, default=30)
    parser.add_argument("--max-bytes", type=int, default=2_000_000)
    parser.add_argument("--max-tries", type=int, default=400)
    parser.add_argument("--build-gap", action="store_true")
    parser.add_argument("--build-regression", action="store_true")
    parser.add_argument("--before", type=Path)
    parser.add_argument("--after", type=Path)
    parser.add_argument("--gap-out", type=Path, default=DEFAULT_GAP_OUT)
    parser.add_argument("--reg-out", type=Path, default=DEFAULT_REG_OUT)
    parser.add_argument("--child-export", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)

    if args.child_export is not None:
        print(json.dumps(_child(args.child_export), sort_keys=True))
        return 0
    if args.selftest:
        return selftest()
    if args.build_gap:
        return build_gap(args)
    if args.build_regression:
        return build_regression(args)
    if args.run:
        if args.out is None:
            parser.error("--run needs --out")
        if args.reuse_run:
            # Re-export exactly the parts of an earlier run (the seeded
            # sample must keep its membership between the before and the
            # after tree).
            earlier = read_jsonl(args.reuse_run)
            triples = [
                (row.get("source", "dev"), part_id, row["rel_path"])
                for part_id, row in earlier.items()
            ]
            rows = run_children(args, triples)
            for row, (source, part_id, rel_path) in zip(rows, triples):
                row.update(source=source, part_id=part_id, rel_path=rel_path)
            write_jsonl(args.out, rows)
            print(f"wrote {args.out}: {len(rows)} rows")
            return 0
        if args.population == "gap":
            parts = read_parts(args.parts_csv)
            if args.limit:
                parts = parts[: args.limit]
            triples = [(s, p, r) for s, p, r, _c in parts]
            rows = run_children(args, triples)
            for row, (_s, _p, _r, cls) in zip(rows, parts):
                row["structural_class"] = cls
        else:
            rows = run_regression(args)
        write_jsonl(args.out, rows)
        print(f"wrote {args.out}: {len(rows)} rows")
        return 0
    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
