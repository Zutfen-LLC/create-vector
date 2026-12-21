# Web-first CI policy

Adopted for the Zutfen forks under [Zutfen-LLC/create#57](https://github.com/Zutfen-LLC/create/issues/57).
Zutfen Create is a browser-hosted product today; standalone desktop apps are a possible future
product, not a current release target. These are **public** repositories, so public PR/main CI
runs on **standard GitHub-hosted runners only** — never Zutfen's private self-hosted fleet.

## CI lanes

| Lane | Trigger | Scope and check |
|---|---|---|
| Draft fast feedback (2–5 min objective) | Draft opened, synchronized, reopened or converted back to draft; `ci.yml` dispatch with `fast_feedback=true` | PR-wide Git scope, focused selector/aggregate/workflow tests, and Rust fmt unless the change is audited prose or CI logic only. `fast feedback (informational)` is not merge qualification. The required-name PR verdict deliberately fails on a draft instead of ending `skipped`. Other governance workflows retain their existing triggers. |
| Merge qualification (10–15 min objective) | Ready opened, synchronized, reopened or marked ready, including transitions without changing the head; `main` pushes | Native gate and applicable optimized web package. `web-first aggregate` requires the tested PR merge ref to have the event's exact head/base, and validates both against the live open, ready PR before crediting the prerequisite jobs. |
| Extended / release qualification | Schedule, or dispatch `ci.yml` on an explicitly approved exact candidate ref with `cold_full=true` | Full Linux gate, cold native and WASM compilation (no target-cache restore), optimized font-equipped package, size/integrity. Dispatch without `cold_full` runs full coverage but permits the normal build cache; it is not a cold release witness. Both use `extended CI aggregate`, never the PR check name. No publishing. |
| Desktop (on demand, unchanged) | Explicit on-demand only (`workflow_dispatch`) | `windows-tests.yml`, `windows-paths.yml`, `print.yml`, `windows-arm64.yml`, `freebsd.yml`, `nix.yml`, `nightly-macos.yml`, `nightly-check.yml`'s Windows suites, `release-rpm-smoke.yml`. No schedules, no push/PR paths. Dispatch with `gh workflow run <file>`. |

A ready PR and a main push still use the inherited native archive/build, lint and test jobs.
An exact allowlist of human prose and selector/verdict test logic may omit **only** the optimized
web build on a PR. Both endpoints of renames, deletions, and unusual filenames are classified using
NUL-delimited Git name/status records with rename detection disabled. Both the PR-wide merge-base
comparison and the tested integration diff must support the reduction. Changes to workflow YAML,
runner/toolchain/cache inputs, build-read docs, dependencies and unmodeled paths widen coverage.
Localized Rust edits retain the existing dependency-aware native path. An unverifiable, malformed
or empty comparison cannot qualify a merge. Main, schedules and full dispatches do not narrow.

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

## Required checks (maintainer action)

Neither fork currently has branch protection or rulesets on `main`, so no check is yet
non-bypassable in GitHub settings. Recommended required check for a maintainer ruleset:
`web-first aggregate` (stable name; it internally requires the gate and, when selected, the
web leg). Underlying leg names as reported by hosted runs: `gate / gate (ubuntu-24.04)`,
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
