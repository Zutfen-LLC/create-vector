# Web-first CI policy

Adopted for the Zutfen forks under [Zutfen-LLC/create#57](https://github.com/Zutfen-LLC/create/issues/57).
Zutfen Create is a browser-hosted product today; standalone desktop apps are a possible future
product, not a current release target. These are **public** repositories, so public PR/main CI
runs on **standard GitHub-hosted runners only** — never Zutfen's private self-hosted fleet.

## Tiers

| Tier | Trigger | What runs |
|---|---|---|
| 1 — Web-first PR/main | Every PR and main push | Hosted Linux gate (`gate`, explicit `ubuntu-24.04`): fmt/clippy/layers and the other `cargo xtask ci checks` steps including the wasm32 check of the web set, doctests, dependency-aware test shards (`select-tests`), corpus samples. Path-aware `web build and package` (`packaging/web/package.sh`: Trunk release build, relative-URL validation, zip + size report) when web-relevant files change. `affinity-corpus.yml` on `crates/**`/`xtask/**` changes (document compatibility stays in the merge path). Governance: house-rules, packaging-lint, nightly-check's Ubuntu suites, SonarCloud PR analysis. |
| 2 — Extended | Nightly schedule (`ci.yml` 03:37 UTC cold build, all shards) or explicit `workflow_dispatch` | Full Linux suite from a cold cache; manual reruns of any Tier 3 workflow. |
| 3 — Native desktop | Explicit on-demand only (`workflow_dispatch`) | `windows-tests.yml`, `windows-paths.yml`, `print.yml`, `windows-arm64.yml`, `freebsd.yml`, `nix.yml`, `nightly-macos.yml`, `nightly-check.yml`'s Windows suites, `release-rpm-smoke.yml`. No schedules, no push/PR paths. Dispatch with `gh workflow run <file>`. |

Path selection fails safe: the gate's shard selection only *removes* shards a change cannot
reach (logged as `select legs`), and the web job runs whenever selection does not positively
return `false` — a failed `select platforms` still builds the web package.

## Suspended distribution

No automatic native release, nightly publication, signing, notarization or upstream service
notification runs on this fork:

- `release.yml`: nightly dry-run schedule and push-to-`release` signed builds removed.
  Preserved manual paths: `workflow_dispatch` and the published-release Flatpak step; either
  needs separate maintainer authorization for a future desktop release. See `docs/releasing.md`.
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
non-bypassable in GitHub settings. Recommended required checks for a maintainer ruleset
(names as reported by hosted runs): `lint (ubuntu-24.04)`, `build (ubuntu-24.04)`,
`gate (ubuntu-24.04)`, the `test shard … (ubuntu-24.04)` legs that selection schedules, and
`web build and package` where scheduled. This policy does not change branch protection.

## Known limitations

- Windows-only behaviour (file-path semantics, desktop printing, installers, signing suites)
  is qualified only on Tier 3 dispatch; shared logic remains covered by the Linux gate.
- The web package job builds without `CRAFT_FONTS_DIR` (the web-fonts hook no-ops) and with
  wasm-opt level 0 instead of `-Oz` (the `-Oz` pass killed the standard hosted runner twice on
  2026-12-20, ~60 s in each time); release builds keep fonts and `-Oz`. Packaging, URLs and
  (unoptimized) size are still verified on every relevant change.
- The Affinity corpus workflow pins its own toolchain and runs the shared gate; it stays
  path-triggered in Tier 1 so import/export regressions surface before merge, not nightly.
