#!/usr/bin/env python3
"""Shared measurement helpers for CREATE-060-P1 (stdlib only)."""
import datetime
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path


def iso_now():
    return (
        datetime.datetime.now(datetime.timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def _tree_rss(root_pid):
    """Return (sum_rss_bytes, max_rss_bytes, sum_swap_bytes, process_count) for root + descendants."""
    ppids = {}
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        pid = int(name)
        try:
            with open(f"/proc/{pid}/stat", "rb") as fh:
                data = fh.read().decode("latin1")
            rparen = data.rfind(")")
            rest = data[rparen + 2 :].split()
            ppids[pid] = int(rest[1])
        except (OSError, ValueError, IndexError):
            continue
    children = {}
    for pid, ppid in ppids.items():
        children.setdefault(ppid, []).append(pid)
    stack = [root_pid]
    seen = set()
    rss_sum = rss_max = swap_sum = count = 0
    while stack:
        pid = stack.pop()
        if pid in seen:
            continue
        seen.add(pid)
        stack.extend(children.get(pid, ()))
        try:
            rss = swap = 0
            with open(f"/proc/{pid}/status", "r", encoding="latin1") as fh:
                for line in fh:
                    if line.startswith("VmRSS:"):
                        rss = int(line.split()[1]) * 1024
                    elif line.startswith("VmSwap:"):
                        swap = int(line.split()[1]) * 1024
        except (OSError, ValueError):
            continue
        rss_sum += rss
        swap_sum += swap
        rss_max = max(rss_max, rss)
        count += 1
    return rss_sum, rss_max, swap_sum, count


def run_measured(cmd, log_path, out_json=None, cwd=None, env=None, interval=0.5, echo=False):
    """Run cmd, timestamp-prefix and tee output to log_path, sample process-tree memory."""
    log_path = Path(log_path)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    start_mono = time.monotonic()
    start_iso = iso_now()
    start_epoch = time.time()
    proc = subprocess.Popen(
        cmd,
        cwd=cwd,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        bufsize=0,
    )
    fh = open(log_path, "wb", buffering=0)

    def write_line(raw):
        ts = iso_now().encode() + b" "
        out = ts + raw
        fh.write(out)
        if echo:
            try:
                sys.stdout.buffer.write(out)
                sys.stdout.buffer.flush()
            except Exception:
                pass

    def reader():
        buf = b""
        try:
            while True:
                chunk = proc.stdout.read(4096)
                if not chunk:
                    break
                buf += chunk
                while True:
                    nl = buf.find(b"\n")
                    cr = buf.find(b"\r")
                    if nl == -1 and cr == -1:
                        break
                    if nl == -1:
                        idx = cr
                    elif cr == -1:
                        idx = nl
                    else:
                        idx = min(nl, cr)
                    line = buf[:idx]
                    buf = buf[idx + 1 :]
                    write_line(line + b"\n")
            if buf:
                write_line(buf + b"\n")
        finally:
            try:
                fh.close()
            except Exception:
                pass

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()
    peak_sum = peak_max = peak_swap = 0
    peak_count = 0
    while proc.poll() is None:
        try:
            rss_sum, rss_max, swap_sum, count = _tree_rss(proc.pid)
            peak_sum = max(peak_sum, rss_sum)
            peak_max = max(peak_max, rss_max)
            peak_swap = max(peak_swap, swap_sum)
            peak_count = max(peak_count, count)
        except Exception:
            pass
        time.sleep(interval)
    rc = proc.wait()
    thread.join(timeout=10)
    end_mono = time.monotonic()
    end_iso = iso_now()
    end_epoch = time.time()
    result = {
        "command": cmd,
        "cwd": cwd or os.getcwd(),
        "start_iso": start_iso,
        "end_iso": end_iso,
        "start_epoch": start_epoch,
        "end_epoch": end_epoch,
        "wall_s": round(end_mono - start_mono, 3),
        "exit_code": rc,
        "peak_tree_rss_bytes": peak_sum,
        "peak_process_rss_bytes": peak_max,
        "peak_tree_swap_bytes": peak_swap,
        "peak_process_count": peak_count,
        "log_path": str(log_path),
    }
    if out_json:
        Path(out_json).parent.mkdir(parents=True, exist_ok=True)
        Path(out_json).write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(result, sort_keys=True), flush=True)
    return result
