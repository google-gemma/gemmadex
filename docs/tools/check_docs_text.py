#!/usr/bin/env python3
# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""Link, anchor, and inclusive-language checker for the GemmaDex documentation.

Scans text files under the given paths (default: docs/) for:
  - broken relative file/image links and missing #heading anchors in Markdown/HTML,
  - non-inclusive terminology in project-authored text files.

Usage (from the repo root):
    python3 docs/tools/check_docs_text.py                 # docs/
    python3 docs/tools/check_docs_text.py README.md docs hardware software
    python3 docs/tools/check_docs_text.py --no-links docs/assembly

Exit code 1 on any problem. Stdlib only.
"""
import argparse
import os
import re
import sys
from urllib.parse import unquote

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(TOOLS_DIR, "..", ".."))
SELF_REL = os.path.relpath(os.path.abspath(__file__), ROOT)

# Inclusive-language rules (Google Open Source documentation policy).
INCLUSIVE_RULES = [
    (r"\bmas" + r"ter\b|\bsla" + r"ve\b|white" + r"list|black" + r"list", "non-inclusive term"),
]
TEXT_EXT = {".md", ".txt", ".py", ".json", ".csv", ".html", ".js", ".css", ".yml", ".yaml", ".svg", ".toml", ".cfg", ".ini"}
LINK_EXT = {".md", ".html"}
SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv", "build"}
MD_LINK = re.compile(r"!?\[(?:[^\[\]]|\[[^\]]*\])*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
REF_DEF = re.compile(r"^\s*\[[^\]]+\]:\s*(\S+)", re.M)
HTML_LINK = re.compile(r"(?:src|href)=[\"']([^\"']+)[\"']", re.I)
HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$", re.M)
ANCHOR = re.compile(r"<a\s+[^>]*(?:id|name)=[\"']([^\"']+)[\"']", re.I)
FENCE = re.compile(r"^(```|~~~).*?^\1", re.M | re.S)


def iter_files(paths):
    for p in paths:
        p = os.path.abspath(p)
        if os.path.isfile(p):
            yield p
            continue
        for dirpath, dirnames, filenames in os.walk(p):
            dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
            for name in sorted(filenames):
                if os.path.splitext(name)[1].lower() in TEXT_EXT:
                    yield os.path.join(dirpath, name)


def _slugify(title: str) -> str:
    title = re.sub(r"<[^>]+>", "", title)
    title = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", title)
    title = title.replace("`", "").lower().strip()
    title = re.sub(r"[^\w\- ]", "", title)
    return title.replace(" ", "-")


def _anchors_for(path: str, cache: dict) -> set:
    if path in cache:
        return cache[path]
    out = set()
    try:
        text = open(path, encoding="utf-8").read()
    except (OSError, UnicodeDecodeError):
        cache[path] = out
        return out
    body = FENCE.sub("", text) if path.endswith(".md") else text
    seen: dict = {}
    if path.endswith(".md"):
        for _, title in HEADING.findall(body):
            slug = _slugify(title)
            n = seen.get(slug, 0)
            out.add(slug if n == 0 else f"{slug}-{n}")
            seen[slug] = n + 1
    out.update(ANCHOR.findall(text))
    out.update(re.findall(r"\bid=[\"']([^\"']+)[\"']", text))
    cache[path] = out
    return out


def check_links(path, text, anchor_cache):
    bad = []
    ext = os.path.splitext(path)[1].lower()
    scan = FENCE.sub("", text) if ext == ".md" else text
    refs = (MD_LINK.findall(scan) + REF_DEF.findall(scan)) if ext == ".md" else []
    refs += HTML_LINK.findall(scan)
    for raw in refs:
        if re.match(r"^[a-z][a-z0-9+.-]*:", raw, re.I):
            continue
        if raw.startswith("{") or "${" in raw:
            continue
        if raw.startswith("/") and ext == ".html":
            continue
        path_part, _, frag = raw.partition("#")
        path_part = unquote(path_part.split("?", 1)[0])
        dest = path if not path_part else os.path.normpath(os.path.join(os.path.dirname(path), path_part))
        if not dest.startswith(ROOT):
            bad.append(f"{raw} (points outside repository)")
            continue
        if not os.path.exists(dest):
            bad.append(f"{raw} (missing file)")
            continue
        if frag and os.path.isfile(dest) and dest.endswith((".md", ".html")):
            anchors = _anchors_for(dest, anchor_cache)
            if frag not in anchors and frag.lower() not in anchors:
                bad.append(f"{raw} (missing anchor)")
    return bad


def check(paths, links=True, verbose=True):
    compiled = [(re.compile(rx, re.I), why) for rx, why in INCLUSIVE_RULES]
    anchor_cache: dict = {}
    problems = 0
    n_files = 0
    for path in iter_files(paths):
        try:
            text = open(path, encoding="utf-8").read()
        except (UnicodeDecodeError, OSError):
            continue
        n_files += 1
        rel = os.path.relpath(path, ROOT)
        if rel != SELF_REL and not rel.startswith("third_party" + os.sep):
            for i, line in enumerate(text.splitlines(), 1):
                for rx, why in compiled:
                    if rx.search(line):
                        problems += 1
                        print(f"{rel}:{i}: STYLE ({why}): {line.strip()[:140]}")
        if links and os.path.splitext(path)[1].lower() in LINK_EXT:
            for r in check_links(path, text, anchor_cache):
                problems += 1
                print(f"{rel}: BROKEN LINK: {r}")
    if verbose:
        print(f"checked {n_files} files · {problems} problem(s)")
    return problems


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paths", nargs="*", help="files or directories (default: docs/)")
    ap.add_argument("--no-links", action="store_true", help="skip the relative-link check")
    a = ap.parse_args()
    paths = a.paths or [os.path.join(ROOT, "docs")]
    return 1 if check(paths, links=not a.no_links) else 0


if __name__ == "__main__":
    sys.exit(main())
