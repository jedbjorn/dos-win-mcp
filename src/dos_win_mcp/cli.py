"""The `dos-win-mcp` command: serve, attach, service and clients.

With --json, a service or clients command prints exactly one JSON object on standard output, and exits
with 0 when it reports "ok": true and 1 otherwise.
"""
from __future__ import annotations

import argparse
import importlib
import inspect
import json
import sys

from . import __version__, control
from .paths import DEFAULT_PORT


class _Parser(argparse.ArgumentParser):
    json_errors = False

    def error(self, message):
        if _Parser.json_errors:
            _emit({"ok": False, "error": "usage", "message": message}, True)
            raise SystemExit(1)
        super().error(message)


def _port(value):
    port = int(value)
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError("must be between 1 and 65535")
    return port


def build_parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--port", type=_port, default=argparse.SUPPRESS,
                        help=f"Guest loopback port (default {DEFAULT_PORT})")
    output = argparse.ArgumentParser(add_help=False)
    output.add_argument("--json", action="store_true", help="Print one JSON object and nothing else")

    parser = _Parser(prog="dos-win-mcp", description="Drive the signed-in Windows desktop over MCP.")
    parser.add_argument("--version", action="version", version=f"dos-win-mcp {__version__}")
    parser.add_argument("--port", type=_port, default=DEFAULT_PORT, help=f"Guest loopback port (default {DEFAULT_PORT})")
    commands = parser.add_subparsers(dest="command", required=True, parser_class=_Parser, metavar="command")
    commands.add_parser("serve", parents=[common], help="Run the service in the signed-in desktop")
    commands.add_parser("attach", parents=[common], help="Relay MCP stdio to the service, starting it if needed")

    service = commands.add_parser("service", help="Start, stop or inspect the service").add_subparsers(
        dest="action", required=True, parser_class=_Parser, metavar="action")
    service.add_parser("status", parents=[common, output], help="Show whether the service runs")
    for name, text in (("start", "Start the service"), ("restart", "Stop and start the service")):
        command = service.add_parser(name, parents=[common, output], help=text)
        command.add_argument("--timeout", type=float, default=60.0,
                             help="Seconds to wait for the service to answer (default 60)")
    service.add_parser("stop", parents=[common, output], help="Stop the service")
    autostart = service.add_parser("autostart", parents=[common, output],
                                   help="Start the service when you sign in, or not")
    autostart.add_argument("setting", choices=["on", "off", "status"])

    clients = commands.add_parser("clients", help="Connect agent apps to dos-win-mcp").add_subparsers(
        dest="action", required=True, parser_class=_Parser, metavar="action")
    clients.add_parser("list", parents=[common, output], help="List the agent apps and their state")
    for name, text in (("connect", "Register dos-win-mcp with an app"),
                       ("disconnect", "Remove dos-win-mcp from an app")):
        clients.add_parser(name, parents=[common, output], help=text).add_argument("client_id")
    computer = clients.add_parser("computer-use", parents=[common, output],
                                  help="Show or change an app's own computer use")
    computer.add_argument("client_id")
    computer.add_argument("setting", choices=["off", "on", "status"])
    return parser


def _emit(result, as_json):
    if as_json:
        sys.stdout.write(json.dumps(result, ensure_ascii=False) + "\n")
        sys.stdout.flush()
        return
    if not result.get("ok", False) and "message" in result:
        print(f"Error: {result['message']}", file=sys.stderr)
        return
    for key, value in result.items():
        if key == "ok":
            continue
        if key == "clients" and isinstance(value, list):
            for client in value:
                state = ("connected" if client.get("connected") else "registered" if client.get("registered")
                         else "installed" if client.get("installed") else "not installed")
                print(f"{client.get('id', '?'):<16} {state:<14} {client.get('name', '')}")
            continue
        if isinstance(value, (dict, list)):
            value = json.dumps(value, ensure_ascii=False)
        print(f"{key}: {'' if value is None else value}")


# service

def _service_command(options):
    from .service import Service

    service = Service.for_windows(options.port)
    if options.action == "status":
        return service.status()
    if options.action == "start":
        return service.start(options.timeout)
    if options.action == "stop":
        return service.stop()
    if options.action == "restart":
        return service.restart(options.timeout)
    return service.autostart(options.setting)


# clients

def _call_clients(function_name, *args, port=DEFAULT_PORT):
    """Call the clients package, giving it the service's presence record if it asks for one."""
    from .service import ServiceError

    try:
        module = importlib.import_module("dos_win_mcp.clients")
    except ImportError as exc:
        raise ServiceError("clients_unavailable", f"The clients package is not installed ({exc}).") from exc
    function = getattr(module, function_name, None)
    if function is None:
        raise ServiceError("clients_unavailable", f"The clients package has no {function_name}().")

    def presence():
        return control.presence(port)

    try:
        accepts = "presence" in inspect.signature(function).parameters
    except (TypeError, ValueError):
        accepts = False
    if accepts:
        return function(*args, presence=presence)
    if hasattr(module, "set_presence"):
        module.set_presence(presence)
    return function(*args)


def _clients_command(options):
    if options.action == "list":
        result = _call_clients("list_clients", port=options.port)
    elif options.action == "connect":
        result = _call_clients("connect", options.client_id, port=options.port)
    elif options.action == "disconnect":
        result = _call_clients("disconnect", options.client_id, port=options.port)
    else:
        result = _call_clients("computer_use", options.client_id, options.setting, port=options.port)
    if not isinstance(result, dict):
        return {"ok": False, "error": "internal", "message": "The clients package returned no result."}
    if not result.get("ok", False):
        result = dict(result)
        result.setdefault("error", "client_failed")
        result.setdefault("message", "The change was not made.")
    return result


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    _Parser.json_errors = "--json" in argv
    options = build_parser().parse_args(argv)

    if options.command == "serve":
        from .server import serve

        serve(options.port)
        return
    if options.command == "attach":
        from .server import attach

        attach(options.port)
        return

    from .service import ServiceError

    as_json = getattr(options, "json", False)
    try:
        result = _service_command(options) if options.command == "service" else _clients_command(options)
    except ServiceError as exc:
        result = exc.result()
    except KeyboardInterrupt:
        raise
    except Exception as exc:  # One JSON object, even for a fault we did not foresee.
        result = {"ok": False, "error": "internal", "message": f"{type(exc).__name__}: {exc}"}
    _emit(result, as_json)
    raise SystemExit(0 if result.get("ok", False) else 1)
