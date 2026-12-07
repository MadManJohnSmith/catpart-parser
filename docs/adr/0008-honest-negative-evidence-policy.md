# ADR-0008: Honest-negative evidence policy

Many exact-STEP attempts fail, and a failure is easy to lose: it can be omitted
from a headline, retried until one run passes, or left only in a runtime log.
The project decides that negatives are first-class evidence:

1. **Every prose number comes from a committed artifact.** A figure in an
   evidence note must be a cell of, a row count of, or arithmetic over a
   committed CSV or committed anchor CSV, and a checker prints the same
   numbers ([dispatch-recipes hard rules](../agents/dispatch-recipes.md)).
   Runtime JSONL, generated STEP text and session directories are never
   committed and never the source of a prose figure.
2. **Negatives are recorded with their evidence and a reopen criterion.** The
   format dictionary keeps `negative` and `unknown` rows with a measured
   statement and the next experiment; a documented negative closes a claim as
   definitively as a decode.
3. **No retry to manufacture a pass.** A harness timeout or worker restart is
   recorded as non-exact, not retried until it passes.

Evidence: the Issue #83 verdict is **NOT MET, 0/9**
([note](../evidence/2026-12-07-issue83-verdict.md), PR #129); the
no-closed-shell diagnosis closes 150 of 575 parts topologically but only 16 of
220 re-run parts become exact, and it says so
([note](../evidence/2026-12-07-no-closed-shell.md), PR #131); the wave-5 run
records four emitter timeouts and three worker timeouts as non-exact and does
not retry them ([note](../evidence/2026-12-07-exact-step-wave5-dev-run.md), PR
#136); the mesh-gap note states that one mesh-records row and 16 see-body rows
stay open ([note](../evidence/2026-12-07-mesh-gap-fix.md), PR #135); the
dictionary's known-gaps section lists the measured negatives
([DICTIONARY.md](../format/DICTIONARY.md)).

## Considered Options

- Report only wins: rejected — it hides the cost of failed attempts and makes
  the trend unusable.
- Keep negatives in runtime logs: rejected — not auditable after the run.
- Treat a timeout or worker restart as a pass: rejected — it would be an
  unmeasured claim.

## Consequences

- The fitness history is append-only for accepted and rejected runs, and every
  evidence family lands with a mechanical CSV check.
- A reader can re-derive every prose figure from the repository alone.
- A negative is reopened only by new measured evidence against its stated
  criterion, with its own ticket and acceptance.
