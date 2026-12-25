import shutil
from pathlib import Path

from .config import Error, Machine, require_unique_slot
from .distros import get_distro
from .run import is_successful


def create(machine: Machine) -> None:
    root = machine.root
    if root.exists():
        raise Error(f"{root} already exists")
    require_unique_slot(machine)
    _make_root(root)
    try:
        get_distro(machine).install()
    except BaseException:
        remove(machine)
        raise


def sync_declared(machine: Machine) -> None:
    """Installs the image that the NixOS module of the host declares."""
    distro = get_distro(machine)
    if not distro.is_declared():
        return
    if not machine.root.exists():
        create(machine)
    elif not distro.is_installed():
        distro.install()


def remove(machine: Machine) -> None:
    root = machine.root
    if not root.exists():
        return
    # systemd creates nested subvolumes such as var/lib/portables, machinectl handles them
    if not is_successful("machinectl", "remove", machine.name):
        shutil.rmtree(root)


def _make_root(root: Path) -> None:
    root.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not (shutil.which("btrfs") and is_successful("btrfs", "subvolume", "create", root)):
        root.mkdir()
    root.chmod(0o755)
