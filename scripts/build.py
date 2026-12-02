#!/usr/bin/env python3
"""Inject normalized data into the page template -> single self-contained index.html.

Usage: python3 build.py <template.html> <data.json> <snapshot-date> <out.html>
"""
import sys
from pathlib import Path

tpl, data, snap, out = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], Path(sys.argv[4])
html = tpl.read_text(encoding="utf-8")
payload = data.read_text(encoding="utf-8").replace("</", "<\\/")  # never close the <script> early
assert "/*__DATA__*/[]" in html and "/*__SNAPSHOT__*/" in html
html = html.replace("/*__DATA__*/[]", payload).replace("/*__SNAPSHOT__*/", snap)
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(html, encoding="utf-8")
print(f"built {out} ({len(html) // 1024} KB)")
