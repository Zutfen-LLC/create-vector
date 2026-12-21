# Web-first CI policy

Adopted for the Zutfen forks under [Zutfen-LLC/create#57](https://github.com/Zutfen-LLC/create/issues/57).
Zutfen Create is a browser-hosted product today; standalone desktop apps are a possible future
product, not a current release target. These are **public** repositories, so public PR/main CI
runs on **standard GitHub-hosted runners only** — never Zutfen's private self-hosted fleet.

## Tiers

| Tier | Trigger | What runs |
|---|---|---|
| 1 — Web-first PR/main | Every PR and main push | Hosted Linux gate (`gate`, explicit `ubuntu-24.04`): fmt/clippy/layers and the other `cargo xtask ci checks` steps including the wasm32 check of the web set, doctests, dependency-aware test shards (`select-tests`), corpus samples. Conservative `web build and package` (`packaging/web/package.sh`: Trunk release build, relative-URL validation, zip + size report); `web-first aggregate` check over the applicable legs. `affinity-corpus.yml` on `crates/**`/`xtask/**` changes (document compatibility stays in the merge path). Governance: house-rules, packaging-lint, nightly-check's Ubuntu suites, SonarCloud PR analysis. |
| 2 — Extended | Nightly schedule (`ci.yml` 03:37 UTC cold build, all shards) or explicit `workflow_dispatch` of `ci.yml` | Full Linux shard selection; cold cache only on the schedule. Tier 3 workflows have separate dispatches. |
| 3 — Native desktop | Explicit on-demand only (`workflow_dispatch`) | `windows-tests.yml`, `windows-paths.yml`, `print.yml`, `windows-arm64.yml`, `freebsd.yml`, `nix.yml`, `nightly-macos.yml`, `nightly-check.yml`'s Windows suites, `release-rpm-smoke.yml`. No schedules, no push/PR paths. Dispatch with `gh workflow run <file>`. |

Path selection widens for unknown/shared/dependency paths or if the diff cannot be determined.
Only a successful selector with valid outputs can authorize a documentation-only web skip on a
PR. A selector failure is allowed only when the required widened coverage succeeds: Linux gate
and web package. Vector has no nightly exception for a skipped selector or web package.
The gate's shard selection only removes shards a change cannot reach. Missing results,
cancellation and unexpected skips are not a pass.

The `web-first aggregate` job uses `!cancelled()` as its only job condition. It evaluates
failed/skipped dependencies without implicit `success()` filtering; a cancelled workflow
cancels the check instead of letting an `always()` verdict continue.
GitHub can treat a conditionally skipped job as passing for merge protection; PR label changes
are therefore not CI triggers. Use explicit dispatch on the intended ref instead of `full-ci`:
`gh workflow run ci.yml --ref <branch>` for full CI, or dispatch the specific Tier 3 workflow.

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
