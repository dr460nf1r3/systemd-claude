"""Writing as root to the directory of a machine, where root in the machine can place links."""

import shutil
from pathlib import Path

from .config import Error
from .run import run


def require_real_directory(path: Path) -> None:
    if path.is_symlink():
        raise Error(f"{path} is a link that could lead to the files of the host, remove it")


def run_confined(root: Path, *command: str | Path) -> None:
    """Runs a command that can write to nothing on the host except root."""
    program = shutil.which(command[0])
    if program is None:
        raise Error(f"{command[0]} is not installed")
    run("systemd-run", "--quiet", "--collect", "--wait", "--pipe", "--expand-environment=no",
        "--property=ProtectSystem=strict", f"--property=ReadWritePaths={root}",
        "--property=PrivateDevices=yes", "--property=ProtectKernelTunables=yes",
        "--property=PrivateTmp=yes", "--setenv=HOME=/tmp",
        "--", program, *command[1:])  # fmt: skip
