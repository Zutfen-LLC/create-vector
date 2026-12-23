#!/usr/bin/env python3
import os
import runpy
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

helpers = runpy.run_path(str(Path(__file__).with_name('ci-fast-feedback.py')))
plan = helpers['plan']
run_bounded = helpers['run_bounded']
run_rust = helpers['run_rust']
discover_packages = helpers['discover_packages']
DiscoveryError = helpers['DiscoveryError']
REPO = Path(__file__).resolve().parents[1]


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def synthetic_workspace(root):
    """A tiny workspace: crates/small (lib tests), crates/big -> engine-ish
    chain via workspace deps, apps/webby (Trunk), apps/worker (wasm32 deps)."""
    write(root / 'Cargo.toml', '''\
[workspace]
resolver = "2"
members = ["crates/*", "apps/*"]
[workspace.dependencies]
small = { path = "crates/small" }
''')
    for crate, name in (('small', 'small'), ('mid', 'mid'), ('big', 'big')):
        write(root / 'crates' / crate / 'Cargo.toml',
              f'[package]\nname = "{name}"\nversion = "0.1.0"\nedition = "2021"\n')
        write(root / 'crates' / crate / 'src' / 'lib.rs',
              '#[test]\nfn it_works() {}\n')
    write(root / 'crates' / 'mid' / 'Cargo.toml', '''\
[package]
name = "mid"
version = "0.1.0"
edition = "2021"
[dependencies]
small = { workspace = true }
''')
    write(root / 'crates' / 'big' / 'Cargo.toml', '''\
[package]
name = "big"
version = "0.1.0"
edition = "2021"
[dependencies]
mid = { path = "../mid" }
''')
    write(root / 'apps' / 'webby' / 'Cargo.toml', '''\
[package]
name = "webby"
version = "0.1.0"
edition = "2021"
[dependencies]
big = { path = "../../crates/big" }
''')
    write(root / 'apps' / 'webby' / 'src' / 'main.rs', 'fn main() {}\n')
    write(root / 'apps' / 'webby' / 'index.html', '<html></html>\n')
    write(root / 'apps' / 'webby' / 'Trunk.toml', '[build]\npublic_url = "./"\n')
    write(root / 'apps' / 'worker' / 'Cargo.toml', '''\
[package]
name = "worker"
version = "0.1.0"
edition = "2021"
[[bin]]
name = "worker"
path = "src/main.rs"
[target.'cfg(target_arch = "wasm32")'.dependencies]
small = { workspace = true }
''')
    write(root / 'apps' / 'worker' / 'src' / 'main.rs', 'fn main() {}\n')
    return root


class RealTreePlan(unittest.TestCase):
    def test_ci_changes_lint_without_claiming_a_product_build(self):
        self.assertEqual(plan({(b'M', b'.github/workflows/ci.yml')}, 'full')[:4],
                         (True, False, '', False))

    def test_manifest_derived_native_packages(self):
        # Newly mapped valid Vector crates (previously unmapped).
        for crate, package in (('apischema', 'vectorcraft-apischema'),
                               ('color', 'vectorcraft-color'),
                               ('doc', 'vectorcraft-doc'),
                               ('scriptcheck', 'vectorcraft-scriptcheck')):
            src = f'crates/{crate}/src/lib.rs'.encode()
            result = plan({(b'M', src)}, 'native')
            self.assertEqual(result.package, package, crate)
            self.assertFalse(result.wasm)
            self.assertEqual(result.category, 'cargo test --lib')
        self.assertEqual(plan({(b'M', b'crates/apischema/src/lib.rs'),
                               (b'M', b'Cargo.lock')}, 'full').package, '')

    def test_stale_photo_mappings_removed(self):
        result = plan({(b'M', b'crates/geom/src/lib.rs')}, 'native')
        self.assertEqual(result.package, '')
        self.assertIn('no workspace package', result.reason)
        for app in ('photocraft-web', 'photocraft-web-boot'):
            result = plan({(b'M', f'apps/{app}/src/main.rs'.encode())}, 'web')
            self.assertEqual(result.package, '', app)
            self.assertEqual(result.target, '', app)
        source = (REPO / 'scripts/ci-fast-feedback.py').read_text()
        self.assertNotIn('photocraft', source)
        self.assertNotIn("'geom'", source)

    def test_shared_engine_and_dependency_graphs_deferred_up_front(self):
        engine = plan({(b'M', b'crates/engine/src/lib.rs')}, 'native')
        self.assertEqual(engine.package, '')
        self.assertEqual(engine.target, 'vectorcraft-engine')
        self.assertGreater(engine.closure, 6)
        self.assertIn('shared-engine', engine.reason)
        # format's own dev-dependencies pull in the shared graph: a
        # cargo test --lib would compile it, so it defers too.
        fmt = plan({(b'M', b'crates/format/src/lib.rs')}, 'native')
        self.assertEqual(fmt.package, '')
        self.assertIn('closure', fmt.reason)

    def test_zero_lib_test_crate_deferred_not_run(self):
        result = plan({(b'M', b'crates/affinity/src/lib.rs')}, 'native')
        self.assertEqual(result.package, '')
        self.assertIn('zero-test', result.reason)

    def test_uncertain_native_shapes_deferred(self):
        src = b'crates/color/src/lib.rs'
        cases = [
            {(b'D', src)},                                            # deletion
            {(b'A', src)},                                            # addition
            {(b'M', src), (b'M', b'crates/doc/src/lib.rs')},           # mixed crates
            {(b'M', b'crates/color/build.rs')},                        # build script
            {(b'M', b'crates/color/Cargo.toml')},                      # manifest
            {(b'M', b'crates/color/tests/it.rs')},                     # integration only
            {(b'M', b'crates/plugins/example-panel/src/lib.rs')},      # nested non-member
        ]
        for changes in cases:
            result = plan(changes, 'native')
            self.assertEqual(result.package, '', changes)
            self.assertTrue(result.reason, changes)
        integration_only = plan({(b'M', b'crates/color/tests/it.rs')}, 'native')
        self.assertIn('integration-test-only', integration_only.reason)

    def test_web_targets_derived_from_manifests(self):
        web = b'apps/vectorcraft-web/src/api.rs'
        result = plan({(b'M', web)}, 'web')
        self.assertTrue(result.web_files)
        # Shared-engine closure: static checks run, wasm32 check deferred.
        self.assertEqual(result.package, '')
        self.assertEqual(result.target, 'vectorcraft-web')
        self.assertIn('shared-engine', result.reason)
        worker = plan({(b'M', b'apps/vectorcraft-plugin-worker/src/main.rs')}, 'web')
        self.assertEqual(worker.package, 'vectorcraft-plugin-worker')
        self.assertTrue(worker.wasm)
        for changes in ({(b'D', web)}, {(b'M', web), (b'M', b'Cargo.toml')},
                        {(b'M', b'apps/vectorcraft-web/index.html')},
                        {(b'M', web), (b'M', b'apps/vectorcraft-plugin-worker/src/main.rs')}):
            result = plan(changes, 'web')
            self.assertEqual(result.package, '', changes)
            self.assertFalse(result.wasm, changes)
        packaging = plan({(b'M', b'packaging/web/package.sh')}, 'web')
        self.assertTrue(packaging.web_files)
        self.assertEqual(packaging.package, '')

    def test_desktop_app_is_not_a_web_target(self):
        result = plan({(b'M', b'apps/vectorcraft/src/main.rs')}, 'full')
        self.assertFalse(result.web_files)
        self.assertEqual(result.package, '')

    def test_ready_scopes_never_select_a_draft_target(self):
        src = {(b'M', b'crates/apischema/src/lib.rs')}
        for scope in ('full', 'docs', 'ci-logic', 'unknown'):
            self.assertEqual(plan(src, scope).package, '', scope)

    def test_manual_dispatch_is_not_a_product_build(self):
        result = plan(set(), 'full')
        self.assertEqual(result[:4], (True, False, '', False))


class Discovery(unittest.TestCase):
    def test_synthetic_workspace_discovery_and_eligibility(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = synthetic_workspace(Path(tmp))
            disc = discover_packages(root)
            self.assertEqual(disc['by_dir'][b'crates/small'], 'small')
            self.assertEqual(disc['by_dir'][b'apps/webby'], 'webby')
            self.assertEqual(disc['trunk_apps'], {b'apps/webby': 'webby'})
            self.assertEqual(disc['web_apps'][b'apps/worker'], 'worker')
            small = plan({(b'M', b'crates/small/src/lib.rs')}, 'native', root=root)
            self.assertEqual(small.package, 'small')
            self.assertEqual(small.closure, 1)
            big = plan({(b'M', b'crates/big/src/lib.rs')}, 'native', root=root)
            self.assertEqual(big.package, 'big')
            self.assertEqual(big.closure, 3)  # big -> mid (direct) -> small (workspace)
            webby = plan({(b'M', b'apps/webby/src/main.rs')}, 'web', root=root)
            self.assertEqual(webby.package, 'webby')  # closure 4 incl. itself
            self.assertEqual(webby.closure, 4)  # webby -> big -> mid -> small

    def test_newly_added_crate_is_discovered(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = synthetic_workspace(Path(tmp))
            write(root / 'crates' / 'fresh' / 'Cargo.toml',
                  '[package]\nname = "fresh-pkg"\nversion = "0.1.0"\nedition = "2021"\n')
            write(root / 'crates' / 'fresh' / 'src' / 'lib.rs', '#[test]\nfn t() {}\n')
            result = plan({(b'M', b'crates/fresh/src/lib.rs')}, 'native', root=root)
            self.assertEqual(result.package, 'fresh-pkg')

    def test_duplicate_package_names_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = synthetic_workspace(Path(tmp))
            write(root / 'crates' / 'dupe' / 'Cargo.toml',
                  '[package]\nname = "small"\nversion = "0.1.0"\nedition = "2021"\n')
            write(root / 'crates' / 'dupe' / 'src' / 'lib.rs', '')
            with self.assertRaises(DiscoveryError):
                discover_packages(root)
            result = plan({(b'M', b'crates/small/src/lib.rs')}, 'native', root=root)
            self.assertEqual(result.package, '')
            self.assertIn('discovery failed', result.reason)

    def test_malformed_and_incomplete_manifests_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = synthetic_workspace(Path(tmp))
            write(root / 'crates' / 'mid' / 'Cargo.toml', 'this is [not toml')
            with self.assertRaises(DiscoveryError):
                discover_packages(root)
        with tempfile.TemporaryDirectory() as tmp:
            root = synthetic_workspace(Path(tmp))
            write(root / 'crates' / 'mid' / 'Cargo.toml',
                  '[package]\nversion = "0.1.0"\n')
            with self.assertRaises(DiscoveryError):
                discover_packages(root)
        with tempfile.TemporaryDirectory() as tmp:
            root = synthetic_workspace(Path(tmp))
            (root / 'crates' / 'mid' / 'Cargo.toml').unlink()
            with self.assertRaises(DiscoveryError):
                discover_packages(root)

    def test_type_malformed_manifest_defers_at_plan_level(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = synthetic_workspace(Path(tmp))
            write(root / 'crates' / 'mid' / 'Cargo.toml', 'package = "oops"\n')
            with self.assertRaises(DiscoveryError):
                discover_packages(root)
            result = plan({(b'M', b'crates/small/src/lib.rs')}, 'native', root=root)
            self.assertEqual(result.package, '')
            self.assertIn('discovery failed', result.reason)

    def test_path_dependency_escaping_members_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = synthetic_workspace(Path(tmp))
            write(Path(tmp) / 'outside' / 'Cargo.toml',
                  '[package]\nname = "outside"\nversion = "0.1.0"\n')
            write(root / 'crates' / 'small' / 'Cargo.toml', '''\
[package]
name = "small"
version = "0.1.0"
edition = "2021"
[dependencies]
outside = { path = "../../../outside" }
''')
            with self.assertRaises(DiscoveryError):
                discover_packages(root)


class StaticWebConfiguration(unittest.TestCase):
    def test_static_checks_run_when_discovery_fails_type_malformed(self):
        web_configuration = helpers['web_configuration']
        with tempfile.TemporaryDirectory() as tmp:
            root = synthetic_workspace(Path(tmp))
            write(root / 'packaging' / 'web' / 'package.sh', '#!/bin/bash\ntrue\n')
            write(root / 'packaging' / 'env.sh', '#!/bin/bash\ntrue\n')
            # Discovery fails on a type-malformed workspace (exclude=123),
            # but the static Trunk/entry checks must still run and report.
            manifest = (root / 'Cargo.toml').read_text().replace(
                'members = ["crates/*", "apps/*"]',
                'members = ["crates/*", "apps/*"]\nexclude = 123')
            write(root / 'Cargo.toml', manifest)
            with self.assertRaises((TypeError, DiscoveryError)):
                discover_packages(root)
            self.assertIsNone(web_configuration(root=root))
            write(root / 'apps' / 'webby' / 'Trunk.toml', '[build]\npublic_url = "/"\n')
            with self.assertRaises(AssertionError):
                web_configuration(root=root)


class BoundedExecution(unittest.TestCase):
    def run_fake(self, cargo_script, wasm=False, seconds=150, extra_env=None):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        bindir = Path(tmp.name) / 'bin'
        bindir.mkdir()
        write(bindir / 'cargo', cargo_script).chmod(0o755)
        write(bindir / 'rustup', '#!/bin/sh\nexit 0\n').chmod(0o755)
        summary = Path(tmp.name) / 'summary.md'
        summary.write_text('')
        env = {'PACKAGE': 'somepkg', 'TOOLCHAIN': 'fake', 'WASM': str(wasm).lower(),
               'GITHUB_STEP_SUMMARY': str(summary),
               'PATH': f"{bindir}:{os.environ['PATH']}"}
        env.update(extra_env or {})
        with mock.patch.dict(os.environ, env):
            code = run_rust(seconds=seconds)
        return code, summary.read_text()

    def test_deadline_is_not_a_spawned_process_failure(self):
        self.assertIsNone(run_bounded([sys.executable, '-c', 'import time; time.sleep(5)'], .2))
        self.assertEqual(run_bounded([sys.executable, '-c', 'raise SystemExit(124)'], 5), 124)
        self.assertEqual(run_bounded([sys.executable, '-c',
                         'import os, signal; os.kill(os.getpid(), signal.SIGKILL)'], 5), -signal.SIGKILL)

    def test_timeout_kills_the_whole_process_group(self):
        with tempfile.TemporaryDirectory() as tmp:
            gc_file = str(Path(tmp) / 'grandchild.pid')
            script = ('#!/bin/sh\nsleep 30 &\necho $! > "$GC_FILE"\nwait\n')
            code, summary = self.run_fake(script, seconds=1, extra_env={'GC_FILE': gc_file})
            self.assertEqual(code, 0)
            self.assertIn('TIMEOUT-DEFERRED', summary)
            pid = int(Path(gc_file).read_text())
            deadline = time.time() + 5
            while time.time() < deadline:
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    break
                time.sleep(0.1)
            else:
                self.fail(f'grandchild {pid} survived the bounded timeout')

    def test_timeout_kills_sigterm_ignoring_grandchild(self):
        with tempfile.TemporaryDirectory() as tmp:
            gc_file = str(Path(tmp) / 'stubborn.pid')
            gc_script = write(Path(tmp) / 'grandchild.py', (
                'import os, signal, time\n'
                'signal.signal(signal.SIGTERM, signal.SIG_IGN)\n'
                "open(os.environ['GC_FILE'], 'w').write(str(os.getpid()))\n"
                'time.sleep(30)\n'))
            script = '#!/bin/sh\npython3 "$GC_SCRIPT" &\nwait\n'
            start = time.time()
            code, summary = self.run_fake(
                script, seconds=1,
                extra_env={'GC_FILE': gc_file, 'GC_SCRIPT': str(gc_script)})
            elapsed = time.time() - start
            self.assertEqual(code, 0)
            self.assertIn('TIMEOUT-DEFERRED', summary)
            self.assertLess(elapsed, 15)
            pid = int(Path(gc_file).read_text())
            deadline = time.time() + 5
            while time.time() < deadline:
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    break
                time.sleep(0.1)
            else:
                self.fail(f'SIGTERM-ignoring grandchild {pid} survived the timeout sweep')

    def test_successful_native_run_reports_executed_pass_with_count(self):
        script = '#!/bin/sh\necho "running 3 tests"\necho "test result: ok. 3 passed"\n'
        code, summary = self.run_fake(script)
        self.assertEqual(code, 0)
        self.assertIn('EXECUTED — PASS', summary)
        self.assertIn('target=somepkg', summary)
        self.assertIn('category=cargo test --lib', summary)
        self.assertIn('elapsed=', summary)
        self.assertIn('3 lib test(s) ran', summary)

    def test_zero_test_run_is_deferred_never_a_pass(self):
        script = '#!/bin/sh\necho "running 0 tests"\n'
        code, summary = self.run_fake(script)
        self.assertEqual(code, 0)
        self.assertIn('DEFERRED', summary)
        self.assertIn('0 tests', summary)
        self.assertNotIn('EXECUTED — PASS', summary)

    def test_genuine_nonzero_exit_propagates_as_executed_fail(self):
        code, summary = self.run_fake('#!/bin/sh\necho boom >&2\nexit 7\n')
        self.assertEqual(code, 7)
        self.assertIn('EXECUTED — FAIL', summary)
        self.assertIn('exit 7', summary)

    def test_signal_termination_propagates_as_executed_fail(self):
        code, summary = self.run_fake('#!/bin/sh\nkill -TERM $$\n')
        self.assertEqual(code, 128 + signal.SIGTERM)
        self.assertIn('EXECUTED — FAIL', summary)
        self.assertIn('signal 15', summary)

    def test_wasm_check_pass_claims_no_tests(self):
        code, summary = self.run_fake('#!/bin/sh\nexit 0\n', wasm=True)
        self.assertEqual(code, 0)
        self.assertIn('EXECUTED — PASS', summary)
        self.assertIn('wasm32 check completed', summary)
        self.assertIn('no tests were executed', summary)

    def test_timeout_is_reported_not_passed(self):
        code, summary = self.run_fake('#!/bin/sh\nsleep 5\n', seconds=1)
        self.assertEqual(code, 0)
        self.assertIn('TIMEOUT-DEFERRED', summary)
        self.assertNotIn('EXECUTED — PASS', summary)


class WorkflowParity(unittest.TestCase):
    def test_generated_workflow_matches_source(self):
        result = subprocess.run(
            [sys.executable, 'scripts/ci-generate-pr-workflow.py', '--check'],
            cwd=REPO, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_aggregate_and_selector_scripts_unchanged_by_this_lane(self):
        # Draft feedback must not smuggle ready-qualification changes: the
        # aggregate/selector files keep their committed semantics, covered
        # by their own suites in CI. Here we only pin that this script does
        # not import or invoke them as a qualification path.
        source = (REPO / 'scripts/ci-fast-feedback.py').read_text()
        self.assertNotIn('web-first aggregate', source)
        self.assertNotIn('ci-web-first-aggregate', source)
        # Reverse isolation: the ready-path scripts must not consume this
        # draft-only planner either.
        for name in ('ci-web-first-aggregate.py', 'ci-change-scope.py',
                     'ci-generate-pr-workflow.py'):
            self.assertNotIn('ci-fast-feedback',
                             (REPO / 'scripts' / name).read_text(), name)


if __name__ == '__main__':
    unittest.main(verbosity=2)
