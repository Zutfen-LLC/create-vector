#!/usr/bin/env python3
"""Apply the previous main commit's D7 policy to the complete push tree delta."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

REPOSITORY = 'Zutfen-LLC/create-vector'
REPOSITORY_ID = 1498340320
PROOF_PATH = b'scripts/ci-d7-proof.py'
NARROW = ('docs', 'ci-logic')


def git(*args, data=None):
    return subprocess.check_output(['git', *args], input=data, timeout=30,
                                   env=dict(os.environ, GIT_NO_REPLACE_OBJECTS='1'))


def sha(value):
    return isinstance(value, str) and re.fullmatch('[0-9a-f]{40}', value) and value != '0' * 40


def read_target():
    event = json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_bytes())
    repository = event['repository']
    after = event['after']
    if (os.environ['GITHUB_EVENT_NAME'] != 'push' or event['ref'] != 'refs/heads/main'
            or repository['full_name'] != REPOSITORY or repository['id'] != REPOSITORY_ID
            or not sha(after) or after != os.environ['GITHUB_SHA']
            or git('cat-file', '-t', after) != b'commit\n'
            or git('rev-parse', '--verify', 'HEAD').strip() != after.encode()):
        raise ValueError('repository, ref, event or checkout identity mismatch')
    return event


def classify(event):
    before, after = event.get('before'), event['after']
    if (any(event.get(key) is not False for key in ('forced', 'created', 'deleted')) or not sha(before)
            or git('rev-parse', '--is-shallow-repository') != b'false\n'
            or git('cat-file', '-t', before) != b'commit\n'):
        return 'full'
    git('merge-base', '--is-ancestor', before, after)
    entry = git('ls-tree', '-z', before, '--', PROOF_PATH)
    source = re.fullmatch(rb'100(?:644|755) blob ([0-9a-f]{40})\t' + re.escape(PROOF_PATH) + rb'\0', entry)
    if not source:
        return 'full'
    namespace: dict = {'__name__': 'trusted_d7_proof'}
    exec(compile(git('cat-file', 'blob', source[1]), f'{before}:{PROOF_PATH.decode()}', 'exec'), namespace)
    delta = git('diff', '--no-ext-diff', '--no-textconv', '--ignore-submodules=none',
                '--no-renames', '--raw', '--no-abbrev', '-r', '-z', before, after, '--')
    # Ready PRs compare two deltas. A push has one authoritative delta, not a PR;
    # reuse the trusted byte-level change/allowlist predicate without any PR inputs.
    predicate = namespace.get('classify')
    if not callable(predicate):
        return 'full'
    scope = predicate(delta, delta)
    if scope not in NARROW:
        return 'full'
    fields = delta.split(b'\0')
    oids = sorted({oid for meta in fields[:-1:2] for oid in meta.split()[2:4]})
    # A regular-file mode is insufficient if the object itself is malformed or missing.
    objects = git('cat-file', '--batch-check=%(objectname) %(objecttype)', data=b'\n'.join(oids) + b'\n')
    if not oids or objects.splitlines() != [oid + b' blob' for oid in oids]:
        return 'full'
    print(f'Proved {scope} for {before} -> {after}: {fields[1:-1:2]!r}', file=sys.stderr)
    return scope


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--verify-target', action='store_true')
    modes.add_argument('--validate-d7', choices=NARROW)
    args = parser.parse_args()
    try:
        event = read_target()
    except (OSError, KeyError, TypeError, ValueError, subprocess.SubprocessError) as exc:
        sys.exit(f'Cannot establish main push target: {exc}')
    if args.verify_target:
        return
    try:
        scope = classify(event)
    except (OSError, KeyError, TypeError, ValueError, SyntaxError, subprocess.SubprocessError) as exc:
        print(f'Uncertain main push classification: {exc}', file=sys.stderr)
        scope = 'full'
    if args.validate_d7:
        if scope != args.validate_d7:
            sys.exit('Main D7 evidence did not reproduce the selected scope')
        subprocess.run(['git', 'diff', '--no-ext-diff', '--no-textconv', '--check',
                        event['before'], event['after'], '--'], check=True,
                       env=dict(os.environ, GIT_NO_REPLACE_OBJECTS='1'), timeout=30)
    else:
        print(scope)


if __name__ == '__main__':
    main()
