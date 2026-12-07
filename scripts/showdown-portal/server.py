"""The showdown's test portal: a page that needs scripts and an image, and a log of what the browser asked for."""
import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).parent
FILES = {"/": ("index.html", "text/html; charset=utf-8"), "/photo.png": ("photo.png", "image/png"),
         "/drawing-register.csv": ("drawing-register.csv", "text/csv")}


class Portal(BaseHTTPRequestHandler):
    def do_GET(self):
        with (HERE / "requests.jsonl").open("a") as log:
            log.write(json.dumps({"t": time.time(), "path": self.path}) + "\n")
        name, kind = FILES.get(self.path.split("?")[0], (None, None))
        body = (HERE / name).read_bytes() if name else b""
        self.send_response(200 if name else 204)
        self.send_header("Cache-Control", "no-store")
        if name:
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            if name.endswith(".csv"):
                self.send_header("Content-Disposition", 'attachment; filename="drawing-register.csv"')
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


ThreadingHTTPServer(("127.0.0.1", 8780), Portal).serve_forever()
