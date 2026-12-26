#!/usr/bin/env python3
"""Exercise the actual selector against real Git commits; fixtures are generated text only."""
from pathlib import Path
import runpy
import subprocess
from tempfile import TemporaryDirectory
import unittest

SCRIPT = Path(__file__).with_name("ci-change-scope.py").resolve()
CLASSIFY = runpy.run_path(str(SCRIPT))["classify"]
D7 = runpy.run_path(str(SCRIPT.with_name('ci-d7-proof.py')))["classify"]
DOC_CHECK = runpy.run_path(str(SCRIPT.with_name('ci-check-ready-docs.py')))["validate"]


class Scope(unittest.TestCase):
    def test_documentation_link_controls(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            path = root / 'doc.md'
            (root / 'present file.md').touch()
            for text in ("[missing](<missing file.md>)\n", "[missing](missing.md 'title')\n",
                         "10. Example\n\n    [missing](missing.md)\n", "> [used][ref]\n> [ref]: missing.md\n",
                         "1. [ref]: missing.md\n\n[used][ref]\n"):
                path.write_text(text)
                with self.assertRaisesRegex(ValueError, 'missing'):
                    DOC_CHECK(path, root)
            path.write_text("[found](<present file.md> 'title')\n```md\n[example](missing.md)\n```\n")
            DOC_CHECK(path, root)
            path.write_text("> ```md\n> [example](not-a-link.md)\n\n[missing](missing.md)\n")
            with self.assertRaisesRegex(ValueError, 'nested'):
                DOC_CHECK(path, root)

    def git(self, *args):
        return subprocess.check_output(["git", "-c", "user.name=CI", "-c",
                                        "user.email=ci@example.invalid", *args], cwd=self.repo, text=True).strip()

    def test_real_git_diff(self):
        for old, new, expected in (
            ("packaging/web/input.txt", "docs/ci-policy.md", "web"),
            ("docs/ci-policy.md", "packaging/web/input.txt", "web"),
            ("packaging/web/input.txt", None, "web"),
            ("docs/ci-policy.md", "docs/contributors.md", "full"),
            ("docs/ci-policy.md", "docs/ci-policy.md", "docs"),
            ("docs/ci-policy.md", None, "full"),
            ("docs/ci-policy.md", "docs/unknown\npath.md", "full"),
            ("docs/control-protocol.md", "docs/ci-policy.md", "full"),
            ("Cargo.lock", "Cargo.lock", "full"),
            ("crates/local/src/lib.rs", "crates/local/src/lib.rs", "native"),
            ("scripts/ci-web-first-aggregate.py", "scripts/ci-web-first-aggregate.py", "ci-logic"),
            (".github/workflows/ci.yml", ".github/workflows/ci.yml", "full"),
            ("scripts/ci-generate-pr-workflow.py", "scripts/ci-generate-pr-workflow.py", "full"),
        ):
            with self.subTest(old=old, new=new), TemporaryDirectory() as tmp:
                self.repo = Path(tmp)
                self.git("init", "-q", "-b", "main")
                (self.repo / old).parent.mkdir(parents=True, exist_ok=True)
                (self.repo / old).write_text("original\n")
                self.git("add", ".")
                self.git("commit", "-qm", "base")
                base = self.git("rev-parse", "HEAD")
                self.git("switch", "-qc", "pr")
                if new is None:
                    self.git("rm", "--", old)
                elif old == new:
                    (self.repo / old).write_text("modified\n")
                    self.git("add", "--", old)
                else:
                    (self.repo / new).parent.mkdir(parents=True, exist_ok=True)
                    self.git("mv", "--", old, new)
                self.git("commit", "-qm", "PR update")
                head = self.git("rev-parse", "HEAD")
                self.git("switch", "-q", "main")
                self.git("merge", "--no-ff", "-qm", "integration", "pr")
                def scope(b, h):
                    return subprocess.run(["python3", str(SCRIPT), b, h], cwd=self.repo,
                                          text=True, capture_output=True, check=True).stdout.strip()
                self.assertEqual(scope(base, head), expected)
                self.assertEqual(scope(base, base), "unknown")  # stale head cannot qualify
                self.assertEqual(scope(head, head), "unknown")  # stale base cannot qualify
                self.assertEqual(scope("", head), "unknown")

    def test_narrowing_requires_two_positive_matching_proofs(self):
        docs = b"M\0docs/ci-policy.md\0"
        ci = b"M\0scripts/ci-change-scope.py\0"
        for pair in ((docs, b""), (b"", docs), (docs, ci), (docs + ci, docs + ci),
                     (docs, docs + b"M\0crates/local/src/lib.rs\0"),
                     (docs, docs + b"M\0docs/control-protocol.md\0")):
            with self.subTest(pair=pair):
                self.assertEqual(CLASSIFY(*pair), "full")

    def test_product_or_mixed_changes_cannot_use_d7(self):
        docs = b"docs/ci-policy.md"
        logic = b"scripts/test-ci-change-scope.py"
        native = b"crates/engine/src/lib.rs"
        web = b"apps/vectorcraft-web/src/main.rs"
        aggregate = runpy.run_path(str(SCRIPT.with_name('ci-web-first-aggregate.py')))["evaluate"]
        for paths, expected in (((native,), "native"), ((web,), "web"),
                                ((docs, native), "full"), ((logic, web), "web"),
                                ((docs, logic), "full")):
            with self.subTest(paths=paths):
                diff = b"".join(b"M\0" + path + b"\0" for path in paths)
                raw = b"".join(b":100644 100644 " + b"a"*40 + b" " + b"b"*40 + b" M\0" + path + b"\0"
                               for path in paths)
                scope = CLASSIFY(diff, diff)
                self.assertEqual(scope, expected)
                self.assertEqual(D7(raw, raw), "full")
                ready = dict(EVENT_NAME="pull_request", PR_ACTION="synchronize", PR_DRAFT="false",
                             PLATFORMS_RESULT="success", PLATFORMS_WEB="true", SCOPE=scope,
                             LIVE_PR_RESULT="success", FAST_RESULT="skipped", AFFINITY_RESULT="skipped",
                             GATE_RESULT="success", WEB_RESULT="success", D7_RESULT="skipped")
                self.assertEqual(aggregate(ready), [])
                for leg in ("GATE_RESULT", "WEB_RESULT"):
                    self.assertTrue(aggregate(ready | {leg: "skipped"}))
                self.assertTrue(aggregate(ready | {"PLATFORMS_WEB": "false", "GATE_RESULT": "skipped",
                                                  "WEB_RESULT": "skipped", "D7_RESULT": "success"}))

    def test_base_owned_proof_is_independent_and_binds_blob_pairs(self):
        raw = b':100644 100644 ' + b'a'*40 + b' ' + b'b'*40 + b' M\0'
        docs = raw + b'docs/ci-policy.md\0'
        ci = raw + b'scripts/ci-change-scope.py\0'
        self.assertEqual(D7(docs, docs), 'docs')
        self.assertEqual(D7(ci, ci), 'ci-logic')
        for pr, integration in ((docs, b''), (docs, docs.replace(b'b'*40, b'c'*40)),
                                (ci, ci + docs), (ci + docs, ci + docs),
                                (docs, docs.replace(b'100644', b'100755', 1)),
                                (ci, ci + raw + b'crates/engine/src/lib.rs\0')):
            self.assertEqual(D7(pr, integration), 'full')

    def test_malformed_git_stream_cannot_narrow(self):
        for raw in (b"M\0docs/ci-policy.md", b"M\0", b"?\0docs/ci-policy.md\0",
                    b"R100\0docs/ci-policy.md\0docs/contributors.md\0", b"D\0../file\0"):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                CLASSIFY(raw)
        self.assertEqual(CLASSIFY(b""), "full")


if __name__ == "__main__":
    unittest.main()
