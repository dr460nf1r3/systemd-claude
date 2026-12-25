import argparse
import os
import shutil
import sys
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from . import config, machine, network, rootfs, wayland
from .config import DISTRO_NAMES, Error, Machine
from .distros import get_distro
from .run import capture_output, is_successful, run

GUEST_DESKTOP = "systemd-claude-desktop.service"

Command = Callable[[argparse.Namespace], int | None]


def find_program() -> str:
    found = shutil.which(sys.argv[0])
    if found is None:
        raise Error(f"cannot find the path of {sys.argv[0]}")
    return str(Path(found).absolute())


def as_root(*arguments: str, stdin: str | None = None) -> None:
    run("sudo", find_program(), *arguments, input=stdin)


def require_user() -> None:
    if os.geteuid() == 0:
        raise Error("run this as your user, it calls sudo where needed")


def get_wayland_unit(target: Machine) -> str:
    return f"systemd-claude-wayland-{target.name}.service"


def ensure_started(target: Machine) -> None:
    if not machine.is_running(target):
        as_root("start", target.name)


def ensure_socket(target: Machine) -> None:
    socket = target.exchange / "wayland-0"
    unit = get_wayland_unit(target)
    if socket.is_socket() and is_successful("systemctl", "--user", "is-active", unit):
        return
    run("systemctl", "--user", "stop", unit, check=False, capture_output=True)
    run("systemd-run", "--user", "--quiet", "--collect", f"--unit={unit}",
        f"--setenv=WAYLAND_DISPLAY={os.environ.get('WAYLAND_DISPLAY', '')}",
        find_program(), "hook", "wayland", target.name)  # fmt: skip
    for _ in range(50):
        if socket.is_socket():
            return
        time.sleep(0.1)
    raise Error(f"no Wayland socket after 5 seconds, see: journalctl --user --unit {unit}")


def build_machine(args: argparse.Namespace) -> Machine:
    if config.find_config(args.name):
        raise Error(f"{args.name} already has a configuration")
    is_flake = "#" in args.image
    return Machine(
        name=args.name,
        distro=args.distro or ("nixos" if is_flake else "garuda"),
        image=args.image if is_flake else str(Path(args.image).absolute()),
        owner=capture_output("id", "--user", "--name"),
        guest_user=args.guest_user,
        shares=[str(Path(share).resolve()) for share in args.share],
        ports=args.port,
        render_node=args.render_node,
        kvm=args.kvm,
        allow_domains=args.allow_domain,
        block_domains=args.block_domain,
        allow_networks=args.allow_network,
    )


def create(args: argparse.Namespace) -> None:
    require_user()
    target = build_machine(args) if args.image else config.load_machine(args.name)
    config.require_unique_slot(target)

    image = get_distro(target).build_image()
    if args.image:
        as_root("hook", "configure", target.name, stdin=target.to_toml())
    try:
        as_root("hook", "create", target.name, image)
    except Error:
        if args.image:
            as_root("hook", "unconfigure", target.name)
        raise
    print(f"{target.name} is ready, run Claude Code with: systemd-claude run {target.name}")


def update(args: argparse.Namespace) -> None:
    require_user()
    target = config.load_machine(args.name)
    distro = get_distro(target)
    if distro.update_hint:
        raise Error(distro.update_hint)
    if machine.is_running(target):
        raise Error(f"{target.name} is running, stop it first")
    as_root("hook", "update", target.name, distro.build_image())


def start(args: argparse.Namespace) -> None:
    target = config.load_machine(args.name)
    if os.geteuid() == 0:
        machine.start(target, find_program())
    else:
        ensure_started(target)


def stop(args: argparse.Namespace) -> None:
    target = config.load_machine(args.name)
    if os.geteuid() == 0:
        machine.stop(target)
        return
    run("systemctl", "--user", "stop", get_wayland_unit(target), check=False, capture_output=True)
    as_root("stop", target.name)


def remove(args: argparse.Namespace) -> None:
    require_user()
    target = config.load_machine(args.name)
    if not args.yes:
        answer = input(f"Delete {target.root} with everything in it? Shares are kept. [y/N] ")
        if answer.lower() != "y":
            return
    stop(args)
    as_root("hook", "remove", target.name)


def desktop(args: argparse.Namespace) -> None:
    require_user()
    target = config.load_machine(args.name)
    if machine.find_render_node(target) is None:
        raise Error(
            "KWin needs a GPU for the desktop, set render_node to its /dev/dri/renderD* path"
        )
    ensure_started(target)
    ensure_socket(target)
    run("sudo", "systemctl", f"--machine={target.guest_user}@{target.name}", "--user",
        "start", GUEST_DESKTOP)  # fmt: skip


def run_in_guest(target: Machine, command: list[str]) -> int:
    directory = str(Path.cwd().resolve())
    if not any(Path(directory).is_relative_to(share) for share in target.shares):
        raise Error(f"{directory} is not in a share of {target.name}")
    ensure_started(target)
    if os.environ.get("WAYLAND_DISPLAY"):
        ensure_socket(target)
    return run(
        "sudo", "systemd-run", f"--machine={target.guest_user}@{target.name}", "--user",
        "--quiet", "--collect", "--wait", "--pty" if sys.stdin.isatty() else "--pipe",
        # Leftover processes that ignore SIGTERM would block the exit for 90 seconds
        "--property=TimeoutStopSec=5s",
        f"--working-directory={directory}",
        f"--setenv=TERM={os.environ.get('TERM', 'xterm-256color')}",
        f"--setenv=COLORTERM={os.environ.get('COLORTERM', '')}",
        # kwin_wayland_wrapper numbers its socket from 1
        "--setenv=WAYLAND_DISPLAY=wayland-1",
        "--", "/usr/bin/env", "bash", "-lc", 'exec "$@"', "bash", *command,
        check=False,
    ).returncode  # fmt: skip


def run_claude(args: argparse.Namespace) -> int:
    require_user()
    target = config.load_machine(args.name)
    claude = ["claude", "--mcp-config=/etc/systemd-claude/mcp.json", *target.claude_args]
    return run_in_guest(target, [*claude, *args.arguments])


def shell(args: argparse.Namespace) -> int:
    require_user()
    return run_in_guest(config.load_machine(args.name), args.arguments or ["bash", "-l"])


def list_machines(_args: argparse.Namespace) -> None:
    for target in config.load_machines():
        state = "running" if machine.is_running(target) else "stopped"
        print(f"{target.name:12} {target.distro:7} {state:8} {' '.join(target.shares)}")


def load_built(args: argparse.Namespace) -> Machine:
    """The machine with the image that build_image() returned to the calling user."""
    return replace(config.load_machine(args.name), image=args.image)


def configure(args: argparse.Namespace) -> None:
    config.CREATED_DIR.mkdir(mode=0o755, exist_ok=True)
    (config.CREATED_DIR / f"{args.name}.toml").write_text(sys.stdin.read())


def unconfigure(args: argparse.Namespace) -> None:
    (config.CREATED_DIR / f"{args.name}.toml").unlink(missing_ok=True)


def delete(args: argparse.Namespace) -> None:
    rootfs.remove(config.load_machine(args.name))
    unconfigure(args)


def serve_wayland(args: argparse.Namespace) -> None:
    target = config.load_machine(args.name)
    wayland.serve_socket(target.exchange / "wayland-0", target.name)


HOOKS: dict[str, Command] = {
    "configure": configure,
    "unconfigure": unconfigure,
    "create": lambda args: rootfs.create(load_built(args)),
    "update": lambda args: get_distro(load_built(args)).install(),
    "remove": delete,
    "prepare": lambda args: machine.prepare(config.load_machine(args.name)),
    "network": lambda args: network.configure_network(config.load_machine(args.name)),
    "cleanup": lambda args: machine.cleanup(config.load_machine(args.name)),
    "wayland": serve_wayland,
}


def build_parser() -> argparse.ArgumentParser:
    main_parser = argparse.ArgumentParser(prog="systemd-claude")
    commands = main_parser.add_subparsers(required=True, metavar="command")

    def command(name: str, function: Command, description: str) -> argparse.ArgumentParser:
        sub = commands.add_parser(name, help=description, description=description)
        sub.set_defaults(function=function)
        sub.add_argument("name")
        return sub

    sub = command("create", create, "create a machine")
    sub.add_argument(
        "--image",
        help="<flake>#<nixosConfiguration>, or a Garuda root directory or tar archive, "
        "not needed for machines declared in /etc/systemd-claude",
    )
    sub.add_argument("--distro", choices=DISTRO_NAMES, help="default: guessed from --image")
    sub.add_argument("--share", action="append", default=[], help="writable directory, repeatable")
    sub.add_argument(
        "--port", action="append", default=[], type=int, help="host loopback TCP port, repeatable"
    )
    sub.add_argument("--render-node", default="auto", help="auto, none or a /dev/dri path")
    sub.add_argument("--kvm", action="store_true", help="give the machine access to KVM")
    sub.add_argument(
        "--allow-domain",
        action="append",
        default=[],
        help="reach only these domains and their subdomains, repeatable",
    )
    sub.add_argument(
        "--block-domain",
        action="append",
        default=[],
        help="domain that does not resolve, repeatable",
    )
    sub.add_argument(
        "--allow-network",
        action="append",
        default=[],
        help="IPv4 address or network that is always reachable, repeatable",
    )
    sub.add_argument("--guest-user", default="claude")

    command("start", start, "start a machine")
    command("stop", stop, "stop a machine")
    command("desktop", desktop, "open the Plasma desktop of a machine in a window")
    command("update", update, "rebuild a stopped NixOS machine from its flake")

    sub = command("remove", remove, "delete a machine")
    sub.add_argument("--yes", action="store_true", help="do not ask")

    sub = command("run", run_claude, "run Claude Code in the current directory")
    sub.add_argument("arguments", nargs=argparse.REMAINDER)
    sub = command("shell", shell, "run a shell or a command in the current directory")
    sub.add_argument("arguments", nargs=argparse.REMAINDER)

    sub = commands.add_parser("list", help="list machines", description="list machines")
    sub.set_defaults(function=list_machines)

    sub = commands.add_parser("hook")
    sub.add_argument("action", choices=HOOKS)
    sub.add_argument("name")
    sub.add_argument("image", nargs="?")
    sub.set_defaults(function=lambda args: HOOKS[args.action](args))
    return main_parser


def main() -> None:
    args = build_parser().parse_args()
    try:
        sys.exit(args.function(args))
    except Error as error:
        sys.exit(f"systemd-claude: {error}")
    except KeyboardInterrupt:
        sys.exit(130)
