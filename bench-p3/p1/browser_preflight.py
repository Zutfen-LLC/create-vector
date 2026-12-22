#!/usr/bin/env python3
"""Early preflight: prove the Playwright/Chrome browser harness can launch."""
import argparse
import json
from pathlib import Path

from browser_common import launch
from playwright.sync_api import sync_playwright


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--chrome", default=None)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    with sync_playwright() as p:
        browser = launch(p, args.chrome, headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.set_content("<canvas id='c' width='4' height='4'></canvas>")
        width = page.evaluate("document.querySelector('#c').width")
        version = browser.version
        browser.close()
    result = {"ok": width == 4, "browser_version": version, "canvas_width": width}
    Path(args.out).write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
