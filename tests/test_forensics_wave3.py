"""cp-07d wave-3 forensics helpers, CI-safe (no corpus, no OCCT)."""

from __future__ import annotations

import csv
import importlib.util
import math
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "triage" / "forensics_wave3.py"

_MODULE = None


def _load():
    global _MODULE
    if _MODULE is None:
        spec = importlib.util.spec_from_file_location("forensics_wave3_under_test", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        _MODULE = module
    return _MODULE


def test_selftest():
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--selftest"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "selftest ok" in proc.stdout


def test_float32_ulp():
    f = _load().float32_ulp
    assert f(1.0) == 2.0**-23
    assert f(1024.0) == 2.0 ** (10 - 23)
    assert f(0.0) == 2.0**-149
    assert math.isnan(f(math.inf))


def test_bbox_stats():
    stats = _load().bbox_stats([(0, 0, 0), (1, 2, -3), (0.5, 1, 1)])
    assert stats["x"] == 1
    assert stats["y"] == 2
    assert stats["z"] == 4
    assert stats["max_abs"] == 3
    assert abs(stats["diag"] - math.sqrt(1 + 4 + 16)) < 1e-12
    empty = _load().bbox_stats([])
    assert empty == {"x": 0.0, "y": 0.0, "z": 0.0, "diag": 0.0, "max_abs": 0.0}


def test_buckets():
    module = _load()
    assert module.decade_bucket(0.0) == "<=0"
    assert module.decade_bucket(5.0) == "1-10"
    assert module.decade_bucket(0.02) == "0.01-0.1"
    assert module.count_bucket(0, module.FACE_BUCKETS) == "0"
    assert module.count_bucket(6, module.FACE_BUCKETS) == "6-11"
    assert module.count_bucket(7, module.FACE_BUCKETS) == "6-11"
    assert module.count_bucket(10**6, module.FACE_BUCKETS) == "384+"


def test_parse_refusal():
    module = _load()
    rule3 = module.parse_refusal(
        "rule3: max_vertex_dist_mm=66.9 rel_volume_err=0.56 "
        "(tol volume=0.022, dist=0.001)"
    )
    assert rule3["displacement_mm"] == 66.9
    assert rule3["rel_volume_err"] == 0.56
    assert rule3["volume_tol_mm3"] == 0.022
    worker = module.parse_refusal(
        "worker: worker restart after timeout/crash; stderr tail: <none>"
    )
    assert worker["worker_stderr"] == "<none>"
    bare = module.parse_refusal("corner-refit-exceeded")
    assert bare["raw"] == "corner-refit-exceeded"
    assert bare["displacement_mm"] is None
    assert bare["corner_vertex"] is None
    assert bare["face_types"] == ""


def test_classify_refit():
    module = _load()
    assert module.classify_refit("x", "vertex 3: residual 1e-06 mm after refit") == "residual"
    assert module.classify_refit("x", "vertex 3: refit moved 0.003 mm (limit 0.002 mm)") == "displacement"
    assert module.classify_refit("x", "edge 1 collapsed to zero length after refit") == "collapsed"
    assert module.classify_refit("x", "vertex 1: incident surfaces are singular") == "singular"
    assert module.classify_refit("x", "vertex 1: refit is not finite") == "nonfinite"
    assert module.classify_refit("shell-non-manifold", "canonical edge") == "shell-non-manifold"


def test_cramers_v():
    module = _load()
    assert abs(module.cramers_v([("a", "x")] * 5 + [("b", "y")] * 5) - 1.0) < 1e-12
    independent = [("a", "x")] * 5 + [("a", "y")] * 5 + [("b", "x")] * 5 + [("b", "y")] * 5
    assert abs(module.cramers_v(independent)) < 1e-12
    assert module.cramers_v([("a", "x")] * 5) == 0.0


def _part(sha, cause, max_coord, faces, cyls, repo="r", version="v"):
    return {
        "sha256": sha,
        "primary_cause": cause,
        "max_abs_coord_mm": repr(max_coord),
        "bbox_diag_mm": repr(max_coord),
        "n_faces_jsonl": str(faces),
        "n_face_groups": str(faces),
        "n_triangles": str(faces * 2),
        "n_cylinders_fit": str(cyls),
        "repo": repo,
        "detected_version": version,
        "ceiling_class": "planar_cyl" if cyls else "planar_only",
        "local_path": f"corpus/{sha}.CATPart",
        "rerun_check": "displacement" if cause.startswith("corner") else "",
        "rerun_value_mm": repr(0.003) if cause.startswith("corner") else "",
        "f32_ulp_mm": repr(_load().float32_ulp(max_coord)),
    }


def test_build_summary_rows():
    module = _load()
    parts = [
        _part("a", "exact_ok", 1.0, 6, 0, repo="r1"),
        _part("b", "corner-refit-exceeded", 100.0, 20, 3),
        _part("c", "edge-spline-exceeded", 1000.0, 40, 5),
        _part("d", "rule3: bad", 10.0, 8, 1),
    ]
    with tempfile.TemporaryDirectory() as tmp:
        join = Path(tmp) / "join.csv"
        join.write_text(
            "step_file,product_name,catpart_stem,catpart_found,ceiling_class\n"
            "s,p,b,1,planar_cyl\n",
            encoding="utf-8",
        )
        rows = module.build_summary_rows(parts, join)
    tables = {row["table"] for row in rows}
    assert {"max_coord_decade", "separator", "analysis", "rescue"} <= tables
    best = [row for row in rows if row["bucket"] == "best_separator" and row["metric"] == "property"]
    assert len(best) == 1 and best[0]["value"]
    overlap = [row for row in rows if row["table"] == "tr1700_overlap"]
    assert overlap and overlap[0]["parts"] == "1"


def test_write_csv_roundtrip():
    module = _load()
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "out.csv"
        rows = [{"a": "1", "b": ""}, {"a": "2", "b": "x"}]
        module.write_csv(path, ("a", "b"), rows)
        with path.open(newline="", encoding="utf-8") as handle:
            assert list(csv.DictReader(handle)) == rows


def test_committed_summary_matches_recomputation():
    module = _load()
    data = ROOT / "docs" / "evidence" / "data"
    with (data / "exact-step-wave3-forensics-by-part.csv").open(newline="", encoding="utf-8") as handle:
        parts = list(csv.DictReader(handle))
    with (data / "exact-step-wave3-forensics-summary.csv").open(newline="", encoding="utf-8") as handle:
        committed = list(csv.DictReader(handle))
    recomputed = module.build_summary_rows(parts, data / "catia-step-oracle-join.csv")
    assert recomputed == committed
