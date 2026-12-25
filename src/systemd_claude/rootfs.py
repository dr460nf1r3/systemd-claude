import os
import shutil
from importlib import resources
from pathlib import Path

from .config import GUEST_ID, UID_RANGE, Error, Machine, require_unique_slot
from .run import capture_output, is_successful, run

SYSTEM_PROFILE = "nix/var/nix/profiles/system"

NIX = ("nix", "--extra-experimental-features", "nix-command flakes")

KWIN_MCP_REVISION = "68a4aad47380331e3c355ec080f9182123730c41"
KWIN_MCP_VENV = "/opt/kwin-mcp"

GARUDA_PACKAGES = (
    "at-spi2-core",
    "claude-code",
    "libei",
    "python",
    "python-dbus",
    "python-gobject",
    "python-pillow",
    "python-pip",
    "spectacle",
    "wl-clipboard",
    "xorg-xwayland",
)


def build_nixos(machine: Machine) -> Path:
    """Runs as the owner, so Nix uses the owner's Git access and settings."""
    if machine.image.startswith("/nix/store/"):
        return Path(machine.image)
    flake, separator, name = machine.image.partition("#")
    if not separator:
        raise Error(f"image {machine.image!r} must be <flake>#<nixosConfiguration>")
    attribute = f"{flake}#nixosConfigurations.{name}.config.system.build.toplevel"
    return Path(capture_output(*NIX, "build", "--no-link", "--print-out-paths", attribute))


def create(machine: Machine, system: Path | None) -> None:
    root = machine.root
    if root.exists():
        raise Error(f"{root} already exists")
    require_unique_slot(machine)
    _make_root(root)
    try:
        if system:
            install_nixos(machine, system)
        else:
            _unpack(Path(machine.image), root)
            _provision_garuda(machine)
    except BaseException:
        remove(machine)
        raise


def sync_declared(machine: Machine) -> None:
    """Installs the system that the NixOS module of the host declares."""
    if not machine.image.startswith("/nix/store/"):
        return
    system = Path(machine.image)
    if not machine.root.exists():
        create(machine, system)
    elif _read_installed_system(machine) != system:
        install_nixos(machine, system)


def _read_installed_system(machine: Machine) -> Path | None:
    profile = machine.root / SYSTEM_PROFILE
    if not profile.is_symlink():
        return None
    return (profile.parent / profile.readlink()).readlink()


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


def install_nixos(machine: Machine, system: Path) -> None:
    root = machine.root
    run(*NIX, "copy", "--no-check-sigs", "--to", f"local?root={root}", system)
    run("nix-env", "--store", root, "--profile", root / SYSTEM_PROFILE, "--set", system)
    for directory in ("etc", "sbin", "usr", "var", "root"):
        (root / directory).mkdir(exist_ok=True)
    init = root / "sbin/init"
    init.unlink(missing_ok=True)
    init.symlink_to(f"/{SYSTEM_PROFILE}/init")
    # nspawn refuses a tree without os-release, activation replaces this file on the first boot
    release = root / "etc/os-release"
    if not os.path.lexists(release):
        release.write_text((system / "etc/os-release").read_text())


def _unpack(image: Path, root: Path) -> None:
    if (image / "usr").is_dir():
        run("cp", "--archive", "--reflink=auto", f"{image}/.", root)
    elif image.is_file():
        run("tar", "--extract", "--numeric-owner", "--xattrs", "--xattrs-include=*",
            "--preserve-permissions", "--file", image, "--directory", root)  # fmt: skip
    else:
        raise Error(f"{image} is neither a root directory nor a tar archive")
    if not (root / "etc/os-release").exists():
        raise Error(f"{image} has no etc/os-release")


def _read_data(name: str) -> str:
    return resources.files("systemd_claude").joinpath("data", name).read_text()


def _provision_garuda(machine: Machine) -> None:
    root, user = machine.root, machine.guest_user

    def run_in_rootfs(*command: str) -> None:
        run("systemd-nspawn", "--quiet", "--pipe", f"--machine={machine.name}",
            f"--directory={root}", f"--private-users={machine.uid_base}:{UID_RANGE}",
            "--private-users-ownership=map", "--resolv-conf=replace-host", "--register=no",
            *command)  # fmt: skip

    def write_file(path: str, content: str, mode: int = 0o644) -> None:
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
        target.chmod(mode)

    run_in_rootfs("pacman-key", "--init")
    run_in_rootfs("pacman-key", "--populate")
    run_in_rootfs("pacman", "-Syu", "--noconfirm", "--needed", *GARUDA_PACKAGES)
    run_in_rootfs("groupadd", "--gid", str(GUEST_ID), user)
    run_in_rootfs("useradd", "--create-home", "--uid", str(GUEST_ID), "--gid", str(GUEST_ID),
          "--groups", "wheel", "--shell", "/bin/bash", user)  # fmt: skip
    run_in_rootfs("python", "-m", "venv", "--system-site-packages", KWIN_MCP_VENV)
    archive = f"https://github.com/isac322/kwin-mcp/archive/{KWIN_MCP_REVISION}.tar.gz"
    run_in_rootfs(f"{KWIN_MCP_VENV}/bin/pip", "install", f"kwin-mcp @ {archive}")
    run_in_rootfs("ln", "--symbolic", f"{KWIN_MCP_VENV}/bin/kwin-mcp", "/usr/local/bin/kwin-mcp")

    write_file("etc/sudoers.d/50-systemd-claude", f"{user} ALL=(ALL:ALL) NOPASSWD: ALL\n", 0o440)
    write_file(f"var/lib/systemd/linger/{user}", "")
    write_file("etc/systemd-claude/mcp.json", _read_data("mcp.json"))
    write_file("etc/systemd/user/systemd-claude-desktop.service", _read_data("desktop.service"))
    write_file(
        "etc/systemd/user/plasma-kwin_wayland.service.d/50-systemd-claude.conf",
        _read_data("kwin.conf"),
    )

    run_in_rootfs("systemctl", "disable", "display-manager.service", "NetworkManager.service")
    run_in_rootfs("systemctl", "mask", "systemd-firstboot.service")
    run_in_rootfs("systemctl", "enable", "systemd-networkd.service", "systemd-resolved.service")
    resolv = root / "etc/resolv.conf"
    resolv.unlink(missing_ok=True)
    resolv.symlink_to("../run/systemd/resolve/stub-resolv.conf")
