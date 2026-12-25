"""Finds the files in shares that a machine must not read or change."""

import os
import re
from collections.abc import Iterator
from fnmatch import fnmatch
from pathlib import Path

from .config import Error, Machine


def render_protection(machine: Machine) -> list[str]:
    """Lines for the [Files] section of the .nspawn file."""
    if not (machine.hidden_files or machine.read_only_files):
        return []
    lines = []
    for index, share in enumerate(machine.all_shares):
        hidden: list[Path] = []
        for path in _walk(Path(share), hidden, machine.hidden_files):
            if _matches(path, machine.read_only_files):
                source = machine.runtime / "shares" / str(index) / path.relative_to(share)
                lines.append(f"BindReadOnly={source}:{_check(path)}")
        lines += [f"Inaccessible={_check(path)}" for path in hidden]
    return lines


def _walk(share: Path, hidden: list[Path], patterns: list[str]) -> Iterator[Path]:
    for directory, directories, files in os.walk(share):
        for name in (*directories, *files):
            path = Path(directory, name)
            if path.is_symlink():
                continue
            if _matches(path, patterns):
                hidden.append(path)
            else:
                yield path
        directories[:] = [name for name in directories if Path(directory, name) not in hidden]


def _matches(path: Path, patterns: list[str]) -> bool:
    for pattern in patterns:
        parts = Path(pattern).parts
        names = path.parts[-len(parts) :]
        if len(names) == len(parts) and all(map(fnmatch, names, parts)):
            return True
    return False


def _check(path: Path) -> Path:
    if re.search(r"[\n:\\\\%]", str(path)):
        raise Error(f"{path} cannot be protected, because its name contains : \\ or %")
    return path
