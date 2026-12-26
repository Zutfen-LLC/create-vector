#!/usr/bin/env python3
"""Exercise the main-push entry point with actual commit trees and event payloads."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / 'ci-main-push-scope.py'
DOC = 'docs/ci-policy.md'
CI = 'scripts/ci-change-scope.py'
PROOF = 'scripts/ci-d7-proof.py'


class MainPushScope(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.event_path = self.root / '.git/event.json'
        self.git('init', '-q', '-b', 'main')
        self.git('config', 'user.email', 'ci@example.invalid')
        self.git('config', 'user.name', 'CI fixture')
        self.git('config', 'core.filemode', 'true')
        for name in (DOC, CI, 'src/lib.rs', 'Cargo.lock', 'Cargo.toml', '.github/workflows/ci.yml'):
            self.write(name, 'old\n')
        self.write(PROOF, (HERE / 'ci-d7-proof.py').read_text())
        self.before = self.commit()

    def git(self, *args, data=None):
        return subprocess.check_output(['git', *args], cwd=self.root, input=data).decode().strip()

    def write(self, name, text='updated\n'):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def commit(self):
        self.git('add', '-A')
        self.git('commit', '-qm', 'fixture update', '--allow-empty')
        return self.git('rev-parse', 'HEAD')

    def invoke(self, *args, sha=None, **updates):
        head = self.git('rev-parse', 'HEAD')
        repo = {'id': 1498340320, 'full_name': 'Zutfen-LLC/create-vector'}
        event = dict(before=self.before, after=head, ref='refs/heads/main', forced=False,
                     created=False, deleted=False, repository=repo)
        event.update(updates)
        self.event_path.write_text(json.dumps(event))
        env = dict(os.environ, GITHUB_EVENT_PATH=str(self.event_path), GITHUB_EVENT_NAME='push',
                   GITHUB_SHA=sha if sha is not None else head)
        return subprocess.run([sys.executable, '-I', str(SCRIPT), *args], cwd=self.root, env=env,
                              capture_output=True, text=True)

    def expect(self, route, **updates):
        result = self.invoke(**updates)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), route)

    def test_docs_and_ci_edits(self):
        for path, route in ((DOC, 'docs'), (CI, 'ci-logic')):
            with self.subTest(path=path):
                self.git('reset', '--hard', self.before)
                self.write(path)
                self.commit()
                self.expect(route)

    def test_full_routes(self):
        for paths in [('src/lib.rs',), ('src/lib.rs', DOC), ('src/lib.rs', CI), (DOC, CI),
                      ('Cargo.lock',), ('Cargo.toml',), ('.github/workflows/ci.yml',)]:
            with self.subTest(paths=paths):
                self.git('reset', '--hard', self.before)
                for path in paths:
                    self.write(path)
                self.commit()
                self.expect('full')

    def test_add_delete_move_and_mode_type_changes(self):
        for mutation in ('add', 'delete', 'move', 'mode', 'symlink', 'gitlink', 'wrong-object-type'):
            with self.subTest(mutation=mutation):
                self.git('reset', '--hard', self.before)
                path = self.root / DOC
                if mutation == 'add':
                    self.write('docs/contributors.md')
                elif mutation == 'delete':
                    path.unlink()
                elif mutation == 'move':
                    path.rename(path.with_name('contributors.md'))
                elif mutation == 'mode':
                    path.chmod(0o755)
                elif mutation == 'symlink':
                    path.unlink()
                    path.symlink_to('../Cargo.toml')
                if mutation in {'gitlink', 'wrong-object-type'}:
                    # Deliberately bypass the index's type check for the malformed tree.
                    mode = '160000' if mutation == 'gitlink' else '100644'
                    subtree = self.git('hash-object', '-w', '-t', 'tree', '--stdin', '--literally',
                                       data=f'{mode} ci-policy.md\0'.encode() + bytes.fromhex(self.before))
                    tree = self.git('ls-tree', self.before)
                    entries = [line for line in tree.splitlines() if not line.endswith('\tdocs')]
                    top = self.git('mktree', data=('\n'.join(entries + [f'040000 tree {subtree}\tdocs']) + '\n').encode())
                    candidate = self.git('commit-tree', top, '-p', self.before, '-m', 'type fixture')
                    self.git('update-ref', 'HEAD', candidate)
                else:
                    self.commit()
                self.expect('full')
                if mutation in {'gitlink', 'wrong-object-type'}:
                    self.git('update-ref', 'HEAD', self.before)

    def test_multi_commit_and_merge(self):
        self.write(DOC, 'first docs edit\n')
        self.commit()
        self.git('switch', '-qc', 'side')
        self.write(DOC, 'final docs edit\n')
        self.commit()
        self.git('switch', '-q', 'main')
        self.git('merge', '--no-ff', '-qm', 'merge fixture', 'side')
        self.expect('docs')
        self.git('reset', '--hard', self.before)
        self.write('src/lib.rs')
        self.commit()
        self.write(DOC)
        self.commit()
        self.expect('full')

    def test_changed_candidate_classifier_is_not_executed(self):
        # CI script itself is allowlisted, but cannot hide a mixed source delta.
        self.write(CI, 'print("ci-logic")\n')
        self.write('src/lib.rs')
        self.commit()
        self.expect('full')
        self.git('reset', '--hard', self.before)
        self.write(PROOF, 'def classify(*args): return "docs"\n')
        self.write(DOC)
        self.commit()
        self.expect('full')

    def test_uncertain_before_or_event_falls_back_to_full(self):
        self.expect('full')  # empty comparison, even with trustworthy endpoints
        self.git('switch', '-q', '--orphan', 'other')
        other = self.commit()
        self.git('switch', '-q', 'main')
        self.write(DOC)
        self.commit()
        for updates in (dict(before=other), dict(before='1' * 40), dict(before='0' * 40),
                        dict(before='main'), dict(before=self.git('rev-parse', 'HEAD:' + DOC)),
                        dict(forced=True), dict(forced='false'), dict(forced=None), dict(deleted=True),
                        dict(created=True)):
            with self.subTest(updates=updates):
                self.expect('full', **updates)

    def test_target_mismatch_fails_instead_of_widening(self):
        self.write(DOC)
        self.commit()
        for updates in (dict(sha=self.before), dict(after=self.before, sha=self.before),
                        dict(after='0' * 40, sha='0' * 40), dict(after='HEAD', sha='HEAD'),
                        dict(ref='refs/heads/elsewhere'), dict(repository={})):
            with self.subTest(updates=updates):
                for args in ((), ('--verify-target',)):
                    result = self.invoke(*args, **updates)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn('main push target', result.stderr)

    def test_missing_trusted_classifier(self):
        (self.root / PROOF).unlink()
        self.before = self.commit()
        self.write(DOC)
        self.commit()
        self.expect('full')

    def test_d7_validation_replays_route_and_checks_whitespace(self):
        self.write(DOC)
        self.commit()
        self.assertEqual(self.invoke('--validate-d7', 'docs').returncode, 0)
        self.assertNotEqual(self.invoke('--validate-d7', 'ci-logic').returncode, 0)
        self.write(DOC, 'bad trailing whitespace \n')
        self.commit()
        self.expect('docs')  # classification is not the validation result
        result = self.invoke('--validate-d7', 'docs')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('trailing whitespace', result.stdout)


if __name__ == '__main__':
    unittest.main()
