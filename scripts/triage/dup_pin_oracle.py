#!/usr/bin/env python3
"""The dup-pin oracle runner (U4-D): verify the welded loops' pins.

For every part file given on the command line, drives the SHIPPED
decode (``build_export`` with ``composite._e0b_dup_pin`` wrapped to
capture each store's dropped loops — the weld's own candidate set,
unchanged) and measures, with the oracle module
``catpart.geometry.dup_pin_oracle``:

- every dropped curve-entry loop classified by the oracle:
  verified / verified-corner / partial / violated / undecided /
  unpinnable, with the battery class the shipped gate would face
  (cross-tab only — the oracle's decision never reads the normal),
- per-skip verdicts, the coincident-neighbor flag, the skip-run
  lengths and the strict-constraint counts,
- the cross-loop slot consistency (consistent / conflict / violated /
  undecided),
- the reconciliation: the battery-supported candidate count vs the
  summary's own ``dup_pin_loops`` (the sustained-loop count; a
  mismatch names manifold-guard refusals — the one sustained-set
  difference the oracle does not re-derive).

The constraints come from the raw bytes only (the canonical ``33 3X``
walker ``catpart.brep.curves.parse_curve_records`` + the shipped
law-checked decoders); the dup rule enters on the tested side alone.

Outputs ``docs/evidence/data/dup-pin-oracle-loops.csv`` (one row per
dropped loop) and ``docs/evidence/data/dup-pin-oracle-claims.csv`` in
the stage4b claims schema, plus a stdout summary.  Deterministic: the
parts are processed in argument order, no wall-clock value enters the
CSVs.  Read-only over the parts (the PLY lands in --out-dir, default a
temp dir; keep it out of the repo).  ``--selftest`` runs the module's
committed synthetic negatives instead.  Run with the worktree venv:

  .venv/bin/python -I scripts/triage/dup_pin_oracle.py \
      [--out-dir DIR] <part1.CATPart> [part2.CATPart ...]

The corpus run is NOT part of this ticket (the corpus machine runs it
with the same command over the manifest rows).
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from catpart.brep import curves as brep_curves  # noqa: E402
from catpart.geometry import composite, curves, dup_pin_oracle  # noqa: E402
from catpart.geometry.export import build_export  # noqa: E402

LOOP_FIELDS = [
    "part", "rep", "marker", "normal_class", "battery", "verdict",
    "n_refs", "skips", "skips_verified", "skips_corner", "skips_violated",
    "skips_undecided", "coincident", "max_skip_run", "strict_curves_max",
    "reason",
]

CLAIM_FIELDS = [
    "claim", "construct", "statement", "scope", "observations",
    "passes", "rate", "label", "note",
]


def _find_key(obj, key):
    """First value under ``key`` anywhere in the summary dict."""
    if isinstance(obj, dict):
        if key in obj:
            return obj[key]
        for v in obj.values():
            found = _find_key(v, key)
            if found is not None:
                return found
    elif isinstance(obj, list):
        for v in obj:
            found = _find_key(v, key)
            if found is not None:
                return found
    return None


def measure_part(path: Path, out_dir: Path):
    """One part's oracle rows.  Returns ``(loop_rows, part_stats)``."""
    data = path.read_bytes()
    captured = []
    orig = composite._e0b_dup_pin

    def spy(elements, points, written_rank, dropped, triangles):
        captured.append(([tuple(e) for e in elements], list(dropped)))
        return orig(elements, points, written_rank, dropped, triangles)

    composite._e0b_dup_pin = spy
    try:
        ply_path = out_dir / (path.stem + ".ply")
        summary = build_export(path, ply_path)
    finally:
        composite._e0b_dup_pin = orig

    records = brep_curves.iter_curve_records(data, 0, len(data))
    cset = dup_pin_oracle.curve_set(records, data)

    reps = []
    seen_spaces = set()
    for elements, dropped in captured:
        els = tuple((int(v), tuple(pt) if pt is not None else None) for v, pt in elements)
        if els in seen_spaces or not dropped:
            continue
        seen_spaces.add(els)
        pins, _kinds = curves.pin_skips(els)
        for mk, normal, loop in dropped:
            reps.append((int(mk), normal, list(loop), els, pins))

    loop_rows, slot_map = dup_pin_oracle.verify_reps(reps, cset)
    slots = dup_pin_oracle.slot_classes(slot_map)

    csv_rows = []
    for i, row in enumerate(loop_rows):
        counts = row["counts"]
        sv = row["skips"]
        csv_rows.append({
            "part": path.name,
            "rep": i,
            "marker": f"0x{row['mk']:02x}",
            "normal_class": "none" if row["normal"] is None else "stored",
            "battery": row["battery"],
            "verdict": row["verdict"],
            "n_refs": row["n_refs"],
            "skips": len(sv),
            "skips_verified": counts[dup_pin_oracle.VERIFIED],
            "skips_corner": counts[dup_pin_oracle.CORNER],
            "skips_violated": counts[dup_pin_oracle.VIOLATED],
            "skips_undecided": counts[dup_pin_oracle.UNDECIDED],
            "coincident": sum(1 for s in sv if s.coincident_neighbor),
            "max_skip_run": max((s.skip_run for s in sv), default=0),
            "strict_curves_max": max((s.strict_curves for s in sv), default=0),
            "reason": "; ".join(
                dict.fromkeys(s.reason for s in sv if s.reason)
            ),
        })

    battery_supported = sum(
        1
        for r in loop_rows
        if r["battery"] in ("coplanar", "normal-less")
    )
    summary_loops = _find_key(summary, "dup_pin_loops")
    stats = {
        "loops": len(loop_rows),
        "battery_supported": battery_supported,
        "summary_dup_pin_loops": (
            int(summary_loops) if summary_loops is not None else None
        ),
        "skips": sum(len(r["skips"]) for r in loop_rows),
        "cset": len(cset),
        "slots": slots,
        "skip_verdicts": {
            v: sum(r["counts"][v] for r in loop_rows)
            for v in (
                dup_pin_oracle.VERIFIED,
                dup_pin_oracle.CORNER,
                dup_pin_oracle.VIOLATED,
                dup_pin_oracle.UNDECIDED,
                dup_pin_oracle.UNPINNABLE,
            )
        },
    }
    return csv_rows, stats


def claims_rows(totals, n_parts):
    """The stage4b-schema claims for this run's scope (the fixtures
    given on the command line — nothing corpus-wide is claimed)."""
    loops = totals["loops"]
    sv = totals["skip_verdicts"]
    decidable = sv[dup_pin_oracle.VERIFIED] + sv[dup_pin_oracle.CORNER]
    return [
        {
            "claim": "dup-pin-oracle-pin-on-boundary-curve",
            "construct": "dup-pin oracle (U4-D)",
            "statement": (
                "every decidable skip position's dup-pin lies on a curve "
                "its written loop-neighbors lie on (33 3X circle/midring "
                "shell at R_TOL, or a law-holding 33 32 segment)"
            ),
            "scope": f"fixtures ({n_parts} parts)",
            "observations": decidable,
            "passes": decidable - sv[dup_pin_oracle.VIOLATED],
            "rate": (
                f"{(decidable - sv[dup_pin_oracle.VIOLATED]) / decidable:.4f}"
                if decidable
                else "undecidable (0 observations)"
            ),
            "label": "fact" if decidable else "unknown",
            "note": (
                "consistency, not bit-exactness: shell constraint (no "
                "plane normal in the records); adjacent-step pins on a "
                "coarse ring are the blind spot; coincident-neighbor "
                f"skips: {totals['coincident']}"
            ),
        },
        {
            "claim": "dup-pin-oracle-discriminates-wrong-pin",
            "construct": "dup-pin oracle selftest",
            "statement": (
                "a synthetic off-curve pin (the law grabbing a written "
                "element of a different vertex) classifies violated; an "
                "on-curve pin verifies; the corner form, the undecided "
                "class and the unpinnable fail-closed pin as designed"
            ),
            "scope": "committed synthetic negatives (--selftest)",
            "observations": 8,
            "passes": 8 - len(dup_pin_oracle.selftest()),
            "rate": "1.0000" if not dup_pin_oracle.selftest() else "0.0000",
            "label": "fact",
            "note": "the oracle's discriminating edge, pinned in tests/",
        },
    ]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("parts", nargs="*", type=Path, help="CATPart files")
    ap.add_argument("--out-dir", type=Path, default=None,
                    help="CSV + PLY output directory (default: a temp dir)")
    ap.add_argument("--loops-csv", type=Path, default=None,
                    help="explicit loops CSV path (default: <out-dir>/dup-pin-oracle-loops.csv)")
    ap.add_argument("--claims-csv", type=Path, default=None,
                    help="explicit claims CSV path (default: <out-dir>/dup-pin-oracle-claims.csv)")
    ap.add_argument("--selftest", action="store_true",
                    help="run the committed synthetic negatives and exit")
    args = ap.parse_args()

    if args.selftest:
        failures = dup_pin_oracle.selftest()
        for f in failures:
            print(f"SELFTEST-FAIL {f}")
        print(f"selftest: {'PASS' if not failures else 'FAIL'}")
        return 1 if failures else 0

    if not args.parts:
        ap.error("no parts given (or use --selftest)")

    out_dir = args.out_dir or Path(tempfile.mkdtemp(prefix="dup-pin-oracle-"))
    out_dir.mkdir(parents=True, exist_ok=True)
    loops_csv = args.loops_csv or out_dir / "dup-pin-oracle-loops.csv"
    claims_csv = args.claims_csv or out_dir / "dup-pin-oracle-claims.csv"

    totals = {
        "loops": 0, "skips": 0, "coincident": 0,
        "battery_supported": 0, "summary_dup_pin_loops": 0,
        "reconcile_mismatch": 0,
        "skip_verdicts": {v: 0 for v in (
            dup_pin_oracle.VERIFIED, dup_pin_oracle.CORNER,
            dup_pin_oracle.VIOLATED, dup_pin_oracle.UNDECIDED,
            dup_pin_oracle.UNPINNABLE,
        )},
        "slots": {"consistent": 0, "conflict": 0, "violated": 0, "undecided": 0},
    }
    with loops_csv.open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=LOOP_FIELDS)
        writer.writeheader()
        for path in args.parts:
            rows, stats = measure_part(path, out_dir)
            writer.writerows(rows)
            totals["loops"] += stats["loops"]
            totals["skips"] += stats["skips"]
            totals["coincident"] += sum(r["coincident"] for r in rows)
            totals["battery_supported"] += stats["battery_supported"]
            totals["slots"] = {
                k: totals["slots"][k] + stats["slots"][k]
                for k in totals["slots"]
            }
            for v in totals["skip_verdicts"]:
                totals["skip_verdicts"][v] += stats["skip_verdicts"][v]
            if stats["summary_dup_pin_loops"] is not None:
                totals["summary_dup_pin_loops"] += stats["summary_dup_pin_loops"]
                if stats["summary_dup_pin_loops"] != stats["battery_supported"]:
                    totals["reconcile_mismatch"] += 1
            sv = stats["skip_verdicts"]
            slots = stats["slots"]
            print(
                f"{path.name}: loops={stats['loops']} "
                f"battery-supported={stats['battery_supported']} "
                f"summary-dup-pin-loops={stats['summary_dup_pin_loops']} "
                f"curves={stats['cset']} "
                f"skips(v/c/x/u)={sv[dup_pin_oracle.VERIFIED]}/"
                f"{sv[dup_pin_oracle.CORNER]}/{sv[dup_pin_oracle.VIOLATED]}/"
                f"{sv[dup_pin_oracle.UNDECIDED]} "
                f"slots={json.dumps(slots, sort_keys=True)}"
            )

    with claims_csv.open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=CLAIM_FIELDS)
        writer.writeheader()
        writer.writerows(claims_rows(totals, len(args.parts)))

    sv = totals["skip_verdicts"]
    print(
        f"\nTOTAL parts={len(args.parts)} loops={totals['loops']} "
        f"battery-supported={totals['battery_supported']} "
        f"summary-dup-pin-loops={totals['summary_dup_pin_loops']} "
        f"reconcile-mismatch-parts={totals['reconcile_mismatch']}"
    )
    print(
        f"skip verdicts: verified={sv[dup_pin_oracle.VERIFIED]} "
        f"corner={sv[dup_pin_oracle.CORNER]} "
        f"violated={sv[dup_pin_oracle.VIOLATED]} "
        f"undecided={sv[dup_pin_oracle.UNDECIDED]} "
        f"unpinnable={sv[dup_pin_oracle.UNPINNABLE]} "
        f"coincident-flagged={totals['coincident']}"
    )
    print(f"slot classes: {json.dumps(totals['slots'], sort_keys=True)}")
    print(f"loops CSV: {loops_csv}")
    print(f"claims CSV: {claims_csv}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
