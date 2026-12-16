"""Serve built HTML with extensionless paths and the generated exact redirects."""

import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

DIST = Path(__file__).resolve().parent / "site"


class Preview(SimpleHTTPRequestHandler):
    def send_head(self):
        url = urlsplit(self.path)
        rules = (Path(self.directory) / "_redirects").read_text(encoding="utf-8")
        for line in rules.splitlines():
            old, new, status = line.split()
            if url.path == old:
                self.send_response(int(status))
                self.send_header("Location", new + ("?" + url.query if url.query else ""))
                self.end_headers()
                return None
        if not Path(url.path).suffix and not url.path.endswith("/"):
            if Path(self.translate_path(url.path + ".html")).is_file():
                self.path = url.path + ".html"
        return super().send_head()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    handler = partial(Preview, directory=str(DIST))
    with ThreadingHTTPServer(("127.0.0.1", args.port), handler) as server:
        print(f"Preview at http://127.0.0.1:{args.port}/", flush=True)
        server.serve_forever()
