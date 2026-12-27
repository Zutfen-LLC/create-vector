# Web-first CI policy

Adopted for the Zutfen forks under [Zutfen-LLC/create#57](https://github.com/Zutfen-LLC/create/issues/57).
Zutfen Create is a browser-hosted product today; standalone desktop apps are a possible future
product, not a current release target. These are **public** repositories, so public PR/main CI
runs on **standard GitHub-hosted runners only** — never Zutfen's private self-hosted fleet.

## CI lanes

| Lane | Trigger | Scope and check |
|---|---|---|
| Draft fast feedback (2–5 min objective) | Draft opened, synchronized, reopened or converted back to draft; `ci.yml` dispatch with `fast_feedback=true` | Exact-integration Git scope and selector/aggregate/workflow regressions. CI changes run workflow lint. Package identities are derived from the workspace Cargo manifests in the checked-out integration tree (no hand-kept crate map; nonexistent Photo packages are never targets). A localized single-owner native change runs bounded `cargo test --lib` only when its workspace-internal closure (normal/build deps, plus the root crate's dev-deps) is at most 6 packages (the closure is a budget heuristic, not a completeness assertion; malformed, unresolved inherited, escaping, local [patch] path, or otherwise unsupported local dependency declarations fail discovery closed and defer) and it has lib tests; a localized web-app change runs the static packaging/subpath checks always (including, via the tree-presence fallback, when manifest discovery itself fails), and a bounded wasm32 `cargo check` only under the same closure bound (the Trunk web app's shared-engine closure defers it up front; the wasm32-only plugin worker is checkable). The bounded Rust budget is 150 s including setup. Every draft check is reported in the step summary as `EXECUTED — PASS`, `EXECUTED — FAIL`, `DEFERRED` or `TIMEOUT-DEFERRED` with target, command category, elapsed time and reason: a zero-test `cargo test` run is DEFERRED (not coverage; a native EXECUTED — PASS requires exit 0 plus a positive confirmed passed count from validated completed libtest results — ignored, filtered and unexecuted tests do not count, and missing, malformed, contradictory, incomplete, capture-truncated or no-confirmed-EOF result evidence is unproven coverage, DEFERRED), a timeout is TIMEOUT-DEFERRED (never a pass), and genuine nonzero/signal exits fail the step. Mixed, shared-engine, dependency/lockfile, rename, deletion, addition and otherwise uncertain inputs are DEFERRED with the reason named. Rust fmt remains in the applicable paths. `fast feedback (informational)` is not merge qualification. The draft verdict is named `web-first draft feedback`, never the required ready check. Other governance workflows retain their existing triggers. |
| Merge qualification (10–15 min objective) | Ready opened, synchronized, reopened or marked ready, including transitions without changing the head; `main` pushes | Native gate and applicable optimized web package. `ci-qualification.yml` alone publishes the literal `web-first aggregate` for PR events. It checks all applicable job results, the tested checkout, its exact merge parents and the live open/ready PR. Main stays in `ci.yml` with its existing workflow ID and prerequisite job names; main and extended checks use `extended CI aggregate`, which cannot qualify a PR. The applicable optimized ZIP is verified with pinned fonts/notices and booted under a representative subpath in Chrome. |
| Extended / release qualification | Schedule, or dispatch `ci.yml` on an explicitly approved exact candidate ref with `cold_full=true` | Full Linux gate, cold native and WASM compilation (no target-cache restore), optimized font-equipped package, size/integrity. Dispatch without `cold_full` runs full coverage but permits the normal build cache; it is not a cold release witness. The schedule and manual runs use `extended CI aggregate`, never the PR check name. No publishing. |
| Desktop (on demand, unchanged) | Explicit on-demand only (`workflow_dispatch`) | `windows-tests.yml`, `windows-paths.yml`, `print.yml`, `windows-arm64.yml`, `freebsd.yml`, `nix.yml`, `nightly-macos.yml`, `nightly-check.yml`'s Windows suites, `release-rpm-smoke.yml`. No schedules, no push/PR paths. Dispatch with `gh workflow run <file>`. |

For a same-repository ready PR targeting `main`, exact allowlisted edits can use the D7 ready lane:
either human prose (`docs/ci-policy.md`, `docs/contributors.md`) or selector/verdict logic and its
tests. The PR-wide and tested integration diffs must agree on the changed regular files, modes,
and blobs. Only in-place edits in one class can narrow, and the proof runs from the exact base's
code. The ready aggregate must observe successful D7 validation (diff hygiene, documentation
links where applicable, and CI regressions) and a live exact integration; the native gate and
optimized web package must both be skipped on that path.

Ordinary pushes to Vector `main` can use the same D7 classes. The selector verifies the event
repository and ref, the actual `after` checkout, and that `before` is an ancestor. It uses the
proof from `before` on the complete `before` → `after` tree delta, not the last commit or the
previous PR result. The extended aggregate rechecks the target and requires successful D7
validation against `after` plus both heavy skips. This is post-merge evidence, not PR or release
qualification.

Product edits, mixed classes, additions, renames, deletions, workflow/build/dependency changes
and uncertain routing cannot use D7. They retain native qualification and optimized packaging;
localized ready PR Rust edits retain the existing dependency-aware native path. Missing push
history or proof, forced updates and empty deltas fall back to full when `after` is verifiable;
an unverifiable `after` fails visibly. Schedules, explicit full/cold dispatches and release
qualification do not narrow.

The verdict job's sole condition is `!cancelled()`: it evaluates failed/skipped dependencies without
implicit `success()` filtering, and cancellation prevents a pass. A failed selector can qualify only
through widened checks; missing/contradictory scope, unexpected skips, missing jobs and stale PR
identities fail closed. Labels create no CI verdict. PR transitions and pushes share a per-PR
concurrency key; other events have independent run IDs. Do not treat a prior candidate's result as
proof for a later head or base.

Vector cold-full runs require the existing Affinity corpus via a local reusable call, in addition
to the native gate and optimized package's pinned font/notice verification. The independent PR/main
corpus path triggers are retained.

An explicitly approved release witness requires the actual candidate commit, an exact-source
successful cold-full run, and package integrity/size evidence. A successful dispatch, a dependency
cache hit, or an optimized PR package by itself is not authority to publish or stage.

## Suspended distribution

No automatic native release, nightly publication, signing, notarization or upstream service
notification runs on this fork:

- `release.yml` and `nightly-sign.yml` are dispatch-only. Native release, signing and
  Flatpak OCI publishing require both repository variable `NATIVE_RELEASE_ENABLED=true` and
  dispatch input `authorize_native_release: true`. Leave the variable unset on this fork.
  Ordinary dispatch starts none of those jobs, even if a version or OCI tag is supplied.
  The signer also retains its upstream-repository and signer-branch restrictions.
- `nightly.yml` is dispatch-only and guarded to `storytold/vectorcraft`. The
  `nightly-dispatch.yml` relay retains its upstream-only `workflow_run` guard and cannot
  dispatch a signer from this fork.
- `sonarcloud.yml`: the nightly-admission `workflow_run` chain and its `nightly-commit` job
  are removed; PR/manual analysis remains.
- `notify-services.yml`: job guarded to `storytold/vectorcraft`; skipped here.

## Runners, caches, artifacts

- Current labels: `ubuntu-24.04` (gate, web) and `ubuntu-latest` (governance jobs). Intended:
  unchanged; all standard GitHub-hosted.
- Gate shard archives are transient inter-job artifacts the shared gate workflow uploads and
  the shard legs download; consumers still depend on them, so they are not disabled.
- Cache management (`cache-prune.yml`, gate `cache-replace`, nightly cold-cache clearing) is
  unchanged. No cross-repository cleanup is performed.

## Required checks

Vector `main` requires a PR and the current-base `web-first aggregate` from the GitHub Actions
app, without a ruleset bypass. The aggregate checks either the applicable full legs or the
proved D7 lane. Full leg names as reported by hosted runs: `gate / gate (ubuntu-24.04)`,
`gate / lint (ubuntu-24.04)`, `gate / build (ubuntu-24.04)`, the scheduled
`gate / test … (ubuntu-24.04)` shards, and `web build and package`. This policy does not
change branch protection.

## Known limitations

- Windows-only behaviour (file-path semantics, desktop printing, installers, signing suites)
  is qualified only on Tier 3 dispatch; shared logic remains covered by the Linux gate.
- The web package job builds the production configuration: wasm-opt `-Oz` (unchanged
  `index.html`) with fonts equipped (`CRAFT_FONTS_DIR` at the release pin). Cold timings on
  the standard 16 GiB hosted runner (2026-12-21, run 50721795904): compile 37m at
  `CARGO_BUILD_JOBS=2`, then wasm-opt `-Oz` ~22m with a 16G swapfile — without swap the
  runner died ~60 s into `-Oz` on three consecutive attempts while the compile itself
  succeeded. The zip limit is 100 MiB (measured 84M). Warm-cache runs are far shorter;
  the job timeout is 120m for cold builds.
- The Affinity corpus workflow pins its own toolchain and runs the shared gate; it stays
  path-triggered in Tier 1 so import/export regressions surface before merge, not nightly.

## Timing baseline and remaining work

Four prior successful runs (50721795904, 50732251745, 50814412484 and 50828989169) took 65.2–113.5
min end-to-end (140.0–185.8 runner-min), including 62.3–111.6 min web jobs and about 9.7 GiB/run
of transient shard archives. The rolling native gate cache restored in all four web jobs; that hit
was not a hit for the optimized WASM. On main 50828989169 the initial release compile phase took
48m48s and the package job took 111m34s. The remaining time includes tool setup, optimization
and packaging. These measurements are not a controlled warm/cold pair.

No compiled or optimized output cache was added. A native rolling cache hit does not make `-Oz`
cheap; do not re-use a package across changed sources. Splitting and keying the WASM/optimizer
pipeline requires a separate exact-input benchmark and invalidation proof before adoption. No
standalone browser interaction test is claimed by package generation. Compare exact-head hosted
results before treating the timing targets or new cold witness as achieved.

### Qualification boundaries

Contributors and coding agents: open product PRs as drafts and keep corrections in draft while
the implementation is changing. Use the informational job's step summary to identify what ran
and what was deferred; check formatting and run relevant local tests before pushing when
available. The draft selector reads the exact Git comparison without checking out the full
source; the informational job still checks the integration tree. Mark ready when the source and
local checks are settled, not to get feedback on an intermediate edit. A changed head or base
needs fresh current-integration qualification before merge; do not rerun a still-valid unchanged
qualification just for a new receipt.

`converted_to_draft` supersedes a PR run even when its source SHA is unchanged.
Historical checks remain accessible; neither a historical green check nor an
informational success is evidence that a current revision is open and ready.
Provider check updates are asynchronous. The workflow does not manage repository settings.
An informational timeout is reported
`TIMEOUT-DEFERRED` with target, category and elapsed time; it defers that
compile/test leg to ready qualification and is not a passing build claim.
A bounded run that executes zero tests is reported `DEFERRED`, never as
executed coverage. No new cross-run compiled WASM or optimized artifact cache is introduced.

The standalone Affinity workflow supersedes only another standalone run on the
same ref. Reusable cold/full calls have their own per-caller run namespace.

`ci-qualification.yml` is generated from the allowlisted `ci.yml` jobs with
read-only permissions and PR-only triggers. After changing those jobs, run
`python3 scripts/ci-generate-pr-workflow.py`; both verdict paths check for drift.
