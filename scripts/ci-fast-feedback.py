#!/usr/bin/env python3
"""Choose small informational checks; never produce merge-qualification evidence.

Package discovery is derived from the workspace Cargo manifests in the
checked-out integration tree (member globs -> ``package.name``), never from
a hand-kept map. Discovery and bounded-execution eligibility are separate:
a localized single-owner change is executed in the draft lane only when
its workspace-internal dependency closure is small and the bounded command
would exercise real lib tests (native) or a real binary target (wasm32).
Shared-engine graphs are deferred up front instead of spending the budget
compiling them. Every check is reported as EXECUTED -- PASS, EXECUTED --
FAIL, DEFERRED or TIMEOUT-DEFERRED with its target, command category,
elapsed time and reason; a timeout or a zero-test run is never a pass.
"""
from collections import namedtuple
from contextlib import suppress
import os
from html.parser import HTMLParser
from pathlib import Path
import re
import runpy
import signal
import subprocess
import sys
import threading
import time
import tomllib

scope = runpy.run_path(str(Path(__file__).with_name('ci-change-scope.py')))

RUST_BUDGET_SECONDS = 150
# Retained child-output cap for the bounded runner. Overflow is flagged
# (never silently dropped): accounting over a truncated capture is
# unproven coverage.
CAPTURE_LIMIT_BYTES = 64 * 1024 * 1024
# Maximum workspace-internal packages (including the target itself, plus
# the target's own dev-dependency closure) that a bounded draft-lane
# command may compile. Above this the change is DEFERRED up front.
# Closure size is a budget heuristic only: it bounds how much the draft
# lane spends, never asserts that the discovered graph is complete.
# Completeness comes from manifest discovery failing closed (see
# discover_packages); an incomplete graph defers, it does not shrink
# the closure into eligibility.
MAX_BOUNDED_CLOSURE = 6
NATIVE_CATEGORY = 'cargo test --lib'
WASM_CATEGORY = 'cargo check --target wasm32-unknown-unknown'
STATIC_CATEGORY = 'static web configuration'

EXECUTED_PASS = 'EXECUTED — PASS'
EXECUTED_FAIL = 'EXECUTED — FAIL'
DEFERRED = 'DEFERRED'
TIMEOUT_DEFERRED = 'TIMEOUT-DEFERRED'

# lint/web_files/package/wasm keep the positional GITHUB_OUTPUT contract
# the workflow consumes; category/target/reason/closure describe the
# bounded-Rust disposition for honest per-check reporting; discovered is
# the manifest graph (or None when discovery failed) for the static checks.
Plan = namedtuple('Plan', 'lint web_files package wasm category target reason closure discovered')


class DiscoveryError(ValueError):
    """Manifest discovery is missing, malformed, duplicate or ambiguous."""


def repo_root():
    try:
        return Path(__file__).resolve().parents[1]
    except (NameError, IndexError):
        return Path.cwd()


def _dependency_specs(data, sections):
    for section in sections:
        if section in data:
            table = data[section]
            if not isinstance(table, dict):
                raise DiscoveryError(
                    f'malformed [{section}] table: {table!r}')
            yield from table.items()
    target = data.get('target')
    if target is not None:
        if not isinstance(target, dict):
            raise DiscoveryError(f'malformed [target] table: {target!r}')
        for cfg, table in target.items():
            if not isinstance(table, dict):
                raise DiscoveryError(
                    f'malformed target table {cfg!r}: {table!r}')
            for section in sections:
                if section in table:
                    deps = table[section]
                    if not isinstance(deps, dict):
                        raise DiscoveryError(
                            f'malformed [{section}] table for {cfg!r}: '
                            f'{deps!r}')
                    yield from deps.items()


def discover_packages(root):
    """Derive package identities and the workspace dependency graph.

    Raises DiscoveryError on a missing/malformed manifest, a missing
    package name, duplicate package names, or a path dependency that does
    not resolve to a workspace member: discovery then fails closed and the
    caller defers every bounded target instead of guessing.
    """
    root = Path(os.path.normpath(Path(root)))
    try:
        with (root / 'Cargo.toml').open('rb') as fh:
            workspace = tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise DiscoveryError(f'workspace manifest unreadable: {exc}') from exc
    ws = workspace.get('workspace')
    if not isinstance(ws, dict):
        raise DiscoveryError('workspace manifest has no [workspace] table')
    members = ws.get('members')
    if not isinstance(members, list) or not members:
        raise DiscoveryError('workspace manifest declares no members')
    excluded_raw = ws.get('exclude')
    if excluded_raw is None:
        excluded = set()
    elif isinstance(excluded_raw, list) and all(
            isinstance(item, str) for item in excluded_raw):
        excluded = set(excluded_raw)
    else:
        raise DiscoveryError(
            f'malformed workspace exclude: {excluded_raw!r}')
    logical_root = Path(os.path.normpath(root))
    resolved_root = root.resolve()
    member_dirs = []
    seen_member_dirs = set()
    for pattern in members:
        if not isinstance(pattern, str) or not pattern:
            raise DiscoveryError(f'malformed member pattern: {pattern!r}')
        if Path(pattern).is_absolute():
            raise DiscoveryError(
                f'absolute member pattern escapes the workspace: {pattern!r}')
        candidates = []
        if pattern.endswith('/*'):
            base = root / pattern[:-2]
            base_logical = Path(os.path.normpath(base))
            try:
                base_logical.relative_to(logical_root)
            except ValueError:
                raise DiscoveryError(
                    f'member pattern escapes the workspace: {pattern!r}') from None
            if not base.is_dir():
                raise DiscoveryError(f'member directory missing: {pattern[:-2]}')
            for child in sorted(base.iterdir()):
                rel = child.relative_to(root).as_posix()
                if child.is_dir() and rel not in excluded:
                    candidates.append(Path(os.path.normpath(child)))
        else:
            child = root / pattern
            child_logical = Path(os.path.normpath(child))
            try:
                rel_logical = child_logical.relative_to(logical_root)
            except ValueError:
                raise DiscoveryError(
                    f'member pattern escapes the workspace: {pattern!r}') from None
            if rel_logical.as_posix() not in excluded:
                candidates.append(child_logical)
        for directory in candidates:
            # A member directory is an identity: it must stay inside the
            # workspace root (following symlinks) and appear exactly once,
            # however the member patterns spell it.
            try:
                directory.resolve().relative_to(resolved_root)
            except ValueError:
                raise DiscoveryError(
                    f'member directory escapes the workspace root: '
                    f'{directory}') from None
            rel = directory.relative_to(root).as_posix()
            if rel in seen_member_dirs:
                raise DiscoveryError(
                    f'ambiguous duplicate member directory: {rel}')
            seen_member_dirs.add(rel)
            member_dirs.append(directory)
    by_dir = {}
    by_package = {}
    manifests = {}
    for directory in member_dirs:
        manifest_path = directory / 'Cargo.toml'
        if not manifest_path.is_file():
            raise DiscoveryError(f'member has no manifest: {directory.relative_to(root)}')
        try:
            with manifest_path.open('rb') as fh:
                data = tomllib.load(fh)
        except (OSError, tomllib.TOMLDecodeError) as exc:
            raise DiscoveryError(f'malformed manifest {manifest_path}: {exc}') from exc
        package_table = data.get('package')
        if not isinstance(package_table, dict):
            raise DiscoveryError(f'manifest without a [package] table: {manifest_path}')
        name = package_table.get('name')
        if not isinstance(name, str) or not name:
            raise DiscoveryError(f'manifest without package.name: {manifest_path}')
        if name in by_package:
            raise DiscoveryError(f'duplicate package name: {name}')
        rel = directory.relative_to(root).as_posix()
        by_dir[rel.encode()] = name
        by_package[name] = rel.encode()
        manifests[name] = (directory, data)
    ws_deps_raw = ws.get('dependencies')
    if ws_deps_raw is None:
        ws_deps = {}
    elif isinstance(ws_deps_raw, dict):
        ws_deps = ws_deps_raw
    else:
        raise DiscoveryError(
            f'malformed [workspace.dependencies]: {ws_deps_raw!r}')
    for dep_name, spec in ws_deps.items():
        if not isinstance(spec, (str, dict)):
            raise DiscoveryError(
                f'malformed workspace dependency {dep_name}: {spec!r}')
        if isinstance(spec, dict) and 'path' in spec and (
                not isinstance(spec['path'], str) or not spec['path']):
            raise DiscoveryError(
                f'malformed path in workspace dependency {dep_name}: '
                f'{spec["path"]!r}')
    def _check_patch_entry(patch_name, spec):
        if isinstance(spec, str):
            return  # registry version string: supported external patch
        if not isinstance(spec, dict):
            raise DiscoveryError(
                f'malformed [patch] entry {patch_name}: {spec!r}')
        if 'path' in spec:
            if not isinstance(spec['path'], str) or not spec['path']:
                raise DiscoveryError(
                    f'malformed local [patch] path for {patch_name}: '
                    f'{spec["path"]!r}')
            # A local patch rewires resolution outside the declared
            # member graph: unsupported here, so discovery defers
            # instead of deriving a silently incomplete graph.
            raise DiscoveryError(
                f'unsupported local [patch] path dependency: {patch_name}')
        if 'git' in spec or 'version' in spec:
            return  # supported git/registry patch: no local graph edge
        raise DiscoveryError(
            f'unsupported [patch] entry {patch_name}: {spec!r}')

    def _check_patch_table(patch_raw, origin):
        if patch_raw is None:
            return
        if not isinstance(patch_raw, dict):
            raise DiscoveryError(
                f'malformed [patch] table in {origin}: {patch_raw!r}')
        spec_keys = ('path', 'git', 'version', 'rev', 'branch', 'tag',
                     'registry', 'package', 'features')
        for source_name, table in patch_raw.items():
            if not isinstance(table, dict):
                raise DiscoveryError(
                    f'malformed [patch] table {source_name} in {origin}: '
                    f'{table!r}')
            # The actual Cargo shape nests dependency entries under a
            # source-registry table: [patch.<source>] <name> = <spec>.
            # Traverse those nested entries. A table that is itself a
            # dependency spec (the flat shape the previous code assumed
            # under [workspace.patch]) is checked as one entry instead
            # of mistaking its keys for dependency names; inspection
            # fails closed either way.
            if any(key in table for key in spec_keys):
                _check_patch_entry(source_name, table)
                continue
            for patch_name, spec in table.items():
                _check_patch_entry(patch_name, spec)

    # Inspect the actual root manifest [patch] table (top level, nested
    # by source registry) as well as the previously-read
    # [workspace.patch] location, so neither spelling escapes inspection.
    _check_patch_table(workspace.get('patch'), 'root manifest [patch]')
    _check_patch_table(ws.get('patch'), '[workspace.patch]')

    def resolve(directory, dep_name, spec):
        """Workspace package a path/workspace dependency resolves to, or None.

        None means a genuinely external (registry/git) dependency. A
        malformed or unresolved *local* declaration raises DiscoveryError:
        discovery fails closed rather than dropping the edge and deriving
        an under-counted closure.
        """
        origin = directory.relative_to(root).as_posix()
        if isinstance(spec, str):
            return None  # registry version string: external
        if not isinstance(spec, dict):
            raise DiscoveryError(
                f'malformed dependency specification for {dep_name} '
                f'in {origin}: {spec!r}')
        rename = spec.get('package')
        if rename is not None and not isinstance(rename, str):
            raise DiscoveryError(
                f'malformed package rename for {dep_name} in {origin}: '
                f'{rename!r}')
        target_path = None
        if 'workspace' in spec:
            if spec['workspace'] is not True:
                raise DiscoveryError(
                    f'malformed workspace flag for {dep_name} in {origin}: '
                    f'{spec["workspace"]!r}')
            for conflict in ('path', 'git', 'version'):
                if conflict in spec:
                    raise DiscoveryError(
                        f'ambiguous workspace-inherited dependency '
                        f'{dep_name} in {origin} also specifies {conflict}')
            inherited_name = rename or dep_name
            if inherited_name not in ws_deps:
                raise DiscoveryError(
                    f'inherited workspace dependency {inherited_name} '
                    f'from {origin} has no [workspace.dependencies] '
                    f'declaration (unresolved local edge)')
            inherited = ws_deps[inherited_name]
            if isinstance(inherited, str):
                return None  # registry version: external
            if not isinstance(inherited, dict):
                raise DiscoveryError(
                    f'malformed workspace dependency {inherited_name}: '
                    f'{inherited!r}')
            if 'workspace' in inherited:
                raise DiscoveryError(
                    f'workspace dependency {inherited_name} itself '
                    f'inherits from the workspace (unsupported)')
            if 'path' in inherited:
                target_path = root / inherited['path']
            elif 'git' in inherited or 'version' in inherited:
                return None  # external git/registry dependency
            else:
                raise DiscoveryError(
                    f'unsupported workspace dependency specification for '
                    f'{inherited_name}: {inherited!r}')
        elif 'path' in spec:
            if not isinstance(spec['path'], str) or not spec['path']:
                raise DiscoveryError(
                    f'malformed path for {dep_name} in {origin}: '
                    f'{spec["path"]!r}')
            target_path = directory / spec['path']
        else:
            return None  # external git/registry dependency: confers no edge
        resolved = Path(os.path.normpath(target_path))
        try:
            resolved.resolve().relative_to(resolved_root)
        except ValueError:
            raise DiscoveryError(
                f'path dependency from {origin} escapes the workspace '
                f'root (incomplete derivation): {dep_name}') from None
        try:
            rel = resolved.relative_to(logical_root).as_posix()
        except ValueError:
            rel = None
        package = by_dir.get(rel.encode()) if rel else None
        if package is None:
            raise DiscoveryError(
                f'path dependency from {origin} escapes '
                f'workspace members (incomplete derivation): {dep_name}')
        return package

    edges = {}
    dev_edges = {}
    has_lib = {}
    has_bin = {}
    for name, (directory, data) in manifests.items():
        normal = set()
        for dep_name, spec in _dependency_specs(data, ('dependencies', 'build-dependencies')):
            package = resolve(directory, dep_name, spec)
            if package is not None:
                normal.add(package)
        edges[name] = normal
        dev = set()
        for dep_name, spec in _dependency_specs(data, ('dev-dependencies',)):
            package = resolve(directory, dep_name, spec)
            if package is not None:
                dev.add(package)
        dev_edges[name] = dev
        has_lib[name] = 'lib' in data or (directory / 'src' / 'lib.rs').is_file()
        has_bin[name] = 'bin' in data or (directory / 'src' / 'main.rs').is_file()
    trunk_apps = {}
    web_apps = {}
    for rel, name in by_dir.items():
        if not rel.startswith(b'apps/'):
            continue
        directory = root / os.fsdecode(rel)
        if (directory / 'index.html').is_file():
            trunk_apps[rel] = name
            web_apps[rel] = name
            continue
        data = manifests[name][1]
        # A web-facing worker app: a positive wasm32-only dependency table
        # (a negated `cfg(not(target_arch = "wasm32"))` is a desktop app).
        for key, table in (data.get('target') or {}).items():
            if key.replace(' ', '') == 'cfg(target_arch="wasm32")' and \
                    isinstance(table, dict) and table.get('dependencies'):
                web_apps[rel] = name
                break
    return {
        'root': root,
        'by_dir': by_dir,
        'by_package': by_package,
        'edges': edges,
        'dev_edges': dev_edges,
        'has_lib': has_lib,
        'has_bin': has_bin,
        'trunk_apps': trunk_apps,
        'web_apps': web_apps,
    }


def closure_size(discovered, package, include_dev=True):
    """Workspace packages compiled for `package`: its normal/build closure
    plus, for the root package only and only when include_dev (a test
    command builds the root crate's dev-dependencies; a check does not),
    its direct dev-dependency closure."""
    seen = set()
    stack = [package]
    if include_dev:
        stack.extend(discovered['dev_edges'].get(package, ()))
    while stack:
        current = stack.pop()
        if current in seen:
            continue
        seen.add(current)
        stack.extend(discovered['edges'].get(current, ()))
    return len(seen)


def _lib_test_count(root, rel_dir):
    src = root / os.fsdecode(rel_dir) / 'src'
    if not src.is_dir():
        return 0
    count = 0
    for path in src.rglob('*.rs'):
        try:
            text = path.read_bytes()
        except OSError:
            continue
        count += len(re.findall(rb'#\[\s*(?:tokio::test|test)\b', text))
    return count


def _tree_trunk_apps(root):
    """Trunk apps present in the tree, independent of manifest discovery.

    Conservative static-check fallback: apps/<app>/index.html presence is
    all the static web checks need. Returns {} when the tree cannot be
    enumerated, so callers fail quiet on relevance and loud on content.
    """
    try:
        apps_dir = root / 'apps'
        if not apps_dir.is_dir():
            return {}
        return {
            child.relative_to(root).as_posix().encode(): child.name
            for child in sorted(apps_dir.iterdir())
            if child.is_dir() and (child / 'index.html').is_file()}
    except (DiscoveryError, OSError, ValueError, TypeError, AttributeError,
            KeyError):
        return {}


def plan(changes, classification, root=None):
    changes = set(changes)
    paths = {path for _, path in changes}
    ci = not paths or any(p.startswith((b'.github/', b'scripts/')) for p in paths)
    root = Path(root) if root is not None else repo_root()
    try:
        discovered = discover_packages(root)
        discovery_error = ''
    except (DiscoveryError, OSError, ValueError, TypeError, AttributeError, KeyError) as exc:
        discovered = None
        discovery_error = f'package discovery failed: {exc}'
    web_apps = discovered['web_apps'] if discovered else {}
    browsers = {package for prefix, package in web_apps.items()
                if any(p.startswith(prefix + b'/') for p in paths)}
    web_files = bool(browsers) or any(p.startswith(b'packaging/web/') for p in paths)
    if discovered is None and not web_files:
        # Static web relevance must not depend on successful Cargo graph
        # discovery: a malformed workspace (e.g. `exclude = 123`) defers
        # bounded Rust execution, but known web inputs still get the
        # static checks. Tree presence (a Trunk app's index.html) and the
        # web classification over apps/ are the conservative fallback;
        # web_configuration re-derives the same fallback for its checks.
        trunk_prefixes = _tree_trunk_apps(root)
        web_files = (
            any(p.startswith(prefix + b'/')
                for prefix in trunk_prefixes for p in paths)
            or (classification == 'web'
                and any(p.startswith(b'apps/') for p in paths)))
    package = ''
    wasm = False
    category = ''
    target = ''
    reason = ''
    closure = 0
    statuses = {status for status, _ in changes}
    if classification == 'native':
        category = NATIVE_CATEGORY
        owners = {b'/'.join(p.split(b'/')[:2]) for p in paths}
        shape_ok = bool(changes) and statuses == {b'M'} and len(owners) == 1 and all(
            re.fullmatch(rb'crates/[a-z0-9-]+/(?:src|tests)/[a-zA-Z0-9_./-]+\.rs', p)
            for p in paths)
        if discovery_error:
            reason = discovery_error
        elif not shape_ok:
            reason = ('not a single-crate localized native src/tests change; '
                      'bounded target deferred')
        else:
            owner = owners.pop()
            target = discovered['by_dir'].get(owner, '')
            if not target:
                reason = f'no workspace package manifest owns {os.fsdecode(owner)}'
            else:
                closure = closure_size(discovered, target)
                if closure > MAX_BOUNDED_CLOSURE:
                    reason = (f'workspace dependency closure {closure} exceeds the '
                              f'bounded limit {MAX_BOUNDED_CLOSURE} (shared-engine '
                              'graph); not compiled in the draft lane')
                elif not discovered['has_lib'].get(target):
                    reason = 'no library target; cargo test --lib would prove nothing'
                elif not any(p.startswith(owner + b'/src/') for p in paths):
                    reason = ('integration-test-only change; cargo test --lib would '
                              'not exercise it')
                elif _lib_test_count(root, owner) == 0:
                    reason = ('no lib tests (#[test] under src/); a zero-test '
                              'cargo test --lib run is not coverage')
                else:
                    package = target
    elif browsers:
        category = WASM_CATEGORY
        if discovery_error:
            reason = discovery_error
        elif len(browsers) != 1:
            reason = 'mixed web-app changes; wasm32 check deferred'
        else:
            app_dir = next(prefix for prefix, name in web_apps.items()
                           if name in browsers)
            target = browsers.pop()
            shape_ok = statuses == {b'M'} and all(
                p.endswith(b'.rs') and p.startswith(app_dir + b'/src/')
                for p in paths)
            if not shape_ok:
                reason = 'not a single localized web-app src change; wasm32 check deferred'
            else:
                closure = closure_size(discovered, target, include_dev=False)
                if closure > MAX_BOUNDED_CLOSURE:
                    reason = (f'wasm32 check deferred: workspace dependency closure '
                              f'{closure} exceeds the bounded limit '
                              f'{MAX_BOUNDED_CLOSURE} (shared-engine graph)')
                elif not discovered['has_bin'].get(target):
                    reason = 'no binary target for a wasm32 check'
                else:
                    package = target
                    wasm = True
    elif classification == 'web':
        category = WASM_CATEGORY
        reason = (discovery_error or
                  'no discovered web-app package for these inputs; wasm32 check deferred')
    return Plan(ci, web_files, package, wasm, category, target, reason, closure, discovered)


class SubpathHTML(HTMLParser):
    def handle_starttag(self, tag, attrs):
        assert tag != 'base', 'base element changes all generated relative asset URLs'
        for key, value in attrs:
            if key in {'src', 'href'} and value is not None:
                assert not value.strip().startswith(('/', '\\')), f'non-relative {key}={value!r}'


def web_configuration(root=None, discovered=None):
    root = Path(root) if root is not None else repo_root()
    subprocess.run(['bash', '-n', str(root / 'packaging/web/package.sh')], check=True, timeout=15)
    subprocess.run(['bash', '-n', str(root / 'packaging/env.sh')], check=True, timeout=15)
    if discovered is None:
        try:
            discovered = discover_packages(root)
        except (DiscoveryError, OSError, ValueError, TypeError, AttributeError, KeyError):
            # Static checks do not need the package graph: fall back to the
            # Trunk apps present in the tree so bash -n and entry checks
            # still run (and are honestly reported) when discovery failed.
            discovered = {'trunk_apps': _tree_trunk_apps(root)}
    for prefix in sorted(discovered.get('trunk_apps') or {}):
        app = root / os.fsdecode(prefix)
        with (app / 'Trunk.toml').open('rb') as config:
            assert tomllib.load(config)['build']['public_url'] == './', app
        SubpathHTML().feed((app / 'index.html').read_text())
        print(f'Checked shell syntax and relative browser entry configuration: {app}')


def check_line(status, target, category, elapsed, reason):
    return (f'{status} — target={target} category={category} '
            f'elapsed={elapsed:.1f}s reason={reason}')


def append_summary(lines):
    path = os.environ.get('GITHUB_STEP_SUMMARY')
    if not path:
        return
    with open(path, 'a') as out:
        for line in lines:
            print(line, file=out)


def run_bounded_timed(command, seconds, capture=False):
    """Run `command` in its own session under a deadline.

    Returns {'status': exit code or None on timeout, 'elapsed': seconds,
    'output': captured bytes when capture=True, 'capture_truncated': bool
    recording whether the retention cap dropped overflow,
    'capture_complete': bool recording whether a capture=True pump
    reached confirmed EOF (an unfinished pump thread, or a pump that
    died before EOF, leaves the capture incomplete)}. On timeout the whole
    process group gets SIGTERM, a 10s grace, then SIGKILL; the group is
    always reaped before returning, so no grandchild survives a timeout.
    """
    start = time.monotonic()
    captured = []
    captured_bytes = [0]
    capture_truncated = [False]
    capture_eof = [False]
    capture_limit = CAPTURE_LIMIT_BYTES

    def pump(stream):
        while True:
            chunk = stream.read1(65536) if hasattr(stream, 'read1') else stream.read(65536)
            if not chunk:
                capture_eof[0] = True
                return
            remaining = capture_limit - captured_bytes[0]
            if remaining <= 0:
                capture_truncated[0] = True
            elif len(chunk) > remaining:
                captured.append(chunk[:remaining])
                captured_bytes[0] += remaining
                capture_truncated[0] = True
            else:
                captured.append(chunk)
                captured_bytes[0] += len(chunk)
            with suppress(BrokenPipeError, OSError):
                os.write(1, chunk)

    child = subprocess.Popen(command, start_new_session=True,
                             stdout=subprocess.PIPE if capture else None,
                             stderr=subprocess.STDOUT if capture else None)
    thread = None
    if capture and child.stdout is not None:
        thread = threading.Thread(target=pump, args=(child.stdout,), daemon=True)
        thread.start()
    try:
        status = child.wait(timeout=seconds)
    except subprocess.TimeoutExpired:
        with suppress(ProcessLookupError):
            os.killpg(child.pid, signal.SIGTERM)
        try:
            child.wait(timeout=10)
        except subprocess.TimeoutExpired:
            pass
        # Always sweep the group with SIGKILL after the grace period:
        # a grandchild that ignores SIGTERM must not survive merely
        # because its leader honoured it.
        with suppress(ProcessLookupError):
            os.killpg(child.pid, signal.SIGKILL)
        child.wait()
        status = None
    if thread is not None:
        thread.join(timeout=10)
    if thread is None or not thread.is_alive():
        with suppress(Exception):
            if child.stdout is not None:
                child.stdout.close()
    # If the pump is still blocked (a writer escaped the process group
    # and holds the pipe), leave the daemon thread and fd behind rather
    # than blocking forever on close; the group itself is reaped above.
    # Such a capture never reached confirmed EOF, so capture_complete
    # stays False and callers must treat the output as incomplete.
    pump_finished = thread is not None and not thread.is_alive()
    return {'status': status, 'elapsed': time.monotonic() - start,
            'output': b''.join(captured) if capture else b'',
            'capture_truncated': capture_truncated[0] if capture else False,
            'capture_complete': bool(
                capture and pump_finished and capture_eof[0])}


def run_bounded(command, seconds):
    return run_bounded_timed(command, seconds)['status']


LIBTEST_RUNNING_RE = re.compile(rb'^running (\d+) tests?\s*$')
LIBTEST_RESULT_RE = re.compile(
    rb'^test result: (ok|FAILED)\. (\d+) passed; (\d+) failed; '
    rb'(\d+) ignored; (\d+) measured; (\d+) filtered out; '
    rb'finished in [0-9.]+s\s*$')
LIBTEST_ANSI_RE = re.compile(rb'\x1b\[[0-9;]*m')


def confirmed_libtest_accounting(output):
    """Validated completed-libtest accounting over captured cargo output.

    Returns (passed, executed, ignored, filtered, enumerated, detail).
    Enumerated is the validated `running N tests` total; executed is
    passed+failed only -- ignored and measured entries are enumerated
    but never executed, and filtered-out tests are separate again.
    `detail` is None only when the capture proves at least one completed
    result: every anchored `running N tests` line is closed by exactly
    one full `test result:` line whose
    passed+failed+ignored+measured equals N, with no FAILED/failed-count
    contradiction. Anything missing, malformed, contradictory or
    incomplete yields a detail string and the caller reports the coverage
    as unproven (DEFERRED) -- prose that merely mentions a running count,
    ignored/filtered tests, and unexecuted tests never count as confirmed
    passes.
    """
    passed = executed = ignored = filtered = enumerated = 0
    pending = None
    seen_result = False
    for line in LIBTEST_ANSI_RE.sub(b'', output).splitlines():
        running = LIBTEST_RUNNING_RE.match(line)
        if running:
            if pending is not None:
                return (passed, executed, ignored, filtered, enumerated,
                        f'running line without a completed result before '
                        f'the next running line (incomplete accounting)')
            pending = int(running.group(1))
            continue
        result = LIBTEST_RESULT_RE.match(line)
        if result:
            if pending is None:
                return (passed, executed, ignored, filtered, enumerated,
                        'completed result without a preceding running line')
            verdict = result.group(1)
            counts = [int(result.group(i)) for i in (2, 3, 4, 5)]
            result_filtered = int(result.group(6))
            if pending != sum(counts):
                return (passed, executed, ignored, filtered, enumerated,
                        f'contradictory accounting: running {pending} but '
                        f'result counts sum to {sum(counts)}')
            if verdict == b'FAILED' or counts[1]:
                return (passed, executed, ignored, filtered, enumerated,
                        'FAILED result contradicts the successful exit')
            passed += counts[0]
            executed += counts[0] + counts[1]
            ignored += counts[2]
            filtered += result_filtered
            enumerated += pending
            pending = None
            seen_result = True
            continue
        if line.startswith(b'test result:') or \
                re.match(rb'^running\b', line):
            return (passed, executed, ignored, filtered, enumerated,
                    f'malformed libtest line: {line[:80]!r}')
    if pending is not None:
        return (passed, executed, ignored, filtered, enumerated,
                'running line without a completed result '
                '(incomplete/truncated accounting)')
    if not seen_result:
        return (passed, executed, ignored, filtered, enumerated,
                'no completed libtest result in the capture')
    return (passed, executed, ignored, filtered, enumerated, None)


def run_rust(seconds=RUST_BUDGET_SECONDS):
    package, toolchain = (os.environ[key] for key in ('PACKAGE', 'TOOLCHAIN'))
    wasm = os.environ['WASM'] == 'true'
    cargo = ['cargo', f'+{toolchain}']
    if wasm:
        category = WASM_CATEGORY
        command = ['bash', '-ec',
                   'rustup target add --toolchain "$TOOLCHAIN" wasm32-unknown-unknown; exec "$@"',
                   'rustup-then-check', *cargo, 'check', '--locked', '-p', package,
                   '--target', 'wasm32-unknown-unknown']
        setup_note = 'bounded budget includes rustup target setup'
    else:
        category = NATIVE_CATEGORY
        command = [*cargo, 'test', '--locked', '-p', package, '--lib']
        setup_note = 'bounded budget includes toolchain invocation setup'
    result = run_bounded_timed(command, seconds, capture=True)
    status, elapsed, output = result['status'], result['elapsed'], result['output']
    if status is None:
        line = check_line(TIMEOUT_DEFERRED, package, category, elapsed,
                          f'exceeded the {seconds}s bounded budget ({setup_note}); '
                          'compilation/tests deferred to ready CI, never a pass')
        print(f'::warning::{line}')
        append_summary([line])
        return 0
    if status != 0:
        cause = f'exit {status}'
        if status < 0:
            try:
                cause = f'terminated by signal {-status} ({signal.Signals(-status).name})'
            except ValueError:
                cause = f'terminated by signal {-status}'
        line = check_line(EXECUTED_FAIL, package, category, elapsed, cause)
        print(line)
        append_summary([line])
        return status if status >= 0 else 128 - status
    if wasm:
        line = check_line(EXECUTED_PASS, package, category, elapsed,
                          f'wasm32 check completed within the {seconds}s budget '
                          f'({setup_note}); no tests were executed by a check')
    else:
        if result.get('capture_truncated'):
            line = check_line(DEFERRED, package, category, elapsed,
                              'cargo test --lib exited 0 but the captured '
                              f'output exceeded the {CAPTURE_LIMIT_BYTES}-byte '
                              'retention cap; test accounting over an '
                              'incomplete capture is unproven coverage and '
                              'is deferred to ready CI')
            print(line)
            append_summary([line])
            return 0
        if not result.get('capture_complete'):
            # No confirmed EOF (unfinished pump thread): the retained
            # prefix may be missing its tail, so accounting over it is
            # incomplete evidence even when a passing result is visible.
            line = check_line(DEFERRED, package, category, elapsed,
                              'cargo test --lib exited 0 but the capture '
                              'has no confirmed EOF (incomplete pump '
                              'capture); test accounting over incomplete '
                              'evidence is unproven coverage and is '
                              'deferred to ready CI')
            print(line)
            append_summary([line])
            return 0
        passed, executed, ignored, filtered, enumerated, detail = \
            confirmed_libtest_accounting(output)
        if detail is not None:
            line = check_line(DEFERRED, package, category, elapsed,
                              f'cargo test --lib exited 0 but completed '
                              f'libtest accounting is unproven ({detail}); '
                              'coverage is deferred to ready CI')
            print(line)
            append_summary([line])
            return 0
        if passed == 0:
            line = check_line(DEFERRED, package, category, elapsed,
                              f'cargo test --lib exited 0 but ran {executed} '
                              f'tests with 0 passed confirmed '
                              f'({ignored} ignored, {filtered} filtered '
                              f'out, {enumerated} enumerated); zero-pass '
                              'execution is not coverage '
                              'and is deferred to ready CI')
            print(line)
            append_summary([line])
            return 0
        line = check_line(EXECUTED_PASS, package, category, elapsed,
                          f'{passed} passed of {executed} executed '
                          f'lib test(s) ran within the {seconds}s budget '
                          f'({setup_note}); {ignored} ignored and '
                          f'{filtered} filtered out are not executed, '
                          f'{enumerated} enumerated in total')
    print(line)
    append_summary([line])
    return 0


def main():
    classification = os.environ['SCOPE']
    if os.environ['GITHUB_EVENT_NAME'] == 'pull_request':
        base, head = (os.environ[name] for name in ('EVENT_BASE', 'EVENT_HEAD'))
        streams = scope['pr_streams'](base, head)
        if scope['classify'](*streams) != classification:
            raise SystemExit('draft PR scope disagrees with the exact checked-out integration')
        changes = {change for raw in streams for change in scope['records'](raw)}
    else:
        # A manual dispatch supplies no PR comparison, so run workflow lint but
        # do not guess which native or web feature can qualify this revision.
        changes = set()
    result = plan(changes, classification)
    report = [f'Informational scope: {classification}',
              'Optimized package, full native/WASM, corpus and governance remain separate '
              '(deferred to ready/main qualification).']
    if result.web_files:
        start = time.monotonic()
        try:
            web_configuration(discovered=result.discovered)
        except Exception as exc:
            line = check_line(EXECUTED_FAIL, 'static-web-configuration', STATIC_CATEGORY,
                              time.monotonic() - start, f'{type(exc).__name__}: {exc}')
            print(line)
            append_summary([f'Informational scope: {classification}', line])
            raise
        report.append(check_line(
            EXECUTED_PASS, 'static-web-configuration', STATIC_CATEGORY,
            time.monotonic() - start,
            'bash -n packaging scripts and relative-entry Trunk/SubpathHTML '
            'configuration checks passed'))
    if result.package:
        report.append(f'Bounded Rust target selected: target={result.package} '
                      f'category={result.category} workspace-closure={result.closure}; '
                      f'executed by the bounded step within {RUST_BUDGET_SECONDS}s')
    elif classification in ('native', 'web', 'full'):
        if result.reason:
            report.append(check_line(DEFERRED, result.target or 'none',
                                     result.category or 'bounded-rust', 0.0, result.reason))
        else:
            report.append('No safe bounded Rust target for these inputs; '
                          'compile/test qualification deferred.')
    with open(os.environ['GITHUB_OUTPUT'], 'a') as out:
        print(f'lint={str(result.lint).lower()}\npackage={result.package}\n'
              f'wasm={str(result.wasm).lower()}', file=out)
    print('\n'.join(report))
    append_summary(report)


if __name__ == '__main__':
    if sys.argv[1:] == ['rust']:
        sys.exit(run_rust())
    main()
