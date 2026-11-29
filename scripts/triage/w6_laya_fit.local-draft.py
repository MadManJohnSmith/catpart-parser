#!/usr/bin/env python3
"""W6 laya domain calibrator: fit + calibrate on the 2,199 labeled parts
(official corpus + Submarino), report per-class accuracy/F1, and gate on
``route == "auto"`` / ``probabilities`` — never raw ``confidence``.

Input: the compact JSONL from ``w6_build_features.py``. Label: ``fail_family``
(pass / check:empty-mesh / check:not-manifold / error:* / fail-unclassified).
Split: official dev = train/calibrate, official held-out + Submarino = eval
(distribution shift is the interesting case: train official-only, test
Submarino too).

Also runs the deterministic router (router.py) over the same records and
compares laya vs the router on the router's residue (records where
``route`` returns None), the exact set jev-1.13-free was measured on
(34.5% route accuracy on L5 residue).

Usage:
  python3 scripts/triage/w6_laya_fit.py --features <features.jsonl> \
      [--out-dir ~/.local/state/catpart-parser/w6-laya]
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts/triage"))

import router  # noqa: E402


def laya_record(rec: dict) -> dict:
    """Compact feature record -> laya fit() input (flat JSON features)."""
    return {
        "source": rec["source"],
        "split": rec["split"],
        "version_family": rec["version_family"],
        "classification": rec["classification"] or "unknown",
        "container_count": len(rec["containers"]),
        "has_CGMGeom": "CGMGeom" in rec["containers"],
        "has_CATPrtCont": "CATPrtCont" in rec["containers"],
        "has_CATStdCont": "CATStdCont" in rec["containers"],
        "has_CATCGRCont": "CATCGRCont" in rec["containers"],
        "error_class": rec["error_class"] or "none",
        "failed_check": rec["failed_check"] or "none",
        "open_class": rec["open_class"] or "none",
        "vertex_count": rec["vertex_count"] or 0,
        "triangle_count": rec["triangle_count"] or 0,
        "degenerate_triangle_count": rec["degenerate_triangle_count"] or 0,
        "display_points": rec["display_points"] or 0,
        "display_segments": rec["display_segments"] or 0,
        "mesh_manifold": rec["mesh_manifold"] if rec["mesh_manifold"] is not None else "na",
        "mesh_closed": rec["mesh_closed"] if rec["mesh_closed"] is not None else "na",
        "boundary_edge_count": rec["boundary_edge_count"] or 0,
        "size_bytes": rec["size_bytes"] or 0,
        "warning_count": len(rec["warnings"]),
        "warnings": rec["warnings"],
        "seconds": rec["seconds"] or 0.0,
    }


def route_record(rec: dict) -> dict | None:
    """Feature record -> router.make_record input; None where unsupported."""
    return router.make_record(
        path=rec["path"],
        source="submarine-m1" if rec["source"] == "submarine" else "open-rate",
        error_class=rec["error_class"] or "",
        failed_check=rec["failed_check"] or "",
        l2_status=rec["l2_status"] or "",
        open_kind=rec["open_class"] or "",
        warnings=rec["warnings"],
        triangle_count=rec["triangle_count"] or 0,
        point_count=rec["vertex_count"] or 0,
        display_points=rec["display_points"] or 0,
        display_segments=rec["display_segments"] or 0,
        size_bytes=rec["size_bytes"],
        report_kind=None,
    )


def prf(confusion: dict[str, Counter], cls: str) -> tuple[float, float, float]:
    tp = confusion[cls][cls]
    fp = sum(c[cls] for k, c in confusion.items() if k != cls)
    fn = sum(confusion[cls].values()) - tp
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * p * r / (p + r) if p + r else 0.0
    return p, r, f1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--features", type=Path, required=True)
    ap.add_argument("--out-dir", type=Path, default=Path.home() / ".local/state/catpart-parser/w6-laya")
    args = ap.parse_args()

    import laya  # USE_TF=0 is set by the caller (python -B, env USE_TF=0)

    records = [json.loads(line) for line in args.features.read_text().splitlines() if line]
    labeled = [r for r in records if r["l2_status"]]
    print(f"labeled records: {len(labeled)}")
    print("fail_family dist:", dict(Counter(r["fail_family"] for r in labeled)))

    train = [r for r in labeled if r["split"] == "dev"]
    eval_official = [r for r in labeled if r["split"] == "held-out"]
    eval_sub = [r for r in labeled if r["split"] == "submarine"]
    print(f"train(dev)={len(train)} eval(held-out)={len(eval_official)} eval(sub)={len(eval_sub)}")

    agent = laya.Agent()
    agent.fit([laya_record(r) for r in train], [r["fail_family"] for r in train])
    agent.calibrate(
        [laya_record(r) for r in train], [r["fail_family"] for r in train]
    )

    results = {}
    for name, subset in (("held-out", eval_official), ("submarine", eval_sub)):
        confusion: dict[str, Counter] = {}
        gated = 0
        for r in subset:
            pred = agent.predict(laya_record(r))
            route = getattr(pred, "route", None) or (pred.get("route") if isinstance(pred, dict) else None)
            probs = getattr(pred, "probabilities", None) or (pred.get("probabilities") if isinstance(pred, dict) else None)
            if route != "auto":
                gated += 1
                continue
            best = max(probs, key=probs.get) if probs else None
            truth = r["fail_family"]
            confusion.setdefault(truth, Counter())[best or "?"] += 1
        correct = sum(c[k] for k, c in confusion.items())
        total = sum(sum(c.values()) for c in confusion.values())
        acc = correct / total if total else 0.0
        print(f"\n== {name}: acc={acc:.4f} on {total} auto-routed ({gated} gated out) ==")
        classes = sorted({k for c in confusion.values() for k in c} | set(confusion))
        for cls in classes:
            p, r_, f1 = prf(confusion, cls)
            print(f"  {cls:34s} P={p:.3f} R={r_:.3f} F1={f1:.3f}")
        results[name] = {
            "accuracy": acc,
            "auto_routed": total,
            "gated_out": gated,
            "per_class": {cls: {"P": prf(confusion, cls)[0], "R": prf(confusion, cls)[1], "F1": prf(confusion, cls)[2]} for cls in classes},
        }

    # Deterministic-router residue on the same records: laya's arbitration target.
    residue, routed = [], 0
    for r in labeled:
        rec = route_record(r)
        bucket = router.route(rec) if rec is not None else None
        if bucket is None:
            residue.append(r)
        else:
            routed += 1
    print(f"\nrouter: {routed} routed deterministically, {len(residue)} residue (route=None)")
    residue_truth = Counter(r["fail_family"] for r in residue)
    print("residue truth dist:", dict(residue_truth))

    args.out_dir.mkdir(parents=True, exist_ok=True)
    out = {
        "schema": "w6-laya-fit-1",
        "n_train": len(train),
        "results": results,
        "router_residue": len(residue),
        "residue_truth": dict(residue_truth),
    }
    (args.out_dir / "laya-fit-metrics.json").write_text(json.dumps(out, indent=1))
    print(f"metrics -> {args.out_dir/'laya-fit-metrics.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
