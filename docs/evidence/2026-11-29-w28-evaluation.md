# W28 evaluation on the post-audit main

Date: 2026-11-29. Branch `eval/w28-on-main`. It applies W28 (`48b5e88`) on
`main` `6513729`; the only conflict was additive, in `tests/test_seebody_gp.py`,
and both sides were kept. The viewer bundle was rebuilt for W28
(`b4ab1e5`). Every measurement below is on
`b4ab1e5` with `src/` clean, against `main`'s measurements on `e6b80b4`
(same `src/` as `main`). Corpus root: `/home/alan/dev/catpart-corpus`.

Entry criterion, set by the owner: not the L2 gain, but whether the added
triangles are real surface without artifacts.

## (a) Oracles

Audi R8 and Ducati Motor export **byte-identical PLYs** with and without W28.
Neither part reaches the compact see-body route that W28 extends, so **no
external oracle exercises W28**. Its triangles cannot be validated against a
reference, and this evaluation does not claim that they are real surface.

What can be checked internally, on the 13 Dev parts W28 changes
([`data/w28-eval-internal-checks.jsonl`](data/w28-eval-internal-checks.jsonl)):

| Check | Result |
|---|---|
| Added triangles | 9,636 (+100,532 mm²); 0 triangles lost on any part |
| Duplicates: a coordinate-identical triangle emitted twice | **0** on all 13 |
| Boundary edges, main → W28 | 3,322 → 2,772; 796 of main's boundary edges are closed by W28 triangles |
| Shells closed by W28 | 3 (CAAMaiDumpToolPath7, CAAMaiDumpToolPath8, CAAPriEditSketch: 46/20/30 boundary edges → 0) |
| Disjoint additions | CAAPriChangePattern +8,500 triangles, of which only 224 share an edge with the previous mesh: a new, separate region (the two format-B records) |
| Plaque1 / Plaque2 | 0 → 4 triangles each (4,400 / 4,800 mm²), 6 boundary edges and 4 records refused: partial plates, the +2 L2 |

Triangles that fill existing holes with no duplicates are what real missing
surface would look like, but it is internal consistency, not fidelity. The
8,500-triangle region and the two plates are not corroborated by anything.

## (b) Laws registry

W28 changes **13 parts, all in one repository** (`SSadayuki/B31CAADoc`). Under
the ≥ 5 parts from ≥ 2 repositories rule it is a **`candidate`**. Row added
to `data/phase4-laws-registry.csv`.

## (c) Parity

| Harness | Result |
|---|---|
| `scripts/fidelity_run.py --slice both --split all` (Python ≡ native Rust) | **3,266 / 3,266 match**, 0 harness failures |
| `scripts/wasm_parity.py --split all` (Python ≡ shipped WASM, incl. `quality` and `triColors`) | **1,442 / 1,442 match**; 82 parts with native colors (80 on main, plus Plaque1/2) |

Artifact: [`data/w28-eval-fidelity-claims.csv`](data/w28-eval-fidelity-claims.csv).

## (d) Baselines (read-only)

| Baseline | main | W28 |
|---|---|---|
| A, Dev L2 | 1,247 / 1,381 (90.30%), run `20261129T151242Z-1cd630` | **1,249 / 1,381 (90.44%)**, run `20261129T182609Z-e67703` |
| A, held-out L2 | 57 / 61 | 57 / 61 |
| A, L1 | 1,745/1,751; 73/73 | unchanged |
| B, held-out v2 L2 | 292 / 319, run `20261129T180334Z-7897bb` | **292 / 319**, run `20261129T182821Z-b4ab1e` |
| B, `quality` of passes | complete 103 / inferred 166 / partial+inferred 20 / partial 3 | identical |

Baseline B was run once on this branch and only its aggregate row was read.
No held-out v2 failure and no per-file result was opened, including the two
`not-manifold` failures. The W28 run is recorded separately, in
`fitness/heldout-v2/eval-w28.jsonl` and its report. The official series
`fitness/heldout-v2/history.jsonl` keeps baseline B's single reference row.

## Verdict

- **Safe:** parity is total, nothing is lost, there are no duplicates, 796
  boundary edges close, and neither baseline regresses.
- **Unverified:** no oracle reaches the route, so the claim that the 9,636
  triangles are real surface stays unproven.
- **Status `candidate`:** the rule has one repository of adopters.
- **Merged to `main` (2026-11-29).** The owner delegated the decision. It is
  merged because it is safe, it extends an existing `candidate` route under
  the same byte-exact gates, and it is labelled `candidate` in the registry.
  The accepted fitness row is `20261129T192008Z-6b280b`: L2 Dev 1,249/1,381,
  `dev_rose`, held-out flat. README and site figures move to that row.
