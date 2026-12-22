#!/usr/bin/env python3
"""Shared Playwright/Chrome setup for the packaged subpath browser checks."""
import os
import shutil
from pathlib import Path


def resolve_chrome(chrome=None):
    if chrome:
        return {"executable_path": str(chrome)}
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        found = shutil.which(name)
        if found:
            return {"executable_path": found}
    for candidate in (
        "/opt/google/chrome/chrome",
        "/usr/bin/google-chrome",
        "/usr/bin/google-chrome-stable",
    ):
        if Path(candidate).exists():
            return {"executable_path": candidate}
    return {"channel": "chrome"}


CHROMIUM_ARGS = [
    "--no-sandbox",
    "--disable-dev-shm-usage",
    "--use-angle=swiftshader",
    "--enable-unsafe-swiftshader",
    "--window-size=1440,900",
]


def launch(p, chrome=None, headless=True):
    opts = resolve_chrome(chrome)
    return p.chromium.launch(headless=headless, args=CHROMIUM_ARGS, **opts)
