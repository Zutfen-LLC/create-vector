#!/usr/bin/env python3
"""Run one command and write a timestamped log + measured JSON result."""
import argparse
import sys

from benchlib import run_measured


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--log", required=True)
    ap.add_argument("--cwd", default=None)
    ap.add_argument("--interval", type=float, default=0.5)
    ap.add_argument("--echo", action="store_true")
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    args = ap.parse_args()
    cmd = args.cmd[1:] if args.cmd[:1] == ["--"] else args.cmd
    if not cmd:
        raise SystemExit("missing command")
    result = run_measured(
        cmd,
        args.log,
        args.out,
        cwd=args.cwd,
        interval=args.interval,
        echo=args.echo,
    )
    return result["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
