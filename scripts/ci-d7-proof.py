#!/usr/bin/env python3
"""Independent D7 proof. CI executes only the version from the exact main base."""
import re
import subprocess
import sys

DOCS = {b'docs/ci-policy.md', b'docs/contributors.md'}
CI = {b'scripts/ci-change-scope.py', b'scripts/test-ci-change-scope.py',
      b'scripts/ci-web-first-aggregate.py', b'scripts/test-ci-web-first-aggregate.py',
      b'scripts/test-ci-web-first-triggers.py'}
RAW = re.compile(rb':(100644|100755) \1 ([0-9a-f]{40}) ([0-9a-f]{40}) M')


def git(*args):
    return subprocess.check_output(['git', *args], timeout=30)


def classify(pr, integration):
    if not pr or pr != integration:
        return 'full'
    fields = pr.split(b'\0')
    if fields[-1] or len(fields) % 2 != 1:
        return 'full'
    paths = set()
    for meta, path in zip(fields[:-1:2], fields[1:-1:2], strict=True):
        match = RAW.fullmatch(meta)
        if not match or match[2] == match[3] or path in paths:
            return 'full'
        paths.add(path)
    if paths and paths <= DOCS:
        return 'docs'
    if paths and paths <= CI:
        return 'ci-logic'
    return 'full'


def proof(base, head, integration):
    if not all(re.fullmatch('[0-9a-f]{40}', val) for val in (base, head, integration)):
        return 'full'
    if git('rev-list', '--parents', '-n1', 'HEAD').decode('ascii').split() != [integration, base, head]:
        return 'full'
    ancestors = git('merge-base', '--all', base, head).decode('ascii').split()
    if len(ancestors) != 1:
        return 'full'
    args = ('diff', '--no-ext-diff', '--no-renames', '--raw', '--no-abbrev', '-z')
    return classify(git(*args, ancestors[0], head, '--'), git(*args, base, integration, '--'))


if __name__ == '__main__':
    try:
        print(proof(*sys.argv[1:]))
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        print('full')
