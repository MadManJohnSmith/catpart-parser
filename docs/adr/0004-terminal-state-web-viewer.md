# ADR-0004: Terminal state — client-side web viewer in Rust/WASM; closure at v1.0

The roadmap previously ended at Phase 5 "L3 B-rep … may remain partial
indefinitely" — an open-ended commitment with a moving denominator
(`docs/format/` grows as reverse engineering discovers constructs). We
decided (owner, 2026-11-10): the project's terminal goal is a web
viewer that parses arbitrary `.CATPart`/`.CATProduct` files entirely
client-side, built as a Rust→WASM port of the Python decode pipeline —
upfront cost explicitly accepted in exchange for native-level fluidity.
The port must prove Fidelity to the Python reference over the corpus,
because Python stays the fitness seam (ADR-0001) and the only
implementation the corpus validates. L3 B-rep stays in scope after the
viewer and assemblies, with its construct-coverage denominator frozen
by its own census. The project closes at v1.0 (tagged release, final
report, frozen corpus, public repo, no maintenance promise), and phase
bars carry a pre-authorized revision rule: a demonstrated reachable
ceiling below a bar re-adjusts that bar to ceiling − declared margin,
with the arithmetic published.

## Considered Options

- Pyodide (run the actual Python in the browser): rejected — ~10 MB
  runtime and slow decode contradict the fluidity requirement; remains
  the documented fallback if the WASM port stalls.
- TypeScript port: rejected — same double-maintenance cost as Rust
  without the sustained decode performance on large meshes.
- Viewer over an offline-converted corpus (the browser never parses
  CATIA): rejected — the owner wants arbitrary user files opened in the
  browser, not a curated gallery.
- Close the project at L2 and declare B-rep out of scope: rejected by
  the owner — the terminal goal is a usable viewer plus precise
  geometry, not mesh-only.

## Consequences

- Two implementations of the decoder exist from Phase 5 on; the
  fidelity harness (port output identical to the Python reference over
  the corpus, measured locally per ADR-0003) is mandatory acceptance,
  not nice-to-have. CI covers the port with synthetic fixtures only.
- Assemblies and B-rep become bounded phases with census-first tickets
  — neither can silently stay "partial indefinitely"; a phase closes by
  acceptance or by the pre-authorized negative path.
- `v1.0` is a verifiable state: the tag exists with every phase closed
  or negatived, or the project is not done.

## Terminal scope — what the project does not promise (added 2026-11-29)

Per the recorded state — the `v1.0` release notes and the closed phase
status blocks — the shipped viewer is a partial decode inspector, not a
CAD viewer (`docs/releases/v1.0.md:211-215`), and the project promises
none of the following; each is a documented negative or an explicit
out-of-scope decision in a committed artifact:

- **Exact B-rep geometry.** The decode output is a triangle
  tessellation: exact STEP solids 0/1,442 parts; 0/76 closed shells
  satisfy the loop-segment B-rep pairing law and the exporter refuses
  rather than invents topology (`docs/ROADMAP.md:288-290`); the shipped
  STEP surface is faceted and carries no product structure
  (`docs/releases/v1.0.md:239-247`).
- **Metrology and tolerances.** An L2 pass certifies topology legality
  — a non-empty manifold mesh — never surface completeness or distance
  to the real geometry (`docs/releases/v1.0.md:182-186`).
- **Parametric recipe recovery** (features, sketches, editable
  parameters): out of scope by decision (`docs/releases/v1.0.md:116-120`).
- **Product geometry from `.CATProduct` files.** Products carry no
  geometry store (census 0/382, `docs/ROADMAP.md:236`,
  `docs/releases/v1.0.md:124-127`); the assembly viewer resolves
  structure, instance placement and transforms, not product geometry.
- **A corpus-wide L3 decode rate.** L3 is construct coverage over the
  frozen 23-row vocabulary; the corpus rate is reported alongside and
  never gates, and the eight unprovenanced denominator cells are quoted
  as frozen input, never as decode rates (`docs/releases/v1.0.md:49-52`,
  `:219-233`).
- **Version coverage beyond what the corpus measures.** R33–R35 are
  untested — no candidate source was found
  (`docs/design/heldout-v2.md:65-67`); modern releases are barely
  represented in Dev (`README.md:121-135`).

The amendment below makes the project active without widening this
scope: maintenance keeps the Fidelity requirement and no-regret over
these same documented negatives; a documented negative is reopened only
as new scope with its own ticket and acceptance.

## Amendment (owner decision, 2026-11-29): active maintenance after v1.0

The `v1.0` tag (2026-11-18) stands as the closure of the phased plan:
every phase above stays closed and its acceptance stays as recorded.
The "no maintenance promise" clause is withdrawn. Since `v1.0` the
decoder and the viewer have been under active development (the
2026-11-19..25 fidelity work and the marathon rounds raised L2 Dev from
74.80 % to 90.30 %), and the 2026-11-29 honesty audit
(`docs/evidence/audit-honesty.md`) schedules further viewer and
measurement work. The project is therefore **active**:

- the viewer and the Python reference are maintained; changes keep the
  Fidelity requirement (Python ≡ Rust) and the no-regret rule;
- reported figures carry their run date and tree, and a figure measured
  on an older tree is labelled as such;
- closed phases are not reopened by maintenance; new scope gets its own
  ticket and acceptance.
