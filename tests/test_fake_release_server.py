"""scripts/fake_release_server.py answers what the tray's update check and download ask, as GitHub does."""

import hashlib
import http.client
import importlib.util
import json
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]


@pytest.fixture
def server(tmp_path):
    spec = importlib.util.spec_from_file_location("fake_release_server", ROOT / "scripts" / "fake_release_server.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    setup = b"setup bytes"
    (tmp_path / "dos-win-mcp-setup.exe").write_bytes(setup)
    sums = f"{hashlib.sha256(setup).hexdigest()}  dos-win-mcp-setup.exe\n"
    (tmp_path / "SHA256SUMS.txt").write_text(sums, encoding="ascii")
    httpd = module.make_server(tmp_path, "0.4.1")
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield httpd.server_port, setup, sums
    httpd.shutdown()
    httpd.server_close()


def request(port, method, path):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.request(method, path)
    response = conn.getresponse()
    body = response.read()
    conn.close()
    return response, body


def test_it_answers_the_four_requests_of_an_update(server):
    port, setup, sums = server
    response, _ = request(port, "HEAD", "/jedbjorn/dos-win-mcp/releases/latest")
    assert response.status == 302
    assert response.getheader("Location") == f"http://127.0.0.1:{port}/jedbjorn/dos-win-mcp/releases/tag/v0.4.1"

    response, body = request(port, "GET", "/jedbjorn/dos-win-mcp/releases/download/v0.4.1/SHA256SUMS.txt")
    assert (response.status, body.decode()) == (200, sums)

    response, body = request(port, "GET", "/repos/jedbjorn/dos-win-mcp/releases/tags/v0.4.1")
    release = json.loads(body)
    assert (release["tag_name"], release["draft"], release["prerelease"]) == ("v0.4.1", False, False)
    digests = {a["name"]: a["digest"] for a in release["assets"]}
    assert digests["dos-win-mcp-setup.exe"] == "sha256:" + hashlib.sha256(setup).hexdigest()

    response, body = request(port, "GET", "/jedbjorn/dos-win-mcp/releases/download/v0.4.1/dos-win-mcp-setup.exe")
    assert (response.status, body) == (200, setup)


def test_anything_else_is_not_found(server):
    port, _, _ = server
    for path in ("/jedbjorn/dos-win-mcp/releases/download/v0.4.0/dos-win-mcp-setup.exe",
                 "/jedbjorn/dos-win-mcp/releases/download/v0.4.1/missing.exe",
                 "/repos/jedbjorn/dos-win-mcp/releases/tags/v0.4.0"):
        response, _ = request(port, "GET", path)
        assert response.status == 404
