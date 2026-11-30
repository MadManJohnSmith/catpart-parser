#!/usr/bin/env python3
"""Surface-debt area in mm2 per declined-surface route (fleet-a1; audit debt #4).

Quantifies what the exporter's discarded-surface routes leave out, in
mm2 (debt #4 of docs/evidence/2026-11-29-phase4-fidelity-and-laws.md):

- ``primary-loop-manifold-skip``: the primary-emit seam's sliver arm —
  ``composite._triangulate``'s ``emit`` closure drops a refused loop only
  when its area is <= ``PRIMARY_LOOP_AREA_REL`` (1%) of the store mesh's
  area; the refused loop's triangles are what the export leaves out.
- ``extended-header-geometry-declined``: an extended-header record
  (0x47/0x4f) whose valid remainder :meth:`EdgeGuard.admit` refuses is
  declined whole; the record's triangles are what the export leaves out.
- ``EdgeGuard``: the ONE incremental topology lever behind every
  emission site. Beyond the two named routes above, the sites that
  refuse decoded surface through it are measured per site: the dup-pin
  weld guard (``_e0b_dup_pin``), the T3 relaxed second pass, the
  see-body compact face-GP records (``seebody_gp``) and the
  CATSurfacicRep face-GP sub-records (``face_gp``).

Method (the honesty audit's F_int harness ``scripts/f_int.py``, reused
verbatim — no reimplementation, no second method): wrap
``EdgeGuard.admit`` for one process; when a unit is refused, the
caller's frame names the emission site and the unit's triangles are
measured against that frame's ``points`` — the same written-rank
coordinates the emission would have used — summing
``0.5 * |cross(b-a, c-a)|`` per triangle (``mesh.triangle_area``).

What this detector does NOT discriminate: a refused unit is usually a
re-listing of surface the export already emits (that is WHY its edges
over-use) or a misread record; the wrapper cannot tell lost surface
from already-present surface or from a misread, so declined mm2 is an
UPPER BOUND on missing area, never a measurement of it (the audit's
calibration: Audi within 3% of the oracle's net-missing area, Ducati at
zero). A unit whose caller's ``points`` do not cover its indices is
counted, never measured. When the seam is declined fail-closed
(``primary-loop-manifold-declined``) the pre-seam emission is returned
unchanged, so the refused slivers are renamed
``primary-loop-manifold-skip-reverted`` and are not losses.

Modes:
- default: the synthetic fixture matrix — every ``VALID_VARIANTS``
  variant of ``tests/fixtures_gen.py`` built on disk exactly as the
  tests build them (the corpus is gitignored and absent on this
  machine, ADR-0003).
- ``--corpus-root PATH``: corpus-wide over ``manifests/corpus-
  manifest.csv`` (kind=part rows, each at ``PATH/<local_path>``) — the
  command for the machine holding the corpus::

      .venv/bin/python scripts/triage/fleet_a1_surface_debt.py \
          --corpus-root /home/alan/dev/catpart-corpus --workers 8 \
          --out docs/evidence/data/fleet-a1-surface-debt-corpus.jsonl

- ``--files PATH [PATH ...]``: explicit .CATPart files.
- ``--selftest``: the discriminating edges — the seam's tiny-fin
  positive must measure > 0 mm2, the seam-declined negative must not
  report a loss (its slivers revert), the dup-pin mesh-guard positive
  must measure > 0 mm2, and the extended-header decline positive
  (``extended-header-geometry-declined`` — the debt family no other
  fixture-matrix variant fires) must measure > 0 mm2; nonzero exit on
  any miss.

Writes f_int's JSON-line records to ``--out`` (optional), then a
per-route summary on stdout: parts / refused units / measured mm2 /
unmeasured units, the audit-debt families first.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import subprocess
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

#: The audit-debt families this script headlines, in report order: the
#: two named warning classes plus the remaining EdgeGuard refusal sites.
DEBT_FAMILIES = (
    "primary-loop-manifold-skip",
    "extended-header-geometry-declined",
    "dup-pin-guard-refused",
    "t3-relaxed-refused",
    "seebody-record-refused",
    "face-gp-refused",
)

SELFTEST_VARIANTS = {
    "geometry-composite-law-primary-seam-tiny": "primary-loop-manifold-skip",
    "geometry-composite-law-primary-seam-declined": None,  # negative: slivers revert
    "geometry-composite-law-e0b-mesh-guard": "dup-pin-guard-refused",
    "geometry-composite-law-extended-declined": "extended-header-geometry-declined",
}

# scripts/f_int.py (the audit's harness) inserts REPO_ROOT/src itself and
# reaches the manifest off its own REPO_ROOT; tests/fixtures_gen.py is the
# fixtures' single generator (conftest re-exports it for pytest).
sys.path.insert(0, str(REPO_ROOT / "tests"))
sys.path.insert(0, str(REPO_ROOT / "scripts"))
sys.path.insert(0, str(REPO_ROOT / "src"))

import f_int  # noqa: E402  # scripts/f_int.py — reused verbatim

WARN_PRIMARY_SKIP = f_int.WARN_PRIMARY_SKIP


def fixture_jobs(tmp: str, seed: int):
    """Every valid-shape variant, built on disk by the tests' own generator."""
    import fixtures_gen

    jobs = []
    for variant in fixtures_gen.VALID_VARIANTS:
        data = fixtures_gen.build_fixture("part", seed=seed, variant=variant)
        name = (variant or "plain").replace("/", "_")
        path = Path(tmp) / f"{name}.CATPart"
        path.write_bytes(data)
        jobs.append((hashlib.sha256(data).hexdigest(), "fixture", str(path)))
    return jobs


def corpus_jobs(corpus_root: Path):
    """The manifest's kind=part rows, each at ``corpus_root`` (f_int's list)."""
    with f_int.MANIFEST.open(newline="", encoding="utf-8") as fh:
        return [
            (row["sha256"], row["split"], str(corpus_root / row["local_path"]))
            for row in csv.DictReader(fh)
            if row["kind"] == "part"
        ]


def measure_jobs(jobs, workers: int):
    """``f_int.measure`` per job — pooled like ``f_int.main`` at workers > 1."""
    recs = []
    if workers > 1:
        with ProcessPoolExecutor(workers, initializer=f_int._install) as pool:
            for rec in pool.map(f_int.measure, jobs, chunksize=1):
                recs.append(rec)
    else:
        f_int._install()
        for job in jobs:
            recs.append(f_int.measure(job))
    return recs


def summarize(recs):
    """``(ok, exported_mm2, per_site)`` with parts/units/mm2/unmeasured per site."""
    per_site: dict[str, list] = {}
    ok = 0
    exported_mm2 = 0.0
    for rec in recs:
        if not rec.get("ok"):
            continue
        ok += 1
        exported_mm2 += rec.get("exported_mm2", 0.0)
        for site, block in (rec.get("declined") or {}).items():
            row = per_site.setdefault(site, [0, 0, 0.0, 0])
            row[0] += 1
            row[1] += block["units"]
            row[2] += block["mm2"]
            row[3] += block["unmeasured_units"]
    return ok, exported_mm2, per_site


def print_summary(recs, per_site, ok, exported_mm2):
    print(f"records: {len(recs)}  ok: {ok}  exported area total: {exported_mm2:.3f} mm2")
    if not per_site:
        print("no refused units measured anywhere")
        return
    width = max(len(site) for site in per_site)
    header = f"{'route/site':<{width}}  {'parts':>5}  {'units':>6}  {'mm2':>18}  {'unmeasured':>10}"
    print(header)
    ordered = DEBT_FAMILIES + tuple(
        site for site in sorted(per_site) if site not in DEBT_FAMILIES
    )
    for site in ordered:
        if site not in per_site:
            continue
        parts, units, mm2, unmeasured = per_site[site]
        print(f"{site:<{width}}  {parts:>5}  {units:>6}  {mm2:>18.3f}  {unmeasured:>10}")
    print(
        "reading: declined mm2 is an upper bound on missing surface — refused"
        " units are usually re-listings of emitted surface or misreads"
        " (see the module docstring)"
    )


def selftest(seed: int) -> int:
    """The discriminating edges: two positives measure > 0 mm2, the
    seam-declined negative reports no loss (its slivers revert)."""
    import fixtures_gen

    f_int._install()
    failures = []
    for variant, site in SELFTEST_VARIANTS.items():
        data = fixtures_gen.build_fixture("part", seed=seed, variant=variant)
        with tempfile.TemporaryDirectory(prefix="fleet-a1-selftest-") as tmp:
            path = Path(tmp) / f"{variant}.CATPart"
            path.write_bytes(data)
            rec = f_int.measure((hashlib.sha256(data).hexdigest(), "selftest", str(path)))
        declined = rec.get("declined") or {}
        if not rec.get("ok"):
            failures.append(f"{variant}: export failed ({rec.get('error_class')})")
            continue
        if rec.get("unreconciled"):
            failures.append(f"{variant}: unreconciled {rec['unreconciled']}")
        if site is None:
            if WARN_PRIMARY_SKIP in declined:
                failures.append(f"{variant}: negative reports a loss: {declined}")
            else:
                reverted = declined.get(WARN_PRIMARY_SKIP + "-reverted")
                note = (
                    f" (slivers reverted: {reverted['units']} unit(s),"
                    f" {reverted['mm2']:.3f} mm2)"
                    if reverted
                    else ""
                )
                print(f"ok  {variant}: no loss{note}")
            continue
        block = declined.get(site)
        if block is None:
            failures.append(f"{variant}: positive site {site} absent: {declined}")
        elif block["mm2"] <= 0:
            failures.append(f"{variant}: {site} measures {block['mm2']} mm2")
        else:
            print(
                f"ok  {variant}: {site} {block['units']} unit(s),"
                f" {block['mm2']:.3f} mm2"
            )
    if failures:
        for line in failures:
            print("FAIL", line)
        return 1
    print("selftest: all discriminating edges hold")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument(
        "--corpus-root",
        type=Path,
        default=None,
        help="corpus mode: the manifest's kind=part rows at this root",
    )
    ap.add_argument("--files", type=Path, nargs="*", default=None, help="explicit files")
    ap.add_argument(
        "--out", type=Path, default=None, help="JSON-line record file (f_int's format)"
    )
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--seed", type=int, default=7, help="fixture-matrix seed")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()

    if args.selftest:
        return selftest(args.seed)

    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True
    ).stdout.strip()
    dirty = subprocess.run(
        ["git", "status", "--porcelain", "--", "src"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    ).stdout.strip()

    mode = "fixture"
    jobs = []
    recs = []
    if args.files:
        mode = "explicit"
        jobs = [
            (hashlib.sha256(Path(p).read_bytes()).hexdigest(), "explicit", str(p))
            for p in args.files
        ]
        recs = measure_jobs(jobs, args.workers)
    elif args.corpus_root is not None:
        mode = "corpus"
        jobs = corpus_jobs(args.corpus_root)
        recs = measure_jobs(jobs, args.workers)
    else:
        with tempfile.TemporaryDirectory(prefix="fleet-a1-surface-debt-") as tmp:
            jobs = fixture_jobs(tmp, args.seed)
            recs = measure_jobs(jobs, args.workers)

    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("w", encoding="utf-8") as fh:
            fh.write(
                json.dumps(
                    {
                        "tool": "scripts/triage/fleet_a1_surface_debt.py",
                        "commit": head,
                        "src_dirty": bool(dirty),
                        "mode": mode,
                        "parts": len(jobs),
                    }
                )
                + "\n"
            )
            for rec in recs:
                fh.write(json.dumps(rec) + "\n")

    ok, exported_mm2, per_site = summarize(recs)
    print_summary(recs, per_site, ok, exported_mm2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
