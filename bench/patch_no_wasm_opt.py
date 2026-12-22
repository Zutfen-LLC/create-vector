#!/usr/bin/env python3
"""Arm B index.html transform: disable only Trunk's wasm-opt step.

Trunk's index.html carries data-wasm-opt="z" on both rust links.  Setting the
level to "0" makes Trunk skip wasm-opt completely
(src/pipelines/rust/mod.rs: WasmOptLevel::Off), while keeping the release
cargo build, wasm-bindgen, post_build fonts hook and packaging identical.
"""
import argparse
import hashlib
import json
from pathlib import Path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("index_html")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    p = Path(args.index_html)
    old = p.read_text(encoding="utf-8")
    count = old.count('data-wasm-opt="z"')
    if count != 2:
        raise SystemExit(f"expected 2 data-wasm-opt=\"z\" attrs, found {count}")
    new = old.replace('data-wasm-opt="z"', 'data-wasm-opt="0"')
    p.write_text(new, encoding="utf-8")
    record = {
        "path": args.index_html,
        "replaced": count,
        "old_sha256": hashlib.sha256(old.encode()).hexdigest(),
        "new_sha256": hashlib.sha256(new.encode()).hexdigest(),
        "transform": 'data-wasm-opt="z" -> data-wasm-opt="0" on both Trunk rust links',
    }
    Path(args.out).write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(record, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
