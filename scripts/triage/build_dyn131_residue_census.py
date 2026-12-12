#!/usr/bin/env python3
"""Build the dyn-131 exact-STEP validation-residue census from committed CSVs.

Phase 1 of dyn-131 is a diagnosis with no source change and no corpus/OCCT
run.  The population is the 63 ``dev`` parts that dyn-125 still fails in
the validation/refit/timeout residue, selected from the committed
``dyn-125-dev-parts.csv`` through the committed
``dyn-125-dev-taxonomy.csv``:

* 12 ``validation_failed,BRepCheck_CheckFail``;
* 12 ``validation_failed,rule3``;
*  7 ``validation_failed,rule1``;
*  2 ``validation_failed,rule2``;
* 18 ``emitter_refused,corner-refit-shift-exceeded``;
*  4 ``emitter_refused,corner-refit-residual-exceeded``;
*  5 ``error,timeout``;
*  3 ``emitter_refused,fit-budget-exceeded``.

The builder reads only committed CSVs (no corpus payload, no OCCT) and
writes two deterministic tables:

* ``dyn-131-residue-parts.csv`` -- one row per residue part, with the
  exact dyn-125 validator/emitter cells (status, cause, OCCT statuses,
  refusal, the applied Rule-3 gates, geometry and timings), the
  per-part subcluster, and clearly-labelled joins to the committed
  dyn-28 mesh census, dyn-40 stage profile and dyn-52/dyn-18 forensic
  families;
* ``dyn-131-residue-clusters.csv`` -- one row per (taxonomy cluster,
  subcluster), with recomputed arithmetic, the measured signature, the
  correctable/honest-limit classification, code citations against
  ``main @ bc964da`` and the phase-2 action/acceptance.

Determinism: committed input order is not trusted; parts are sorted by
``(subcluster order, sha256)`` and clusters by a fixed order.  Every
cell is either copied verbatim from an input CSV or formatted with a
fixed precision.  ``--check`` rebuilds in memory and compares the
committed bytes, so CI needs no corpus, no OCCT and no clock.

Run::

    python scripts/triage/build_dyn131_residue_census.py
    python scripts/triage/build_dyn131_residue_census.py --check
    python scripts/triage/build_dyn131_residue_census.py --out-dir /tmp/dyn131
"""

from __future__ import annotations

import argparse
import csv
import io
import re
import statistics
import sys
from pathlib import Path
from typing import Iterable

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"

DYN125_PARTS = DATA / "dyn-125-dev-parts.csv"
DYN125_TAXONOMY = DATA / "dyn-125-dev-taxonomy.csv"
DYN52_PARTS = DATA / "topology-refusals-parts.csv"
DYN18_DIAG = DATA / "corner-refit-diag.csv"
DYN28_CENSUS = DATA / "no-closed-shell-diag.csv"
DYN40_STAGE = DATA / "emitter-timeouts-stage-times.csv"

OUT_PARTS = DATA / "dyn-131-residue-parts.csv"
OUT_CLUSTERS = DATA / "dyn-131-residue-clusters.csv"

#: The dyn-125 deterministic fit-work cap (scripts/triage/exact_step_emitter.py:81).
#: Kept as a literal so this builder reads CSVs only; the test pins the three
#: fit-budget rows above it.
FIT_BUDGET_TRIANGLES = 475_000

#: Residue taxonomy groups, in the note's order.  Each entry is the exact
#: ``(status, primary_cause)`` key used by the dyn-125 taxonomy CSV.
RESIDUE_CLUSTERS: tuple[tuple[str, str], ...] = (
    ("validation_failed", "BRepCheck_CheckFail"),
    ("validation_failed", "rule3"),
    ("validation_failed", "rule1"),
    ("validation_failed", "rule2"),
    ("emitter_refused", "corner-refit-shift-exceeded"),
    ("emitter_refused", "corner-refit-residual-exceeded"),
    ("error", "timeout"),
    ("emitter_refused", "fit-budget-exceeded"),
)

#: One row per fix-relevant subcluster, in output order.  The parent cluster
#: is the committed taxonomy key; the subcluster is computed from the
#: measured cells (never from prose).
SUBCLUSTER_ORDER: tuple[tuple[str, str], ...] = (
    ("validation_failed/BRepCheck_CheckFail", "rule3-valid-kernel-invalid"),
    ("validation_failed/BRepCheck_CheckFail", "rule3-invalid-negative-volume"),
    ("validation_failed/rule3", "volume+distance"),
    ("validation_failed/rule3", "distance-only"),
    ("validation_failed/rule1", "metric-ineligible-revolution"),
    ("validation_failed/rule2", "open-shell-3-free-edges"),
    ("emitter_refused/corner-refit-shift-exceeded", "displacement-measured"),
    ("emitter_refused/corner-refit-shift-exceeded", "displacement-inferred"),
    (
        "emitter_refused/corner-refit-residual-exceeded",
        "envelope-boundary-precision",
    ),
    ("emitter_refused/corner-refit-residual-exceeded", "residual-over-envelope"),
    ("error/timeout", "decoder-bound-profiled"),
    ("error/timeout", "unprofiled-over-cap"),
    ("emitter_refused/fit-budget-exceeded", "over-fit-budget"),
)

PARTS_HEADER: tuple[str, ...] = (
    "sha256",
    "parent_cluster",
    "subcluster",
    "status",
    "primary_cause",
    "occt_statuses",
    "occt_is_valid",
    "refusal_class",
    "refusal",
    "refused_surface_entity",
    "refusal_free_edges",
    "rule1_ok",
    "rule2_ok",
    "rule3_ok",
    "volume_gate",
    "distance_gate",
    "rule3_failed_gates",
    "rel_volume_err",
    "volume_tol_rel",
    "max_vertex_dist_mm",
    "volume_mm3",
    "mesh_volume_mm3",
    "occt_volume_negative",
    "geometry_measured",
    "occt_measured",
    "surface_counts_measured",
    "n_solids",
    "n_faces",
    "n_planes",
    "n_cylinders",
    "n_cones",
    "n_spheres",
    "n_tori",
    "n_other_surfaces",
    "n_decoded",
    "n_fitted",
    "planar_only",
    "curved_faces",
    "emit_ms",
    "validate_ms",
    "rss_mb",
    "census_band",
    "closed_shells",
    "open_shell_rescue",
    "pilot_slice",
    "wave5_status",
    "wave5_cause",
    "dyn28_present",
    "dyn28_n_vertices",
    "dyn28_n_triangles",
    "dyn28_n_groups",
    "dyn28_boundary_edges",
    "dyn28_root_cause_class",
    "dyn40_present",
    "dyn40_dominant_stage",
    "dyn40_dominant_stage_ms",
    "prior_source",
    "prior_sub_mechanism",
    "prior_root_cause",
    "prior_action",
    "prior_refusal",
    "prior_corner_shift_mm",
    "prior_corner_residual_mm",
    "prior_shift_limit_mm",
    "prior_residual_limit_mm",
    "prior_bad_wires",
    "prior_seam_edges",
    "prior_bad_shells",
    "prior_n_faces",
    "prior_fix_class",
    "prior_recovery_upper_bound",
    "local_path",
)

CLUSTERS_HEADER: tuple[str, ...] = (
    "parent_cluster",
    "subcluster",
    "status",
    "primary_cause",
    "count",
    "pct_of_residue",
    "pct_of_parent",
    "pct_of_dev",
    "sample_part_ids",
    "signature",
    "finding",
    "classification",
    "root_cause",
    "root_cause_grade",
    "phase2_action",
    "phase2_fix",
    "code_refs",
    "prior_evidence",
    "acceptance",
    "n_rule1_fail",
    "n_rule2_fail",
    "n_rule3_fail",
    "n_rule1_not_run",
    "n_rule2_not_run",
    "n_rule3_not_run",
    "n_volume_gate_pass",
    "n_volume_gate_fail",
    "n_volume_gate_not_run",
    "n_distance_gate_pass",
    "n_distance_gate_fail",
    "n_distance_gate_not_run",
    "occt_statuses",
    "refusal_classes",
    "refused_surface_entities",
    "n_geometry_measured",
    "n_geometry_unknown",
    "n_occt_measured",
    "n_surface_counts_measured",
    "n_multi_solid",
    "n_negative_volume",
    "n_planar_only",
    "n_curved",
    "n_solids_min",
    "n_solids_max",
    "n_faces_min",
    "n_faces_max",
    "n_planes_total",
    "n_cylinders_total",
    "n_cones_total",
    "n_spheres_total",
    "n_tori_total",
    "n_other_surfaces_total",
    "n_decoded_total",
    "n_fitted_total",
    "n_emit_ms",
    "emit_ms_min",
    "emit_ms_median",
    "emit_ms_max",
    "emit_ms_sum",
    "n_validate_ms",
    "validate_ms_min",
    "validate_ms_median",
    "validate_ms_max",
    "validate_ms_sum",
    "n_dyn28",
    "dyn28_n_triangles_min",
    "dyn28_n_triangles_max",
    "n_dyn28_above_fit_budget",
    "n_dyn40_profiled",
    "prior_sources",
    "n_prior_measured",
)

#: Static diagnosis per (parent, subcluster).  Counts and measured cells are
#: recomputed; this table carries only the interpretation, the code citations
#: against main @ bc964da and the phase-2 contract.  ``finding`` is the
#: human-readable evidence line; ``signature`` is computed mechanically.
CLUSTER_SPECS: dict[tuple[str, str], dict[str, str]] = {
    (
        "validation_failed/BRepCheck_CheckFail",
        "rule3-valid-kernel-invalid",
    ): {
        "finding": (
            "faithful geometry rejected by the kernel: Rule 3 volume+distance "
            "pass on all rows, yet BRepCheck_Analyzer.IsValid() is false and "
            "the synthesized status list is only BRepCheck_CheckFail; the "
            "dyn-52 rows for these 10 wave-5-identical parts carry 87 bad "
            "wires and 167 seam edges with 0 bad shells, so the defect is "
            "wire/seam topology rather than surface fit"
        ),
        "classification": "correctable",
        "root_cause": (
            "kernel-invalid B-Rep with a bad face wire; the writer assembles "
            "each face loop without asserting that the concatenated chains "
            "close, then emits CLOSED_SHELL without an edge-use audit"
        ),
        "root_cause_grade": "inferred",
        "phase2_action": "fix",
        "phase2_fix": (
            "P2-1 names the per-sub-shape BRepCheck status; then add a "
            "pre-emission loop audit (chain endpoints contiguous and "
            "loop_vertices[-1]==loop_vertices[0]) in build_shell_topology and "
            "an EDGE_CURVE-used-exactly-twice-with-opposite-senses audit in "
            "_emit_shell; reorder the chain list by endpoint matching when the "
            "loop is recoverable, otherwise refuse face-loop-unclosed before "
            "writing.  The Rule 1/2/3 gates are untouched"
        ),
        "code_refs": (
            "scripts/triage/exact_step_validate.py:1099;"
            "scripts/triage/exact_step_validate.py:1202;"
            "scripts/triage/exact_step_validate.py:1569;"
            "src/catpart/brep/exact_solid.py:3550;"
            "src/catpart/brep/exact_solid.py:3758;"
            "src/catpart/brep/exact_solid.py:3985;"
            "src/catpart/brep/exact_solid.py:4495"
        ),
        "prior_evidence": (
            "docs/evidence/2026-12-07-topology-refusals-forensics.md;"
            "docs/evidence/data/topology-refusals-parts.csv"
        ),
        "acceptance": (
            "11-part sample measured: each part is exact_ok (Rules 1/2/3) or "
            "fails closed with a named refusal; no emitted OCCT-invalid solid "
            "counted as a gain; 150/150 deterministic regression exact rows "
            "retained"
        ),
    },
    (
        "validation_failed/BRepCheck_CheckFail",
        "rule3-invalid-negative-volume",
    ): {
        "finding": (
            "multi-solid output whose total OCCT volume is negative against a "
            "positive mesh volume; Rule 3 volume and distance both fail; the "
            "dyn-52 relaxed-corner experiments on this part emitted invalid, "
            "so this is an extraction/orientation defect, not a wire-only one"
        ),
        "classification": "honest_limit",
        "root_cause": (
            "per-solid sign/void grouping is wrong (a nested or inverted "
            "component is emitted as a second MANIFOLD_SOLID_BREP); the "
            "specific extraction error is not identified from committed data"
        ),
        "root_cause_grade": "inferred",
        "phase2_action": "diagnose-first",
        "phase2_fix": (
            "diagnose the per-solid volumes and the outer/void grouping in "
            "extract_closed_components before any repair; an orientation flip "
            "or void classification is only accepted if the independent OCCT "
            "validator returns one positive solid (or BREP_WITH_VOIDS) with "
            "Rules 2 and 3 passing; no tolerance change"
        ),
        "code_refs": (
            "scripts/triage/exact_step_validate.py:1569;"
            "src/catpart/brep/exact_solid.py:2765;"
            "src/catpart/brep/exact_solid.py:2783;"
            "src/catpart/brep/exact_solid.py:5501"
        ),
        "prior_evidence": (
            "docs/evidence/2026-12-07-topology-refusals-forensics.md;"
            "docs/evidence/data/topology-refusals-parts.csv"
        ),
        "acceptance": (
            "1-part sample: exact_ok (Rules 1/2/3) or a documented fail-closed "
            "negative; an emission that still fails Rule 2/3 is never counted "
            "as a gain"
        ),
    },
    ("validation_failed/rule3", "volume+distance"): {
        "finding": (
            "the emitted solid is a grossly different shape from the mesh: "
            "both the relative volume error and the max vertex distance fail; "
            "the dyn-52 tested knobs (spline tolerance, corner shift, generic "
            "corner solver) recovered none of these rows"
        ),
        "classification": "honest_limit",
        "root_cause": (
            "gross mesh/solid mismatch (missing or extra material, wrong "
            "branch or uncapped component); the specific extraction defect is "
            "not identified and the gate is not a near-miss"
        ),
        "root_cause_grade": "unknown",
        "phase2_action": "no-fix",
        "phase2_fix": (
            "none in phase 2; do not relax Rule 3.  Any later attempt starts "
            "with a per-face mesh-to-solid residual localization to identify "
            "which component/branch is wrong, not with a tolerance change"
        ),
        "code_refs": (
            "scripts/triage/exact_step_validate.py:1582;"
            "scripts/triage/exact_step_validate.py:1617;"
            "scripts/triage/exact_step_corpus_run.py:954;"
            "src/catpart/brep/exact_solid.py:4119;"
            "src/catpart/brep/exact_solid.py:4932"
        ),
        "prior_evidence": (
            "docs/evidence/2026-12-07-topology-refusals-forensics.md;"
            "docs/evidence/data/topology-refusals-parts.csv;"
            "docs/evidence/2026-12-09-dyn-125-current-rule1-dev.md"
        ),
        "acceptance": (
            "no phase-2 change; re-measure only after an extraction diagnosis; "
            "Rule 3 volume/distance thresholds unchanged"
        ),
    },
    ("validation_failed/rule3", "distance-only"): {
        "finding": (
            "volume is inside the loose curved tolerance but one tessellation "
            "vertex is 213.124 mm from the emitted faces; the dyn-28 census "
            "for this part is an empty mesh while dyn-125 emits a 4-face "
            "solid, so historical census cells are not current geometry"
        ),
        "classification": "honest_limit",
        "root_cause": (
            "the emitted solid is still a different shape (gross distance) "
            "even though its volume is close; the source extraction defect is "
            "unknown"
        ),
        "root_cause_grade": "unknown",
        "phase2_action": "no-fix",
        "phase2_fix": (
            "none in phase 2; the loose 0.038 relative volume tolerance is the "
            "row's declared chord bound, not a licence to accept a 213 mm "
            "vertex displacement"
        ),
        "code_refs": (
            "scripts/triage/exact_step_validate.py:1582;"
            "scripts/triage/exact_step_validate.py:1617;"
            "scripts/triage/exact_step_corpus_run.py:954"
        ),
        "prior_evidence": (
            "docs/evidence/data/dyn-125-dev-parts.csv;"
            "docs/evidence/data/no-closed-shell-diag.csv"
        ),
        "acceptance": (
            "no phase-2 change; Rule 3 distance gate (1e-3 mm) unchanged"
        ),
    },
    ("validation_failed/rule1", "metric-ineligible-revolution"): {
        "finding": (
            "every refusal names SURFACE_OF_REVOLUTION; the exporter supports "
            "and emits the fitted revolution face, but plan Section 1 Rule 1 "
            "excludes it and admits B_SPLINE_SURFACE_WITH_KNOTS only with "
            "decoded provenance; Rule 1 aborts before the surface-count cells "
            "are populated, so the n_*_total columns are 0 by construction "
            "while the refused face itself is curved"
        ),
        "classification": "honest_limit",
        "root_cause": (
            "metric boundary, not a geometry defect: the fitted surface of "
            "revolution has no eligible Section 1 entity; relabelling a "
            "fitted B-spline as decoded would be a metric violation"
        ),
        "root_cause_grade": "proven",
        "phase2_action": "no-fix",
        "phase2_fix": (
            "none within the metric; only a Section 1 amendment or a "
            "byte-decoded B-spline representation of the surface would change "
            "eligibility.  Do not emit fitted output with decoded provenance"
        ),
        "code_refs": (
            "scripts/triage/exact_step_validate.py:403;"
            "scripts/triage/exact_step_validate.py:413;"
            "scripts/triage/exact_step_validate.py:432;"
            "src/catpart/brep/exact_types.py:40;"
            "src/catpart/brep/exact_types.py:65;"
            "src/catpart/brep/exact_solid.py:4336"
        ),
        "prior_evidence": (
            "docs/evidence/2026-12-07-revolution-bspline-support.md;"
            "docs/evidence/2026-12-09-dyn-125-current-rule1-dev.md"
        ),
        "acceptance": (
            "no phase-2 change; the seven parts stay refused as metric-"
            "ineligible (not counted as defects)"
        ),
    },
    ("validation_failed/rule2", "open-shell-3-free-edges"): {
        "finding": (
            "OCCT reads the emitted MANIFOLD_SOLID_BREP as 0 solids with 3 "
            "free edges and IsValid=True; because the emitter's extraction "
            "found a closed component (it wrote a solid), the loss happens in "
            "the emitted shell/wire topology, not at mesh closure"
        ),
        "classification": "correctable",
        "root_cause": (
            "a face wire is emitted without being closed: build_shell_topology "
            "concatenates the chain list but only pops the duplicated final "
            "vertex when it happens to equal the first; an open concatenation "
            "is still emitted, and the dyn-52 deep census saw 3 free edges and "
            "a bad shell on each part"
        ),
        "root_cause_grade": "inferred",
        "phase2_action": "fix",
        "phase2_fix": (
            "add the loop-closure assertion/repair at the chain concatenation "
            "(P2-2): every chain start equals the previous chain end and the "
            "completed loop returns to its first vertex; reorder chains by "
            "endpoint matching when possible, otherwise refuse "
            "face-loop-unclosed before writing.  Add the shell EDGE_CURVE "
            "two-use audit in _emit_shell; keep the Rule 2 gate unchanged"
        ),
        "code_refs": (
            "scripts/triage/exact_step_validate.py:1569;"
            "src/catpart/brep/exact_solid.py:3550;"
            "src/catpart/brep/exact_solid.py:3613;"
            "src/catpart/brep/exact_solid.py:3758;"
            "src/catpart/brep/exact_solid.py:3985;"
            "src/catpart/brep/exact_solid.py:4495"
        ),
        "prior_evidence": (
            "docs/evidence/2026-12-07-topology-refusals-forensics.md;"
            "docs/evidence/data/topology-refusals-parts.csv"
        ),
        "acceptance": (
            "2/2 sample: exact_ok (Rules 1/2/3) or a named fail-closed "
            "refusal; 150/150 deterministic regression exact rows retained"
        ),
    },
    (
        "emitter_refused/corner-refit-shift-exceeded",
        "displacement-measured",
    ): {
        "finding": (
            "measured corner candidates move 2.204621064e-3 to "
            "7.591491017e-3 mm, above the fixed 2e-3 mm budget; the dyn-52 "
            "50x-shift and generic-solver experiments refused on these parts"
        ),
        "classification": "honest_limit",
        "root_cause": (
            "real geometry displacement: the decoded corner is farther than "
            "the cp-06 budget from the intersection of its fitted surfaces"
        ),
        "root_cause_grade": "proven",
        "phase2_action": "no-fix",
        "phase2_fix": (
            "none; accepting these candidates would emit a corner outside the "
            "pre-registered displacement budget.  Do not widen the 2e-3 mm "
            "limit; re-measure after dyn-127/128 only"
        ),
        "code_refs": (
            "src/catpart/brep/exact_solid.py:858;"
            "src/catpart/brep/exact_solid.py:968;"
            "src/catpart/brep/exact_solid.py:3852;"
            "src/catpart/brep/exact_solid.py:3907"
        ),
        "prior_evidence": (
            "docs/evidence/2026-12-07-corner-refit-root-cause.md;"
            "docs/evidence/2026-12-07-topology-refusals-forensics.md;"
            "docs/evidence/data/corner-refit-diag.csv;"
            "docs/evidence/data/topology-refusals-parts.csv"
        ),
        "acceptance": (
            "no phase-2 change; the shift budget and fail-closed labels are "
            "unchanged"
        ),
    },
    (
        "emitter_refused/corner-refit-shift-exceeded",
        "displacement-inferred",
    ): {
        "finding": (
            "class is stable across the wave-5 and dyn-125 sources for 5 of "
            "these parts, but no per-corner displacement is committed here; "
            "the dyn-52 rows for 3 of them were corner-refit-degenerate, and "
            "the current solver now produces a candidate over the shift "
            "budget rather than a rank-0 refusal"
        ),
        "classification": "honest_limit",
        "root_cause": (
            "real corner displacement inferred from the fail-closed acceptance "
            "policy (candidate over 2e-3 mm with the seed outside the fit "
            "envelope); not measured per corner in the committed data"
        ),
        "root_cause_grade": "inferred",
        "phase2_action": "no-fix",
        "phase2_fix": (
            "none without a per-corner measurement; a future diagnosis may add "
            "the measured shift/residual, but the acceptance budget stays fixed"
        ),
        "code_refs": (
            "src/catpart/brep/exact_solid.py:858;"
            "src/catpart/brep/exact_solid.py:968;"
            "src/catpart/brep/exact_solid.py:3852"
        ),
        "prior_evidence": (
            "docs/evidence/2026-12-09-dyn-125-current-rule1-dev.md;"
            "docs/evidence/data/dyn-125-dev-parts.csv"
        ),
        "acceptance": (
            "no phase-2 change; measurement-only follow-up, no gain claimed"
        ),
    },
    (
        "emitter_refused/corner-refit-residual-exceeded",
        "envelope-boundary-precision",
    ): {
        "finding": (
            "measured wave-5 candidate residual 3.765859213e-7 mm against the "
            "incident fit envelope 3.765859207e-7 mm: 6e-16 mm over, with the "
            "seed also outside the envelope, so the fail-closed acceptance "
            "refuses"
        ),
        "classification": "honest_limit",
        "root_cause": (
            "precision boundary at the declared surface-fit envelope, not a "
            "2e-3 mm displacement"
        ),
        "root_cause_grade": "proven",
        "phase2_action": "no-fix",
        "phase2_fix": (
            "none; widening the residual budget or comparing at a coarser "
            "epsilon is a criterion change.  Improve the incident surface fit "
            "only if it stays inside the declared envelope"
        ),
        "code_refs": (
            "src/catpart/brep/exact_solid.py:878;"
            "src/catpart/brep/exact_solid.py:968;"
            "src/catpart/brep/exact_solid.py:3852"
        ),
        "prior_evidence": (
            "docs/evidence/2026-12-07-topology-refusals-forensics.md;"
            "docs/evidence/data/topology-refusals-parts.csv"
        ),
        "acceptance": (
            "no phase-2 change; residual floor and fit envelope unchanged"
        ),
    },
    (
        "emitter_refused/corner-refit-residual-exceeded",
        "residual-over-envelope",
    ): {
        "finding": (
            "the candidate residual is above the incident fit envelope; the "
            "one measured row (d594d37ad0) is 1.61x its envelope after the "
            "current solver reaches a revolution/B-spline corner, and two "
            "rows have no committed per-corner numbers"
        ),
        "classification": "honest_limit",
        "root_cause": (
            "the fitted surfaces cannot represent the corner inside their "
            "declared envelope; the seed is outside it too, so fail-closed "
            "refusal is the honest outcome"
        ),
        "root_cause_grade": "inferred",
        "phase2_action": "no-fix",
        "phase2_fix": (
            "none; only a better surface fit inside the existing envelope "
            "would change the residual, and it must be re-measured under the "
            "same acceptance guard"
        ),
        "code_refs": (
            "src/catpart/brep/exact_solid.py:878;"
            "src/catpart/brep/exact_solid.py:968;"
            "src/catpart/brep/exact_solid.py:3852"
        ),
        "prior_evidence": (
            "docs/evidence/2026-12-07-topology-refusals-forensics.md;"
            "docs/evidence/data/topology-refusals-parts.csv;"
            "docs/evidence/data/dyn-125-dev-parts.csv"
        ),
        "acceptance": (
            "no phase-2 change; no residual-budget widening"
        ),
    },
    ("error/timeout", "decoder-bound-profiled"): {
        "finding": (
            "profiled decoder-bound: mesh export alone is 279.399764428 s of "
            "the 300 s cap on this part; no exact-STEP topology change can "
            "move it"
        ),
        "classification": "honest_limit",
        "root_cause": (
            "decoder cost, not topology: the mesh export dominates the "
            "per-part wall clock"
        ),
        "root_cause_grade": "proven",
        "phase2_action": "no-fix",
        "phase2_fix": (
            "none in this ticket; decoder speedup belongs to geometry/* and "
            "the 300 s fail-closed cap stays"
        ),
        "code_refs": (
            "scripts/triage/exact_step_corpus_run.py:273;"
            "scripts/triage/exact_step_corpus_run.py:647;"
            "scripts/triage/exact_step_emitter.py:524"
        ),
        "prior_evidence": (
            "docs/evidence/2026-12-07-emitter-timeouts.md;"
            "docs/evidence/data/emitter-timeouts-stage-times.csv"
        ),
        "acceptance": (
            "no phase-2 change; cap unchanged; no gain claimed"
        ),
    },
    ("error/timeout", "unprofiled-over-cap"): {
        "finding": (
            "crossed the 300 s cap in dyn-125 but completed in 130.9-261.1 s "
            "in wave 5; no dyn-125 stage profile is committed, so the hot "
            "stage is unknown"
        ),
        "classification": "honest_limit",
        "root_cause": (
            "wall-clock cost crossed the cap after the expanded surface-fit "
            "ladder; the exact stage is unmeasured for these four parts"
        ),
        "root_cause_grade": "unknown",
        "phase2_action": "diagnose-first",
        "phase2_fix": (
            "profile these four parts first (phase 2, corpus lock permitting); "
            "do not raise the 300 s cap and do not claim a gain"
        ),
        "code_refs": (
            "scripts/triage/exact_step_corpus_run.py:273;"
            "scripts/triage/exact_step_corpus_run.py:647;"
            "scripts/triage/exact_step_emitter.py:81"
        ),
        "prior_evidence": (
            "docs/evidence/2026-12-07-emitter-timeouts.md;"
            "docs/evidence/data/dyn-125-dev-parts.csv"
        ),
        "acceptance": (
            "measurement-only: a stage profile for each part; cap unchanged; "
            "no gain claimed"
        ),
    },
    ("emitter_refused/fit-budget-exceeded", "over-fit-budget"): {
        "finding": (
            "all three exceed the deterministic 475,000-triangle cap "
            "(484,980 / 487,214 / 658,972) and were wave-5 300 s timeouts; the "
            "cap refuses them in 10.1-16.1 s, before closure and fit"
        ),
        "classification": "honest_limit",
        "root_cause": (
            "work cap doing its job: the parts are too large for the current "
            "closure/fit ladder, which was 76.8-210.1 s of closure plus "
            "44.5-197.6 s of refine in the dyn-40 wave-5 profile"
        ),
        "root_cause_grade": "proven",
        "phase2_action": "no-fix",
        "phase2_fix": (
            "keep the deterministic cap; only a measured closure/fit speedup "
            "that brings a part under the cap can change the outcome.  Do not "
            "raise the cap to manufacture a pass"
        ),
        "code_refs": (
            "scripts/triage/exact_step_emitter.py:81;"
            "scripts/triage/exact_step_emitter.py:336;"
            "scripts/triage/exact_step_emitter.py:346;"
            "scripts/triage/exact_step_corpus_run.py:954"
        ),
        "prior_evidence": (
            "docs/evidence/2026-12-07-emitter-timeouts.md;"
            "docs/evidence/data/emitter-timeouts-stage-times.csv;"
            "docs/evidence/data/no-closed-shell-diag.csv"
        ),
        "acceptance": (
            "no phase-2 change; cap and refusal label unchanged; no gain "
            "claimed"
        ),
    },
}


def _read_csv(path: Path) -> tuple[tuple[str, ...], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        rows = [dict(row) for row in reader]
        return tuple(reader.fieldnames or ()), rows


def _float_or_none(value: str | None) -> float | None:
    if value is None or str(value).strip() == "":
        return None
    return float(value)


def _int_or_none(value: str | None) -> int | None:
    if value is None or str(value).strip() == "":
        return None
    return int(value)


def _refusal_class(refusal: str) -> str:
    if not refusal:
        return ""
    prefix = refusal.split(":", 1)[0].strip()
    if prefix in {"rule1", "rule2", "rule3", "timeout", "worker", "read failed"}:
        return prefix
    return refusal


def _refused_surface_entity(refusal: str) -> str:
    match = re.search(r"surface entity '([A-Z_]+)'", refusal)
    return match.group(1) if match else ""


def _refusal_free_edges(refusal: str) -> str:
    match = re.search(r"free_edges=(\d+)", refusal)
    return match.group(1) if match else ""


def _occt_is_valid(refusal: str) -> str:
    match = re.search(r"valid=(True|False)", refusal)
    return match.group(1).lower() if match else ""


def _gate(measured: str, tolerance: str) -> str:
    value = _float_or_none(measured)
    limit = _float_or_none(tolerance)
    if value is None or limit is None:
        return "not_run"
    return "pass" if value <= limit else "fail"


def _rule3_failed_gates(
    rule3_ok: str, volume_gate: str, distance_gate: str
) -> str:
    if rule3_ok == "1":
        return "none"
    if volume_gate == "not_run" and distance_gate == "not_run":
        return "not_run"
    if rule3_ok != "0":
        return "not_run"
    failed = [
        name
        for name, gate in (("volume", volume_gate), ("distance", distance_gate))
        if gate == "fail"
    ]
    if not failed:
        # rule3_ok=0 with both operands passing is an input inconsistency.
        return "unknown"
    return "+".join(failed)


class _Prior:
    """The committed cross-family joins, keyed by sha256."""

    def __init__(self) -> None:
        _h, dyn52_rows = _read_csv(DYN52_PARTS)
        self.dyn52 = {row["sha256"]: row for row in dyn52_rows}
        _h, dyn18_rows = _read_csv(DYN18_DIAG)
        self.dyn18 = {
            row["sha256"]: row
            for row in dyn18_rows
            if row.get("is_first_failure") == "1"
        }
        _h, dyn28_rows = _read_csv(DYN28_CENSUS)
        self.dyn28 = {row["part_id"]: row for row in dyn28_rows}
        _h, dyn40_rows = _read_csv(DYN40_STAGE)
        self.dyn40: dict[str, dict[str, str]] = {}
        for row in dyn40_rows:
            if row.get("selection") != "timeouts":
                continue
            previous = self.dyn40.get(row["part_id"])
            key = (float(row["total_ms"]), row["stage"])
            if previous is None or key > (
                float(previous["total_ms"]),
                previous["stage"],
            ):
                self.dyn40[row["part_id"]] = row

    def dyn28_fields(self, sha: str) -> dict[str, str]:
        row = self.dyn28.get(sha)
        if row is None:
            return {
                "dyn28_present": "0",
                "dyn28_n_vertices": "",
                "dyn28_n_triangles": "",
                "dyn28_n_groups": "",
                "dyn28_boundary_edges": "",
                "dyn28_root_cause_class": "",
            }
        return {
            "dyn28_present": "1",
            "dyn28_n_vertices": row["n_vertices"],
            "dyn28_n_triangles": row["n_triangles"],
            "dyn28_n_groups": row["n_groups"],
            "dyn28_boundary_edges": row["boundary_edges"],
            "dyn28_root_cause_class": row["root_cause_class"],
        }

    def dyn40_fields(self, sha: str) -> dict[str, str]:
        row = self.dyn40.get(sha)
        if row is None:
            return {
                "dyn40_present": "0",
                "dyn40_dominant_stage": "",
                "dyn40_dominant_stage_ms": "",
            }
        return {
            "dyn40_present": "1",
            "dyn40_dominant_stage": row["stage"],
            "dyn40_dominant_stage_ms": row["total_ms"],
        }

    @staticmethod
    def _dyn52_fields(row: dict[str, str]) -> dict[str, str]:
        return {
            "prior_source": "dyn-52",
            "prior_sub_mechanism": row.get("sub_mechanism", ""),
            "prior_root_cause": row.get("root_cause", ""),
            "prior_action": "",
            "prior_refusal": row.get("refusal_class", ""),
            "prior_corner_shift_mm": row.get("corner_shift_mm", ""),
            "prior_corner_residual_mm": row.get("corner_residual_mm", ""),
            "prior_shift_limit_mm": row.get("shift_limit_mm", ""),
            "prior_residual_limit_mm": row.get("residual_limit_mm", ""),
            "prior_bad_wires": row.get("deep_bad_wires", ""),
            "prior_seam_edges": row.get("deep_seam_edges", ""),
            "prior_bad_shells": row.get("deep_bad_shells", ""),
            "prior_n_faces": row.get("n_faces", ""),
            "prior_fix_class": row.get("fix_class", ""),
            "prior_recovery_upper_bound": row.get("recovery_upper_bound", ""),
        }

    @staticmethod
    def _dyn18_fields(row: dict[str, str]) -> dict[str, str]:
        return {
            "prior_source": "dyn-18",
            "prior_sub_mechanism": row.get("dyn18_refusal", "")
            or row.get("stage", ""),
            "prior_root_cause": row.get("part_class", ""),
            "prior_action": row.get("dyn18_action", ""),
            "prior_refusal": row.get("dyn18_refusal", ""),
            "prior_corner_shift_mm": row.get("dyn18_shift_mm", ""),
            "prior_corner_residual_mm": row.get("dyn18_residual_mm", ""),
            "prior_shift_limit_mm": row.get("shift_limit_mm", ""),
            "prior_residual_limit_mm": row.get("residual_limit_mm", ""),
            "prior_bad_wires": "",
            "prior_seam_edges": "",
            "prior_bad_shells": "",
            "prior_n_faces": row.get("n_faces", ""),
            "prior_fix_class": "",
            "prior_recovery_upper_bound": "",
        }

    def prior_fields(self, parent: str, sha: str) -> dict[str, str]:
        blank = {
            "prior_source": "",
            "prior_sub_mechanism": "",
            "prior_root_cause": "",
            "prior_action": "",
            "prior_refusal": "",
            "prior_corner_shift_mm": "",
            "prior_corner_residual_mm": "",
            "prior_shift_limit_mm": "",
            "prior_residual_limit_mm": "",
            "prior_bad_wires": "",
            "prior_seam_edges": "",
            "prior_bad_shells": "",
            "prior_n_faces": "",
            "prior_fix_class": "",
            "prior_recovery_upper_bound": "",
        }
        if parent in {
            "emitter_refused/corner-refit-shift-exceeded",
            "emitter_refused/corner-refit-residual-exceeded",
        }:
            row52 = self.dyn52.get(sha)
            row18 = self.dyn18.get(sha)
            measured52 = bool(
                row52
                and (
                    row52.get("corner_shift_mm")
                    or row52.get("corner_residual_mm")
                )
            )
            measured18 = bool(
                row18
                and (
                    row18.get("dyn18_shift_mm")
                    or row18.get("dyn18_residual_mm")
                )
            )
            if row18 is not None and (row52 is None or (not measured52 and measured18)):
                return self._dyn18_fields(row18)
            if row52 is not None:
                return self._dyn52_fields(row52)
            if row18 is not None:
                return self._dyn18_fields(row18)
            return blank
        if parent.startswith("validation_failed/"):
            row52 = self.dyn52.get(sha)
            if row52 is not None:
                return self._dyn52_fields(row52)
        return blank


def _subcluster(parent: str, part: dict[str, str], prior: dict[str, str]) -> str:
    if parent == "validation_failed/BRepCheck_CheckFail":
        if part["rule3_ok"] == "0":
            return "rule3-invalid-negative-volume"
        return "rule3-valid-kernel-invalid"
    if parent == "validation_failed/rule3":
        if part["volume_gate"] == "pass" and part["distance_gate"] == "fail":
            return "distance-only"
        return "volume+distance"
    if parent == "validation_failed/rule1":
        return "metric-ineligible-revolution"
    if parent == "validation_failed/rule2":
        return "open-shell-3-free-edges"
    if parent == "emitter_refused/corner-refit-shift-exceeded":
        shift = _float_or_none(prior["prior_corner_shift_mm"])
        limit = _float_or_none(prior["prior_shift_limit_mm"])
        if shift is not None and limit is not None and shift > limit:
            return "displacement-measured"
        return "displacement-inferred"
    if parent == "emitter_refused/corner-refit-residual-exceeded":
        residual = _float_or_none(prior["prior_corner_residual_mm"])
        limit = _float_or_none(prior["prior_residual_limit_mm"])
        if residual is not None and limit is not None and limit > 0.0:
            if residual / limit <= 1.001:
                return "envelope-boundary-precision"
        return "residual-over-envelope"
    if parent == "error/timeout":
        if part["dyn40_dominant_stage"] == "mesh-export":
            return "decoder-bound-profiled"
        return "unprofiled-over-cap"
    if parent == "emitter_refused/fit-budget-exceeded":
        return "over-fit-budget"
    raise AssertionError(f"no subcluster rule for {parent!r}")


def _part_row(item: dict[str, str], prior: _Prior) -> dict[str, str]:
    parent = f"{item['status']}/{item['primary_cause']}"
    refusal = item.get("refusal", "")
    volume_gate = _gate(item.get("rel_volume_err", ""), item.get("volume_tol_rel", ""))
    distance_gate = _gate(item.get("max_vertex_dist_mm", ""), "0.001")
    rule3_ok = item.get("rule3_ok", "")
    n_faces = _int_or_none(item.get("n_faces"))
    geometry_measured = "1" if n_faces is not None and n_faces > 0 else "0"
    surface_count = sum(
        int(item.get(key) or 0)
        for key in (
            "n_planes",
            "n_cylinders",
            "n_cones",
            "n_spheres",
            "n_tori",
            "n_other_surfaces",
        )
    )
    surface_counts_measured = (
        "1" if geometry_measured == "1" and surface_count > 0 else "0"
    )
    refused_entity = _refused_surface_entity(refusal)
    curved_entities = {
        "CYLINDRICAL_SURFACE",
        "CONICAL_SURFACE",
        "SPHERICAL_SURFACE",
        "TOROIDAL_SURFACE",
        "SURFACE_OF_REVOLUTION",
        "B_SPLINE_SURFACE_WITH_KNOTS",
    }
    if geometry_measured == "0":
        planar_only = ""
        curved_faces = ""
    elif refused_entity in curved_entities:
        planar_only = "0"
        curved_faces = "1"
    elif surface_counts_measured == "1":
        curved = sum(
            int(item.get(key) or 0)
            for key in (
                "n_cylinders",
                "n_cones",
                "n_spheres",
                "n_tori",
                "n_other_surfaces",
            )
        )
        planar_only = "1" if curved == 0 else "0"
        curved_faces = "1" if curved > 0 else "0"
    else:
        planar_only = ""
        curved_faces = ""
    occt_measured = "1" if item.get("rule1_ok") == "1" else "0"
    volume = _float_or_none(item.get("volume_mm3"))
    row: dict[str, str] = {
        "sha256": item["sha256"],
        "parent_cluster": parent,
        "subcluster": "",
        "status": item["status"],
        "primary_cause": item["primary_cause"],
        "occt_statuses": item.get("occt_statuses", ""),
        "occt_is_valid": _occt_is_valid(refusal),
        "refusal_class": _refusal_class(refusal),
        "refusal": refusal,
        "refused_surface_entity": _refused_surface_entity(refusal),
        "refusal_free_edges": _refusal_free_edges(refusal),
        "rule1_ok": item.get("rule1_ok", ""),
        "rule2_ok": item.get("rule2_ok", ""),
        "rule3_ok": rule3_ok,
        "volume_gate": volume_gate,
        "distance_gate": distance_gate,
        "rule3_failed_gates": _rule3_failed_gates(
            rule3_ok, volume_gate, distance_gate
        ),
        "rel_volume_err": item.get("rel_volume_err", ""),
        "volume_tol_rel": item.get("volume_tol_rel", ""),
        "max_vertex_dist_mm": item.get("max_vertex_dist_mm", ""),
        "volume_mm3": item.get("volume_mm3", ""),
        "mesh_volume_mm3": item.get("mesh_volume_mm3", ""),
        "occt_volume_negative": (
            "" if volume is None else ("1" if volume <= 0.0 else "0")
        ),
        "geometry_measured": geometry_measured,
        "occt_measured": occt_measured,
        "surface_counts_measured": surface_counts_measured,
        "n_solids": item.get("n_solids", ""),
        "n_faces": item.get("n_faces", ""),
        "n_planes": item.get("n_planes", ""),
        "n_cylinders": item.get("n_cylinders", ""),
        "n_cones": item.get("n_cones", ""),
        "n_spheres": item.get("n_spheres", ""),
        "n_tori": item.get("n_tori", ""),
        "n_other_surfaces": item.get("n_other_surfaces", ""),
        "n_decoded": item.get("n_decoded", ""),
        "n_fitted": item.get("n_fitted", ""),
        "planar_only": planar_only,
        "curved_faces": curved_faces,
        "emit_ms": item.get("emit_ms", ""),
        "validate_ms": item.get("validate_ms", ""),
        "rss_mb": item.get("rss_mb", ""),
        "census_band": item.get("census_band", ""),
        "closed_shells": item.get("closed_shells", ""),
        "open_shell_rescue": item.get("open_shell_rescue", ""),
        "pilot_slice": item.get("pilot_slice", ""),
        "wave5_status": item.get("wave5_status", ""),
        "wave5_cause": item.get("wave5_cause", ""),
    }
    row.update(prior.dyn28_fields(item["sha256"]))
    row.update(prior.dyn40_fields(item["sha256"]))
    prior_fields = prior.prior_fields(parent, item["sha256"])
    row.update(prior_fields)
    row["subcluster"] = _subcluster(parent, row, prior_fields)
    row["local_path"] = item.get("local_path", "")
    missing = set(PARTS_HEADER) - set(row)
    extra = set(row) - set(PARTS_HEADER)
    if missing or extra:
        raise AssertionError(f"part row columns: missing={missing} extra={extra}")
    return row


def _residue_parts(
    parts: list[dict[str, str]],
    taxonomy: list[dict[str, str]],
) -> list[dict[str, str]]:
    taxonomy_by_key = {
        (row["status"], row["primary_cause"]): row for row in taxonomy
    }
    selected: list[dict[str, str]] = []
    for status, cause in RESIDUE_CLUSTERS:
        key = (status, cause)
        expected_row = taxonomy_by_key.get(key)
        if expected_row is None:
            raise AssertionError(f"taxonomy is missing {key}")
        rows = [
            row
            for row in parts
            if row["status"] == status and row["primary_cause"] == cause
        ]
        if len(rows) != int(expected_row["count"]):
            raise AssertionError(
                f"{key}: {len(rows)} rows vs taxonomy {expected_row['count']}"
            )
        samples = [
            row["sha256"] for row in sorted(rows, key=lambda row: row["sha256"])
        ][:5]
        taxonomy_samples = expected_row["sample_part_ids"].split(";")
        if samples != taxonomy_samples:
            raise AssertionError(
                f"{key}: sample ids {samples} != taxonomy {taxonomy_samples}"
            )
        selected.extend(rows)
    if len(selected) != 63:
        raise AssertionError(f"residue population {len(selected)} != 63")
    if len({row["sha256"] for row in selected}) != 63:
        raise AssertionError("duplicate residue sha256")
    return selected


def _sorted_unique(values: Iterable[str]) -> str:
    return ";".join(sorted({value for value in values if value}))


def _stat(values: Iterable[float]) -> tuple[str, str, str, str]:
    numbers = list(values)
    if not numbers:
        return "", "", "", ""
    return (
        f"{min(numbers):.3f}",
        f"{statistics.median(numbers):.3f}",
        f"{max(numbers):.3f}",
        f"{sum(numbers):.3f}",
    )


def _min_max(values: Iterable[int]) -> tuple[str, str]:
    numbers = list(values)
    if not numbers:
        return "", ""
    return str(min(numbers)), str(max(numbers))


def _rule3_fail_count(rows: list[dict[str, str]]) -> int:
    return sum(
        row["rule3_failed_gates"]
        in {"volume", "distance", "volume+distance"}
        for row in rows
    )


def _cluster_signature(rows: list[dict[str, str]]) -> str:
    geometry = [row for row in rows if row["geometry_measured"] == "1"]
    occt = [row for row in rows if row["occt_measured"] == "1"]
    surface_mix = [
        row for row in rows if row["surface_counts_measured"] == "1"
    ]
    pieces = [
        f"{len(rows)} parts",
        f"occt={'/'.join(_sorted_unique(row['occt_statuses'] for row in rows).split(';')) or '-'}",
        f"rule1_fail={sum(row['rule1_ok'] == '0' for row in rows)}",
        f"rule2_fail={sum(row['rule1_ok'] == '1' and row['rule2_ok'] == '0' for row in rows)}",
        f"rule3_fail={_rule3_fail_count(rows)}",
        "not_run(r1/r2/r3)="
        f"{sum(row['rule1_ok'] == '' for row in rows)}"
        f"/{sum(row['rule1_ok'] != '1' for row in rows)}"
        f"/{sum(row['rule3_failed_gates'] == 'not_run' for row in rows)}",
        f"volume_fail={sum(row['volume_gate'] == 'fail' for row in rows)}",
        f"distance_fail={sum(row['distance_gate'] == 'fail' for row in rows)}",
        f"step={len(geometry)}/{len(rows)}",
        f"occt_ran={len(occt)}/{len(rows)}",
        f"surface_mix={len(surface_mix)}/{len(rows)}",
        f"curved={sum(row['curved_faces'] == '1' for row in rows)}",
        f"multi_solid={sum(int(row['n_solids'] or 0) >= 2 for row in occt)}",
    ]
    if occt:
        solids_min, solids_max = _min_max(
            int(row["n_solids"]) for row in occt
        )
        pieces.append(f"solids={solids_min}-{solids_max}")
    if geometry:
        faces_min, faces_max = _min_max(int(row["n_faces"]) for row in geometry)
        pieces.append(f"faces={faces_min}-{faces_max}")
    return "; ".join(pieces)


def _cluster_row(
    parent: str,
    subcluster: str,
    rows: list[dict[str, str]],
    parent_count: int,
    total_residue: int,
    total_dev: int,
) -> dict[str, str]:
    spec = CLUSTER_SPECS.get((parent, subcluster))
    if spec is None:
        raise AssertionError(f"missing CLUSTER_SPECS for {(parent, subcluster)}")
    status, cause = parent.split("/", 1)
    geometry = [row for row in rows if row["geometry_measured"] == "1"]
    occt = [row for row in rows if row["occt_measured"] == "1"]
    surface_mix = [
        row for row in rows if row["surface_counts_measured"] == "1"
    ]
    emit_ms = [
        float(row["emit_ms"]) for row in rows if row["emit_ms"] != ""
    ]
    validate_ms = [
        float(row["validate_ms"]) for row in rows if row["validate_ms"] != ""
    ]
    emit_min, emit_median, emit_max, emit_sum = _stat(emit_ms)
    val_min, val_median, val_max, val_sum = _stat(validate_ms)
    solids_min, solids_max = _min_max(int(row["n_solids"]) for row in occt)
    faces_min, faces_max = _min_max(int(row["n_faces"]) for row in geometry)
    dyn28_triangles = [
        int(row["dyn28_n_triangles"])
        for row in rows
        if row["dyn28_n_triangles"] != ""
    ]
    dyn28_min, dyn28_max = _min_max(dyn28_triangles)
    count = len(rows)
    row = {
        "parent_cluster": parent,
        "subcluster": subcluster,
        "status": status,
        "primary_cause": cause,
        "count": str(count),
        "pct_of_residue": f"{count / total_residue * 100.0:.4f}",
        "pct_of_parent": f"{count / parent_count * 100.0:.4f}",
        "pct_of_dev": f"{count / total_dev * 100.0:.4f}",
        "sample_part_ids": ";".join(
            sorted(item["sha256"] for item in rows)[:5]
        ),
        "signature": _cluster_signature(rows),
        "finding": spec["finding"],
        "classification": spec["classification"],
        "root_cause": spec["root_cause"],
        "root_cause_grade": spec["root_cause_grade"],
        "phase2_action": spec["phase2_action"],
        "phase2_fix": spec["phase2_fix"],
        "code_refs": spec["code_refs"],
        "prior_evidence": spec["prior_evidence"],
        "acceptance": spec["acceptance"],
        "n_rule1_fail": str(sum(item["rule1_ok"] == "0" for item in rows)),
        "n_rule2_fail": str(
            sum(
                item["rule1_ok"] == "1" and item["rule2_ok"] == "0"
                for item in rows
            )
        ),
        "n_rule3_fail": str(_rule3_fail_count(rows)),
        "n_rule1_not_run": str(
            sum(item["rule1_ok"] == "" for item in rows)
        ),
        "n_rule2_not_run": str(
            sum(item["rule1_ok"] != "1" for item in rows)
        ),
        "n_rule3_not_run": str(
            sum(item["rule3_failed_gates"] == "not_run" for item in rows)
        ),
        "n_volume_gate_pass": str(
            sum(item["volume_gate"] == "pass" for item in rows)
        ),
        "n_volume_gate_fail": str(
            sum(item["volume_gate"] == "fail" for item in rows)
        ),
        "n_volume_gate_not_run": str(
            sum(item["volume_gate"] == "not_run" for item in rows)
        ),
        "n_distance_gate_pass": str(
            sum(item["distance_gate"] == "pass" for item in rows)
        ),
        "n_distance_gate_fail": str(
            sum(item["distance_gate"] == "fail" for item in rows)
        ),
        "n_distance_gate_not_run": str(
            sum(item["distance_gate"] == "not_run" for item in rows)
        ),
        "occt_statuses": _sorted_unique(
            item["occt_statuses"] for item in rows
        ),
        "refusal_classes": _sorted_unique(
            item["refusal_class"] for item in rows
        ),
        "refused_surface_entities": _sorted_unique(
            item["refused_surface_entity"] for item in rows
        ),
        "n_geometry_measured": str(len(geometry)),
        "n_geometry_unknown": str(len(rows) - len(geometry)),
        "n_occt_measured": str(len(occt)),
        "n_surface_counts_measured": str(len(surface_mix)),
        "n_multi_solid": str(
            sum(int(item["n_solids"] or 0) >= 2 for item in occt)
        ),
        "n_negative_volume": str(
            sum(item["occt_volume_negative"] == "1" for item in rows)
        ),
        "n_planar_only": str(
            sum(item["planar_only"] == "1" for item in rows)
        ),
        "n_curved": str(sum(item["curved_faces"] == "1" for item in rows)),
        "n_solids_min": solids_min,
        "n_solids_max": solids_max,
        "n_faces_min": faces_min,
        "n_faces_max": faces_max,
        "n_planes_total": str(
            sum(int(item["n_planes"] or 0) for item in surface_mix)
        ),
        "n_cylinders_total": str(
            sum(int(item["n_cylinders"] or 0) for item in surface_mix)
        ),
        "n_cones_total": str(
            sum(int(item["n_cones"] or 0) for item in surface_mix)
        ),
        "n_spheres_total": str(
            sum(int(item["n_spheres"] or 0) for item in surface_mix)
        ),
        "n_tori_total": str(
            sum(int(item["n_tori"] or 0) for item in surface_mix)
        ),
        "n_other_surfaces_total": str(
            sum(int(item["n_other_surfaces"] or 0) for item in surface_mix)
        ),
        "n_decoded_total": str(
            sum(int(item["n_decoded"] or 0) for item in surface_mix)
        ),
        "n_fitted_total": str(
            sum(int(item["n_fitted"] or 0) for item in surface_mix)
        ),
        "n_emit_ms": str(len(emit_ms)),
        "emit_ms_min": emit_min,
        "emit_ms_median": emit_median,
        "emit_ms_max": emit_max,
        "emit_ms_sum": emit_sum,
        "n_validate_ms": str(len(validate_ms)),
        "validate_ms_min": val_min,
        "validate_ms_median": val_median,
        "validate_ms_max": val_max,
        "validate_ms_sum": val_sum,
        "n_dyn28": str(
            sum(item["dyn28_present"] == "1" for item in rows)
        ),
        "dyn28_n_triangles_min": dyn28_min,
        "dyn28_n_triangles_max": dyn28_max,
        "n_dyn28_above_fit_budget": str(
            sum(value > FIT_BUDGET_TRIANGLES for value in dyn28_triangles)
        ),
        "n_dyn40_profiled": str(
            sum(item["dyn40_present"] == "1" for item in rows)
        ),
        "prior_sources": _sorted_unique(
            item["prior_source"] for item in rows
        ),
        "n_prior_measured": str(
            sum(item["prior_source"] != "" for item in rows)
        ),
    }
    missing = set(CLUSTERS_HEADER) - set(row)
    extra = set(row) - set(CLUSTERS_HEADER)
    if missing or extra:
        raise AssertionError(
            f"cluster row columns: missing={missing} extra={extra}"
        )
    return row


def build() -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """Recompute the per-part and per-cluster tables from committed CSVs."""
    _h, parts = _read_csv(DYN125_PARTS)
    _h, taxonomy = _read_csv(DYN125_TAXONOMY)
    selected = _residue_parts(parts, taxonomy)
    prior = _Prior()
    part_rows = [_part_row(item, prior) for item in selected]

    order = {key: index for index, key in enumerate(SUBCLUSTER_ORDER)}
    for row in part_rows:
        key = (row["parent_cluster"], row["subcluster"])
        if key not in order:
            raise AssertionError(f"unexpected subcluster {key}")
    part_rows.sort(
        key=lambda row: (
            order[(row["parent_cluster"], row["subcluster"])],
            row["sha256"],
        )
    )

    groups: dict[tuple[str, str], list[dict[str, str]]] = {}
    for row in part_rows:
        key = (row["parent_cluster"], row["subcluster"])
        groups.setdefault(key, []).append(row)
    parent_counts: dict[str, int] = {}
    for row in part_rows:
        parent_counts[row["parent_cluster"]] = (
            parent_counts.get(row["parent_cluster"], 0) + 1
        )
    total_dev = len(parts)
    cluster_rows = [
        _cluster_row(
            parent,
            subcluster,
            groups[(parent, subcluster)],
            parent_counts[parent],
            len(part_rows),
            total_dev,
        )
        for parent, subcluster in SUBCLUSTER_ORDER
    ]
    return part_rows, cluster_rows


def _csv_text(header: tuple[str, ...], rows: list[dict[str, str]]) -> str:
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(
        buffer,
        fieldnames=header,
        lineterminator="\n",
        extrasaction="raise",
    )
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue()


def render(
    part_rows: list[dict[str, str]], cluster_rows: list[dict[str, str]]
) -> dict[Path, str]:
    return {
        OUT_PARTS: _csv_text(PARTS_HEADER, part_rows),
        OUT_CLUSTERS: _csv_text(CLUSTERS_HEADER, cluster_rows),
    }


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        handle.write(text)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="rebuild in memory and fail if the committed CSVs differ",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=None,
        help="write the two tables here instead of docs/evidence/data",
    )
    args = parser.parse_args(argv)
    part_rows, cluster_rows = build()
    rendered = render(part_rows, cluster_rows)
    if args.check and args.out_dir is not None:
        parser.error("--check and --out-dir are mutually exclusive")
    if args.check:
        failures = []
        for path, text in rendered.items():
            if not path.exists():
                failures.append(f"missing {path.relative_to(ROOT)}")
            elif path.read_bytes() != text.encode("utf-8"):
                failures.append(f"stale {path.relative_to(ROOT)}")
        if failures:
            for failure in failures:
                print(f"dyn-131 census: {failure}", file=sys.stderr)
            return 1
        print(
            f"dyn-131 residue census: OK "
            f"({len(part_rows)} parts / {len(cluster_rows)} subclusters)"
        )
        return 0
    out_dir = args.out_dir.resolve() if args.out_dir is not None else None
    for path, text in rendered.items():
        target = out_dir / path.name if out_dir is not None else path
        _write(target, text)
        print(f"wrote {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
