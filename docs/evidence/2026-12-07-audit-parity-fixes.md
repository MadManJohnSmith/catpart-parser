# Audit parity fixes (dyn-48): see-body twins, parity fixtures, weld clusters, keep-run resolution

Closes four of the six dyn-47 brep-audit findings: **AUD-01** (see-body
strip predicate parity), **AUD-05** (no cross-language parity fixture for
the see-body twin), **AUD-04** (boundary-weld clustering can chain past
the tolerance) and **AUD-06** (quadratic keep-run resolution). AUD-02 and
AUD-03 are untouched here (dyn-49 owns them): their repros keep their
strict xfail, and `src/catpart/brep/exact_solid.py` and
`scripts/triage/exact_step_validate.py` are not edited by this branch.

Machine-readable results:

- [`brep-audit-twin-fuzz.csv`](data/brep-audit-twin-fuzz.csv) - the twin
  fuzz re-run on the fixed tree (both pairs clean);
- [`brep-audit-fixes-before-after.csv`](data/brep-audit-fixes-before-after.csv)
  - one row per measured fix (before -> after), including the 40-part weld
  regression; every number in this note is a cell of that CSV or of the
  twin-fuzz CSV;
- [`brep-audit-findings.csv`](data/brep-audit-findings.csv) - unchanged:
  it is the dyn-47 audit record, not a live status board.

The pinned parity data lives in
`port/tests/fixtures/seebody_gp_parity.json`; the gate step is
`scripts/check.sh` (`check: brep-audit CSVs`, `check: see-body parity
fixtures`).

## AUD-01 - the strip predicate classified the flipped triple

`port/src/geometry/seebody_gp.rs` reversed the sliding-window triple for
odd windows *before* the repeated-coordinate/exact-zero-cross predicate.
The exact-zero cross product is not permutation invariant in floating
point, so a window Python counted as degenerate could pass in Rust; the
dyn-47 fuzz found one such case (500 seeded mutations of the see-body
fixtures) and Rust emitted one extra sliver.

The Python decoder is the reference (the format law is written from it and
the exporter is the source of the triangle soup), so the Rust branch now
classifies `lp[t], lp[t+1], lp[t+2]` in loop order and applies the odd-window
winding flip only to the emitted index triple. Two Rust unit tests pin the
fuzz repro (two degenerates, no triangle) and the flip on a non-degenerate
window. The repro `test_strip_degeneracy_predicate_is_winding_invariant`
lost its xfail and is a plain regression test.

What did not change: the predicate itself is still the shared
floating-point `cx == 0.0 && cy == 0.0 && cz == 0.0` equality. A near-zero
but non-zero cross product is still emitted by both twins - that is the
contract, not a new risk. Residual risk: the cross product's rounding can
differ between the two compilers for extreme magnitudes; the parity fixture
set now replays the fuzz families to catch such drift.

## AUD-05 - a Python-generated parity fixture set for seebody_gp

`scripts/triage/gen_seebody_gp_parity_fixtures.py` imports the twin-fuzz
harness itself (`audit_twin_fuzz.py`) and records, for every base see-body
fixture family, 320 seeded mutations (the same byte flips, interesting
bytes, truncations, insertions, slice duplications, splices and tail
garbage) and six truncation/garbage edges: **336 fixtures**
(`brep-audit-fixes-before-after.csv`). Expected vertices are stored as f64
bit patterns, so denormals, `-0.0` and NaN compare exactly.

- `port/tests/seebody_gp_parity.rs` replays the committed JSON through
  `port::geometry::seebody_gp::scan_part` and requires both outcomes
  (a scan and a fail-closed `None`) to stay represented;
- `tests/test_seebody_gp_parity_fixtures.py` re-decodes every fixture with
  the Python reference and requires the committed file to be byte-identical
  to a fresh regeneration (regenerate, never hand-edit);
- the twin fuzz rerun is **0 divergences** for both pairs at 500 cases
  (`brep-audit-twin-fuzz.csv`), see-body down from the dyn-47 divergence.

The fixtures are synthetic byte strings: no CATIA binary, no corpus file,
no held-out data is read or committed.

## AUD-04 - a weld cluster could span 2*tol

`_grid_clusters` in `src/catpart/brep/boundary_weld.py` unioned every
candidate within `tol` of one bucketed anchor and never added linked
vertices to the bucket, so two vertices on opposite sides of the anchor
landed in one cluster even at `2*tol` apart, contradicting the docstring.

The fix keeps the greedy candidate order and the 27-cell grid, but a
vertex joins a cluster only when it is within `tol` of **every** member
(the cluster diameter can then never exceed `tol`); otherwise it anchors a
new cluster. Buckets hold anchors only, ties break on the anchor index,
and the returned clusters are ordered by anchor. The docstring now states
exactly that. The repro
`test_grid_clusters_never_span_more_than_the_tolerance` lost its xfail.

Post-merge validation:

- `tests/test_boundary_weld.py` (fast path, exact/tolerance seams,
  fail-closed revert, idempotence) passes;
- the 40-part dev regression of `scripts/triage/exact_step_corpus_run.py`
  (production emitter, manifest order, `--split dev --limit 40`) keeps
  **17 exact-valid parts before and after**
  (`brep-audit-fixes-before-after.csv`) - no drop.

What did not change: the downstream `_validate_clusters` still rejects
non-manifold or non-improving merge sets whole, so a split cluster is
either welded or reverted, never half-welded. Residual risk: the regression
is a 40-part slice, not the full dev split, so a rare part whose best seam
needs a >tol-span cluster would now stay unwelded instead of being welded
(and possibly reverted) - the slice measured no such part, and the
tolerance stage only ever merges what the strict validation accepts.

## AUD-06 - the keep-run walk was quadratic

`_resolve` walked back over every keep slot for each reference. Both twins
now do one forward pass per node: `_KeepResolver` in Python records the
written rank each slot resolves to, and the Rust twin stores the same
`resolved` rank vector. A reference is then a single index lookup; the LCP
origin is still appended lazily, so a node whose records never use it keeps
its exact point list.

Evidence: `tests/test_seebody_gp.py` keeps a naive walk-back as the oracle
over 60 seeded slot patterns (identical output, including the origin), and
a synthetic 200k-slot keep run with 100k references must finish under a
generous bound - the old walk-back would visit the run per reference. The
Rust twin's walk was the same, so it is fixed too and covered by the
parity fixtures (which include keep-run slots from the seeded families).

## What did not change

- AUD-02 and AUD-03 stay open with their strict xfail repros; no edit to
  `exact_solid.py` or `exact_step_validate.py`.
- No CATIA binary, corpus bytes or held-out data is added; the fixtures are
  synthetic and generated.
- No metric rule, tolerance or format law moved: the fixes restore the
  documented contract of each module.
