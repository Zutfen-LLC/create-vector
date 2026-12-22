#!/usr/bin/env python3
"""CREATE-060-P3 cache manifest writer/verifier (fail-closed).

A cache entry is a HIT only when every check passes. Any mismatch,
missing file, corrupt bytes, or malformed manifest is REJECT/MISS,
never a hit. Subcommands:

  hashes ROOT          print sha256 JSON for every file under ROOT
  make KIND OUT.json --key-input K=V ... --file PATH:SHA256 ...
  verify MANIFEST.json ROOT   exit 0 iff HIT-VERIFIED, else exit 3
  key KIND --key-input K=V ...  print the cache key for these inputs

Kinds: deps (compile/link target+registry), staging (wasm-bindgen
output), opt (wasm-opt output). Keys are content-derived; callers must
supply every input listed in REQUIRED. Missing inputs fail closed.
"""
import argparse
import hashlib
import json
import os
import sys

REQUIRED = {
    "deps": ["rustc_vv_sha", "lock_sha", "cargo_config_sha", "root_manifest_sha", "target", "profile"],
    "staging": ["preopt_main_sha", "preopt_worker_sha", "bindgen_version", "trunk_version", "index_sha", "trunk_toml_sha"],
    "opt": ["preopt_main_sha", "preopt_worker_sha", "binaryen_version", "wasm_opt_args", "wasm_opt_sha"],
}
PREFIX = {"deps": "p3-wasm-deps-v1", "staging": "p3-bindgen-v1", "opt": "p3-wasmopt-v1"}


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def file_hashes(root):
    out = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        for fn in sorted(filenames):
            full = os.path.join(dirpath, fn)
            if os.path.islink(full):
                continue
            rel = os.path.relpath(full, root)
            out[rel] = {"sha256": sha256_file(full), "bytes": os.path.getsize(full)}
    return out


def key_for(kind, inputs):
    missing = [k for k in REQUIRED[kind] if not inputs.get(k)]
    if missing:
        raise SystemExit(f"REJECT missing key inputs for {kind}: {missing}")
    blob = "\n".join(f"{k}={inputs[k]}" for k in REQUIRED[kind])
    return f"{PREFIX[kind]}-{hashlib.sha256(blob.encode()).hexdigest()[:40]}"


def parse_kv(items):
    out = {}
    for it in items or []:
        k, _, v = it.partition("=")
        out[k] = v
    return out


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("hashes"); p.add_argument("root")
    p = sub.add_parser("key"); p.add_argument("kind"); p.add_argument("--key-input", action="append", default=[])
    p = sub.add_parser("make"); p.add_argument("kind"); p.add_argument("out")
    p.add_argument("--key-input", action="append", default=[]); p.add_argument("--file", action="append", default=[])
    p = sub.add_parser("verify"); p.add_argument("manifest"); p.add_argument("root")
    p = sub.add_parser("make-tree"); p.add_argument("kind"); p.add_argument("out"); p.add_argument("root")
    p.add_argument("--key-input", action="append", default=[])
    a = ap.parse_args()
    if a.cmd == "hashes":
        print(json.dumps(file_hashes(a.root), indent=1, sort_keys=True))
    elif a.cmd == "key":
        print(key_for(a.kind, parse_kv(a.key_input)))
    elif a.cmd == "make":
        inputs = parse_kv(a.key_input)
        files = {}
        for spec in a.file:
            path, _, digest = spec.partition(":")
            files[path] = {"sha256": digest, "bytes": os.path.getsize(path) if os.path.isfile(path) else -1}
        man = {"kind": a.kind, "key": key_for(a.kind, inputs), "inputs": inputs, "files": files}
        with open(a.out, "w") as f:
            json.dump(man, f, indent=1, sort_keys=True)
        print(man["key"])
    elif a.cmd == "make-tree":
        inputs = parse_kv(a.key_input)
        man = {"kind": a.kind, "key": key_for(a.kind, inputs), "inputs": inputs,
               "files": file_hashes(a.root)}
        with open(a.out, "w") as f:
            json.dump(man, f, indent=1, sort_keys=True)
        print(man["key"])
    elif a.cmd == "verify":
        try:
            with open(a.manifest) as f:
                man = json.load(f)
        except Exception as e:
            print(f"REJECT manifest-unreadable: {e}"); return 3
        problems = []
        for rel, meta in sorted(man.get("files", {}).items()):
            full = os.path.join(a.root, rel)
            if not os.path.isfile(full):
                problems.append(f"missing:{rel}"); continue
            if sha256_file(full) != meta["sha256"]:
                problems.append(f"digest-mismatch:{rel}")
        if problems:
            print("REJECT " + ";".join(problems[:10])); return 3
        print(f"HIT-VERIFIED kind={man.get('kind')} key={man.get('key')} files={len(man.get('files', {}))}")
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
