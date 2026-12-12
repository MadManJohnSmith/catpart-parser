#!/bin/bash
# Local merge gate (ticket #38): mirrors .github/workflows/ci.yml —
# pinned ruff + pytest over the corpus-free suite, plus the port/
# crate's cargo steps (Phase 5 spec §7, ticket #51) — before history
# reaches main. CI remains the authority; this script is the local copy
# of the same checks (see dispatch-recipes.md hard rules).
set -e -o pipefail
# Hook-safe root: a pre-push hook exports GIT_DIR, and `git rev-parse
# --show-toplevel` would then resolve to the hook's repository instead of
# this checkout (the gate must always test the tree it lives in).
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
if [ -x .venv/bin/python ]; then
  PY=.venv/bin/python
  RUFF=.venv/bin/ruff
else
  PY=python3
  RUFF=ruff
  # A worktree without .venv must not pass silently against the system
  # interpreter (the stage-7 pipe-masking incident; 2026-11-13 retro
  # candidate 8 — the gate exercised a shadow environment and the
  # mismatch surfaced only as a skip-count difference).
  "$PY" -c "import catpart" 2>/dev/null || {
    echo "check: FAIL — no .venv here and the system python3 cannot import catpart." >&2
    echo "        Set up first: python -m venv .venv && .venv/bin/pip install -e '.[test,lint]'" >&2
    echo "        ('.[test]' alone misses the pinned ruff — review F3, ticket #51)." >&2
    exit 1
  }
fi
echo "check: PY=$PY RUFF=$RUFF"
echo "check: ruff check ."
"$RUFF" check .
echo "check: pytest -q"
"$PY" -m pytest -q
# Claims-CSV composability (dispatch hard rule, see
# docs/agents/dispatch-recipes.md): every docs/evidence/data/*claims*.csv
# must parse at header width so csv.DictReader cannot shift rate/label/scope
# into wrong columns. The BR5 review found this checker was documented as
# gate-covered but never invoked here, so an unquoted-comma claims row could
# land green.
echo "check: claims CSV quoting"
"$PY" scripts/triage/check_claims_csv_quoting.py
# W12 evidence-data family (dispatch-recipes rule: a new data family
# lands WITH its width/format checker): docs/evidence/data/w12-*.csv.
echo "check: w12 CSV quoting"
"$PY" scripts/triage/check_w12_csvs.py
# W20 evidence-data family (Dodge routing verdict): docs/evidence/data/w20-*.csv.
echo "check: w20 CSV quoting"
"$PY" scripts/triage/check_w20_csvs.py
# dyn-18 corner-refit evidence family: diag + before/after CSVs.
echo "check: corner-refit CSVs"
"$PY" scripts/triage/check_corner_refit_csvs.py
# dyn-27 unfitted-face taxonomy: per-part, family and greedy-curve CSVs.
echo "check: unfitted-face taxonomy CSVs"
"$PY" scripts/triage/check_unfitted_faces_csvs.py

# dyn-31 none-face diagnosis: per-part, class, greedy and face-sample CSVs.
echo "check: none-face diagnosis CSVs"
"$PY" scripts/triage/check_none_faces_csvs.py

# dyn-45 sliver absorption: before/after, regression sample and classes CSVs.
echo "check: sliver-absorption CSVs"
"$PY" scripts/triage/check_sliver_absorption_csvs.py

# dyn-77 opt-in record-set component family: components, summary,
# pre-registered cohort and TR-1700 fidelity before/after CSVs.
echo "check: dyn-77 record-set CSVs"
"$PY" scripts/triage/check_dyn77_csvs.py

# dyn-81 opt-in record-set exact STEP probe: per-record-set detail and
# the summary recomputed from it (rules 1-3, refusals, dyn-77 anchors).
echo "check: dyn-81 record-set exact CSVs"
"$PY" scripts/triage/check_dyn81_csvs.py

# dyn-29 empty-mesh triage: per-part, class and sheet-sample CSVs.
echo "check: empty-mesh triage CSVs"
"$PY" scripts/triage/check_empty_mesh_csvs.py

# dyn-38 CGMGeom exact-geometry triage: per-part and grammar CSVs.
echo "check: CGMGeom triage CSVs"
"$PY" scripts/triage/check_cgmgeom_csvs.py

# dyn-23 edge-spline / rule-2 evidence family: diagnosis + before/after.
echo "check: edge/rule-2 CSVs"
"$PY" scripts/triage/check_edge_rule2_csvs.py
# cp-08b torus/sphere evidence family: before/after, classes, regression.
echo "check: torus/sphere CSVs"
"$PY" scripts/triage/check_torus_sphere_csvs.py
# dyn-28 no-closed-shell evidence family: diag + classes + before/after.
echo "check: no-closed-shell CSVs"
"$PY" scripts/triage/check_no_closed_shell_csvs.py
# dyn-30 mesh-gap evidence family: 32-part gap fix + regression sample.
echo "check: mesh-gap CSVs"
"$PY" scripts/triage/check_mesh_gap_csvs.py
# dyn-37 round-2 mesh-gap family: 17-part before/after, new regression, census.
echo "check: mesh-gap round-2 CSVs"
"$PY" scripts/triage/check_mesh_gap2_csvs.py

# dyn-39 cap rule-3 / crack weld evidence family: diag, classes, crack, before/after.
echo "check: cap/crack CSVs"
"$PY" scripts/triage/check_cap_crack_csvs.py

# dyn-74 multi-loop planar caps: 51-part dev before/after + summary.
echo "check: dyn-74 cap-opens CSVs"
"$PY" scripts/triage/check_dyn74_cap_open_csvs.py

# cp-08a cone-support evidence family: per-part before/after + failure classes.
echo "check: cone CSVs"
"$PY" scripts/triage/check_cone_csvs.py

# cp-08c revolution/B-spline evidence family: before/after, classes,
# regression sample.
echo "check: revolution/B-spline CSVs"
"$PY" scripts/triage/check_revolution_bspline_csvs.py

# cp-07f wave-5 full-dev CSVs: parts, taxonomy, summary and wave-4 delta.
echo "check: exact-step wave-5 CSVs"
"$PY" scripts/triage/check_exact_step_wave5_csvs.py

# dyn-125 current-rule full-dev CSVs: parts, taxonomy, summary, wave-5
# observational delta and the run provenance record.
echo "check: exact-step dyn-125 CSVs"
"$PY" scripts/triage/check_exact_step_dyn125_csvs.py

# dyn-131 exact-STEP validation residue census: per-part and per-cluster
# diagnosis rebuilt byte-identically from the committed CSVs (no corpus).
echo "check: dyn-131 residue census"
"$PY" scripts/triage/build_dyn131_residue_census.py --check

# dyn-128 edge-spline-exceeded census: per-part and per-edge CSVs.
echo "check: dyn-128 edge-spline census CSVs"
"$PY" scripts/triage/dyn128_edge_spline_census.py --check --out docs/evidence/data

# dyn-128 phase-2 before/after cohort, attribution, regression and class CSVs.
echo "check: dyn-128 phase-2 CSVs"
"$PY" scripts/triage/build_dyn128_phase2_csvs.py --check

# dyn-131 phase-2 target/regression/p2-3 CSVs and the recomputed summary.
echo "check: dyn-131 phase-2 CSVs"
"$PY" scripts/triage/build_dyn131_phase2_csvs.py --check

# dyn-173 residual diagnosis of the dyn-128 phase-2 86-part cohort.
echo "check: dyn-173 dyn-128 residual CSVs"
"$PY" scripts/triage/build_dyn173_dyn128_residual.py --check

# dyn-40 emitter timeout profiling: stage times, hotspots and equivalence.
echo "check: emitter timeout CSVs"
"$PY" scripts/triage/check_emitter_timeouts_csvs.py

# spec-tree evidence-data family (dyn-14): docs/evidence/data/spec-tree-*.csv.
echo "check: spec-tree CSV width"
"$PY" scripts/triage/check_spec_tree_csvs.py
# dyn-32 feature-kind semantics: table, per-part inventory and cross-checks.
echo "check: feature-kind semantics CSVs"
"$PY" scripts/triage/check_feature_kinds_csvs.py

# dyn-44 name-run value grammar: per-part, candidates and before/after CSVs.
echo "check: name-run value CSVs"
"$PY" scripts/triage/check_name_run_values_csvs.py

# dyn-36 assembly-graph evidence family: products, TR-1700 poses, summary.
echo "check: assembly-graph CSVs"
"$PY" scripts/triage/check_assembly_graph_csvs.py

# dyn-46 assembly-resolution family: missing-file, placements, TR-1700 before/after.
echo "check: assembly-resolution CSVs"
"$PY" scripts/triage/check_assembly_resolution_csvs.py

# dyn-34 version-diff evidence family: per-pair + summary CSVs.
echo "check: version-diff CSVs"
"$PY" scripts/triage/check_version_diff_csvs.py

# dyn-35 describe coverage CSVs: width, dev-only rows and a summary that
# reproduces from the coverage rows.
echo "check: describe CSVs"
"$PY" scripts/triage/check_describe_csvs.py

# dyn-43 parameter-coverage gap: per-part, classes and version matrix.
echo "check: parameter-gap CSVs"
"$PY" scripts/triage/check_parameter_gap_csvs.py

# dyn-47/48 brep audit: findings, twin-fuzz and fixes before/after CSVs.
echo "check: brep-audit CSVs"
"$PY" scripts/triage/check_brep_audit_csvs.py
# dyn-48 see-body parity fixtures: the committed JSON stays Python-fresh.
echo "check: see-body parity fixtures"
"$PY" -m pytest -q tests/test_seebody_gp_parity_fixtures.py

# dyn-33 constraint-targets family: per-constraint, hypotheses, offset diagnosis.
echo "check: constraint-targets CSVs"
"$PY" scripts/triage/check_constraint_targets_csvs.py

# dyn-42 spaced-names family: classes, per-file before/after and regression sample.
echo "check: spaced-names CSVs"
"$PY" scripts/triage/check_spaced_names_csvs.py

# dyn-26 Issue #83 verdict CSVs: per-step arithmetic and taxonomy.
echo "check: issue83 verdict CSVs"
"$PY" scripts/triage/check_issue83_verdict_csvs.py
# Wave-6 CSV integrity checkers: each newly landed evidence family must be
# gate-covered, or an unquoted/shifted row can land green.
# dyn-63 Issue #83 wave-6 evidence family.
echo "check: issue83 wave-6 CSVs"
"$PY" scripts/triage/check_issue83_wave6_csvs.py
# dyn-63 topology-refusal evidence family.
echo "check: topology-refusal CSVs"
"$PY" scripts/triage/check_topology_refusals_csvs.py
# dyn-63 freeform-fit evidence family.
echo "check: freeform-fit CSVs"
"$PY" scripts/triage/check_freeform_fit_csvs.py
# dyn-63 open-shell residue evidence family.
echo "check: open-shell residue CSVs"
"$PY" scripts/triage/check_open_shell_residue_csvs.py
# dyn-63 assembly identity-resolution evidence family.
echo "check: assembly identity-resolution CSVs"
"$PY" scripts/triage/check_assembly_identity_resolution_csvs.py
# dyn-63 TR-1700 units / 129b evidence family.
echo "check: TR-1700 units/129b CSVs"
"$PY" scripts/triage/check_tr1700_units_and_129b_csvs.py
# cp-04b surface-fit dev probe CSV: width, numeric metrics, required keys.
echo "check: surface-fit dev probe CSV"
"$PY" scripts/triage/probe_surface_fit_dev.py --check-csv

# Format dictionary (docs/format/dictionary.json): schema/evidence health
# and the coverage CSV must reproduce from the dictionary.
echo "check: format dictionary + coverage"
"$PY" scripts/triage/check_format_dictionary.py
"$PY" scripts/triage/dictionary_coverage.py --check

# Revision manifest (git history harvest): structure + split hygiene.
echo "check: revision manifest"
"$PY" scripts/triage/check_revision_manifest.py
# dyn-134 far-group classifier family: decoded-surface, dense-seed, H2
# union, H4 and graph-net evidence CSVs.
echo "check: dyn-134 far-group CSVs"
"$PY" scripts/triage/check_dyn134_csvs.py
# dyn-134 phase-2 decoded-wiring measurement: cohort/regression before/after
# and the summary recomputed from them (no corpus).
echo "check: dyn-134 phase-2 CSVs"
"$PY" scripts/triage/build_dyn134_phase2.py --check
# dyn-149 manifest integrity audit family: committed rows/shards/summary
# re-checked without corpus access (no payloads hashed at gate time).
echo "check: dyn-149 manifest integrity CSVs"
"$PY" scripts/triage/audit_manifest_integrity.py --check
# dyn-176: the six shard CSVs must tile the full 1,751-row dev frame.
echo "check: dyn-149 full dev frame synthesis (S1-S6)"
"$PY" scripts/triage/audit_dyn149_frame_synthesis.py --check
# dyn-140 0xf1 shadow census family.
echo "check: dyn-140 0xf1 shadow census CSVs"
"$PY" scripts/triage/check_dyn140_csvs.py
# dyn-276 0xf1 kind-2/kind-3 evidence inventory (torus-path and corner-patch laws).
echo "check: dyn-276 0xf1 kind23 evidence CSVs"
"$PY" scripts/triage/dyn276_f1_kind23_evidence.py --check
# dyn-41: every repo-relative link in GLOSSARY.md and docs/adr/*.md resolves.
echo "check: glossary/ADR links"
"$PY" -m pytest -q tests/test_glossary_links.py
# Port crate (Phase 5 spec §7, ticket #51): the cargo steps mirror
# ci.yml's port job, same order. From V0 the Rust toolchain is a
# REQUIRED dev dependency — a machine without it fails the gate
# loudly here exactly as the CI job would fail; nothing skips
# silently.
if ! command -v cargo >/dev/null 2>&1; then
  echo "check: FAIL — cargo not found. From V0 the Rust toolchain is a" >&2
  echo "        required dev dependency (spec §7; ticket #51). Install" >&2
  echo "        rustup, then run 'rustup toolchain install' inside port/" >&2
  echo "        (port/rust-toolchain.toml pins channel, components and" >&2
  echo "        the wasm32 target)." >&2
  exit 1
fi
cd port
echo "check: cargo build (native)"
cargo build --locked
echo "check: cargo build (wasm32-unknown-unknown)"
cargo build --locked --target wasm32-unknown-unknown
echo "check: cargo fmt --check (port)"
cargo fmt --check
echo "check: cargo clippy -D warnings (port)"
cargo clippy --locked -- -D warnings
echo "check: cargo test (port)"
cargo test --locked
# V4 (ticket #43, spec §7 step 6): the shipped-artifact steps mirror
# ci.yml's port job — wasm-pack pinned 0.15.1 (recorded on the ticket
# per §2.1). The build goes to a check dir OUTSIDE the committed pkg/
# (port/pkg/ + site/viewer/pkg/ are reviewed artifacts; refreshing them
# is a deliberate maintainer step, never a gate side effect). The Node
# tests RUN the shipped artifact on the §7 fixture subset. Playwright
# stays LOCAL (scripts/viewer_acceptance.py — never CI, §7).
if ! command -v wasm-pack >/dev/null 2>&1; then
  echo "check: FAIL — wasm-pack not found. From V4 it is a required dev" >&2
  echo "        dependency for these steps (spec §7 step 6; ticket #43)." >&2
  echo "        Install the pinned release:" >&2
  echo "        curl -sSLO https://github.com/wasm-bindgen/wasm-pack/releases/download/v0.15.1/wasm-pack-v0.15.1-x86_64-unknown-linux-musl.tar.gz" >&2
  echo "        (sha256 410101009739b9d01c7d5affaaad6e9c9a24b4cba6791a4805db8e89b9bf7af2;" >&2
  echo "        untar and put wasm-pack on PATH)." >&2
  exit 1
fi
echo "check: wasm-pack build --target web --release (check dir)"
wasm-pack build --target web --release --out-dir target/wasm-pack-check
echo "check: wasm-pack test --node (the shipped artifact runs)"
wasm-pack test --node
# V4 review F1 (ticket #43, 2026-11-14): the two committed pkg copies
# must never drift — the shipped viewer (site/viewer/pkg/, what
# gh-pages serves verbatim) stays byte-identical to the built crate
# (port/pkg/). Refresh both together or neither.
echo "check: pkg sync (port/pkg vs site/viewer/pkg)"
cd "$ROOT"
diff -q -r port/pkg site/viewer/pkg || {
  echo "check: FAIL — port/pkg and site/viewer/pkg have diverged." >&2
  echo "        Rebuild with wasm-pack and refresh BOTH copies together," >&2
  echo "        or neither." >&2
  exit 1
}

# Phase 6 retro (candidate 1): wire Node.js frontend tests.
if command -v node >/dev/null 2>&1; then
  echo "check: node --test tests/*.mjs"
  node --test tests/*.mjs
else
  echo "check: SKIP node tests — node not found on PATH."
fi

# Phase 6 retro (candidate 1): wire Playwright acceptance test if installed.
if "$PY" -c "import playwright" >/dev/null 2>&1; then
  echo "check: python scripts/assembly_viewer_acceptance.py"
  "$PY" scripts/assembly_viewer_acceptance.py
else
  echo "check: SKIP assembly viewer acceptance — playwright not installed in $PY."
fi
