# dyn-125 Dev corpus preflight

Use `scripts/triage/run_exact_step_dyn125_dev.py` for every dyn-125 full-Dev
measurement or continuation. The wrapper acquires `/tmp/catpart-corpus-run.lock`
before checking or launching work, and refuses to start if any invariant fails.
It reads manifest metadata to apply the selector, but opens and hashes payloads
only for the selected Dev-part set; it never opens held-out payloads.

## Checks performed

Before it launches the runner, the wrapper:

1. Requires the frozen manifest SHA-256 and exactly 1,381 unique rows selected
   by `split=dev AND kind=part`; it rejects unsafe paths and product/held-out
   markers.
2. Hashes and size-checks each selected Dev CATPart against its manifest row,
   resolving every path beneath the configured corpus root.
3. In `continue` mode, strictly parses the existing JSONL and requires it to
   be a contiguous, manifest-ordered prefix with no blank, malformed, partial,
   duplicate, foreign, or extra rows. It checks each row's split/path/status,
   exact-ok rule flags and metrics, finite timing/RSS values, and the persisted
   Rule 3 tolerance whenever Rule 3 was evaluated.
4. Resolves the checked-in `exact_step_validate.validate_exact_step` and proves
   the runner selects delegated validation rather than its fallback. It checks
   that `exact_step_emitter:emit_exact_step` resolves to the expected tuple
   emitter, so Rule 3 cannot be skipped by an export-only emitter.
5. Probes the configured OCP Python version, pins the manifest and runtime
   source hashes used by this measurement, and runs both the corpus runner and
   dyn-125 checker selftests.
6. Writes a flushed, fsynced record to
   `preflight-invocations.jsonl` before launch. Standard output is appended to
   `run.log`; the wrapper keeps the corpus lock for the whole child process.

The wrapper does not claim that a part is exact based on a rate or a sample;
the evidence checker still requires the complete 1,381-row output and verifies
the committed CSV family after the run.

## Commands

Inspect every gate without launching the runner:

```sh
.venv/bin/python scripts/triage/run_exact_step_dyn125_dev.py \
  --mode continue --check-only
```

Continue the current partial instrumented run only after the check-only pass:

```sh
.venv/bin/python scripts/triage/run_exact_step_dyn125_dev.py \
  --mode continue
```

Start a new run only with a new run directory, so no existing JSONL or summary
can be overwritten:

```sh
.venv/bin/python scripts/triage/run_exact_step_dyn125_dev.py \
  --mode fresh --run-dir ~/.local/state/catpart-parser/coding-plan/runs/dyn-125-current-rule1-dev-r3
```

`--mode fresh` refuses an existing JSONL or end artifact. `--mode continue`
requires the existing run JSONL, checks it before resume, and preserves it. Both
modes use `--split dev`, the pinned manifest, batch size 25, a 300-second
per-part emitter timeout, the tuple emitter, and the dedicated OCP interpreter.
