# Build VM (`cloud-build`)

Heavy builds and test suites can run on a GCP spot VM (`c2d-highcpu-32`:
32 vCPU, 62 GiB, Ubuntu 26.04) instead of the local hosts. On gallifrey, the
exact-STEP plan of 2026-12-06 had to cap the gate at `MemoryMax=8G` and
`CARGO_BUILD_JOBS=2`. The VM does not need those caps.

Measured on the VM on 2026-12-12 against `origin/main`: `bash scripts/check.sh`
(ruff, pytest, CSV checkers, `port/` cargo + wasm steps) finished **green in
246 s**, cold. The one-time setup below took 11 s.

**Rules**

- The VM is **for builds and tests only**. No agents run there and no
  credentials are stored there (no provider tokens, no `gh`). The agent stays on
  the local host and only calls `cloud-build run`.
- CI remains the authority (ADR-0003 still holds: fitness is published from a
  local run via `scripts/publish_fitness.py`, never from CI). A run on the build
  VM counts as a local run started by hand.
- The VM powers itself off after 20 idle minutes. If spot reclaims it, the
  command fails with an SSH error: retry, and `cloud-build` starts it again.

## How it works

`cloud-build run -- <command>` syncs the current checkout to
`~/work/<host>-<folder>` on the VM and runs the command in the same relative
subdirectory. Git decides the file list (tracked + untracked-but-not-ignored).
The VM holds a minimal git repo with no history and one commit per sync, so
`git ls-files`/`git diff --cached` based tests and checkers work. Remote
`port/target`, `.venv` and caches persist between runs. `sccache` is shared.

Local prerequisites: `gcloud` signed in and `~/.config/cloud-build/config.env`
(TARDIS and gallifrey already have both). `cloud-build vm status` shows the state.

## One-time checkout setup on the VM

```bash
cloud-build run -- 'uv venv -p 3.14 .venv && uv pip install -p .venv -e ".[test,lint]" \
  && (cd port && rustup toolchain install) \
  && curl -sSLo /tmp/wasm-pack.tar.gz https://github.com/wasm-bindgen/wasm-pack/releases/download/v0.15.1/wasm-pack-v0.15.1-x86_64-unknown-linux-musl.tar.gz \
  && echo "410101009739b9d01c7d5affaaad6e9c9a24b4cba6791a4805db8e89b9bf7af2  /tmp/wasm-pack.tar.gz" | sha256sum -c - \
  && tar -xzf /tmp/wasm-pack.tar.gz -C /tmp \
  && install /tmp/wasm-pack-v0.15.1-x86_64-unknown-linux-musl/wasm-pack ~/.cargo/bin/wasm-pack'
```

These are the same pins as `.github/workflows/ci.yml`: Python 3.14, the
toolchain from `port/rust-toolchain.toml`, wasm-pack 0.15.1 sha256-verified, and
Node 22 (the VM default). Playwright is not installed, so `check.sh` skips the
assembly viewer acceptance step, as it does anywhere without it.

## Recipes

```bash
# Full local merge gate
cloud-build run -- 'bash scripts/check.sh'

# port/ crate steps (native + wasm32), mirroring CI
cloud-build run -- 'cd port && cargo build --locked && cargo build --locked --target wasm32-unknown-unknown \
  && cargo fmt --check && cargo clippy --locked -- -D warnings && cargo test --locked'

# wasm-pack web build, bringing the output back to ~/Downloads/cloud-build/<host>-catpart-parser/
cloud-build run --pull port/target/wasm-pack-check -- \
  'cd port && wasm-pack build --target web --release --out-dir target/wasm-pack-check'
```

## Corpus runs (fitness, L1/L2, exact-STEP)

The corpus (`/home/alan/dev/catpart-corpus`, ~7.9 GB, on gallifrey) is copied
to `~/catpart-corpus` on the VM (approved by the owner on 2026-12-12). It is
not a sync target of `cloud-build run`, so refresh it explicitly from gallifrey
when it changes:

```bash
# on gallifrey (incremental; --delete mirrors removals)
cloud-build push ~/dev/catpart-corpus catpart-corpus
cloud-build run -- 'CATPART_CORPUS=$HOME/catpart-corpus .venv/bin/python -m catpart.cli ...'
```

Pull results back with `--pull` and publish them locally with
`scripts/publish_fitness.py`.
