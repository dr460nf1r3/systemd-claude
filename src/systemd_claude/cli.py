import argparse
import itertools
import json
import os
import secrets
import shutil
import signal
import sys
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from tempfile import TemporaryFile
from typing import Any, BinaryIO

from . import (
    audit,
    completion,
    config,
    desktop,
    doctor,
    jobs,
    machine,
    network,
    notify,
    portfilter,
    remote,
    rootfs,
    setup,
    snapshots,
    status,
    wayland,
)
from .config import DISTRO_NAMES, Error, Machine
from .distros import get_distro
from .prompt import render_prompt
from .run import capture_output, is_successful, run

Command = Callable[[argparse.Namespace], int | None]

# Options of run that follow the name of the machine
RUN_OPTIONS = ("--ephemeral", "--project-only")


@dataclass(frozen=True)
class Session:
    directory: str
    terminal: bool
    keep_processes: bool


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


def load_as_user(args: argparse.Namespace) -> Machine:
    require_user()
    return config.load_machine(args.name)


def require_stopped(target: Machine) -> None:
    if machine.is_running(target):
        raise Error(f"{target.name} is running, stop it first: systemd-claude stop {target.name}")


def is_confirmed(args: argparse.Namespace, question: str) -> bool:
    return args.yes or input(f"{question} [y/N] ").lower() == "y"


def ensure_started(target: Machine) -> None:
    if not machine.is_running(target):
        as_root("start", target.name)
    elif machine.is_outdated(target):
        as_root("hook", "refresh", target.name)


def get_helper_unit(target: Machine, helper: str) -> str:
    return f"systemd-claude-{helper}-{target.name}.service"


def ensure_helper(target: Machine, helper: str, socket_name: str) -> None:
    """Starts a hook in the session of the user, which offers a socket to the machine."""
    socket = target.exchange / socket_name
    unit = get_helper_unit(target, helper)
    if socket.is_socket() and is_successful("systemctl", "--user", "is-active", unit):
        return
    run("systemctl", "--user", "stop", unit, check=False, capture_output=True)
    run("systemd-run", "--user", "--quiet", "--collect", f"--unit={unit}",
        f"--setenv=WAYLAND_DISPLAY={os.environ.get('WAYLAND_DISPLAY', '')}",
        find_program(), "hook", helper, target.name)  # fmt: skip
    for _ in range(50):
        if socket.is_socket():
            return
        time.sleep(0.1)
    raise Error(f"no {helper} socket after 5 seconds, see: journalctl --user --unit {unit}")


def stop_helpers(target: Machine) -> None:
    units = [get_helper_unit(target, helper) for helper in ("wayland", "notify")]
    run("systemctl", "--user", "stop", *units, check=False, capture_output=True)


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
        read_only_shares=[str(Path(share).resolve()) for share in args.share_read_only],
        hidden_files=args.hide,
        read_only_files=args.protect,
        audit_files=args.audit,
        ports=args.port,
        port_rules=args.port_rule,
        render_node=args.render_node,
        window_size=args.window_size,
        window_scale=args.window_scale,
        kvm=args.kvm,
        ephemeral=args.ephemeral,
        project_only=args.project_only,
        memory=args.memory,
        cpus=args.cpus,
        tasks=args.tasks,
        allow_domains=args.allow_domain,
        block_domains=args.block_domain,
        allow_networks=args.allow_network,
        claude_config=args.claude_config,
        claude_shares=args.claude_share,
        packages=args.package,
        setup=args.setup.read_text() if args.setup else "",
        prompt=args.prompt,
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


def copy_machine(source: Machine, target: Machine, label: str) -> None:
    as_root("hook", "configure", target.name, stdin=target.to_toml())
    try:
        as_root("hook", "clone", target.name, f"{source.name}@{label}")
    except Error:
        as_root("hook", "unconfigure", target.name)
        raise


def clone(args: argparse.Namespace) -> None:
    source = load_as_user(args)
    if config.find_config(args.new):
        raise Error(f"{args.new} already has a configuration")
    target = replace(source, name=args.new)
    config.require_unique_slot(target)
    if not args.snapshot:
        require_stopped(source)
    copy_machine(source, target, args.snapshot or "")
    print(f"{target.name} is ready, run Claude Code with: systemd-claude run {target.name}")


def update(args: argparse.Namespace) -> int | None:
    target = load_as_user(args)
    require_stopped(target)
    if target.ephemeral:
        raise Error(f"{target.name} would lose the update, turn off ephemeral first")
    distro = get_distro(target)
    image = distro.build_image()
    as_root("hook", "snapshot-update", target.name)
    if distro.update_command:
        return run_in_guest(target, list(distro.update_command), Path("/"))
    as_root("hook", "update", target.name, image)
    return None


def snapshot(args: argparse.Namespace) -> None:
    target = load_as_user(args)
    label = args.label or snapshots.build_label()
    snapshots.get_path(target, label)
    if label.startswith(snapshots.AUTOMATIC_PREFIX):
        raise Error(f"labels with {snapshots.AUTOMATIC_PREFIX} are for the snapshots of update")
    require_stopped(target)
    as_root("hook", "snapshot", target.name, label)
    print(f"Restore it with: systemd-claude restore {target.name} {label}")


def list_snapshots(args: argparse.Namespace) -> None:
    as_root("hook", "snapshots", load_as_user(args).name)


def restore(args: argparse.Namespace) -> None:
    target = load_as_user(args)
    require_stopped(target)
    question = f"Replace {target.name} with the snapshot {args.label}? Its present state is lost."
    if is_confirmed(args, question):
        as_root("hook", "restore", target.name, args.label)


def remove_snapshot(args: argparse.Namespace) -> None:
    target = load_as_user(args)
    if is_confirmed(args, f"Delete the snapshot {args.label} of {target.name}?"):
        as_root("hook", "remove-snapshot", target.name, args.label)


def start(args: argparse.Namespace) -> None:
    target = config.load_machine(args.name)
    if os.geteuid() == 0:
        machine.start(target, find_program())
        setup.apply(target)
    else:
        ensure_started(target)


def stop(args: argparse.Namespace) -> None:
    target = config.load_machine(args.name)
    if os.geteuid() == 0:
        machine.stop(target)
        return
    stop_helpers(target)
    as_root("stop", target.name)


def remove(args: argparse.Namespace) -> None:
    target = load_as_user(args)
    if not is_confirmed(args, f"Delete {target.root} and its snapshots? Shares are kept."):
        return
    stop(args)
    as_root("hook", "remove", target.name)


def open_desktop(args: argparse.Namespace) -> None:
    target = load_as_user(args)
    if machine.find_render_node(target) is None:
        raise Error(
            "KWin needs a GPU for the desktop, set render_node to its /dev/dri/renderD* path"
        )
    ensure_started(target)
    if not args.headless:
        ensure_helper(target, "wayland", "wayland-0")
    desktop.start(target, headless=args.headless)


def load_with_desktop(args: argparse.Namespace) -> Machine:
    target = load_as_user(args)
    if not machine.is_running(target) or not desktop.is_active(target):
        raise Error(f"no desktop, start it with: systemd-claude desktop {target.name}")
    return target


def copy_clipboard(args: argparse.Namespace) -> None:
    target = load_with_desktop(args)
    with TemporaryFile() as types, TemporaryFile() as content:
        if args.direction == "push":
            run("wl-paste", "--list-types", check=False, stdout=types)
            kind = desktop.choose_clipboard_type(types)
            run("wl-paste", "--no-newline", f"--type={kind}", stdout=content)
            content.seek(0)
            # wl-copy stays in the background to offer the content
            status_code = run_in_guest(
                target, ["wl-copy", f"--type={kind}"], Path("/"), keep_processes=True, stdin=content
            )
        else:
            run_in_guest(target, ["wl-paste", "--list-types"], Path("/"), stdout=types)
            kind = desktop.choose_clipboard_type(types)
            paste = ["wl-paste", "--no-newline", f"--type={kind}"]
            status_code = run_in_guest(target, paste, Path("/"), stdout=content)
            content.seek(0)
            if status_code == 0:
                run("wl-copy", f"--type={kind}", stdin=content)
    if status_code != 0:
        raise Error(f"the clipboard of {target.name} is not available")


def take_screenshot(args: argparse.Namespace) -> None:
    target = load_with_desktop(args)
    path = args.file or Path(f"{target.name}-{snapshots.build_label()}.png")
    with path.open("xb") as file:
        status_code = run_in_guest(
            target, ["bash", "-c", desktop.SCREENSHOT], Path("/"), stdout=file
        )
    if status_code != 0:
        path.unlink()
        raise Error("Spectacle did not take a screenshot")
    print(path)


def find_shared_directory(target: Machine) -> Path:
    directory = Path.cwd().resolve()
    if not any(directory.is_relative_to(share) for share in target.all_shares):
        raise Error(f"{directory} is not in a share of {target.name}")
    return directory


def run_in_guest(
    target: Machine,
    command: list[str],
    directory: Path,
    *,
    keep_processes: bool = False,
    **streams: BinaryIO,
) -> int:
    ensure_started(target)
    if os.environ.get("WAYLAND_DISPLAY"):
        ensure_helper(target, "wayland", "wayland-0")
    session = Session(
        directory=str(directory),
        terminal=sys.stdin.isatty() and not streams,
        keep_processes=keep_processes,
    )
    return run(
        "sudo", find_program(), "hook", "session", target.name, json.dumps(asdict(session)),
        *command,
        check=False, **streams,
    ).returncode  # fmt: skip


def start_session(args: argparse.Namespace) -> None:
    """Root starts it, but the caller only chooses what runs in the machine."""
    target = config.load_machine(args.name)
    session = Session(**json.loads(args.value))
    wrapper = f"{get_distro(target).systemd_run} --user --scope --quiet --collect --"
    command = [
        "systemd-run", f"--machine={target.session}", "--user",
        "--quiet", "--collect", "--wait", "--pty" if session.terminal else "--pipe",
        # Leftover processes that ignore SIGTERM would block the exit for 90 seconds
        "--property=TimeoutStopSec=5s",
        f"--property=KillMode={'process' if session.keep_processes else 'control-group'}",
        # Background jobs get units of their own, so they outlive this one. Not through env,
        # which is a multi-call program on NixOS and fails with the names Claude Code sets
        f"--setenv=CLAUDE_CODE_PROCESS_WRAPPER={wrapper}",
        # Otherwise systemd replaces $NAME in the arguments
        "--expand-environment=no",
        f"--working-directory={session.directory}",
        f"--setenv=TERM={os.environ.get('TERM', 'xterm-256color')}",
        f"--setenv=COLORTERM={os.environ.get('COLORTERM', '')}",
        # kwin_wayland_wrapper numbers its socket from 1
        "--setenv=WAYLAND_DISPLAY=wayland-1",
        "--", "/usr/bin/env", "bash", "-lc", 'exec "$@"', "bash", *args.command,
    ]  # fmt: skip
    os.execvp(command[0], command)  # noqa: S606


def run_claude(args: argparse.Namespace) -> int:
    target = load_as_user(args)
    options = list(itertools.takewhile(RUN_OPTIONS.__contains__, args.arguments))
    arguments = args.arguments[len(options) :]
    project_only = target.project_only or "--project-only" in options
    if not (project_only or options):
        return start_claude(target, arguments, args.wrapper, args.env)
    directory = find_shared_directory(target)
    if is_background(arguments):
        raise Error("a temporary copy is deleted at the end, so it cannot run background jobs")
    if project_only:
        target = share_only_project(target, directory)
    return run_in_copy(target, arguments, args.wrapper, args.env)


def share_only_project(target: Machine, directory: Path) -> Machine:
    """The machine with the Git repository of the directory as its only share."""
    # The innermost share, which decides whether the directory is writable
    share = max(
        (Path(share) for share in target.all_shares if directory.is_relative_to(share)),
        key=lambda path: len(path.parts),
    )
    parents = [path for path in (directory, *directory.parents) if path.is_relative_to(share)]
    project = next((path for path in parents if (path / ".git").exists()), directory)
    is_writable = str(share) in target.shares
    return replace(
        target,
        shares=[str(project)] if is_writable else [],
        read_only_shares=[] if is_writable else [str(project)],
        claude_shares=[],
    )


def run_in_copy(
    source: Machine, arguments: list[str], wrapper: str | None, env: list[tuple[str, str]]
) -> int:
    """Runs Claude Code in a copy of the machine, which is deleted afterwards."""
    target = replace(source, name=f"tmp-{secrets.token_hex(3)}", ephemeral=True)
    config.require_unique_slot(target)
    # Closing the terminal must not leave the copy behind
    for number in (signal.SIGHUP, signal.SIGTERM):
        signal.signal(number, signal.default_int_handler)
    copy_machine(source, target, "")
    try:
        return start_claude(target, arguments, wrapper, env)
    finally:
        stop_helpers(target)
        as_root("stop", target.name)
        as_root("hook", "remove", target.name)


def start_claude(
    target: Machine, arguments: list[str], wrapper: str | None, env: list[tuple[str, str]]
) -> int:
    directory = find_shared_directory(target)
    ensure_started(target)
    if machine.find_render_node(target):
        desktop.start(target, headless=True)
    settings: dict[str, Any] = {}
    if target.notifications:
        ensure_helper(target, "notify", notify.SOCKET)
        settings |= notify.build_settings()
    if env:
        # A session that moves to the background loses the variables of its process
        settings["env"] = dict(env)
    if remote.is_server(arguments):
        command = remote.build_command(target, arguments, settings)
    else:
        command = [
            "claude",
            *([f"--settings={json.dumps(settings)}"] if settings else []),
            "--mcp-config=/etc/systemd-claude/mcp.json",
            f"--append-system-prompt={render_prompt(target)}",
            *target.claude_args,
            *arguments,
        ]
    if wrapper:
        command = ["bash", "-c", wrapper, "bash", *command]
    before = audit.read_state(target)
    try:
        return run_in_guest(target, command, directory)
    finally:
        audit.print_changes(before, audit.read_state(target))


def is_background(arguments: list[str]) -> bool:
    return not {"--bg", "--background"}.isdisjoint(arguments)


def manage_jobs(args: argparse.Namespace) -> int:
    target = load_as_user(args)
    if args.action and not args.job:
        raise Error(f"{args.action} needs the ID of a job, see: systemd-claude jobs {target.name}")
    command = [args.action, args.job] if args.action else ["agents"]
    return run_in_guest(target, ["claude", *command], Path("/home", target.guest_user))


def attach(args: argparse.Namespace) -> int:
    if args.job:
        args.action = "attach"
        return manage_jobs(args)
    target = load_as_user(args)
    directory = find_shared_directory(target)
    with TemporaryFile() as output:
        command = ["claude", "agents", "--json", "--all"]
        if run_in_guest(target, command, directory, stdout=output) != 0:
            raise Error(f"cannot list the background jobs of {target.name}")
        output.seek(0)
        found = jobs.find_jobs(output.read().decode(errors="replace"), directory)
    if not found:
        raise Error(f"no background job in {directory}, see: systemd-claude jobs {target.name}")
    command = ["attach", found[0]] if len(found) == 1 else ["agents", f"--cwd={directory}"]
    return run_in_guest(target, ["claude", *command], directory)


def shell(args: argparse.Namespace) -> int:
    target = load_as_user(args)
    command = args.arguments or ["bash", "-l"]
    return run_in_guest(target, command, find_shared_directory(target))


def print_prompt(args: argparse.Namespace) -> None:
    print(render_prompt(config.load_machine(args.name)))


def check_host(_args: argparse.Namespace) -> int:
    require_user()
    return 0 if doctor.run_checks() else 1


def list_machines(_args: argparse.Namespace) -> None:
    for target in config.load_machines():
        state = "running" if machine.is_running(target) else "stopped"
        print(f"{target.name:12} {target.distro:7} {state:8} {' '.join(target.all_shares)}")


def load_built(args: argparse.Namespace) -> Machine:
    """The machine with the image that build_image() returned to the calling user."""
    return replace(config.load_machine(args.name), image=args.value)


def configure(args: argparse.Namespace) -> None:
    config.CREATED_DIR.mkdir(mode=0o755, exist_ok=True)
    (config.CREATED_DIR / f"{args.name}.toml").write_text(sys.stdin.read())


def unconfigure(args: argparse.Namespace) -> None:
    (config.CREATED_DIR / f"{args.name}.toml").unlink(missing_ok=True)


def refresh(args: argparse.Namespace) -> None:
    """Restarts a machine whose configuration has changed, if nothing runs in it."""
    target = config.load_machine(args.name)
    if not machine.is_outdated(target):
        return
    if activity := status.find_activity(target):
        print(
            f"{target.name}: the configuration has changed, but {' and '.join(activity)} "
            f"would be interrupted. It applies at the next run after they have ended, "
            f"or with: systemd-claude stop {target.name}"
        )
        return
    print(f"{target.name}: the configuration has changed, restarting")
    machine.stop(target)
    machine.start(target, find_program())
    setup.apply(target)


def show_status(args: argparse.Namespace) -> None:
    as_root("hook", "status", load_as_user(args).name)


def show_logs(args: argparse.Namespace) -> int:
    target = load_as_user(args)
    source = (
        f"--machine={target.name}"
        if machine.is_running(target)
        else f"--directory={target.root}/var/log/journal"
    )
    return run("sudo", "journalctl", source, *args.arguments, check=False).returncode


def show_blocked(args: argparse.Namespace) -> None:
    target = load_as_user(args)
    if not (target.allow_domains or target.block_domains):
        raise Error(f"{target.name} has neither allow_domains nor block_domains, nothing is logged")
    journal = capture_output(
        "sudo",
        "journalctl",
        "--boot",
        "--output=short-iso",
        f"--unit={network.get_dns_unit(target)}",
    )
    blocked = network.find_blocked_domains(journal)
    for domain, (count, time_of_last) in sorted(blocked.items(), key=lambda item: -item[1][0]):
        print(f"{count:6} {time_of_last} {domain}")


def copy_root(args: argparse.Namespace) -> None:
    target = config.load_machine(args.name)
    if target.root.exists():
        raise Error(f"{target.root} already exists")
    name, _, label = args.value.partition("@")
    source = config.load_machine(name)
    if machine.is_running(source) and not label and not snapshots.is_supported(source):
        raise Error(f"{name} is running, only Btrfs can copy it in this state")
    rootfs.copy_tree(snapshots.find(source, label) if label else source.root, target.root)
    rootfs.reset_identity(target.root)


def delete(args: argparse.Namespace) -> None:
    target = config.load_machine(args.name)
    snapshots.remove_all(target)
    rootfs.delete_tree(target.root)
    unconfigure(args)


def serve_wayland(args: argparse.Namespace) -> None:
    target = config.load_machine(args.name)
    wayland.serve_socket(target.exchange / "wayland-0", target.name)


def on_machine(function: Callable[[Machine], None]) -> Command:
    return lambda args: function(config.load_machine(args.name))


HOOKS: dict[str, Command] = {
    "configure": configure,
    "unconfigure": unconfigure,
    "create": lambda args: rootfs.create(load_built(args)),
    "update": lambda args: get_distro(load_built(args)).install(),
    "clone": copy_root,
    "refresh": refresh,
    "session": start_session,
    "status": on_machine(status.print_status),
    "remove": delete,
    "snapshot": lambda args: snapshots.create(config.load_machine(args.name), args.value),
    "snapshot-update": on_machine(snapshots.create_automatic),
    "snapshots": on_machine(snapshots.print_list),
    "restore": lambda args: snapshots.restore(config.load_machine(args.name), args.value),
    "remove-snapshot": lambda args: snapshots.remove(config.load_machine(args.name), args.value),
    "prepare": on_machine(machine.prepare),
    "network": on_machine(network.configure_network),
    "cleanup": on_machine(machine.cleanup),
    "wayland": serve_wayland,
    "notify": on_machine(notify.serve),
    "filter": lambda args: portfilter.serve(config.load_machine(args.name), int(args.value)),
}


def add_create_options(sub: argparse.ArgumentParser) -> None:
    def add_list(flag: str, description: str, **options: Any) -> None:
        sub.add_argument(
            flag, action="append", default=[], help=f"{description}, repeatable", **options
        )

    sub.add_argument(
        "--image",
        help="<flake>#<nixosConfiguration>, or a Garuda root directory or tar archive, "
        "not needed for machines declared in /etc/systemd-claude",
    )
    sub.add_argument("--distro", choices=DISTRO_NAMES, help="default: guessed from --image")
    add_list("--share", "writable directory")
    add_list("--share-read-only", "directory that the machine cannot change")
    add_list(
        "--hide",
        "files in the shares that the machine cannot read, such as .env",
        metavar="PATTERN",
    )
    add_list(
        "--protect",
        "files in the shares that the machine cannot change, such as .git/hooks",
        metavar="PATTERN",
    )
    add_list(
        "--audit",
        "files in the shares whose changes are listed after a run, such as .git/hooks",
        metavar="PATTERN",
    )
    add_list("--port", "host loopback TCP port", type=int)
    add_list(
        "--port-rule",
        "HTTP requests that a port accepts, such as '8080 GET /docs/*', all without a rule",
        metavar="RULE",
    )
    sub.add_argument("--render-node", default="auto", help="auto, nvidia, none or a /dev/dri path")
    sub.add_argument("--window-size", default="1600x900", help="size of the desktop")
    sub.add_argument("--window-scale", default=1.0, type=float, help="scaling of the desktop")
    sub.add_argument("--kvm", action="store_true", help="give the machine access to KVM")
    sub.add_argument(
        "--ephemeral", action="store_true", help="discard all changes when the machine stops"
    )
    sub.add_argument(
        "--project-only",
        action="store_true",
        help="share only the current project with Claude Code, in a temporary copy",
    )
    sub.add_argument("--memory", default="", help="limit of RAM, for example 16G or 50%%")
    sub.add_argument("--cpus", default=0, type=int, help="limit of CPU time in cores")
    sub.add_argument("--tasks", default=0, type=int, help="limit of processes and threads")
    add_list("--allow-domain", "reach only these domains and their subdomains")
    add_list("--block-domain", "domain that does not resolve")
    add_list("--allow-network", "IPv4 address or network that is always reachable")
    sub.add_argument("--guest-user", default="claude")
    add_list(
        "--claude-config", "entry of ~/.claude to share read-only, such as skills or CLAUDE.md"
    )
    add_list("--claude-share", "directory in ~/.claude to share writable, such as projects")
    add_list("--package", "package to install")
    sub.add_argument(
        "--setup", type=Path, metavar="FILE", help="Bash script that sets up the machine once"
    )
    sub.add_argument("--prompt", default="", help="further instructions for Claude Code")


def parse_variable(text: str) -> tuple[str, str]:
    name, separator, value = text.partition("=")
    if not (name and separator):
        raise argparse.ArgumentTypeError(f"{text} is not NAME=VALUE")
    return name, value


def add_run_options(sub: argparse.ArgumentParser) -> None:
    sub.add_argument(
        "--env",
        action="append",
        default=[],
        type=parse_variable,
        metavar="NAME=VALUE",
        help="environment variable for Claude Code, also in the background, can be repeated",
    )
    sub.add_argument(
        "--wrapper",
        metavar="SCRIPT",
        help='Bash script that runs in the machine and starts Claude Code with "$@"',
    )
    sub.add_argument(
        "arguments",
        nargs=argparse.REMAINDER,
        help="arguments of claude, after --ephemeral to run it in a temporary copy, "
        "or --project-only to also share only the current project with it",
    )


def add_snapshot_commands(command: Callable[..., argparse.ArgumentParser]) -> None:
    sub = command("snapshot", snapshot, "take a snapshot of a stopped machine")
    sub.add_argument("label", nargs="?", help="default: the date and time")
    command("snapshots", list_snapshots, "list the snapshots of a machine")
    sub = command("restore", restore, "replace a stopped machine with one of its snapshots")
    sub.add_argument("label")
    sub.add_argument("--yes", action="store_true", help="do not ask")
    sub = command("remove-snapshot", remove_snapshot, "delete a snapshot")
    sub.add_argument("label")
    sub.add_argument("--yes", action="store_true", help="do not ask")


def build_parser() -> argparse.ArgumentParser:
    main_parser = argparse.ArgumentParser(prog="systemd-claude")
    commands = main_parser.add_subparsers(required=True, metavar="command")

    def add(name: str, function: Command, description: str) -> argparse.ArgumentParser:
        sub = commands.add_parser(name, help=description, description=description)
        sub.set_defaults(function=function)
        return sub

    def command(name: str, function: Command, description: str) -> argparse.ArgumentParser:
        sub = add(name, function, description)
        sub.add_argument("name")
        return sub

    add_create_options(command("create", create, "create a machine"))

    sub = command("clone", clone, "copy a stopped machine or a snapshot to a new machine")
    sub.add_argument("new", help="name of the new machine")
    sub.add_argument("--snapshot", metavar="LABEL", help="copy this snapshot instead")

    command("start", start, "start a machine")
    command("stop", stop, "stop a machine")
    sub = command("desktop", open_desktop, "open the Plasma desktop of a machine in a window")
    sub.add_argument("--headless", action="store_true", help="run it without a window")
    sub = command("clipboard", copy_clipboard, "copy the clipboard to the machine or back")
    sub.add_argument("direction", choices=("push", "pull"), help="push copies to the machine")
    sub = command("screenshot", take_screenshot, "save a picture of the desktop on the host")
    sub.add_argument("file", nargs="?", type=Path, help="default: a PNG in the current directory")
    command("update", update, "take a snapshot of a stopped machine and update it")
    command("prompt", print_prompt, "show what Claude Code is told about a machine")

    add_snapshot_commands(command)

    command("status", show_status, "show the state of a machine and what runs in it")
    sub = command("logs", show_logs, "show the journal of a machine")
    sub.add_argument("arguments", nargs=argparse.REMAINDER, help="options of journalctl")

    command("blocked", show_blocked, "list the domains that a machine was not allowed to reach")

    sub = command("remove", remove, "delete a machine")
    sub.add_argument("--yes", action="store_true", help="do not ask")

    add_run_options(command("run", run_claude, "run Claude Code in the current directory"))
    sub = command("jobs", manage_jobs, "list background jobs, or work with one of them")
    sub.add_argument("action", nargs="?", choices=("attach", "logs", "stop", "rm"))
    sub.add_argument("job", nargs="?", help="ID of the job")
    sub = command("attach", attach, "open the background job of the current directory")
    sub.add_argument("job", nargs="?", help="ID of a job in any directory")
    sub = command("shell", shell, "run a shell or a command in the current directory")
    sub.add_argument("arguments", nargs=argparse.REMAINDER)

    add("list", list_machines, "list machines")
    add("doctor", check_host, "check whether this host can run machines")
    sub = add("completion", completion.print_script, "print the completion script for a shell")
    sub.add_argument("shell", choices=completion.SHELLS)

    sub = commands.add_parser("hook")
    sub.add_argument("action", choices=HOOKS)
    sub.add_argument("name")
    sub.add_argument("value", nargs="?")
    sub.add_argument("command", nargs=argparse.REMAINDER)
    sub.set_defaults(function=lambda args: HOOKS[args.action](args))
    return main_parser


def main() -> None:
    parser = build_parser()
    # argparse would take the options among the words as its own
    if sys.argv[1:2] == ["complete"]:
        completion.print_candidates(parser, sys.argv[2:])
        return
    args = parser.parse_args()
    try:
        sys.exit(args.function(args))
    except Error as error:
        sys.exit(f"systemd-claude: {error}")
    except KeyboardInterrupt:
        sys.exit(130)
