"""How the Plasma desktop of a machine is shown: in a window on the host, or not at all."""

from typing import BinaryIO

from .config import Error, Machine
from .run import is_successful, run

UNIT = "systemd-claude-desktop.service"
CLIPBOARD_TYPES = ("text/plain;charset=utf-8", "text/plain", "image/png")
SCREENSHOT = """
file=$(mktemp --suffix=.png)
trap 'rm "$file"' EXIT
spectacle --background --nonotify --fullscreen --output "$file" >&2 && [ -s "$file" ] && cat "$file"
"""


def render_environment(machine: Machine, *, headless: bool) -> str:
    width, height = machine.window_size.split("x")
    arguments = f"--width {width} --height {height} --scale {machine.window_scale}"
    if headless:
        return f"KWIN_ARGUMENTS=--virtual {arguments}\n"
    return f"KWIN_ARGUMENTS={arguments}\nWAYLAND_DISPLAY=/run/systemd-claude/wayland-0\n"


def choose_clipboard_type(listing: BinaryIO) -> str:
    listing.seek(0)
    offered = listing.read().decode().split("\n")
    for kind in CLIPBOARD_TYPES:
        if kind in offered:
            return kind
    raise Error("the clipboard contains neither text nor a PNG image")


def is_active(machine: Machine) -> bool:
    return is_successful("sudo", *_get_systemctl(machine), "is-active", "--quiet", UNIT)


def is_headless(machine: Machine) -> bool:
    """Whether the desktop was last started without a window."""
    path = machine.desktop_environment
    return path.exists() and "--virtual" in path.read_text()


def start(machine: Machine, *, headless: bool) -> None:
    if is_active(machine):
        if headless or not is_headless(machine):
            return
        run("sudo", *_get_systemctl(machine), "stop", UNIT)
    machine.desktop_environment.write_text(render_environment(machine, headless=headless))
    run("sudo", *_get_systemctl(machine), "start", UNIT)


def _get_systemctl(machine: Machine) -> tuple[str, ...]:
    return ("systemctl", f"--machine={machine.guest_user}@{machine.name}", "--user")
