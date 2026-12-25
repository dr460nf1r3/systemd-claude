"""Shows a notification on the host when Claude Code in a machine finishes or asks something.

Hooks of Claude Code post their input to a socket that the machine can reach. The content comes
from the machine, so only a short plain text of it is shown.
"""

import html
import json
import signal
import sys
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from socketserver import UnixStreamServer
from typing import Any

from .config import Machine
from .run import run

SOCKET = "notify.sock"
MAX_REQUEST = 4 * 1024 * 1024
MAX_TEXT = 200
MIN_INTERVAL = 2
# Repeats the notification of the Stop hook a minute later
IGNORED_TYPES = ("idle_prompt", "auth_success")


def render_settings() -> str:
    """Settings that make Claude Code in the machine post to the socket."""
    command = (
        f"curl --silent --max-time 2 --unix-socket /run/systemd-claude/{SOCKET} "
        "--data-binary @- http://localhost/ || true"
    )
    hooks = [{"hooks": [{"type": "command", "command": command}]}]
    return json.dumps({"hooks": {"Notification": hooks, "Stop": hooks}})


def build_text(event: Any) -> str | None:
    """The text for the input of a hook, or None if it needs no notification."""
    if not isinstance(event, dict):
        return None
    if event.get("hook_event_name") == "Stop":
        # Claude Code continues by itself when these end
        if event.get("background_tasks"):
            return None
        text = "Finished"
    elif event.get("notification_type") in IGNORED_TYPES:
        return None
    else:
        text = str(event.get("message", "Waiting for you"))
    project = Path(str(event.get("cwd", ""))).name
    text = f"{text} ({project})" if project else text
    printable = "".join(character if character.isprintable() else " " for character in text)
    return html.escape(printable[:MAX_TEXT])


def show(machine: Machine, text: str) -> None:
    service = "org.freedesktop.Notifications"
    run("busctl", "--user", "--", "call", service, "/org/freedesktop/Notifications", service,
        "Notify", "susssasa{sv}i", "systemd-claude", "0", "dialog-information",
        f"Claude Code in {machine.name}", text, "0", "0", "-1",
        check=False, capture_output=True)  # fmt: skip


def serve(machine: Machine) -> None:
    last = 0.0

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            nonlocal last
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= MAX_REQUEST:
                self.send_error(413)
                return
            try:
                text = build_text(json.loads(self.rfile.read(size)))
            except ValueError:
                self.send_error(400)
                return
            self.send_response(204)
            self.end_headers()
            if text and time.monotonic() - last >= MIN_INTERVAL:
                last = time.monotonic()
                show(machine, text)

        def setup(self) -> None:
            self.request.settimeout(5)
            super().setup()

        def address_string(self) -> str:
            return machine.name

    path = machine.exchange / SOCKET
    pending = path.with_suffix(".new")
    pending.unlink(missing_ok=True)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit())
    with UnixStreamServer(str(pending), Handler) as server:
        # The machine's user has a shifted UID. Other host users can't enter the runtime directory
        pending.chmod(0o666)
        pending.rename(path)
        try:
            server.serve_forever()
        finally:
            path.unlink(missing_ok=True)
