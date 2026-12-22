#!/usr/bin/env python3
"""Arm B -> Arm A reconstruction: run production wasm-opt -Oz on the verified
pre-optimization wasm-bindgen intermediate, update the Trunk SRI preload in
index.html, and replace the site's wasm files.  Matches Trunk 0.21.14's
src/pipelines/rust/mod.rs wasm_opt_build() call: wasm-opt --output=<out> -Oz <in>.
"""
import argparse
import base64
import hashlib
import json
import re
import shutil
from pathlib import Path

from benchlib import run_measured


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", required=True)
    ap.add_argument("--wasm-opt", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--log-dir", required=True)
    ap.add_argument("--wasm-opt-sha256", default="")
    args = ap.parse_args()
    site = Path(args.site)
    out_dir = Path(args.out_dir)
    log_dir = Path(args.log_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    log_dir.mkdir(parents=True, exist_ok=True)

    mains = sorted(site.glob("vectorcraft-web-*_bg.wasm"))
    worker = site / "vectorcraft-plugin-worker_bg.wasm"
    if len(mains) != 1 or not worker.is_file():
        raise SystemExit(f"expected one main wasm and one worker wasm, got {mains} worker={worker}")
    targets = [("main", mains[0]), ("worker", worker)]
    result = {
        "wasm_opt": args.wasm_opt,
        "wasm_opt_sha256": args.wasm_opt_sha256,
        "site": str(site),
        "outputs": {},
        "site_digests_before": {},
        "site_digests_after": {},
    }
    def manifest(root):
        entries = {}
        for p in sorted(root.rglob("*")):
            if p.is_file():
                entries[p.relative_to(root).as_posix()] = {
                    "sha256": sha256(p),
                    "bytes": p.stat().st_size,
                }
        return entries

    result["site_manifest_before"] = manifest(site)
    for label, path in targets:
        result["site_digests_before"][path.name] = {
            "sha256": sha256(path),
            "bytes": path.stat().st_size,
        }
        target_out = out_dir / path.name
        log = log_dir / f"wasm-opt-{label}.log"
        measured = run_measured(
            [args.wasm_opt, f"--output={target_out}", "-Oz", str(path)],
            log,
            log_dir / f"wasm-opt-{label}.json",
        )
        if measured["exit_code"] != 0:
            raise SystemExit(f"wasm-opt failed for {label}: exit {measured['exit_code']}")
        result["outputs"][label] = {
            "input_name": path.name,
            "input_sha256": result["site_digests_before"][path.name]["sha256"],
            "input_bytes": result["site_digests_before"][path.name]["bytes"],
            "output_sha256": sha256(target_out),
            "output_bytes": target_out.stat().st_size,
            "optimizer_wall_s": measured["wall_s"],
            "optimizer_peak_tree_rss_bytes": measured["peak_tree_rss_bytes"],
            "optimizer_peak_process_rss_bytes": measured["peak_process_rss_bytes"],
            "optimizer_start_iso": measured["start_iso"],
            "optimizer_end_iso": measured["end_iso"],
        }
        # Trunk copies the optimized output over the staging wasm file.
        shutil.copyfile(target_out, path)

    # Trunk's final_digest() records sha384 SRI over the post-wasm-opt wasm and
    # injects it into the preload link.  B's index.html carries the pre-opt SRI.
    main_name = targets[0][1].name
    optimized = out_dir / main_name
    digest = base64.b64encode(hashlib.sha384(optimized.read_bytes()).digest()).decode()
    integrity = f"sha384-{digest}"
    index = site / "index.html"
    html = index.read_text(encoding="utf-8")
    pattern = re.compile(
        r'(<link rel="preload" href="\./' + re.escape(main_name) + r'" crossorigin="anonymous" integrity=")(sha384-[A-Za-z0-9+/=]+)(" as="fetch" type="application/wasm">)'
    )
    matches = pattern.findall(html)
    if len(matches) != 1:
        raise SystemExit(f"expected exactly one wasm preload SRI link for {main_name}, found {len(matches)}")
    old_integrity = matches[0][1]
    html_new = pattern.sub(lambda m: m.group(1) + integrity + m.group(3), html)
    index.write_text(html_new, encoding="utf-8")
    result["index_html"] = {
        "old_wasm_sri": old_integrity,
        "new_wasm_sri": integrity,
        "old_sha256": hashlib.sha256(html.encode()).hexdigest(),
        "new_sha256": hashlib.sha256(html_new.encode()).hexdigest(),
    }
    result["site_manifest_after"] = manifest(site)
    before = result["site_manifest_before"]
    after = result["site_manifest_after"]
    result["changed_site_files"] = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
    Path(args.out).write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
