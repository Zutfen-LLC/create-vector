#!/usr/bin/env python3
"""Verify packaged, content-addressed Vector web faces and supplier notices."""
import hashlib
from pathlib import Path
import sys
from zipfile import ZipFile


def rows(path):
    return [tuple(part.strip() for part in line.split("|"))
            for raw in path.read_text(encoding="utf-8").splitlines()
            if (line := raw.strip()) and not line.startswith("#")]


def verify(package, font_root, face_list):
    expected = rows(face_list)
    manifest = rows(font_root / "fonts/manifest.txt")
    if not expected:
        raise ValueError("empty expected web font list")
    with ZipFile(package) as archive:
        names = archive.namelist()
        roots = {name.split("/", 1)[0] for name in names}
        if len(roots) != 1 or len(names) != len(set(names)):
            raise ValueError("package must have one root and no duplicate entries")
        root = roots.pop()
        for mode, family, style in expected:
            matching = [row for row in manifest if row[:2] == (family, style)]
            if len(matching) != 1:
                raise ValueError(f"pinned manifest must contain exactly one {family} {style}")
            _, _, font, _, _, notice, digest, *_ = matching[0]
            folder = f"{root}/fonts/{digest[:16]}"
            data = archive.read(f"{folder}/{Path(font).name}")
            if hashlib.sha256(data).hexdigest() != digest:
                raise ValueError(f"packaged {family} {style} differs from pinned manifest")
            if archive.read(f"{folder}/{Path(notice).stem}.txt") != (font_root / notice).read_bytes():
                raise ValueError(f"packaged {family} {style} notice differs from pinned checkout")
            if mode in {"startup", "demand"}:
                relative = Path(font).relative_to("fonts").as_posix()
                if archive.read(f"{root}/fonts/ui/{relative}") != data:
                    raise ValueError(f"packaged interface face {family} {style} differs")
    print(f"Verified {len(expected)} packaged web faces and notices")


if __name__ == "__main__":
    verify(*(Path(arg) for arg in sys.argv[1:]))
