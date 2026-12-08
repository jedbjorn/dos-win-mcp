"""The `dos-win-mcp` command: serve, attach, service and clients.

With --json, a service command prints exactly one JSON object on standard output, and exits with 0 when it
reports "ok": true and 1 otherwise. `clients` is handed to `dos_win_mcp.clients.cli`, which follows the
same rule.
"""
from __future__ import annotations

import argparse
import importlib
import json
import sys

from . import __version__
from .paths import default_port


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
    port = default_port()  # 8765, or the port setup was given with /PORT when this is the installed Python
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--port", type=_port, default=argparse.SUPPRESS,
                        help=f"Guest loopback port (default {port})")
    output = argparse.ArgumentParser(add_help=False)
    output.add_argument("--json", action="store_true", help="Print one JSON object and nothing else")
    # For setup's elevated step: refuse to act if the elevated account is not the one installing.
    output.add_argument("--expect-sid", help=argparse.SUPPRESS)

    parser = _Parser(prog="dos-win-mcp", description="Drive the signed-in Windows desktop over MCP.")
    parser.add_argument("--version", action="version", version=f"dos-win-mcp {__version__}")
    parser.add_argument("--port", type=_port, default=port, help=f"Guest loopback port (default {port})")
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
    service.add_parser("remove", parents=[common, output], help="Stop the service and delete its scheduled task")
    autostart = service.add_parser("autostart", parents=[common, output],
                                   help="Start the service when you sign in, or not")
    autostart.add_argument("setting", choices=["on", "off", "status"])

    legacy = commands.add_parser("legacy", help="Retire a 0.2.0 pip install's venv (used by setup)")
    legacy.add_argument("action", choices=["status", "forward", "restore"])
    legacy.add_argument("--venv", help="The 0.2.0 venv (default: venv in the state folder)")
    legacy.add_argument("--json", action="store_true", help="Print one JSON object and nothing else")

    # Everything after `clients` goes to the clients package's own command line.
    clients = commands.add_parser("clients", add_help=False, prefix_chars="\0",
                                  help="Connect agent apps: list, connect, disconnect, computer-use, uninstall")
    clients.add_argument("rest", nargs=argparse.REMAINDER)
    return parser


def _emit(result, as_json):
    if as_json:
        # ASCII only: callers run Python with -I, so a pipe gets the ANSI code page, which cannot carry
        # every user or path name. JSON escapes the rest, and every reader decodes the escapes.
        sys.stdout.write(json.dumps(result, ensure_ascii=True) + "\n")
        sys.stdout.flush()
        return
    if not result.get("ok", False) and "message" in result:
        print(f"Error: {result['message']}", file=sys.stderr)
        return
    for key, value in result.items():
        if key == "ok":
            continue
        if isinstance(value, (dict, list)):
            value = json.dumps(value, ensure_ascii=False)
        print(f"{key}: {'' if value is None else value}")


# service

def _service_command(options):
    from .service import Service, ServiceError

    service = Service.for_windows(options.port)
    expected = getattr(options, "expect_sid", None)
    if expected and expected.upper() != service.sid.upper():
        raise ServiceError("wrong_user", f"This command runs as {service.user}, not as the account that "
                                         "installed dos-win-mcp, so it changed nothing.")
    if options.action == "status":
        return service.status()
    if options.action == "start":
        return service.start(options.timeout)
    if options.action == "stop":
        return service.stop()
    if options.action == "restart":
        return service.restart(options.timeout)
    if options.action == "remove":
        return service.remove()
    return service.autostart(options.setting)


def _clients(rest, port, port_given):
    """Hand `dos-win-mcp clients ...` to the clients package's own command line, which reads presence itself."""
    if port_given and "--port" not in rest:
        rest = rest + ["--port", str(port)]
    try:
        clients_cli = importlib.import_module("dos_win_mcp.clients.cli")
    except ImportError as exc:
        _emit({"ok": False, "error": "clients_unavailable",
               "message": f"The clients package is not installed ({exc})."}, "--json" in rest)
        raise SystemExit(1) from exc
    raise SystemExit(clients_cli.main(rest))


def _safe_streams():
    """Never fail on a character the console's code page lacks; print an escape instead."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="backslashreplace")
        except (AttributeError, ValueError):  # pythonw has no streams; a test may have replaced them
            pass


def main(argv=None):
    _safe_streams()
    argv = sys.argv[1:] if argv is None else list(argv)
    _Parser.json_errors = "--json" in argv
    options = build_parser().parse_args(argv)

    if options.command == "clients":
        _clients(options.rest, options.port, "--port" in argv[:argv.index("clients")])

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
        if options.command == "legacy":
            from . import legacy

            result = getattr(legacy, options.action)(options.venv)
        else:
            result = _service_command(options)
    except ServiceError as exc:
        result = exc.result()
    except KeyboardInterrupt:
        raise
    except Exception as exc:  # One JSON object, even for a fault we did not foresee.
        result = {"ok": False, "error": "internal", "message": f"{type(exc).__name__}: {exc}"}
    _emit(result, as_json)
    raise SystemExit(0 if result.get("ok", False) else 1)
