import shutil
from pathlib import Path

from .config import Error, Machine, require_unique_slot
from .distros import get_distro
from .run import is_successful, run
from .untrusted import require_real_directory


def create(machine: Machine) -> None:
    root = machine.root
    if root.exists():
        raise Error(f"{root} already exists")
    require_unique_slot(machine)
    _make_root(root)
    try:
        get_distro(machine).install()
    except BaseException:
        delete_tree(root)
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


def delete_tree(root: Path) -> None:
    if not root.exists():
        return
    # systemd creates nested subvolumes such as var/lib/portables, machinectl handles them
    if not is_successful("machinectl", "remove", root.name):
        shutil.rmtree(root)


def copy_tree(source: Path, target: Path) -> None:
    """Copies a root directory, as a snapshot on Btrfs."""
    # Unlike btrfs subvolume snapshot, this includes nested subvolumes
    run("machinectl", "clone", source.name, target.name)


def reset_identity(root: Path) -> None:
    """Lets systemd create a new machine ID, which the journal and D-Bus tell machines apart by."""
    require_real_directory(root / "etc")
    machine_id = root / "etc/machine-id"
    if machine_id.is_file() and not machine_id.is_symlink():
        machine_id.write_text("")


def _make_root(root: Path) -> None:
    root.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not (shutil.which("btrfs") and is_successful("btrfs", "subvolume", "create", root)):
        root.mkdir()
    root.chmod(0o755)
