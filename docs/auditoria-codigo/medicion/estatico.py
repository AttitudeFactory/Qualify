"""Serve the compiled frontend: `python estatico.py <build dir> <port>` (local measuring only)."""

import sys
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(sys.argv[1])


class Handler(SimpleHTTPRequestHandler):
    def translate_path(self, path: str) -> str:
        clean = path.split("?")[0].split("#")[0].strip("/")
        for name in (clean, f"{clean}.html", f"{clean}/index.html"):
            if name and (ROOT / name).is_file():
                return str(ROOT / name)
        fallback = "index.html" if not clean else "__spa-fallback.html"
        return str(ROOT / fallback if (ROOT / fallback).is_file() else ROOT / "404.html")

    def log_message(self, *args: object) -> None:
        pass


ThreadingHTTPServer(
    ("127.0.0.1", int(sys.argv[2])), partial(Handler, directory=str(ROOT))
).serve_forever()
