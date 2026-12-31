"""Checks whether this host can run machines, and names what is missing."""

import shutil
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from . import config, machine, wayland
from .config import Error, Machine
from .run import capture_output, is_successful

PROGRAMS = {
    "systemd-nspawn": "runs the machines, often in the package systemd-container",
    "machinectl": "copies and deletes machines, often in the package systemd-container",
    "dnsmasq": "is the name server of the machines",
    "iptables": "filters the network",
    "setfacl": "protects the runtime directory, often in the package acl",
    "ipset": "is needed for allow_domains",
}
USER_NAMESPACES = Path("/proc/sys/user/max_user_namespaces")
TEMPORARY = ("tmpfs", "ramfs")


@dataclass(frozen=True)
class Result:
    state: str
    text: str


def ok(text: str) -> Result:
    return Result("ok", text)


def note(text: str) -> Result:
    return Result("note", text)


def problem(text: str) -> Result:
    return Result("problem", text)


def run_checks() -> bool:
    """Prints all results and returns whether machines can run."""
    results = [*_check_host(), *_check_desktop()]
    for target in config.load_machines():
        results += _check_machine(target)
    for result in results:
        print(f"{result.state:8} {result.text}")
    return all(result.state != "problem" for result in results)


def _check_host() -> Iterator[Result]:
    for program, purpose in PROGRAMS.items():
        if shutil.which(program):
            yield ok(f"{program} is installed")
        else:
            yield problem(f"{program} is missing, it {purpose}")

    if USER_NAMESPACES.exists() and int(USER_NAMESPACES.read_text()) == 0:
        yield problem(f"user namespaces are turned off, set {USER_NAMESPACES} above 0")

    file_system = _find_file_system(config.MACHINES_DIR)
    if file_system == "btrfs":
        yield ok(f"{config.MACHINES_DIR} is on Btrfs, snapshots work")
    else:
        yield note(f"{config.MACHINES_DIR} is on {file_system}, snapshots need Btrfs")
    for directory in (config.MACHINES_DIR, config.CREATED_DIR):
        if _find_file_system(directory) in TEMPORARY:
            yield note(f"{directory} is in RAM, its machines are lost after a reboot")

    if machine.KVM.exists():
        yield ok("KVM is available for machines with kvm")
    else:
        yield note(f"{machine.KVM} does not exist, turn on virtualization in the firmware setup")
    if is_successful("systemctl", "is-active", "--quiet", "firewalld.service"):
        yield note("firewalld is active, it is untested and may block the network of machines")


def _find_file_system(path: Path) -> str:
    while not path.exists():
        path = path.parent
    return capture_output("stat", "--file-system", "--format=%T", path)


def _check_desktop() -> Iterator[Result]:
    entry = next(iter(sorted(Path("/dev/dri").glob("renderD*"))), None)
    node = machine.find_automatic_render_node()
    if node:
        yield ok(f"{node} renders the desktop")
    elif entry:
        yield note(f"no AMD or Intel GPU was found, set render_node, for example to {entry}")
    else:
        yield note("no GPU was found, machines work without a desktop")
    try:
        wayland.check_compositor()
    except Error as error:
        yield note(f"the desktop does not open here: {error}")
    else:
        yield ok("the compositor can show the desktop")


def _check_machine(target: Machine) -> Iterator[Result]:
    problems = [
        f"share {share} is not a directory"
        for share in target.all_shares
        if not Path(share).is_dir()
    ]
    try:
        machine.find_devices(target)
        config.require_unique_slot(target)
    except Error as error:
        problems.append(str(error))
    yield from (problem(f"{target.name}: {text}") for text in problems)
    if machine.is_outdated(target):
        yield note(f"{target.name}: the configuration has changed, it applies after a restart")
    if not problems:
        yield ok(f"{target.name}: the configuration is valid")
