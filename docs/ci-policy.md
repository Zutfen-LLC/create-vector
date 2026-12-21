# Web-first CI policy

Adopted for the Zutfen forks under [Zutfen-LLC/create#57](https://github.com/Zutfen-LLC/create/issues/57).
Zutfen Create is a browser-hosted product today; standalone desktop apps are a possible future
product, not a current release target. These are **public** repositories, so public PR/main CI
runs on **standard GitHub-hosted runners only** — never Zutfen's private self-hosted fleet.

## Tiers

| Tier | Trigger | What runs |
|---|---|---|
| 1 — Web-first PR/main | Every PR and main push | Hosted Linux gate (`gate`, explicit `ubuntu-24.04`): fmt/clippy/layers and the other `cargo xtask ci checks` steps including the wasm32 check of the web set, doctests, dependency-aware test shards (`select-tests`), corpus samples. Conservative `web build and package` (`packaging/web/package.sh`: Trunk release build, relative-URL validation, zip + size report); `web-first aggregate` check over the applicable legs. `affinity-corpus.yml` on `crates/**`/`xtask/**` changes (document compatibility stays in the merge path). Governance: house-rules, packaging-lint, nightly-check's Ubuntu suites, SonarCloud PR analysis. |
| 2 — Extended | Nightly schedule (`ci.yml` 03:37 UTC cold build, all shards) or explicit `workflow_dispatch` | Full Linux suite from a cold cache; manual reruns of any Tier 3 workflow. |
| 3 — Native desktop | Explicit on-demand only (`workflow_dispatch`) | `windows-tests.yml`, `windows-paths.yml`, `print.yml`, `windows-arm64.yml`, `freebsd.yml`, `nix.yml`, `nightly-macos.yml`, `nightly-check.yml`'s Windows suites, `release-rpm-smoke.yml`. No schedules, no push/PR paths. Dispatch with `gh workflow run <file>`. |

Path selection fails safe, conservatively: the gate's shard selection only *removes* shards a
change cannot reach (logged as `select legs`), and web selection defaults to running —
unknown paths, dependency/lockfile changes, a failed or empty diff all build the web package;
`web=false` only when every changed file is documentation (root `.md`, `docs/`, `book/`). A
failed `select platforms` job also widens (the web leg runs on a platforms failure). The
`web-first aggregate` job passes only when the gate and (when selected) the web leg succeeded
— missing, failed, cancelled or unexpectedly skipped required legs fail it
(`scripts/ci-web-first-aggregate.py`, unit-tested in the lint leg). Unrelated label events
run none of it (separate concurrency group; conditions require `full-ci` or a non-label event).

## Suspended distribution

No automatic native release, nightly publication, signing, notarization or upstream service
notification runs on this fork:

- `release.yml`: dispatch-only. No schedule, no push-to-`release` signed builds, and no
  release-event trigger — publishing a GitHub release here cannot start the Flatpak OCI
  publishing step (also dispatch-only via its input). Needs separate maintainer authorization
  for a future desktop release. See `docs/releasing.md`.
- `nightly.yml`: schedule removed; the job is also repository-guarded to
  `storytold/vectorcraft`. `nightly-dispatch.yml` / `nightly-sign.yml` are likewise guarded
  and skipped here. Preserved for a future authorized desktop release.
- `sonarcloud.yml`: the nightly-admission `workflow_run` chain and its `nightly-commit` job
  are removed (no automated nightly exists to admit); PR/manual analysis remains.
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
