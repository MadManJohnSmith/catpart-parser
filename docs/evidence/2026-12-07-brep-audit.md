# Brep audit (dyn-47): twin fuzz and ranked findings

A read-only audit of the geometry code the swarm merged in the last day:
the exact-solid, surface-fit, shell-closure, boundary-weld and quadric-
intersection paths, the compact-weight decoder, the spec-tree decoders and
the Python/Rust twins. The only added files are this note, its two CSVs,
the xfail repros under `tests/audit/`, the fuzz harness
(`scripts/triage/audit_twin_fuzz.py`) and the CSV checker
(`scripts/triage/check_brep_audit_csvs.py`). No `src/` file changed.

Machine-readable results:

- [`brep-audit-findings.csv`](data/brep-audit-findings.csv) - one row per
  finding (`id,file,line,class,severity,confidence,summary,repro_test,impact`);
- [`brep-audit-twin-fuzz.csv`](data/brep-audit-twin-fuzz.csv) - one row per
  fuzzed twin function (`twin,cases,divergences,seed,...`).

## Twin differential fuzz

`scripts/triage/audit_twin_fuzz.py` starts from the existing fixture
generators (the see-body fixture builders of `tests/test_seebody_gp.py`,
the committed spec-tree parity bytes) and applies seeded mutations (byte
flips, interesting bytes, truncations, insertions, slice duplication,
splices and tail garbage). Each case runs through the Python reference and
through the Rust twin (a temporary integration test under `port/tests/`,
removed after the run; panics are caught per input). The committed run is
500 cases per twin at seed 20261207.

The twin-fuzz CSV records **1 divergence in 500 seebody_gp cases and 0
divergences in 500 spec_tree cases**. The see-body divergence is AUD-01:
the shared fields agree except the degenerate-triangle counter, and the
full divergent input hex is in the CSV. The spec-tree twins agree
bit-exactly on every fuzzed input (offsets, kinds, tags, value bits and
names).

## Ranked findings

Ranked by silent-wrong-geometry risk first, then metric integrity, parity,
test quality and nits. The counts below are the CSV rows.

1. **AUD-03 (wrong-geometry, confirmed)** -
   `src/catpart/brep/exact_solid.py:1658`: `_coaxial_cone_geometry` writes
   each meridian intercept as `radius + sign*shift*tan(semi)` while `shift`
   is already measured along the signed axis. The extra sign displaces the
   computed circle: in the repro it lies on the first cone and misses the
   second by 20 mm, and other exact coaxial pairs are refused as "no
   intersection". Minimal fix: `intercepts.append(radius + shift * tangent)`.
2. **AUD-02 (metric-integrity, confirmed)** -
   `scripts/triage/exact_step_validate.py:908`: rule 3's volume comparison
   is guarded by `if mesh_volume:`, so a 0.0 (or absent) mesh volume leaves
   `vol_ok` true with `rel_volume_err` `None`; the distance rule is also
   vacuously true without a vertex list. A stub worker response that passes
   rule 2 therefore reports `rule3_ok` without any comparison. Minimal fix:
   treat a missing/zero mesh volume (and missing vertices) as a rule-3
   refusal instead of a pass.
3. **AUD-01 (parity, confirmed)** - `port/src/geometry/seebody_gp.rs:171`:
   the strip branch reverses the triple for odd windows before the
   repeated-coordinate/exact-zero-cross predicate, while the Python
   reference classifies the window in loop order. The exact-zero cross
   product is not permutation invariant in floating point, so the Rust twin
   emits one extra sliver triangle on the fuzz case (the CSV detail names
   the case and the differing counter). Minimal fix: classify
   `lp[t], lp[t+1], lp[t+2]` and keep the reversal only for the emitted
   index triple.
4. **AUD-05 (test-quality, confirmed)** -
   `port/src/geometry/seebody_gp.rs:772`: the see-body Rust twin has no
   cross-language parity fixture or differential test (the spec-tree twin
   has `port/tests/spec_tree_parity.rs`), so its self-referential unit
   fixtures cannot catch twin drift - exactly what AUD-01 shows. Minimal
   fix: a generated see-body parity JSON (Python expectations) plus a Rust
   integration test, the spec-tree pattern.
5. **AUD-04 (nit, confirmed)** - `src/catpart/brep/boundary_weld.py:280`:
   `_grid_clusters` unions every candidate within tolerance of one bucketed
   anchor without adding linked vertices to the bucket, so a cluster can
   span 2*tol even though the docstring promises no chaining. Minimal fix:
   compare against a cluster representative and re-check the cluster span,
   or correct the docstring. The post-merge manifold/improvement check
   bounds the practical risk.
6. **AUD-06 (nit, plausible)** - `src/catpart/geometry/seebody_gp.py:314`:
   `_resolve` walks back over a keep run for every reference with no
   memoization, so a node with one long keep run referenced many times is
   quadratic in the run length. Minimal fix: precompute the previous-written
   rank per element once per node (path compression).

## Checked and clean

Absence of a finding is informative only where it was checked:

- **spec-tree twins**: 500 seeded mutated inputs, 0 divergences (CSV).
- **see-body shared fields**: vertices (bit-exact f32-widened f64),
  triangles, colors and the walk/closure/accept counters agree on every
  non-divergent fuzzed input.
- **`EdgeGuard` (Python and Rust)**: `admit` refuses on the candidate
  histogram and leaves the state untouched on refusal; both fold the same
  undirected edge uses.
- **coordinate finiteness gates**: Python `v == v and abs(v) < 1e9` and
  Rust `is_finite() && abs(v) < 1e9` agree on NaN, +inf and -inf.
- **LCP walk-exact gate**: the declared write count must equal
  `sum(SHAPES[slot])` and the coordinate block must fit, in both twins.
- **`compact_weights`**: every read is length-guarded; truncation, unknown
  opcode, illegal repeat, non-positive/non-finite weights and tail mismatch
  all return `None` (no unchecked `struct.unpack`).
- **planar caps**: opt-in only; gate 1 requires every component closed and
  consistently oriented after capping, gate 2 rejects a cap through
  existing geometry, and any failed gate returns the input tuple.
- **rule 1/rule 2 of the OCCT metric**: facet/derived_from names, missing
  surface entities and bad provenance names are refused; rule 2 requires
  solids >= 1, `is_valid`, zero free edges and positive total/per-solid
  volumes.
- **split hygiene**: `exact_step_corpus_run` refuses any split, manifest or
  corpus root containing the heldout-v2 markers before touching the
  filesystem, and dev selection filters the manifest on `split == dev`.
- **determinism**: the reviewed brep paths sort before emitting (no
  dict/set iteration order reaches the output) and carry no unseeded
  randomness.

## Reproduce

```bash
.venv/bin/python scripts/triage/audit_twin_fuzz.py          # regenerate the twin-fuzz CSV
.venv/bin/python scripts/triage/check_brep_audit_csvs.py    # gate both CSVs
.venv/bin/python -m pytest -q tests/audit/                  # repros (xfail) + checker tests
```
