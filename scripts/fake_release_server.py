"""Serve one dos-win-mcp release the way GitHub does, for testing the tray's updates.

An unsigned tray started with DOS_WIN_MCP_UPDATE_BASE=http://<host>:<port> asks this server instead of github.com and
api.github.com. It answers the four requests the tray makes, for the release in --dir:

    HEAD /jedbjorn/dos-win-mcp/releases/latest                        302 to .../releases/tag/v<version>
    GET  /jedbjorn/dos-win-mcp/releases/download/v<version>/<file>    the file from --dir (SHA256SUMS.txt, the setup)
    GET  /repos/jedbjorn/dos-win-mcp/releases/tags/v<version>         the release's JSON, with each file's sha256 digest
    GET  /jedbjorn/dos-win-mcp/releases/tag/v<version>                a small page (the window's "release page" link)

--dir holds dos-win-mcp-setup.exe and SHA256SUMS.txt, such as a pull request's dos-win-mcp-setup artifact. Standard
library only, so the Python that setup installs can run it:

    %LOCALAPPDATA%\\Programs\\dos-win-mcp\\python\\python.exe fake_release_server.py --dir C:\\qa\\dist --version 0.4.1

--digest replaces the setup's digest in the JSON (to see the tray refuse a release whose two checksums disagree), and
--no-release makes releases/latest answer as for a repository with no release. See docs/windows-packaging.md.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO = "jedbjorn/dos-win-mcp"
SETUP = "dos-win-mcp-setup.exe"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def release_json(folder: Path, version: str, setup_digest: str | None) -> dict:
    assets = []
    for path in sorted(p for p in folder.iterdir() if p.is_file()):
        digest = setup_digest if path.name == SETUP and setup_digest else "sha256:" + sha256(path)
        assets.append({"name": path.name, "size": path.stat().st_size, "digest": digest})
    return {"tag_name": "v" + version, "name": "dos-win-mcp v" + version, "draft": False, "prerelease": False, "assets": assets}


class Handler(BaseHTTPRequestHandler):
    server_version = "fake-github"

    def __init__(self, *args, folder: Path, version: str, setup_digest: str | None, no_release: bool, **kwargs):
        self.folder = folder
        self.version = version
        self.setup_digest = setup_digest
        self.no_release = no_release
        super().__init__(*args, **kwargs)

    def do_HEAD(self):
        self.answer(body=False)

    def do_GET(self):
        self.answer(body=True)

    def answer(self, body: bool):
        path = self.path.split("?", 1)[0]
        tag = "v" + self.version
        if path == f"/{REPO}/releases/latest":
            where = f"/{REPO}/releases" if self.no_release else f"/{REPO}/releases/tag/{tag}"
            self.send_response(302)
            self.send_header("Location", f"http://{self.headers.get('Host', '')}{where}")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if path == f"/repos/{REPO}/releases/tags/{tag}":
            data = json.dumps(release_json(self.folder, self.version, self.setup_digest)).encode()
            return self.send(200, "application/json", data, body)
        if path in (f"/{REPO}/releases/tag/{tag}", f"/{REPO}/releases"):
            return self.send(200, "text/html", f"<h1>dos-win-mcp {tag} (fake release)</h1>".encode(), body)
        match = re.fullmatch(rf"/{re.escape(REPO)}/releases/download/{re.escape(tag)}/([^/]+)", path)
        if match and (self.folder / match.group(1)).is_file() and "/" not in match.group(1) and "\\" not in match.group(1):
            return self.send(200, "application/octet-stream", (self.folder / match.group(1)).read_bytes(), body)
        self.send(404, "text/plain", b"not found", body)

    def send(self, code: int, kind: str, data: bytes, body: bool):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if body:
            self.wfile.write(data)


def make_server(folder: Path, version: str, host: str = "127.0.0.1", port: int = 0, setup_digest: str | None = None,
                no_release: bool = False) -> ThreadingHTTPServer:
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ValueError(f"--version must be a full release version like 0.4.1, not {version!r}")
    if not (folder / SETUP).is_file():
        raise ValueError(f"{folder} has no {SETUP}")
    handler = partial(Handler, folder=folder, version=version, setup_digest=setup_digest, no_release=no_release)
    return ThreadingHTTPServer((host, port), handler)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dir", type=Path, required=True, help="folder with dos-win-mcp-setup.exe and SHA256SUMS.txt")
    parser.add_argument("--version", required=True, help="the release's version, such as 0.4.1")
    parser.add_argument("--host", default="127.0.0.1", help="address to listen on (default 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8780)
    parser.add_argument("--digest", help="the setup's digest to report instead of its real one, such as sha256:00...")
    parser.add_argument("--no-release", action="store_true", help="answer releases/latest as for a repository with no release")
    args = parser.parse_args()
    server = make_server(args.dir.resolve(), args.version, args.host, args.port, args.digest, args.no_release)
    print(f"Serving dos-win-mcp v{args.version} from {args.dir} on http://{args.host}:{server.server_port}")
    print(f"Set DOS_WIN_MCP_UPDATE_BASE=http://{args.host}:{server.server_port} for an unsigned tray.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
