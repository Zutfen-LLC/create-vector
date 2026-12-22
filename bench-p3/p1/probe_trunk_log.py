#!/usr/bin/env python3
"""Extract stage boundaries from a timestamp-prefixed Trunk debug log."""
import argparse
import datetime
import json
import re
from pathlib import Path

ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
PREFIX = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z)\s+(.*)$")


def parse_ts(text):
    return datetime.datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()


def parse_log(path):
    events = []
    for raw in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
        line = ANSI.sub("", raw)
        m = PREFIX.match(line)
        if not m:
            continue
        ts_text, rest = m.groups()
        try:
            ts = parse_ts(ts_text)
        except ValueError:
            continue
        events.append({"ts": ts, "ts_text": ts_text, "line": rest})
    return events


def find_events(events, kind):
    out = []
    for e in events:
        line = e["line"]
        if kind == "build_start":
            m = re.search(r"DEBUG building (\S+)$", line)
            if m:
                out.append((e["ts"], m.group(1)))
        elif kind == "cargo_artifacts":
            if "DEBUG fetching cargo artifacts" in line:
                out.append((e["ts"], None))
        elif kind == "bindgen_start":
            m = re.search(r"DEBUG calling wasm-bindgen for (\S+)", line)
            if m:
                out.append((e["ts"], m.group(1)))
        elif kind == "bindgen_cmd_end":
            if "DEBUG copying generated wasm-bindgen artifacts" in line:
                out.append((e["ts"], None))
        elif kind == "wasm_opt_start":
            if "DEBUG calling wasm-opt" in line:
                out.append((e["ts"], None))
        elif kind == "wasm_opt_cmd_end":
            m = re.search(r"DEBUG copying generated wasm-opt artifact from", line)
            if m:
                out.append((e["ts"], None))
        elif kind == "rust_complete":
            if "DEBUG rust build complete" in line:
                out.append((e["ts"], None))
        elif kind == "hook_spawn":
            if "INFO spawning hook stage=PostBuild" in line or "INFO spawned hook cargo" in line:
                out.append((e["ts"], None))
        elif kind == "hook_finish":
            if "INFO finished hook cargo" in line:
                out.append((e["ts"], None))
        elif kind == "apply_start":
            if "INFO applying new distribution" in line:
                out.append((e["ts"], None))
        elif kind == "apply_end":
            if "INFO ✅ success" in line or "INFO success" in line:
                out.append((e["ts"], None))
        elif kind == "cargo_finished":
            m = re.search(r"Finished `([^`]+)` profile.*? in (.+)$", line)
            if m:
                out.append((e["ts"], m.group(1), m.group(2)))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("log")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    events = parse_log(args.log)
    names = [
        "build_start",
        "cargo_artifacts",
        "cargo_finished",
        "bindgen_start",
        "bindgen_cmd_end",
        "wasm_opt_start",
        "wasm_opt_cmd_end",
        "rust_complete",
        "hook_spawn",
        "hook_finish",
        "apply_start",
        "apply_end",
    ]
    found = {name: find_events(events, name) for name in names}

    def span(start_ts, end_ts):
        if start_ts is None or end_ts is None or end_ts < start_ts:
            return None
        return {
            "start_ts": datetime.datetime.fromtimestamp(start_ts, datetime.timezone.utc)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z"),
            "end_ts": datetime.datetime.fromtimestamp(end_ts, datetime.timezone.utc)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z"),
            "wall_s": round(end_ts - start_ts, 3),
        }

    def first(name):
        return found[name][0][0] if found[name] else None

    def last(name):
        return found[name][-1][0] if found[name] else None

    bindgen_end = first("wasm_opt_start") if found["wasm_opt_start"] else last("rust_complete")
    phases = {
        "cargo_compile_link": span(first("build_start"), last("cargo_artifacts")),
        "wasm_bindgen_and_staging": span(first("bindgen_start"), bindgen_end),
        "wasm_opt": span(first("wasm_opt_start"), last("wasm_opt_cmd_end")),
        "post_pipeline_finalize": span(last("rust_complete"), first("hook_spawn")),
        "fonts_post_build_hook": span(first("hook_spawn"), last("hook_finish")),
        "apply_distribution": span(first("apply_start"), last("apply_end")),
    }
    result = {
        "log": args.log,
        "phases": phases,
        "events": {
            k: [
                {
                    "ts": datetime.datetime.fromtimestamp(v[0], datetime.timezone.utc)
                    .isoformat(timespec="milliseconds")
                    .replace("+00:00", "Z"),
                    "detail": v[1:],
                }
                for v in vals
            ]
            for k, vals in found.items()
        },
    }
    Path(args.out).write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(result["phases"], indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
