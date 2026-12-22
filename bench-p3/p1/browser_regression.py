#!/usr/bin/env python3
"""Representative packaged VectorCraft editing/rendering regression in Chrome.

Unpacks a release ZIP to the same /ci/qualification/editor/ subpath used by
scripts/ci-smoke-web-package.py, boots it with ?webgl under headless Chrome
(SwiftShader), then drives the real canvas UI at 1440x900: new Letter document,
rectangle, cmyk red fill, overlapping ellipse, editable point text, move, undo,
redo, native save download, native JSON verification, SVG export verification,
and a screenshot #f2282c pixel count.  Coordinates follow CREATE-002's frozen
journey (create#10 docs/qualification/vector/scripts/qualify.py).
"""
import argparse
import hashlib
import json
import os
import shutil
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit
from zipfile import ZipFile

from PIL import Image

from browser_common import launch
from playwright.sync_api import sync_playwright

PREFIX = "/ci/qualification/editor/"
VIEW_W, VIEW_H = 1440, 900
C_NEW_FILE = (536, 177)
C_CREATE = (1091, 698)
C_RECT_TOOL = (24, 180)
C_ELLIPSE_TOOL = (24, 208)
C_TYPE_TOOL = (24, 613)
C_SELECT_TOOL = (24, 84)
C_FILL_SWATCH = (22, 811)
C_FILE_MENU = (62, 15)
C_EXPORT_ITEM = (158, 468)
C_EXPORT_SVG = (403, 522)
C_SVG_OK = (897, 807)
C_SAVE_OK = (873, 675)
DRAG_RECT_A = (360, 200, 600, 440)
DRAG_ELLIPSE_B = (500, 340, 740, 520)
TEXT_CLICK = (380, 620)
TEXT_STRING = "CREATE-060"
MOVE_FROM = (400, 260)
MOVE_TO = (440, 290)
SAVE_NAME = "create-060-test.vectorcraft"


class Handler(SimpleHTTPRequestHandler):
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".wasm": "application/wasm"}


def drag(page, x1, y1, x2, y2):
    page.mouse.move(x1, y1)
    page.mouse.down()
    steps = 14
    for i in range(1, steps + 1):
        page.mouse.move(x1 + (x2 - x1) * i / steps, y1 + (y2 - y1) * i / steps)
        page.wait_for_timeout(60)
    page.mouse.up()


def unpack(package, site):
    with ZipFile(package) as archive:
        files = [p for p in archive.namelist() if not p.endswith("/")]
        root = PurePosixPath(files[0]).parts[0] if files else ""
        if not root.startswith("vectorcraft-web-"):
            raise RuntimeError("missing package root")
        if len(set(files)) != len(files):
            raise RuntimeError("duplicate ZIP members")
        for member in files:
            path = PurePosixPath(member)
            if path.is_absolute() or path.parts[0] != root or len(path.parts) < 2 or ".." in path.parts or "\\" in member:
                raise RuntimeError(f"unsafe or unexpected package member: {member}")
            output = site.joinpath(*path.parts[1:])
            output.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(member) as src, output.open("xb") as dst:
                shutil.copyfileobj(src, dst)
    if not (site / "index.html").is_file():
        raise RuntimeError("missing package index")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--zip", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--chrome", default=None)
    ap.add_argument("--expect-text-size", type=float, default=12.0)
    ap.add_argument("--expect-text", default=TEXT_STRING)
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    downloads = out / "downloads"
    downloads.mkdir(exist_ok=True)
    checks = []
    console = []
    page_errors = []
    requests = []

    def check(name, ok, detail=""):
        checks.append({"name": name, "status": "PASS" if ok else "FAIL", "detail": str(detail)})
        print(f"[{'PASS' if ok else 'FAIL'}] {name} {detail}", flush=True)
        return bool(ok)

    with tempfile.TemporaryDirectory(prefix="create060-journey-") as temp:
        temp_path = Path(temp)
        site = temp_path / PREFIX.strip("/")
        unpack(Path(args.zip), site)
        with ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, directory=temp)) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{server.server_port}"
            url = base + PREFIX + "?webgl"
            result = {"zip": args.zip, "url": url, "expect_text_size": args.expect_text_size}
            with sync_playwright() as p:
                browser = launch(p, args.chrome, headless=True)
                result["browser_version"] = browser.version
                ctx = browser.new_context(
                    viewport={"width": VIEW_W, "height": VIEW_H}, accept_downloads=True
                )
                page = ctx.new_page()
                page.on("console", lambda m: console.append({"type": m.type, "text": m.text[:600]}))
                page.on("pageerror", lambda e: page_errors.append(str(e)[:600]))
                page.on("request", lambda r: requests.append(r.url))
                try:
                    t0 = time.monotonic()
                    page.goto(url, wait_until="load", timeout=180000)
                    page.wait_for_function(
                        """() => {
                          const c = document.getElementById('vectorcraft_canvas');
                          return !document.getElementById('vectorcraft_loading') && c && c.width > 0 && c.height > 0;
                        }""",
                        timeout=240000,
                    )
                    startup = time.monotonic() - t0
                    page.wait_for_timeout(2000)
                    result["startup_s"] = round(startup, 3)
                    reqs = page.evaluate(
                        "() => performance.getEntriesByType('resource').map(r => ({name: r.name, transfer: r.transferSize, encoded: r.encodedBodySize, decoded: r.decodedBodySize}))"
                    )
                    fetched = [urlsplit(r["name"]) for r in reqs]
                    result["resource_count"] = len(fetched)
                    result["wasm_resources"] = [r["name"] for r in reqs if ".wasm" in r["name"]]
                    result["transferred_bytes"] = sum((r.get("transfer") or 0) for r in reqs)
                    result["decoded_bytes"] = sum((r.get("decoded") or 0) for r in reqs)
                    result["canvas_size"] = page.evaluate(
                        "() => { const c = document.getElementById('vectorcraft_canvas'); return [c.width, c.height]; }"
                    )
                    check("packaged_subpath_startup", True, f"{startup:.1f}s canvas={result['canvas_size']}")
                    check(
                        "subpath_requests_only",
                        all(u.path.startswith(PREFIX) for u in fetched),
                        f"{len(fetched)} resources",
                    )
                    check("browser_fetched_packaged_wasm", bool(result["wasm_resources"]), result["wasm_resources"])

                    # New document + rectangle
                    page.mouse.click(*C_NEW_FILE)
                    page.wait_for_timeout(1200)
                    page.mouse.click(*C_CREATE)
                    page.wait_for_timeout(2500)
                    page.mouse.click(*C_RECT_TOOL)
                    page.wait_for_timeout(500)
                    drag(page, *DRAG_RECT_A)
                    page.wait_for_timeout(1000)
                    page.screenshot(path=str(out / "stage-03-rect.png"))

                    # CMYK red fill via hex field
                    page.mouse.dblclick(*C_FILL_SWATCH)
                    page.wait_for_timeout(1500)
                    page.keyboard.press("Control+a")
                    page.keyboard.type("ff0000", delay=60)
                    page.keyboard.press("Enter")
                    page.wait_for_timeout(1200)

                    # Ellipse
                    page.mouse.click(*C_ELLIPSE_TOOL)
                    page.wait_for_timeout(500)
                    drag(page, *DRAG_ELLIPSE_B)
                    page.wait_for_timeout(1000)

                    # Point text
                    page.mouse.click(*C_TYPE_TOOL)
                    page.wait_for_timeout(500)
                    page.mouse.click(*TEXT_CLICK)
                    page.wait_for_timeout(700)
                    page.keyboard.type(args.expect_text, delay=80)
                    page.wait_for_timeout(1000)
                    page.keyboard.press("Escape")
                    page.wait_for_timeout(700)

                    # Select + move rectangle, undo, redo
                    page.mouse.click(*C_SELECT_TOOL)
                    page.wait_for_timeout(400)
                    page.mouse.click(*MOVE_FROM)
                    page.wait_for_timeout(700)
                    drag(page, *MOVE_FROM, *MOVE_TO)
                    page.wait_for_timeout(1000)
                    page.screenshot(path=str(out / "stage-08-moved.png"))
                    page.keyboard.press("Control+z")
                    page.wait_for_timeout(900)
                    page.keyboard.press("Control+Shift+z")
                    page.wait_for_timeout(900)
                    moved_shot = out / "stage-10-redo.png"
                    page.screenshot(path=str(moved_shot))

                    # Native save
                    page.keyboard.press("Control+s")
                    page.wait_for_timeout(1800)
                    page.keyboard.press("Control+a")
                    page.keyboard.type(SAVE_NAME, delay=40)
                    with page.expect_download(timeout=60000) as dl_info:
                        page.mouse.click(*C_SAVE_OK)
                    dl = dl_info.value
                    native_path = downloads / SAVE_NAME
                    dl.save_as(str(native_path))
                    check(
                        "native_save_download",
                        native_path.is_file() and native_path.stat().st_size > 10000,
                        f"{native_path.name} {native_path.stat().st_size if native_path.exists() else 0} bytes",
                    )
                    page.wait_for_timeout(2500)

                    # SVG export from current document
                    page.mouse.click(*C_FILE_MENU)
                    page.wait_for_timeout(1600)
                    page.mouse.move(*C_EXPORT_ITEM)
                    page.wait_for_timeout(2200)
                    page.screenshot(path=str(out / "stage-export-svg-menu.png"))
                    page.mouse.click(*C_EXPORT_SVG)
                    page.wait_for_timeout(3000)
                    page.screenshot(path=str(out / "stage-export-svg-options.png"))
                    with page.expect_download(timeout=120000) as dl_info:
                        page.mouse.click(*C_SVG_OK)
                    svg_path = downloads / dl_info.value.suggested_filename
                    dl_info.value.save_as(str(svg_path))
                    check(
                        "svg_export_download",
                        svg_path.is_file() and svg_path.stat().st_size > 100,
                        f"{svg_path.name} {svg_path.stat().st_size if svg_path.exists() else 0} bytes",
                    )
                except Exception as exc:
                    check("journey_harness", False, f"{type(exc).__name__}: {exc}")
                    result["exception"] = f"{type(exc).__name__}: {exc}"
                finally:
                    ctx.close()
                    browser.close()
                result["console"] = console
                result["page_errors"] = page_errors
                result["requests"] = requests

            # Independent checks on saved files
            if "native_path" in locals() and native_path.is_file():
                try:
                    raw = native_path.read_bytes()
                    d = json.loads(raw)
                    doc = d["document"]
                    children = doc["layers"][0]["kind"]["children"]
                    kinds = [c["kind"]["type"] for c in children]
                    check("native_format_v5", d.get("format") == "vectorcraft" and d.get("version") == 5, f"generator={d.get('generator')}")
                    check("native_artboard_612x792", doc["artboards"][0]["rect"] == {"x0": 0.0, "y0": 0.0, "x1": 612.0, "y1": 792.0})
                    check("native_child_order_path_path_text", kinds == ["path", "path", "text"], kinds)
                    fills = []
                    for c in children[:2]:
                        for item in c["appearance"]["items"]:
                            if item.get("kind") == "fill":
                                fills.append(item["paint"]["color"])
                    check(
                        "native_fills_cmyk_red",
                        len(fills) == 2 and all(f.get("model") == "cmyk" and (f.get("c"), f.get("m"), f.get("y"), f.get("k")) == (0.0, 1.0, 1.0, 0.0) for f in fills),
                        fills,
                    )
                    run = children[2]["kind"]["runs"][0]
                    check(
                        "native_text_editable_run",
                        run["text"] == args.expect_text
                        and run["style"]["font_family"] == "Source Sans 3"
                        and abs(run["style"]["size"] - args.expect_text_size) < 0.001,
                        f"text={run['text']!r} font={run['style']['font_family']} size={run['style']['size']}",
                    )
                    rect_live = children[0]["kind"]["live"]
                    ell_live = children[1]["kind"]["live"]
                    check(
                        "native_rect_geometry",
                        rect_live.get("shape") == "rectangle" and abs(rect_live["w"] - 262.179) < 0.01 and abs(rect_live["h"] - 262.179) < 0.01,
                        rect_live,
                    )
                    check(
                        "native_ellipse_geometry",
                        ell_live.get("shape") == "ellipse" and abs(ell_live["w"] - 262.179) < 0.01 and abs(ell_live["h"] - 196.634) < 0.01,
                        ell_live,
                    )
                    result["native_sha256"] = hashlib.sha256(raw).hexdigest()
                    result["native_bytes"] = len(raw)
                except Exception as exc:
                    check("native_analysis", False, f"{type(exc).__name__}: {exc}")

            if "svg_path" in locals() and svg_path.is_file():
                try:
                    raw = svg_path.read_bytes()
                    root_el = ET.fromstring(raw)
                    text_all = raw.decode("utf-8")
                    shapes = [el for el in root_el.iter() if el.tag.rsplit("}", 1)[-1] in ("rect", "ellipse", "text")]
                    tags = [el.tag.rsplit("}", 1)[-1] for el in shapes]
                    check("svg_viewbox_612x792", root_el.get("viewBox") == "0 0 612 792", root_el.get("viewBox"))
                    check("svg_paint_order_rect_ellipse_text", tags == ["rect", "ellipse", "text"], tags)
                    check("svg_fill_f2282c", "#f2282c" in text_all.lower(), "contains #f2282c")
                    check("svg_live_text", args.expect_text in "".join(shapes[2].itertext()) if len(shapes) >= 3 else False)
                    result["svg_sha256"] = hashlib.sha256(raw).hexdigest()
                    result["svg_bytes"] = len(raw)
                except Exception as exc:
                    check("svg_analysis", False, f"{type(exc).__name__}: {exc}")

            if "moved_shot" in locals() and moved_shot.is_file():
                im = Image.open(moved_shot).convert("RGB")
                target = (0xF2, 0x28, 0x2C)
                count = sum(1 for p in im.getdata() if p == target)
                result["screenshot_size"] = list(im.size)
                result["red_f2282c_pixels"] = count
                check("render_screenshot_dimensions", im.size == (VIEW_W, VIEW_H), im.size)
                check("render_red_f2282c_pixels", count > 20000, f"exact #f2282c pixels={count}")

            external = [
                u
                for u in requests
                if not (u.startswith(base) or u.startswith("data:") or u.startswith("blob:"))
            ]
            result["external_requests"] = external
            check("no_external_requests", not external, external[:5])
            check("no_page_errors", not page_errors, page_errors[:3])
            result["checks"] = checks
            result["ok"] = all(c["status"] == "PASS" for c in checks)
            (out / "results.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
            print(f"report: {out / 'results.json'} ok={result['ok']}", flush=True)
            server.shutdown()
            thread.join()
            return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
