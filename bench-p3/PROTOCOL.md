# CREATE-060-P3 — Frozen protocol: independent WASM cache qualification

Frozen before any scored hosted run (local feasibility only until freeze).

Pre-scoring amendment 2026-12-22 (before any cache save or scored
result; run 51177263061 cancelled unscored): local inventory with the
pinned toolchain showed (1) cargo 1.100.0 uses
`target/wasm32-unknown-unknown/release/build/<crate>/<hash>/{fingerprint,out}`
— there is no `release/deps` or `release/.fingerprint` — so fingerprint
evidence hashes `build/*/fingerprint/` files; (2) the release target's
measured zstd-19 compressed size is 775,135,474 B on 4,220,825,992 B raw
(ratio 0.18, not the assumed 0.5), so the quota guard now measures the
actual compressed size of release+registry in J1 and saves only when it
fits the remaining quota with margin. The cancelled run (J1 partial,
~35 min) is excluded from scoring and reported as aborted. Budget and
verdict rules unchanged.
Tracking: Zutfen-LLC/create#60 (Phase 3), cross-reference #58.
Primary repo: Zutfen-LLC/create-vector. Photo deferred until Vector review.
This is disposable experiment evidence. It grants no merge, release,
deployment, signing, or production-CI authority.

## 1. Immutable inputs

| Input | Value |
|---|---|
| Pinned source | `Zutfen-LLC/create-vector@47ef99921e77a347db23d02db585f0068ea2e68d` (live main at preflight; tree identical to qualified `f53f88b5...` head) |
| Prerequisites verified live | Vector push 50983613885 success; Photo push 50956127486 success |
| Cargo.lock sha256 | recorded in job evidence (must equal J1/J2/J3) |
| Toolchain | rustc/cargo 1.100.0, target wasm32-unknown-unknown, `.cargo/config.toml` `-C target-feature=+simd128` |
| Profiles | `[profile.release] lto="thin", codegen-units=16`; dev profile untouched |
| Trunk | 0.21.14 (production install-trunk default) |
| wasm-bindgen | 0.2.129 (Cargo.lock; CLI fetched by Trunk, sha256 recorded) |
| wasm-opt | Binaryen `version_133` (`wasm_opt = "version_133"`), args exactly `-Oz` |
| craft-fonts | `16bbfc3d451fad51971ca3f2a28c1e69e279b67c` |
| Runner | GitHub-hosted `ubuntu-24.04` standard only; `CARGO_BUILD_JOBS=2`, `CARGO_INCREMENTAL=0` (Phase 1 parity) |

Phase 1 accepted baseline (create#60 comment 7941052304): cold release
cargo 45m12s, bindgen/staging 32m22s, wasm-opt -Oz 14m05s, native gate
~24m45s; arms B/C NO-GO. Phase 1 is not repeated to reconfirm verdicts.
Local Phase 1 evidence dir named in the brief is absent on this host;
accepted issue evidence + experiment branch `23c0920...` are the record.

## 2. Cache namespaces under test (all experimental, run-scoped)

Three independent namespaces, keys computed by `bench-p3/cache_manifest.py`
(content-derived; missing inputs fail closed). A restored entry counts as
a HIT only after every file sha256 matches its manifest
(`HIT-VERIFIED`); anything else is REJECT/MISS and the stage recomputes.

1. **deps** — `target/wasm32-unknown-unknown/release` + cargo registry.
   Key inputs: rustc -vV sha, Cargo.lock sha, `.cargo/config.toml` sha,
   root `Cargo.toml` sha, target, profile name.
   Distinguishes: registry-dependency reuse vs workspace-crate reuse vs
   complete linked-module reuse (cargo Fresh check in J2).
2. **staging** — post-wasm-bindgen `dist/web` (both wasm, JS glue, index,
   fonts hook output, worker assets) before wasm-opt.
   Key inputs: pre-opt main+worker wasm sha256, wasm-bindgen version,
   Trunk version, `index.html` sha, `Trunk.toml` sha.
3. **opt** — wasm-opt outputs for both wasm.
   Key inputs: pre-opt main+worker wasm sha256, Binaryen version,
   exact args (`-Oz`), wasm-opt binary sha256.

Trust boundaries: saves only from J1 of this experiment run on this
experimental branch; restores only in J2/J3 of the same run. Production
caches are never saved to, restored for writing, or deleted. Cold/full
bypass: schedule/dispatch production lanes are untouched; experiment
keys embed inputs so a changed lockfile/toolchain/features/profile can
never exact-hit. Untrusted-PR promotion is tested by tampered-manifest
and wrong-digest controls (below), never by trusting entry name alone.
All experimental entries are deleted after evidence capture.

Quota guard (preflight fact): repo cache usage 7,626,452,520 B of the
10 GB quota in 9 entries (native gate-crates rolling 3.68 GB compressed).
J1 records raw + compressed sizes before saving; if the deps entry
would exceed remaining quota, J1 saves staging+opt only and deps reuse
is scored INCONCLUSIVE-by-quota with the size evidence (no eviction of
production entries is forced). Local inventory (below) sizes this first.

## 3. Hosted jobs (one workflow run; bounded budget)

Budget ceiling: J1 ≤170m timeout, J2 ≤35m, J3 ≤130m; total ≈ ≤215
runner-minutes. No second scored run without a protocol amendment
recorded before it. Early stop: a job whose restored-manifest verify
rejects proceeds by recomputation (cost noted), never by trusting bytes.

- **J1 cold-populate:** production setup parity (Phase 1 §2, minus native
  cache restore — wasm32 must be cold); `cargo fetch --locked` timed;
  `trunk build --release` with only `data-wasm-opt="z"→"0"` (arm-B
  staging, Phase 1 method) timed with stage probe; inventory target
  sizes; external production `wasm-opt -Oz` on both wasms timed;
  index SRI updated to optimized sha384 (Phase 1 arm-A method);
  manifests written; three caches saved; small evidence artifact only.
- **J2 warm same-source:** restore deps+staging+opt (each restore timed
  separately); verify all manifests; negative controls (§4) on copies;
  `cargo build` freshness proof (timed; Fresh = complete reuse,
  recompiles listed); package `--skip-build`, 100 MiB gate, fonts/
  notices verify, packaged Chrome subpath smoke, browser regression
  (Phase 1 `browser_regression.py`, unmodified logic).
- **J3 warm changed-product:** restore deps only; apply Phase 1
  sensitivity patch (`CharStyle` 12.0→13.0, patched file mtime = now);
  `trunk build --release` (opt 0) timed — compile must reuse registry
  deps and rebuild only dependents; staging/opt exact-key restore
  attempted with the *new* pre-opt digests must MISS (cache-hit=false);
  package/smoke/browser regression asserting 13.0 pt. Changed-product
  wasm-opt time is reconstructed from J1 (labelled, never measured).

Scored timings come only from these hosted jobs. Local runs are
feasibility/inventory only and are labelled as such.

## 4. Negative controls (fail-closed; cheap ones run locally first)

1. Corrupt one byte in a copy of a restored opt wasm → verify REJECT.
2. Tamper one manifest digest → REJECT.
3. Truncated/missing file in restored tree → REJECT.
4. Changed product input (J3) → staging+opt keys miss by digest.
5. Wrong tool/options: opt key computed with `-O2` or different
   Binaryen version must not equal the `-Oz`/`version_133` key.
6. Wrong source/config: deps key changes when lockfile, config, root
   manifest, rustc -vV, target, or profile input changes (local unit
   checks over `cache_manifest.py`) and J3/J1 digests must differ.

## 5. Native gate analysis (no rerun; run 50983613885 step timings)

Decompose build/lint/shard/setup/archive upload+download/cache save
from the verified main-push run; quantify critical path vs parallel
legs, shard imbalance, and transport share. Opportunities are reported
as analysis only; no mandatory test, coverage, or routing change.

## 6. Verdict rules

Independent GO / NO-GO / INCONCLUSIVE per mechanism (deps reuse,
staging reuse, opt reuse, combined warm path, native opportunities).
GO requires: verified hit(s), measured stage savings exceeding restore
+ verify overhead on the standard runner, invalidation controls
passing, and no production-cache harm. Unchanged-source hits alone do
not establish changed-product performance; changed-product claims need
J3 measurements. Targets (draft 2–5m, routine PR 10–15m queue-inclusive)
are reported met/unmet from measured numbers only.

## 7. Boundaries

No production workflow migration, Phase 2 work, protection/ruleset
changes, merges, releases, signing, publishing, deployment, paid/larger
or self-hosted runners, or Photo implementation. Vector PR #5 stays
closed/unmerged and untouched. Stop at maintainer review; leave #60 open.
