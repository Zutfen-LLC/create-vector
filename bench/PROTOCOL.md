# CREATE-060-P1 — Frozen matched benchmark protocol

Frozen: 2026-12-22T04:53:00Z (before any scored arm run; local feasibility work only).

Pre-scoring amendment 2026-12-22T05:27:00Z (before any hosted arm run): local
feasibility testing found that an intentionally faster dev profile with
opt-level 0 (workspace and dependencies, debug 0) fails wasm-bindgen 0.2.129
with "functions count exceeds limit of 1000000" (1,917,826 functions in an
839 MB main wasm). That variant is not a valid arm. Arm C is therefore the
repository's existing development profile (`trunk build` without --release):
`[profile.dev] opt-level = 1, debug = "line-tables-only"` and
`[profile.dev.package."*"] opt-level = 2, debug = false`. The local
feasibility build of that profile succeeded and passed the browser journey;
its cold compile was slow (about 18-21 minutes with 8 local cargo jobs,
including the worker and main cargo invocations) with a 380 MB main wasm and a
94,768,040-byte package. No Cargo.toml transform is applied in arm C.

Tracking: Zutfen-LLC/create#60 (amended, Phase 1), cross-reference Zutfen-LLC/create#58.
Experiment repository: Zutfen-LLC/create-vector.
This protocol describes a disposable benchmark on an isolated experimental branch.
It is not a production CI change and grants no release, merge, deployment or
signing authority.

## 1. Immutable inputs

| Input | Value |
|---|---|
| Vector source revision | `f53f88b5de869a8b51d350aee63f4837476bee1e` (create-vector PR #4 head, the previously qualified correction head; `main` was still pre-fix `de8c4cb9a323ac921ddc1652eea3e5ccaecb4706` at freeze) |
| Source tree | `cd079d10d5a5169ca4eb1785079d6a8a4bf84ba0` |
| Product source in jobs | Jobs check out the benchmark branch, copy `bench/` to `$RUNNER_TEMP/bench`, then `git checkout --detach f53f88b5...` and verify HEAD/tree and a clean tree. All build commands run against that exact product tree. |
| Cargo.lock | `a80ff02ec9bcbb4b4844c6f8612a845dcf3b14cbff2c3555eeb9afa632ec291e` |
| Rust toolchain | `rust-toolchain.toml` channel 1.100.0, target wasm32-unknown-unknown (`eb6c1d800ce70b11d6be8596a9fe7b15d555d4dc77afba4ae2c45bbfca8e1a9c`) |
| Cargo config | `.cargo/config.toml` `-C target-feature=+simd128` (`2970f44df8c25b1768679c272a593f1722a56af90fbbe6067af254207065ff55`) |
| Web entry | `apps/vectorcraft-web/index.html` (`4b5524cf2fdbd0ff4fc9b8dd8e59341ab4fe82b9392900d2fee3f270a3beea9e`), `Trunk.toml` (`5cbc051833acbcae7457d4af6a070ccb2d1943d63b2431396e5b53dc6770f2f2`) |
| Root manifest | `Cargo.toml` (`be868a2948d1bccfec6356cf7736fd7e67fc0d82bfdd328987a7019d075eb3f0`) |
| craft-fonts pin | storytold/craft-fonts `16bbfc3d451fad51971ca3f2a28c1e69e279b67c` (tree `fb44bca09b2968f71e94654e9024734c6a3cbe62`) |
| toolchain action | `storytold/craft-common-actions` `9014d705df242a74dcef8b0bc48eba5cb603a427` (main at freeze; production workflows track @main) |
| Other actions | actions/checkout `3d3c42e5aac5ba805825da76410c181273ba90b1`, harden-runner `1d88384fd173af6ecb012dfd0264a306b711241a`, dtolnay-rust-toolchain `8dd607977d06adf4ed49b190381e74c17a9dd25f`, upload-artifact `ea165f8d65b6e75b540449e92b4886f43607fa02` |
| Trunk | 0.21.14 (install-trunk action default; archive sha256 `f2b4680cd239693a646a2795e4633c625328d7b2a044fbe749fa3a2fe9e7036b`) |
| wasm-bindgen | 0.2.129 (from Cargo.lock; binary sha256 `fb59da714982a04273e9e4b09a85e523e5dd04de35b1a4a8b1641785ee7a71cf` on the local reference cache) |
| wasm-opt | Binaryen `version_133` (Trunk.toml `wasm_opt = "version_133"`; archive `binaryen-version_133-x86_64-linux.tar.gz` sha256 `2dc9c7813f5375db93d96ead4b78222fcc3e2677bbb832297af4797782a37489`; binary sha256 `8f25e9fd5db0fc5f210003aaa432922feb2e52d309e430def2f929e34da9466b`) |
| Runner | GitHub-hosted `ubuntu-24.04` standard image only (no paid/larger or self-hosted runners) |

## 2. Common setup (identical across every arm job)

1. harden-runner (audit), actions/checkout of the experimental branch (`fetch-depth: 0`), copy `bench/` to `$RUNNER_TEMP/bench`, detach to the pinned product source, verify HEAD/tree/clean tree.
2. actions/checkout storytold/craft-fonts at the pinned SHA into `.craft-fonts`.
3. rust-channel action + dtolnay-rust-toolchain with the checkout's toolchain/targets/components.
4. craft-common-actions rust-cache restore-only exactly as the production web job (`cache-version: v2`, `job: gate`, `save-if: false`, `cache-workspace-crates: true`, `align-environment: true`). Cache state (restored entry id, size, whether any `wasm32` target artifacts exist in the restored tree) is recorded. No cache writes.
5. install-trunk 0.21.14; production's 16 GiB swap setup step (kept identical in all arms; only A needs it).
6. Browser harness: isolated venv with playwright 1.66.0 + pillow; early preflight launches system Chrome headless (`--use-angle=swiftshader --enable-unsafe-swiftshader --no-sandbox --disable-dev-shm-usage`, 1440x900). Preflight failing aborts the job before any compile.
7. Dependency preparation: `cargo fetch --locked` timed separately (timed.py).
8. All timed commands run with `CARGO_INCREMENTAL=0`, `CARGO_BUILD_JOBS=2` (production parity), `CRAFT_FONTS_DIR=$GITHUB_WORKSPACE/.craft-fonts`, `CRAFT_FONTS_REQUIRED=1` where applicable.

## 3. Arms

### Arm A — existing production-equivalent optimized WASM build (control)
- Release compile/link (`trunk build --release` cargo phase) and wasm-bindgen staging are shared with arm B, whose inputs are identical except the `data-wasm-opt` level; provenance is the exact pre-optimization (post-wasm-bindgen) main and worker wasm digests recorded from B.
- Production wasm-opt is executed directly on that digest-verified intermediate with the exact Trunk 0.21.14 call: `wasm-opt --output=<out> -Oz <staging wasm>` for the main `vectorcraft-web-*_bg.wasm` and the `vectorcraft-plugin-worker_bg.wasm` (Trunk passes no `--converge` and no extra params in this repository: index.html has only `data-wasm-opt="z"` and no `data-wasm-opt-params`). Each invocation is timed separately with process-tree peak RSS.
- `index.html` has exactly its main-wasm preload SRI updated to sha384 over the optimized wasm (Trunk `final_digest()` behaviour), and the optimized files replace the pre-optimization files in `dist/web`; `packaging/web/package.sh --skip-build` then builds the zip identically to production after `trunk build --release`.
- Production qualification requirements are enforced on A: ZIP integrity, pinned fonts/notices (`scripts/ci-verify-web-fonts.py`), source notices bytes, package integrity, and the 100 MiB distribution ZIP limit.
- A end-to-end wall time is reported as a reconstructed estimate from measured shared pre-opt stages plus measured optimizer/package/verify/browser stages, explicitly distinguished from measured end-to-end latency. The exact-source production run 50942130979 (2026-12-22, f53f88b5, ubuntu-24.04) is reported as historical measured production context.

### Arm B — release compile/link + packaging, omit only wasm-opt
- Same setup, release compile/link, wasm-bindgen, post-build fonts hook and packaging as A. The only input transform is `data-wasm-opt="z"` → `data-wasm-opt="0"` on both Trunk rust links in `apps/vectorcraft-web/index.html` (Trunk's `WasmOptLevel::Off`; applied in the job workspace, hashes recorded). Build command: `trunk build --release`.
- Full job measured end-to-end. Package size/limit differences are recorded honestly; B is not a production/distributable package, and the 100 MiB limit is not enforced on B/C. A failing experimental size limit is not a qualification failure for B/C's non-distributable CI roles.

### Arm C — development WASM build
- Trunk dev mode (`trunk build`, no `--release`; Trunk skips wasm-opt when not release) with the repository's existing development profile unchanged (`[profile.dev] opt-level = 1, debug = "line-tables-only"`; `[profile.dev.package."*"] opt-level = 2, debug = false`). No Cargo.toml transform. This is the canonical "development WASM build" arm; the local opt-level-0 faster variant was rejected before scoring because wasm-bindgen 0.2.129 cannot parse its >1,000,000-function module.
- Actual wasm32 compile/link, wasm-bindgen, fonts hook, packaging, verification, packaged Chrome subpath smoke and browser regression all run.
- Changed-product sensitivity job: same arm C configuration on a fresh runner plus a benchmark-only product input: default `CharStyle` size 12.0 → 13.0 in `crates/doc/src/text/char_style.rs` (workspace-only patch, hash/diff recorded). The browser regression asserts the native saved text run reports 13.0 pt (and the baseline jobs assert 12.0 pt), proving the changed editing path compiled and ran.

## 4. Stage and resource measurement

- Queue-inclusive timestamps come from GitHub Actions run/job metadata (run created_at → job started_at → completed_at); per-step durations come from the jobs API.
- Each measured command runs under `bench/timed.py`, which prefixes every output line with UTC millisecond timestamps and samples the process-tree RSS/swap every 0.5 s (records wall, exit code, sum of VmRSS, peak single-process RSS, swap, start/end ISO/epoch).
- Trunk stages are extracted by `bench/probe_trunk_log.py` from the timestamped `--log trunk=debug` output: cargo compile/link (first `building` → last `fetching cargo artifacts`), wasm-bindgen/staging (first `calling wasm-bindgen` → first `calling wasm-opt` or last `rust build complete`), wasm-opt (when present), post-build fonts hook (`spawning hook` → `finished hook cargo`), and apply distribution.
- Separate timed records: cargo fetch, trunk build, packaging, verification (`ci-verify-web-fonts.py` + `verify_package.py`), existing CI smoke, browser regression, wasm-opt fetch/tool prep, each wasm-opt invocation.
- Sizes/digests: ZIP bytes+sha256; raw and gzip-9 sizes and sha256 of both wasm files; JS/index sha256; dist file count/total; package verify JSON; pre/post site manifests; pre-optimization intermediate digests; A/B site diff (`changed_site_files` should be exactly the two wasm files and index.html).
- Runner-minutes: measured job wall seconds and GitHub Actions billable rounded minutes per job; shared A/B job minutes are split by measured phase attribution and also reported as the combined job total.

## 5. Browser, package and changed-product checks (every viable arm)

1. Existing `scripts/ci-smoke-web-package.py <zip> vectorcraft .craft-fonts` unmodified: packaged ZIP unpack/path safety, source notices byte checks, loopback subpath startup at `/ci/qualification/editor/?webgl`, WebGL2 software startup marker, all resources under subpath, packaged wasm fetched.
2. Existing `scripts/ci-verify-web-fonts.py <zip> .craft-fonts crates/text/web-fonts.txt`: 8 content-addressed pinned faces and OFL notices.
3. `bench/verify_package.py`: unzip integrity, duplicate/safe members, single package root, source notices and licenses bytes, wasm raw/gzip9 sizes and digests; A additionally enforces 100 MiB.
4. `bench/browser_regression.py` (Playwright + system headless Chrome, SwiftShader, exact 1440x900 viewport, packaged ZIP under the same subpath): startup, new Letter document, rectangle, CMYK #ff0000 fill, overlapping ellipse, editable point text `CREATE-060`, select+move, undo/redo, native save download with independent JSON checks (format v5, artboard 612x792, child order path/path/text, two cmyk red fills, text run font/size, rectangle/ellipse geometry), SVG export with independent XML checks (viewBox, paint order, #f2282c, text), screenshot exact #f2282c pixel count (>20,000), no external requests, no page errors.
5. Changed-product sensitivity job additionally asserts native text run size 13.0 for the patched build.

## 6. Decision method

- A must pass all production-equivalent requirements (including 100 MiB ZIP and all browser/package checks).
- B and C correctness-feedback verdicts require representative package/browser checks to pass on their own packages; size over 100 MiB is recorded and disqualifies them from distribution, not from a non-distributable CI candidate role.
- Performance targets (queue-inclusive): draft 2–5 min, routine PR 10–15 min. Targets are reported as met/unmet with measured numbers and remaining bottlenecks; tests are never weakened to meet a target.
- Unmeasured cases are reported as unmeasured, never extrapolated as fact.

## 7. Boundary

No production workflow, PR #4 branch, main branch, ruleset/protection, release, publishing, signing, deployment, or unrelated product change. The experimental workflow only triggers on push to `experiment/create-060-p1-bench` (and manual dispatch). Stop at maintainer review; do not merge or close #60.
