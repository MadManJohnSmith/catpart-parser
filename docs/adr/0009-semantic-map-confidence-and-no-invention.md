# ADR-0009: Semantic-map confidence levels and the no-invention rule

The project's AI-facing outputs (the format dictionary, the spec-tree decoder, the exact STEP emitter) describe a binary format that is only partly decoded. Presenting an interpretation as a fact would make a downstream agent act on invented structure, so every semantic claim carries one of five labels: `confirmed` (byte-measured law at >= 0.98 or a hard invariant), `candidate` (measured below the bar or a plausible decode), `inference` (interpretation of measured bytes, reasoning shown), `negative` (measured absence) and `unknown` (no decode established). Only `confirmed` is treated as a law
([DICTIONARY.md](../format/DICTIONARY.md),
[spec-tree forensics](../evidence/2026-12-06-spec-tree-forensics.md), PR #117).

The no-invention rule follows from the labels: a decoder emits only what the bytes support. The spec-tree decoder returns the flat ordered item list and never a guessed parent or unit
([parametric-records.md](../format/parametric-records.md)); the graph work
returns 0 feature-instance edges rather than a plausible tree
([dyn-20 note](../evidence/2026-12-07-spec-tree-graph.md), PR #122); the
product vocabulary classifies every declared instance name, unresolved ones
included ([dyn-22 note](../evidence/2026-12-07-spec-tree-product-vocab.md), PR
#120); shell closure returns the input unchanged when a step does not validate
and leaves planar caps off by default
([dyn-28 note](../evidence/2026-12-07-no-closed-shell.md), PR #131); the
mesh-gap fix reports the rows it could not fix instead of widening a gate
([dyn-30 note](../evidence/2026-12-07-mesh-gap-fix.md), PR #135). The assembly
side enforces the same rule as the anti-masking invariant: an undecodable
placement is classified, never defaulted to the origin.

## Considered Options

- Emit the best guess with a hidden confidence: rejected — consumers cannot
  distinguish a law from a hypothesis.
- Emit only `confirmed` claims: rejected — `candidate`/`inference` rows are
  useful leads and their evidence is shown; they simply are not laws.
- Infer missing units or parents from names: rejected — no unit is stored and
  no tested id model yields a parent/child tree.

## Consequences

- Consumers see the label on every claim and can decide how much to trust it.
- A `candidate` or `inference` can be promoted only by new measurement that
  meets the stated bar or reopen criterion, not by re-labelling.
- AI-facing output may be incomplete, but it is never silently wrong: an
  undecoded field stays null or is refused with a named cause.
