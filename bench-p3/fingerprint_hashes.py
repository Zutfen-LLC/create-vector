#!/usr/bin/env python3
"""Hash cargo fingerprint files under release/build/<crate>/<hash>/fingerprint/.

Cargo 1.100.0 layout (verified locally): per-unit dirs
release/build/<crate-name>/<hash>/{fingerprint,out}. Prints JSON
{relative/path: sha256} sorted. Usage: fingerprint_hashes.py RELEASE_DIR
"""
import hashlib
import json
import os
import sys


def main():
    release = sys.argv[1]
    build = os.path.join(release, "build")
    out = {}
    if os.path.isdir(build):
        for crate in sorted(os.listdir(build)):
            cdir = os.path.join(build, crate)
            if not os.path.isdir(cdir):
                continue
            for unit in sorted(os.listdir(cdir)):
                fp = os.path.join(cdir, unit, "fingerprint")
                if not os.path.isdir(fp):
                    continue
                for dp, _, fns in os.walk(fp):
                    for fn in sorted(fns):
                        full = os.path.join(dp, fn)
                        h = hashlib.sha256()
                        with open(full, "rb") as f:
                            for chunk in iter(lambda: f.read(1 << 20), b""):
                                h.update(chunk)
                        out[os.path.relpath(full, release)] = h.hexdigest()
    print(json.dumps(out, indent=1, sort_keys=True))


if __name__ == "__main__":
    main()
