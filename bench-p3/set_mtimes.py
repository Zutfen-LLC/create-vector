#!/usr/bin/env python3
"""Set tracked-file mtimes to the HEAD commit time (cache freshness parity).

Cargo fingerprints compare source mtimes with the build that produced a
restored cache entry. Production pairing (restore-mtimes) normalizes
checkout mtimes so an unchanged tree stays fresh on a new runner.
Run in every P3 job after checkout; a patched file afterwards keeps
its patch-time mtime and correctly rebuilds.
"""
import os
import subprocess
import sys


def main():
    root = sys.argv[1] if len(sys.argv) > 1 else "."
    commit_time = int(subprocess.check_output(
        ["git", "-C", root, "show", "-s", "--format=%ct", "HEAD"], text=True).strip())
    files = subprocess.check_output(
        ["git", "-C", root, "ls-files"], text=True).splitlines()
    for rel in files:
        p = os.path.join(root, rel)
        if os.path.isfile(p) and not os.path.islink(p):
            os.utime(p, (commit_time, commit_time))
    print(f"mtimes set to HEAD commit time {commit_time} for {len(files)} files")


if __name__ == "__main__":
    main()
