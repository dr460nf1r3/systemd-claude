"""Remote Control of Claude Code, which serves sessions to claude.ai and the Claude app.

The server refuses the options that a normal session gets, as it does not pass them on to its
sessions. It only takes a file with settings.
"""

import json
import shlex
from hashlib import sha256
from importlib import resources
from typing import Any

from .config import Machine
from .prompt import render_prompt


def is_server(arguments: list[str]) -> bool:
    return arguments[:1] in (["remote-control"], ["rc"])


def build_command(machine: Machine, arguments: list[str], settings: dict[str, Any]) -> list[str]:
    """The command that starts the server, which needs the exchange directory of the machine."""
    command = ["claude", arguments[0], f"--settings={_write_settings(machine, settings)}"]
    return ["bash", "-c", _render_script(), "bash", *command, *arguments[1:]]


def _write_settings(machine: Machine, settings: dict[str, Any]) -> str:
    text = f"printf %s {shlex.quote(render_prompt(machine))}"
    describe = [{"hooks": [{"type": "command", "command": text}]}]
    hooks = {**settings.get("hooks", {}), "SessionStart": describe}
    content = json.dumps({**settings, "hooks": hooks})
    # A running server starts no more sessions once its file has changed
    name = f"remote-{sha256(content.encode()).hexdigest()[:12]}.json"
    path = machine.exchange / name
    if not path.exists():
        path.write_text(content)
    return f"/run/systemd-claude/{name}"


def _render_script() -> str:
    servers = json.loads(resources.files("systemd_claude").joinpath("data/mcp.json").read_text())
    # Fails if the server is already there
    lines = [
        f"claude mcp add-json --scope user {name} {shlex.quote(json.dumps(server))} &>/dev/null"
        for name, server in servers["mcpServers"].items()
    ]
    return "\n".join([*lines, 'exec "$@"'])
