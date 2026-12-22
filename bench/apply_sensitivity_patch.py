#!/usr/bin/env python3
"""Apply the benchmark-only changed-product sensitivity input to the workspace.

This is not a proposed product change.  It changes the default CharStyle text
size (12 -> 13 pt) in crates/doc/src/text/char_style.rs, so a fresh browser
journey on that build must observe the changed default through the real
editing UI and native save output.
"""
import argparse
import difflib
import hashlib
import json
from pathlib import Path

OLD = "            size: 12.0,\n"
NEW = "            size: 13.0,\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("path", nargs="?", default="crates/doc/src/text/char_style.rs")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    p = Path(args.path)
    old = p.read_text(encoding="utf-8")
    if old.count(OLD) != 1:
        raise SystemExit(f"expected exactly one sensitivity target line, found {old.count(OLD)}")
    new = old.replace(OLD, NEW, 1)
    p.write_text(new, encoding="utf-8")
    diff = "".join(
        difflib.unified_diff(
            old.splitlines(keepends=True),
            new.splitlines(keepends=True),
            fromfile=f"a/{args.path}",
            tofile=f"b/{args.path}",
        )
    )
    record = {
        "path": args.path,
        "minimal_old_sha256": hashlib.sha256(old.encode()).hexdigest(),
        "minimal_new_sha256": hashlib.sha256(new.encode()).hexdigest(),
        "change": "default CharStyle size 12.0 -> 13.0 (benchmark-only sensitivity input)",
        "diff": diff,
        "diff_sha256": hashlib.sha256(diff.encode()).hexdigest(),
    }
    Path(args.out).write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(record, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
