# dyn-162 — Playwright Assembly Viewer Acceptance (local run)

**Date**: 2026-12-12
**Ticket**: dyn-162-playwright-viewer-local
**Branch**: `t3/dyn-162-playwright-viewer-local`
**HEAD**: `9c4704f8e251d61825866cf25ea6ebfc831368bf`
**MemAvailable**: ~13 Gi (local machine)
**Result**: PASS (exit code 0)

## 1. Why local

`scripts/check.sh` gates the Playwright acceptance behind `import playwright` and **skips it on the GCP build VM** (no Playwright installed there). This note records the local execution of that exact step, as required by AGENTS.md ("Playwright assembly viewer acceptance stays LOCAL").

## 2. Exact step in `scripts/check.sh`

Lines 296–302:

```bash
# Phase 6 retro (candidate 1): wire Playwright acceptance test if installed.
if "$PY" -c "import playwright" >/dev/null 2>&1; then
  echo "check: python scripts/assembly_viewer_acceptance.py"
  "$PY" scripts/assembly_viewer_acceptance.py
else
  echo "check: SKIP assembly viewer acceptance — playwright not installed in $PY."
fi
```

## 3. Environment

- Working directory: `/home/alan/.t3/worktrees/catpart-parser/t3-bdd5609c-4a8f01a9c9c871a4`
- Python: `.venv/bin/python` (Python 3.14.x) — created in-worktree, gitignored (`.venv/`)
- Playwright: 1.64.1 (downgraded from 1.66.0 to match the cached Chromium revision 1248; browser fetched via `playwright install chromium`)
- Chromium: headless shell 1248 (cached at `~/.cache/ms-playwright/chromium_headless_shell-1248`)
- Node / cargo / wasm-pack steps were **not** re-run (out of scope; this ticket is the Playwright step only).

## 4. Exact command run

```bash
cd /home/alan/.t3/worktrees/catpart-parser/t3-bdd5609c-4a8f01a9c9c871a4
PY=.venv/bin/python
echo "check: python scripts/assembly_viewer_acceptance.py"
"$PY" scripts/assembly_viewer_acceptance.py
```

Equivalent to the check.sh branch (Playwright importable). Exit code: **0**.

## 5. Results by assertion

Script `scripts/assembly_viewer_acceptance.py` verifies the 5 clauses of the P4 Assembly Bar for each fixture, in two ingestion modes (ZIP archive + multi-file folder). All assertions passed.

### Per-fixture scenarios (ZIP archive)

| Fixture | Instances (placed / identity / unresolved / undecodable) | unique GPU geoms | bounding sphere radius | Clauses 1–5 |
|---|---|---|---|---|
| `fixture_assembly_canonical` | 3 (3 / 0 / 0 / 0) | 3 | 136.06 | PASS |
| `fixture_assembly_identity` | 2 (0 / 2 / 0 / 0) | 2 | 59.16 | PASS |
| `fixture_assembly_partial` | 4 (2 / 0 / 2 / 0) | 2 | 113.39 | PASS |
| `fixture_assembly_undecodable` | 2 (0 / 0 / 0 / 2) | 1 | 0.00 | PASS |

### Multi-file folder scenario

- `fixture_assembly_canonical` (4 files): 3 instances (3 placed, 0 identity, 0 unresolved, 0 undecodable), 3 unique GPU geometries, radius 136.06 — Clauses 1–5 PASS.

### Cross-cutting assertions

- Serving is read-only static only: `python3 -m http.server 8932 --bind 127.0.0.1 --directory …/site`.
- 15 requests, all served locally from `http://127.0.0.1:8932`; zero uncaught page errors.
- Anti-masking invariant (Clause 5) held for both `unresolved` and `undecodable` instances: `isPlacedSpatial is False`, not masked to identity, not visible; `transform is None` for undecodable.

## 6. Failures

None. No code changes were made (ticket scope is acceptance execution + evidence only). No trivial test-only fixes were required.

## 7. Gates by location

- **Local (this run)**: Playwright assembly viewer acceptance — PASS (exit 0).
- **VM (not run here)**: cargo fmt/clippy/test, wasm-pack build/test, pkg sync, ruff, pytest, node tests — out of scope for this ticket; unchanged from base `9c4704f`.

## 8. Key figure

Playwright acceptance: **4 ZIP scenarios + 1 folder scenario = 5/5 PASS**, all 5 clauses green, 0 uncaught page errors.
