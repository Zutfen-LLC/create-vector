#!/usr/bin/env python3
"""Validate a VectorCraft release ZIP and record sizes, digests and integrity checks."""
import argparse
import gzip
import hashlib
import io
import json
import sys
from pathlib import Path, PurePosixPath
from zipfile import ZipFile

NOTICES = (
    "README.md",
    "LICENSE",
    "LICENSE-MIT",
    "LICENSE-APACHE",
    "COPYRIGHT",
    "NOTICE",
    "ATTRIBUTION.md",
    "ASSETS.md",
)
EXCLUDED_NOTICE = "ATTRIBUTION.md"
LIMIT = 104857600


class Counter(io.RawIOBase):
    def __init__(self):
        self.count = 0

    def writable(self):
        return True

    def write(self, b):
        self.count += len(b)
        return len(b)


def gzip9_size(stream):
    sink = Counter()
    with gzip.GzipFile(fileobj=sink, mode="wb", compresslevel=9, mtime=0) as gz:
        while True:
            chunk = stream.read(1 << 20)
            if not chunk:
                break
            gz.write(chunk)
    return sink.count


def sha256_stream(stream):
    h = hashlib.sha256()
    while True:
        chunk = stream.read(1 << 20)
        if not chunk:
            break
        h.update(chunk)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("zip")
    ap.add_argument("--out", required=True)
    ap.add_argument("--enforce-limit", action="store_true")
    args = ap.parse_args()
    zip_path = Path(args.zip)
    result = {
        "zip": str(zip_path),
        "zip_bytes": zip_path.stat().st_size,
        "zip_sha256": hashlib.sha256(zip_path.read_bytes()).hexdigest(),
        "checks": [],
        "files": [],
    }

    def check(name, ok, detail=""):
        result["checks"].append({"name": name, "ok": bool(ok), "detail": str(detail)})
        print(f"[{'PASS' if ok else 'FAIL'}] {name} {detail}", flush=True)

    check("zip_size_limit_100mib", result["zip_bytes"] <= LIMIT, f"{result['zip_bytes']} bytes")
    result["within_100mib"] = result["zip_bytes"] <= LIMIT

    with ZipFile(zip_path) as archive:
        bad = archive.testzip()
        check("unzip_integrity", bad is None, f"first_bad={bad}")
        members = archive.namelist()
        files = [m for m in members if not m.endswith("/")]
        check("no_duplicate_members", len(files) == len(set(files)), f"{len(files)} files")
        roots = {PurePosixPath(m).parts[0] for m in files}
        root = roots.pop() if len(roots) == 1 else ""
        check("single_package_root", root.startswith("vectorcraft-web-"), root)
        safe = True
        for member in files:
            p = PurePosixPath(member)
            if p.is_absolute() or p.parts[0] != root or len(p.parts) < 2 or ".." in p.parts or "\\" in member:
                safe = False
                break
        check("member_paths_safe", safe, f"root={root}")

        notices = [Path(n) for n in NOTICES if n != EXCLUDED_NOTICE and Path(n).is_file()]
        notices.extend(p for p in Path("licenses").rglob("*") if p.is_file()) if Path("licenses").is_dir() else []
        missing = [str(n) for n in notices if archive.read(f"{root}/{n.as_posix()}") != n.read_bytes()]
        check("source_notices_bytes", not missing and bool(notices), f"notices={len(notices)} mismatched={missing}")

        wasm_entries = []
        for member in files:
            info = archive.getinfo(member)
            entry = {"name": member, "size": info.file_size}
            if member.endswith(".wasm") or member.endswith(".js") or member.endswith("index.html"):
                entry["sha256"] = sha256_stream(archive.open(member))
            if member.endswith(".wasm"):
                entry["gzip9_size"] = gzip9_size(archive.open(member))
                wasm_entries.append(entry)
            result["files"].append(entry)

    check("wasm_members_present", len(wasm_entries) == 2, [w["name"] for w in wasm_entries])
    main_wasms = [w for w in wasm_entries if PurePosixPath(w["name"]).name.startswith("vectorcraft-web-")]
    worker_wasms = [w for w in wasm_entries if PurePosixPath(w["name"]).name.startswith("vectorcraft-plugin-worker")]
    result["main_wasm"] = main_wasms[0] if len(main_wasms) == 1 else None
    result["worker_wasm"] = worker_wasms[0] if len(worker_wasms) == 1 else None
    result["file_count"] = len(result["files"])
    result["uncompressed_total_bytes"] = sum(f["size"] for f in result["files"])
    result["production_distributable"] = bool(result["within_100mib"])

    Path(args.out).write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    failed = [c for c in result["checks"] if not c["ok"] and not (c["name"] == "zip_size_limit_100mib" and not args.enforce_limit)]
    size_failed = args.enforce_limit and not result["within_100mib"]
    if failed or size_failed:
        print(f"verification failed: {failed}; size_failed={size_failed}", file=sys.stderr)
        return 1
    print(
        f"verified: zip_bytes={result['zip_bytes']} files={result['file_count']} "
        f"uncompressed={result['uncompressed_total_bytes']} "
        f"main_wasm={result['main_wasm']['size'] if result['main_wasm'] else None}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
