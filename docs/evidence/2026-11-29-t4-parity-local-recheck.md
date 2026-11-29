# T4 — Rust/Python parity re-verification on a corpus-less machine (audit DEUDA #2)

Date: 2026-11-29. Branch `fleet/t4-rust-python-parity` (base `fb4b0af` = origin/main).
Task: attack honesty-audit DEUDA #2 — *"No hay paridad Rust/Python de corpus completo
desde 2026-11-22; la paridad de colores nativos no existe. El README cita una corrida
del 2026-11-14."* — and run everything this machine can run.

Corpus probe (2026-11-29, this machine):

```
ls -d /home/alan/dev/catpart-corpus /home/alan/catpart-corpus 2>/dev/null
→ (neither path exists; no CATPart file outside the repo's committed fixtures)
```

So the corpus-wide numbers are **cited from committed artifacts**, never re-derived
here. Every number under "Executed on this machine" comes from a command run for this
note, with its committed artifact next to the figure.

## What the debt maps to today (on origin/main `fb4b0af`)

| Debt item | State on main |
|---|---|
| No full-corpus Rust/Python parity since 2026-11-22 | Re-measured **2026-11-29** on the corpus machine: `scripts/fidelity_run.py --slice both --split all` → **3,266/3,266 match**; `scripts/wasm_parity.py --split all` → **1,442/1,442 match**, 82 parts with native colors. Sources: [`2026-11-29-w28-evaluation.md`](2026-11-29-w28-evaluation.md) §(c); README *What works today* (parity row, run `93760ce`). |
| Native-colors parity "no existe" | The harness exists: `scripts/wasm_parity.py` (audit Phase 3.2, landed in `cd09ab6`) compares the summary, the f32 vertex and u32 triangle buffers **and `triColors`** against the shipped bundle, refusing when `port/pkg` and `site/viewer/pkg` diverge. The corpus-wide run above includes the colors comparison. The Playwright colors + 28°-crease acceptance exists too: `scripts/viewer_acceptance.py` step 4c (`SEEBODY_CREASE_COLORS`, `creaseAngleDeg == 28`). |
| README cites a 2026-11-14 run | *What works today* already cites the 2026-11-29 run. One stale line remained in *Architecture* ("last full-corpus run on the 2026-11-14 tree"); corrected on this branch to the 2026-11-29 tree. |

## Executed on this machine (no corpus)

| What | Command | Result |
|---|---|---|
| Python ≡ native Rust, fixture mode (A2 matrix: 85 valid/corrupted variants, both slices) | `.venv/bin/python scripts/fidelity_run.py --fixtures --csv /tmp/t4-fidelity-fixture-claims.csv --note /tmp/t4-fidelity-fixture-note.md` | exit 0 — **400/400 rows `match`** (283 L1 + 117 L2). CSV: [data/t4-fidelity-fixture-claims.csv](data/t4-fidelity-fixture-claims.csv) |
| The gate pin of the same harness | `.venv/bin/python -m pytest tests/test_port_fidelity.py -q` | **1 passed** (33.10 s) |
| Python ≡ shipped WASM bundle incl. `triColors`, over the same 85 variants materialized to disk plus the see-body crease fixture (86 parts) | materialize with `tests/fixtures_gen.py` (`build_fixture(kind="part", seed=i, variant=v)` for every `VALID_VARIANTS`/`CORRUPTED_VARIANTS` entry + `build_seebody_crease_fixture()` into `/tmp/t4-fixture-parts/`), then `.venv/bin/python scripts/wasm_parity.py --files /tmp/t4-fixture-parts/*.CATPart --out /tmp/t4-wasm-fixture-report.json` | exit 0 — **86/86 `match`**, **1 part with native colors** (seebody-crease), 0.5 s. JSON: [data/t4-wasm-fixture-report.json](data/t4-wasm-fixture-report.json) |
| Local merge gate | `bash scripts/check.sh` | **exit 0** — ruff, pytest, the claims/w12/w20 CSV checks (including this note's new committed CSV), cargo build native + wasm32, fmt, clippy -D warnings, cargo test, wasm-pack build + node test, pkg sync, node tests; the assembly-viewer Playwright acceptance skipped as designed (playwright not installed in this .venv) |

Scope honesty: the fixture runs exercise the A2 synthetic matrix (the corrupted
classes included, and the see-body colors/crease path through the real WASM worker),
not the 1,442-part corpus. No corpus number below was produced on this machine.

## Exact commands for the machine that holds the corpus

Per the committed record ([`2026-11-29-w28-evaluation.md`](2026-11-29-w28-evaluation.md)
§(c); corpus root `/home/alan/dev/catpart-corpus`):

```
.venv/bin/python scripts/fidelity_run.py --slice both --split all --csv <out.csv> --note <note.md>
.venv/bin/python scripts/wasm_parity.py --split all --out <report.json>
```

`wasm_parity.py` refuses to run when `port/pkg` and `site/viewer/pkg` diverge (the
shipped bundle must be current) and when manifest parts are missing on disk — both
refusals are the honest failure mode on a machine like this one.

## Verdict on DEUDA #2

Closed on main by the 2026-11-29 corpus runs and the Phase 3.2 colors harness; the
local re-verification of this note confirms both harnesses green end-to-end on this
machine's toolchain (release `fidelity-cli` + the node WASM worker over the committed
`port/pkg`). Standing watch item: the next decoder change (e.g. T2's 4-bit port
landing) must re-run the two corpus commands above — corpus parity is local-only per
ADR-0003 and cannot be gate-enforced on a corpus-less machine, which is why this note
records the commands.
