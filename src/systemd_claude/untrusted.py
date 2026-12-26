"""Writing as root to the directory of a machine, where root in the machine can place links."""

from pathlib import Path

from .config import Error


def require_real_directory(path: Path) -> None:
    if path.is_symlink():
        raise Error(f"{path} is a link that could lead to the files of the host, remove it")
