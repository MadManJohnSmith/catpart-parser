"""dyn-131: exact-STEP validation-residue census, CI-safe (no corpus, no OCCT).

The builder must reproduce the two committed CSVs byte-for-byte from the
committed dyn-125/dyn-52/dyn-18/dyn-28/dyn-40 CSVs.  These tests also
recompute the Rule-3 gates, the first-failing-rule counters, the
subcluster taxonomy, the prior-evidence join and the correctable versus
honest-limit split, so a shifted or re-worded cell fails here instead of
landing green.
"""

from __future__ import annotations

import csv
import importlib.util
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILDER = ROOT / "scripts" / "triage" / "build_dyn131_residue_census.py"
DATA = ROOT / "docs" / "evidence" / "data"
PARTS = DATA / "dyn-131-residue-parts.csv"
CLUSTERS = DATA / "dyn-131-residue-clusters.csv"
DYN125_PARTS = DATA / "dyn-125-dev-parts.csv"
DYN125_TAXONOMY = DATA / "dyn-125-dev-taxonomy.csv"
DYN52_PARTS = DATA / "topology-refusals-parts.csv"
DYN18_DIAG = DATA / "corner-refit-diag.csv"
DYN28_CENSUS = DATA / "no-closed-shell-diag.csv"
DYN40_STAGE = DATA / "emitter-timeouts-stage-times.csv"

_BUILDER_MODULE = None


def _load_builder():
    global _BUILDER_MODULE
    if _BUILDER_MODULE is None:
        spec = importlib.util.spec_from_file_location(
            "build_dyn131_residue_census_under_test", BUILDER
        )
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        _BUILDER_MODULE = module
    return _BUILDER_MODULE


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _header(path: Path) -> list[str]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle).fieldnames or ())


def test_builder_check_is_byte_identical():
    proc = subprocess.run(
        [sys.executable, str(BUILDER), "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "dyn-131 residue census: OK" in proc.stdout
    assert "63 parts / 13 subclusters" in proc.stdout


def test_render_is_deterministic_and_matches_the_committed_bytes():
    builder = _load_builder()
    first_parts, first_clusters = builder.build()
    second_parts, second_clusters = builder.build()
    assert first_parts == second_parts
    assert first_clusters == second_clusters
    rendered = builder.render(first_parts, first_clusters)
    assert rendered[PARTS].encode("utf-8") == PARTS.read_bytes()
    assert rendered[CLUSTERS].encode("utf-8") == CLUSTERS.read_bytes()
    assert b"\r" not in PARTS.read_bytes()
    assert b"\r" not in CLUSTERS.read_bytes()


def test_committed_tables_are_the_recomputation():
    builder = _load_builder()
    part_rows, cluster_rows = builder.build()
    assert _header(PARTS) == list(builder.PARTS_HEADER)
    assert _header(CLUSTERS) == list(builder.CLUSTERS_HEADER)
    assert _rows(PARTS) == part_rows
    assert _rows(CLUSTERS) == cluster_rows


def test_population_is_the_63_committed_residue_rows():
    builder = _load_builder()
    part_rows, _cluster_rows = builder.build()
    dyn125 = _rows(DYN125_PARTS)
    by_sha = {row["sha256"]: row for row in dyn125}
    assert len(part_rows) == 63
    assert len({row["sha256"] for row in part_rows}) == 63
    for row in part_rows:
        source = by_sha[row["sha256"]]
        assert (row["status"], row["primary_cause"]) == (
            source["status"],
            source["primary_cause"],
        )
        assert source["status"] != "exact_ok"
        assert row["local_path"].startswith("corpus/")
        assert "heldout" not in row["local_path"].lower()
    assert Counter(row["parent_cluster"] for row in part_rows) == {
        "validation_failed/BRepCheck_CheckFail": 12,
        "validation_failed/rule3": 12,
        "validation_failed/rule1": 7,
        "validation_failed/rule2": 2,
        "emitter_refused/corner-refit-shift-exceeded": 18,
        "emitter_refused/corner-refit-residual-exceeded": 4,
        "error/timeout": 5,
        "emitter_refused/fit-budget-exceeded": 3,
    }


def test_subcluster_taxonomy_and_classification_split():
    builder = _load_builder()
    part_rows, cluster_rows = builder.build()
    assert Counter(row["subcluster"] for row in part_rows) == {
        "rule3-valid-kernel-invalid": 11,
        "rule3-invalid-negative-volume": 1,
        "volume+distance": 11,
        "distance-only": 1,
        "metric-ineligible-revolution": 7,
        "open-shell-3-free-edges": 2,
        "displacement-measured": 5,
        "displacement-inferred": 13,
        "envelope-boundary-precision": 1,
        "residual-over-envelope": 3,
        "decoder-bound-profiled": 1,
        "unprofiled-over-cap": 4,
        "over-fit-budget": 3,
    }
    by_class = Counter()
    by_action = Counter()
    for row in cluster_rows:
        by_class[row["classification"]] += int(row["count"])
        by_action[row["phase2_action"]] += int(row["count"])
    assert by_class == {"correctable": 13, "honest_limit": 50}
    assert by_action == {"fix": 13, "diagnose-first": 5, "no-fix": 45}
    assert {row["classification"] for row in cluster_rows} <= {
        "correctable",
        "honest_limit",
    }
    assert {row["root_cause_grade"] for row in cluster_rows} <= {
        "proven",
        "inferred",
        "unknown",
    }
    assert {row["phase2_action"] for row in cluster_rows} <= {
        "fix",
        "diagnose-first",
        "no-fix",
    }


def test_taxonomy_counts_and_samples_match_the_dyn125_source():
    builder = _load_builder()
    part_rows, _cluster_rows = builder.build()
    taxonomy = {
        (row["status"], row["primary_cause"]): row
        for row in _rows(DYN125_TAXONOMY)
    }
    for status, cause in builder.RESIDUE_CLUSTERS:
        parent = f"{status}/{cause}"
        selected = sorted(
            row["sha256"] for row in part_rows if row["parent_cluster"] == parent
        )
        expected = taxonomy[(status, cause)]
        assert len(selected) == int(expected["count"])
        assert selected[:5] == expected["sample_part_ids"].split(";")
    assert sum(int(row["count"]) for row in taxonomy.values() if
               (row["status"], row["primary_cause"]) in set(builder.RESIDUE_CLUSTERS)) == 63


def test_rule3_gates_and_first_failing_rule_counters_are_recomputed():
    builder = _load_builder()
    part_rows, cluster_rows = builder.build()
    for row in part_rows:
        rel = row["rel_volume_err"]
        tol = row["volume_tol_rel"]
        if rel and tol:
            assert row["volume_gate"] == (
                "pass" if float(rel) <= float(tol) else "fail"
            )
        else:
            assert row["volume_gate"] == "not_run"
        dist = row["max_vertex_dist_mm"]
        if dist:
            assert row["distance_gate"] == (
                "pass" if float(dist) <= 1e-3 else "fail"
            )
        else:
            assert row["distance_gate"] == "not_run"
        if row["rule1_ok"] == "0":
            assert row["rule3_failed_gates"] == "not_run"
            assert row["rule2_ok"] == "0"
            assert row["rule3_ok"] == "0"
        if row["refusal_class"] == "rule1":
            assert row["refused_surface_entity"] == "SURFACE_OF_REVOLUTION"
    for cluster in cluster_rows:
        rows = [
            row
            for row in part_rows
            if row["parent_cluster"] == cluster["parent_cluster"]
            and row["subcluster"] == cluster["subcluster"]
        ]
        assert int(cluster["count"]) == len(rows)
        assert int(cluster["n_rule1_fail"]) == sum(
            row["rule1_ok"] == "0" for row in rows
        )
        assert int(cluster["n_rule2_fail"]) == sum(
            row["rule1_ok"] == "1" and row["rule2_ok"] == "0"
            for row in rows
        )
        assert int(cluster["n_rule3_fail"]) == sum(
            row["rule3_failed_gates"]
            in {"volume", "distance", "volume+distance"}
            for row in rows
        )
        assert int(cluster["n_rule1_not_run"]) == sum(
            row["rule1_ok"] == "" for row in rows
        )
        assert int(cluster["n_rule2_not_run"]) == sum(
            row["rule1_ok"] != "1" for row in rows
        )
        assert int(cluster["n_rule3_not_run"]) == sum(
            row["rule3_failed_gates"] == "not_run" for row in rows
        )
    rule1 = next(row for row in cluster_rows if row["subcluster"] == "metric-ineligible-revolution")
    assert rule1["n_rule1_fail"] == "7"
    assert rule1["n_rule2_fail"] == "0"
    assert rule1["n_rule3_fail"] == "0"
    assert rule1["n_rule2_not_run"] == "7"
    assert rule1["n_rule3_not_run"] == "7"
    rule2 = next(row for row in cluster_rows if row["subcluster"] == "open-shell-3-free-edges")
    assert (rule2["n_rule2_fail"], rule2["n_rule3_fail"]) == ("2", "0")


def test_rule1_geometry_is_curved_but_surface_counts_are_absent():
    builder = _load_builder()
    part_rows, cluster_rows = builder.build()
    rule1_rows = [
        row for row in part_rows if row["parent_cluster"] == "validation_failed/rule1"
    ]
    assert len(rule1_rows) == 7
    for row in rule1_rows:
        assert row["refused_surface_entity"] == "SURFACE_OF_REVOLUTION"
        assert row["geometry_measured"] == "1"
        assert row["occt_measured"] == "0"
        assert row["surface_counts_measured"] == "0"
        assert row["curved_faces"] == "1"
        assert row["planar_only"] == "0"
        assert row["n_solids"] == "0"  # runner default, not an OCCT reading
    cluster = next(
        row for row in cluster_rows if row["subcluster"] == "metric-ineligible-revolution"
    )
    assert cluster["n_geometry_measured"] == "7"
    assert cluster["n_occt_measured"] == "0"
    assert cluster["n_surface_counts_measured"] == "0"
    assert cluster["n_curved"] == "7"


def test_prior_evidence_join_is_the_committed_families():
    builder = _load_builder()
    part_rows, _cluster_rows = builder.build()
    assert Counter(row["prior_source"] for row in part_rows) == {
        "dyn-52": 36,
        "dyn-18": 1,
        "": 26,
    }
    dyn52 = {row["sha256"]: row for row in _rows(DYN52_PARTS)}
    dyn18 = {
        row["sha256"]: row
        for row in _rows(DYN18_DIAG)
        if row["is_first_failure"] == "1"
    }
    for row in part_rows:
        if row["prior_source"] == "dyn-52":
            source = dyn52[row["sha256"]]
            assert row["prior_sub_mechanism"] == source["sub_mechanism"]
            assert row["prior_root_cause"] == source["root_cause"]
            assert row["prior_bad_wires"] == source["deep_bad_wires"]
            assert row["prior_seam_edges"] == source["deep_seam_edges"]
            assert row["prior_n_faces"] == source["n_faces"]
        elif row["prior_source"] == "dyn-18":
            source = dyn18[row["sha256"]]
            assert row["prior_corner_shift_mm"] == source["dyn18_shift_mm"]
            assert row["prior_corner_residual_mm"] == source["dyn18_residual_mm"]
            assert row["prior_shift_limit_mm"] == source["shift_limit_mm"]
            assert row["prior_residual_limit_mm"] == source["residual_limit_mm"]
    occt = [row for row in part_rows if row["prior_sub_mechanism"] == "occt-checkfail"]
    assert len(occt) == 10
    assert sum(int(row["prior_bad_wires"]) for row in occt) == 87
    assert sum(int(row["prior_seam_edges"]) for row in occt) == 167
    assert sum(int(row["prior_bad_shells"] or 0) for row in occt) == 0
    measured = [
        row for row in part_rows if row["subcluster"] == "displacement-measured"
    ]
    assert len(measured) == 5
    for row in measured:
        assert float(row["prior_corner_shift_mm"]) > float(
            row["prior_shift_limit_mm"]
        )
    assert next(
        row for row in measured if row["sha256"].startswith("346091")
    )["prior_source"] == "dyn-18"


def test_mesh_census_and_stage_profile_joins():
    builder = _load_builder()
    part_rows, _cluster_rows = builder.build()
    dyn28 = {row["part_id"]: row for row in _rows(DYN28_CENSUS)}
    dyn40: dict[str, dict[str, str]] = {}
    for row in _rows(DYN40_STAGE):
        if row["selection"] != "timeouts":
            continue
        previous = dyn40.get(row["part_id"])
        key = (float(row["total_ms"]), row["stage"])
        if previous is None or key > (
            float(previous["total_ms"]),
            previous["stage"],
        ):
            dyn40[row["part_id"]] = row
    assert sum(row["dyn28_present"] == "1" for row in part_rows) == 10
    assert sum(row["dyn40_present"] == "1" for row in part_rows) == 4
    for row in part_rows:
        if row["dyn28_present"] == "1":
            source = dyn28[row["sha256"]]
            assert row["dyn28_n_vertices"] == source["n_vertices"]
            assert row["dyn28_n_triangles"] == source["n_triangles"]
            assert row["dyn28_n_groups"] == source["n_groups"]
        if row["dyn40_present"] == "1":
            source = dyn40[row["sha256"]]
            assert row["dyn40_dominant_stage"] == source["stage"]
            assert row["dyn40_dominant_stage_ms"] == source["total_ms"]
    fit_budget = [
        row
        for row in part_rows
        if row["parent_cluster"] == "emitter_refused/fit-budget-exceeded"
    ]
    assert len(fit_budget) == 3
    assert {int(row["dyn28_n_triangles"]) for row in fit_budget} == {
        484980,
        487214,
        658972,
    }
    for row in fit_budget:
        assert int(row["dyn28_n_triangles"]) > 475_000
        assert row["dyn40_present"] == "1"
    timeouts = [row for row in part_rows if row["parent_cluster"] == "error/timeout"]
    assert len(timeouts) == 5
    for row in timeouts:
        assert row["refusal_class"] == "timeout"
        assert float(row["emit_ms"]) >= 299_000.0
    decoder = next(
        row for row in timeouts if row["subcluster"] == "decoder-bound-profiled"
    )
    assert decoder["dyn40_dominant_stage"] == "mesh-export"
    assert decoder["sha256"].startswith("13bb5c0c49")


def test_citations_and_prior_evidence_paths_resolve():
    builder = _load_builder()
    _part_rows, cluster_rows = builder.build()
    for cluster in cluster_rows:
        for ref in cluster["code_refs"].split(";"):
            path_text, line_text = ref.rsplit(":", 1)
            path = ROOT / path_text
            assert path.exists(), ref
            lines = path.read_text(encoding="utf-8").splitlines()
            assert 1 <= int(line_text) <= len(lines), ref
        for evidence in cluster["prior_evidence"].split(";"):
            if evidence:
                assert (ROOT / evidence).exists(), evidence
        assert cluster["finding"]
        assert cluster["root_cause"]
        assert cluster["phase2_fix"]
        assert cluster["acceptance"]


def test_metric_thresholds_and_fit_cap_are_pinned():
    validator = (ROOT / "scripts/triage/exact_step_validate.py").read_text(
        encoding="utf-8"
    )
    emitter = (ROOT / "scripts/triage/exact_step_emitter.py").read_text(
        encoding="utf-8"
    )
    assert "MAX_VERTEX_DIST_MM = 1e-3" in validator
    assert "PLANE_VOLUME_TOL_REL = 1e-6" in validator
    assert "FIT_BUDGET_TRIANGLES = 475_000" in emitter
    builder_source = BUILDER.read_text(encoding="utf-8")
    assert "import catpart" not in builder_source
    assert "subprocess" not in builder_source
    assert "OCP" not in builder_source


def test_csv_headers_have_no_duplicate_columns():
    for path in (PARTS, CLUSTERS):
        header = _header(path)
        assert len(header) == len(set(header)), path
        assert all(re.fullmatch(r"[a-z0-9_]+", name) for name in header), path
