#!/usr/bin/env python3
"""Static hygiene for the exact prose files admitted by the ready selector."""
from pathlib import Path
import re
import runpy
import sys
from urllib.parse import unquote, urlsplit

SCRIPT = Path(__file__).resolve().parent
ROOT = SCRIPT.parent
DEST = r'(?:<([^<>\n]+)>|([^<>\s()]+))'
TITLE = r'''(?:[ \t]+(?:"[^"\n]*"|'[^'\n]*'|\([^()\n]*\)))?'''
INLINE = re.compile(r'\]\([ \t]*' + DEST + TITLE + r'[ \t]*\)')
REFERENCE = re.compile(r'(?m)^ {0,3}\[[^\]\n]+\]:[ \t]*' + DEST + TITLE + r'[ \t]*$')
FENCE = re.compile(r'^ {0,3}(`{3,}|~{3,})(.*)$')
CONTAINER = re.compile(r'^[ \t]*(?:>[ \t]?|(?:[-+*]|[0-9]{1,9}[.)])[ \t]+)')


def prose(text):
    fence = None
    for original in text.splitlines():
        match = FENCE.match(original)
        if fence:
            if match and match[1].startswith(fence) and not match[2].strip():
                fence = None
            continue
        if match and (match[1][0] != '`' or '`' not in match[2]):
            fence = match[1]
            continue
        line = original
        while container := CONTAINER.match(line):
            line = line[container.end():]
        line = line.lstrip(' \t')
        if FENCE.match(line):
            # Do not suppress subsequent prose based on an ambiguous container.
            raise ValueError('unsupported nested or ambiguous Markdown fence')
        # Hide link-like examples after an inline code opener without hiding
        # legitimate links whose visible label contains an inline code span.
        yield re.sub(r'(?<!`)(`+)(?!`).*?(?<!`)\1(?!`)', '', line)
    if fence:
        raise ValueError('unclosed Markdown fence')


def validate(path, root):
    text = path.read_text(encoding='utf-8')
    if not text.strip() or not text.endswith('\n') or '\0' in text:
        raise ValueError('empty or invalid Markdown text')
    for line in prose(text):
        for start, pattern in ((r'\]\(', INLINE), (r'^ {0,3}\[[^\]\n]+\]:', REFERENCE)):
            if {m.start() for m in re.finditer(start, line)} != {m.start() for m in pattern.finditer(line)}:
                raise ValueError('unsupported Markdown link syntax')
        for angle, plain in [*INLINE.findall(line), *REFERENCE.findall(line)]:
            dest = angle or plain
            url = urlsplit(dest)
            if url.scheme in ('http', 'https', 'mailto'):
                continue  # Never probe external addresses on the ready path.
            if url.scheme or url.netloc or url.path.startswith('/'):
                raise ValueError('unsupported documentation link')
            if url.path:
                target = (path.parent / unquote(url.path)).resolve()
                if not target.is_relative_to(root) or not target.exists():
                    raise ValueError('missing or out-of-tree documentation link')


if __name__ == '__main__':
    docs = runpy.run_path(str(SCRIPT / 'ci-change-scope.py'))['DOCS']
    for name in sorted(docs):
        path = ROOT / name.decode('ascii')
        try:
            validate(path, ROOT)
        except (OSError, ValueError) as exc:
            sys.exit(f'{name.decode()}: {exc}')
