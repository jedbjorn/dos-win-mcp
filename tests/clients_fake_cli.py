# Adapted from a sister project by the same owner (stand-in client CLI).
"""Stand-in for the ``claude`` CLI: records each call and edits a stand-in ``.claude.json``."""

import json
import os
import sys
from pathlib import Path


def main(*args: str) -> int:
    root = Path(os.environ["CLAUDE_CONFIG_DIR"])
    with (root / "calls.jsonl").open("a", encoding="utf-8") as log:
        print(json.dumps(list(args)), file=log)
    path = root / ".claude.json"
    config = json.loads(path.read_text()) if path.exists() else {"mcpServers": {"other": {}}}
    servers = config.setdefault("mcpServers", {})
    if args[:2] == ("mcp", "add"):
        split = args.index("--")
        options, command = args[2:split], args[split + 1 :]
        name = options[-1]
        assert options[:4] == ("--scope", "user", "--transport", "stdio"), options
        env = dict(option.removeprefix("--env=").split("=", 1) for option in options[4:-1])
        if name in servers:
            print(f"MCP server {name} already exists in user config", file=sys.stderr)
            return 1
        servers[name] = {"type": "stdio", "command": command[0], "args": list(command[1:]), "env": env}
    else:
        assert args[:4] == ("mcp", "remove", "--scope", "user"), args
        del servers[args[4]]
    path.write_text(json.dumps(config))
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
