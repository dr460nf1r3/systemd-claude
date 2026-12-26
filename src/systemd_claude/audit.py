"""Finds files in shares that changed during a run and that the host may execute later."""

import hashlib
import os
import re
import stat
import sys
from collections.abc import Iterator
from fnmatch import translate
from pathlib import Path

from .config import Machine
from .protection import matches

State = dict[Path, str]


def read_state(machine: Machine) -> State:
    if not machine.audit_files:
        return {}
    return {path: _describe(path) for share in machine.shares for path in _find(machine, share)}


def _find(machine: Machine, share: str) -> Iterator[Path]:
    # Most names in a share match nothing, and building their paths is slow
    names = "|".join(translate(Path(pattern).name) for pattern in machine.audit_files)
    is_candidate = re.compile(names).match
    inside: set[str] = set()
    for directory, directories, files in os.walk(share):
        for name in (*directories, *files):
            if directory not in inside and not is_candidate(name):
                continue
            path = Path(directory, name)
            if directory not in inside and not matches(path, machine.audit_files):
                continue
            if path.is_dir() and not path.is_symlink():
                inside.add(str(path))
            else:
                yield path


def _describe(path: Path) -> str:
    """Never follows a link and never waits for a pipe, the machine may have created them."""
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return _describe_unreadable(path)
    with os.fdopen(descriptor, "rb") as file:
        mode = os.fstat(descriptor).st_mode
        content = hashlib.file_digest(file, "sha256").hexdigest() if stat.S_ISREG(mode) else ""
    return f"{mode:o} {content}"


def _describe_unreadable(path: Path) -> str:
    try:
        if path.is_symlink():
            return f"link {path.readlink()}"
        status = path.lstat()
    except OSError:
        return "missing"
    return f"{status.st_mode:o} {status.st_size} {status.st_ctime_ns}"


def print_changes(before: State, after: State) -> None:
    changes = [
        ("new" if path not in before else "deleted" if path not in after else "changed", path)
        for path in sorted(before.keys() | after.keys())
        if before.get(path) != after.get(path)
    ]
    if not changes:
        return
    print("systemd-claude: check these files before the host uses them:", file=sys.stderr)
    for change, path in changes:
        # The machine chooses the names, which could contain control sequences of the terminal
        printable = "".join(part if part.isprintable() else "?" for part in str(path))
        print(f"  {change:8} {printable}", file=sys.stderr)
