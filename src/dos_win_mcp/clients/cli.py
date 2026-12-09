"""``dos-win-mcp clients ...``: the client registry on the command line.

The main CLI hands everything after ``clients`` to :func:`main`. With ``--json`` it prints
exactly one JSON object and nothing else; the exit code is 0 when ``ok`` is true, else 1.
Also runnable alone: ``python -m dos_win_mcp.clients list --json``.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from . import CLIENT_IDS, computer_use, connect, disconnect, list_clients, resume, suspend, uninstall
from .presence import from_service
from ..paths import default_port
from .common import set_port


class _Parser(argparse.ArgumentParser):
    """With --json, a usage error is the contract's error object on stdout, exit code 1."""

    json_errors = False

    def error(self, message: str) -> None:  # type: ignore[override]
        if _Parser.json_errors:
            print(json.dumps({"ok": False, "error": "usage", "message": message}))
            raise SystemExit(1)
        super().error(message)


def _parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="dos-win-mcp clients", description="Connect dos-win-mcp to agent apps.")
    commands = parser.add_subparsers(dest="command", required=True, parser_class=_Parser)

    def command(name: str, text: str) -> argparse.ArgumentParser:
        sub = commands.add_parser(name, help=text)
        sub.add_argument("--json", action="store_true", help="print one JSON object")
        sub.add_argument("--port", type=int, default=default_port(),
                         help="service port, for whether a client is connected (default: the installed "
                              "service's, else 8765)")
        return sub

    command("list", "list the agent apps and their state")
    command("connect", "register dos-win-mcp with a client").add_argument("client", help=", ".join(CLIENT_IDS))
    command("disconnect", "remove the registration from a client").add_argument("client", help=", ".join(CLIENT_IDS))
    use = command("computer-use", "the client's built-in computer use")
    use.add_argument("client", help=", ".join(CLIENT_IDS))
    use.add_argument("action", choices=("off", "on", "status"))
    command("uninstall", "remove every registration (run by the uninstaller)")
    command("suspend", "take dos-win-mcp out of the apps that keep it open after they are quit (run by setup)")
    command("resume", "put back what suspend took out (run by setup)")
    return parser


def _text(result: dict[str, Any]) -> str:
    if "clients" in result:
        lines = []
        for client in result["clients"]:
            state = ("connected" if client["connected"] else "registered" if client["registered"]
                     else "installed" if client["installed"] else "not installed")
            lines.append(f"{client['id']:16} {state}"
                         + (f"  ({client['detail']})" if client["detail"] else ""))
        return "\n".join(lines)
    if "state" in result:
        steps = "".join(f"\n- {step}" for step in result["manual_steps"])
        return f"computer use: {result['state']}. {result.get('message', '')}".rstrip() + steps
    if "changed" in result:
        return str(result["message"])
    if "issues" in result:
        return "\n".join(result["issues"]) or "Removed every registration."
    return str(result.get("message", ""))


def main(argv: list[str] | None = None) -> int:
    from ..cli import _safe_streams

    _safe_streams()
    argv = sys.argv[1:] if argv is None else list(argv)
    _Parser.json_errors = "--json" in argv
    options = _parser().parse_args(argv)
    set_port(options.port)

    def presence() -> dict[str, float]:
        return from_service(options.port)

    if options.command == "list":
        result = list_clients(presence)
    elif options.command == "connect":
        result = connect(options.client, presence)
    elif options.command == "disconnect":
        result = disconnect(options.client, presence)
    elif options.command == "computer-use":
        result = computer_use(options.client, options.action)
    elif options.command == "suspend":
        result = suspend()
    elif options.command == "resume":
        result = resume()
    else:
        result = uninstall()
    if options.json:
        if not result.get("ok") and "error" not in result:
            result = {**result, "error": "failed", "message": result.get("message") or "; ".join(
                result.get("issues", []))}
        print(json.dumps(result))
    else:
        print(_text(result))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
