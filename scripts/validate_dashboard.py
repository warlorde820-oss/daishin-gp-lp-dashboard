#!/usr/bin/env python3
"""Static validation of dashboard data, HTML structure and inline JavaScript."""
import json
import re
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "index.html"

class ScriptCollector(HTMLParser):
    def __init__(self):
        super().__init__()
        self.scripts = []
        self.active = False
        self.external = False
        self.parts = []
    def handle_starttag(self, tag, attrs):
        if tag.lower() == "script":
            attrs = dict(attrs)
            self.active = True
            self.external = bool(attrs.get("src"))
            self.parts = []
    def handle_data(self, data):
        if self.active and not self.external:
            self.parts.append(data)
    def handle_endtag(self, tag):
        if tag.lower() == "script" and self.active:
            if not self.external and "".join(self.parts).strip():
                self.scripts.append("".join(self.parts))
            self.active = False
            self.external = False
            self.parts = []

def extract_data(html):
    match = re.search(r"\bconst\s+DATA\s*=\s*", html)
    if not match:
        raise ValueError("const DATA block not found")
    start = html.index("{", match.end())
    depth, quote, escaped = 0, None, False
    for index in range(start, len(html)):
        char = html[index]
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            continue
        if char in ('"', "'", chr(96)):
            quote = char
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return json.loads(html[start:index + 1])
    raise ValueError("Unterminated DATA block")

def validate():
    html = INDEX.read_text(encoding="utf-8")
    parser = ScriptCollector()
    parser.feed(html)
    parser.close()
    data = extract_data(html)
    for declaration in ("const GP_COLS", "const LP_COLS"):
        start = html.find(declaration)
        if start < 0:
            raise ValueError(f"{declaration} is missing")
        end = html.find("];", start)
        block = html[start:end if end >= 0 else start + 5000]
        if "Secondary News / Corroboration URL" not in block:
            raise ValueError(f"secondary-news provenance column missing from {declaration}")
    for group in ("gps", "lps"):
        for row in data.get(group, []):
            secondary = row.get("Secondary News / Corroboration URL")
            if secondary and secondary in {row.get("Source"), row.get("Latest GP Report URL"), row.get("Latest LP Report URL")}:
                raise ValueError(f"secondary news still occupies an official source field: {row.get('GP Name') or row.get('LP Name (EN)') or row.get('LP Name')}")
    node = shutil.which("node")
    if not node:
        raise RuntimeError("Node.js is required for inline JavaScript syntax validation")
    for index, script in enumerate(parser.scripts, 1):
        result = subprocess.run([node, "--check", "--input-type=module", "-"], input=script, text=True, capture_output=True)
        if result.returncode:
            raise RuntimeError(f"inline JavaScript block {index} failed syntax check: {result.stderr.strip()}")
    return len(parser.scripts), len(data.get("gps", [])), len(data.get("lps", []))

def main():
    scripts, gps, lps = validate()
    print(f"DASHBOARD STATIC VALIDATION PASSED: {gps} GP rows; {lps} LP rows; {scripts} inline JS blocks; DATA JSON, HTML parser, and secondary-news provenance columns verified.")

if __name__ == "__main__":
    main()
