"""Btrfs snapshots of stopped machines, stored next to the root directory."""

import re
from datetime import datetime
from pathlib import Path

from . import rootfs
from .config import Error, Machine
from .run import capture_output, is_successful, run

LABEL_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,39}")
AUTOMATIC_PREFIX = "update-"
KEPT_AUTOMATIC = 3


def build_label() -> str:
    return datetime.now().astimezone().strftime("%Y%m%d-%H%M%S")


def get_path(machine: Machine, label: str) -> Path:
    if not LABEL_PATTERN.fullmatch(label):
        raise Error(f"snapshot label {label!r} must match {LABEL_PATTERN.pattern}")
    # Machine names contain no @, so this is never the root of another machine
    return machine.root.with_name(f"{machine.name}@{label}")


def find_labels(machine: Machine) -> list[str]:
    prefix = f"{machine.name}@"
    paths = machine.root.parent.glob(f"{prefix}*")
    return sorted(path.name.removeprefix(prefix) for path in paths)


def is_supported(machine: Machine) -> bool:
    return is_successful("btrfs", "subvolume", "show", machine.root)


def create(machine: Machine, label: str) -> None:
    target = get_path(machine, label)
    if target.exists():
        raise Error(f"{machine.name} already has a snapshot {label}")
    if not is_supported(machine):
        raise Error(f"snapshots need Btrfs, {machine.root} is not a Btrfs subvolume")
    _clone(machine.root, target)


def create_automatic(machine: Machine) -> None:
    if not is_supported(machine):
        print(f"{machine.root} is not a Btrfs subvolume, updating without a snapshot")
        return
    create(machine, AUTOMATIC_PREFIX + build_label())
    automatic = [label for label in find_labels(machine) if label.startswith(AUTOMATIC_PREFIX)]
    for label in automatic[:-KEPT_AUTOMATIC]:
        remove(machine, label)


def restore(machine: Machine, label: str) -> None:
    snapshot = _find(machine, label)
    staged = machine.root.with_name(f"{machine.name}.restore")
    rootfs.delete_tree(staged)
    _clone(snapshot, staged)
    rootfs.delete_tree(machine.root)
    staged.rename(machine.root)


def remove(machine: Machine, label: str) -> None:
    rootfs.delete_tree(_find(machine, label))


def remove_all(machine: Machine) -> None:
    for label in find_labels(machine):
        remove(machine, label)


def print_list(machine: Machine) -> None:
    for label in find_labels(machine):
        details = capture_output("btrfs", "subvolume", "show", get_path(machine, label))
        created = re.search(r"Creation time:\s*(.+)", details)
        print(f"{label:24} {created[1] if created else ''}")


def _find(machine: Machine, label: str) -> Path:
    path = get_path(machine, label)
    if not path.exists():
        raise Error(f"{machine.name} has no snapshot {label}")
    return path


def _clone(source: Path, target: Path) -> None:
    # Unlike btrfs subvolume snapshot, this includes nested subvolumes
    run("machinectl", "clone", source.name, target.name)
