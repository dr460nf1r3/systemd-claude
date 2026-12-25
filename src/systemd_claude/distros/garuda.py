from pathlib import Path

from systemd_claude.config import GUEST_ID, UID_RANGE, Error
from systemd_claude.run import run

from .base import Distro

KWIN_MCP_REVISION = "68a4aad47380331e3c355ec080f9182123730c41"
KWIN_MCP_VENV = "/opt/kwin-mcp"

PACKAGES = (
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

# They maintain the initramfs, the boot loader and Secure Boot, a machine boots without them
BOOT_HOOKS = (
    "20-grub-btrfs-config",
    "60-dracut-remove",
    "61-garuda-kernel-install-remove",
    "90-dracut-install",
    "95-garuda-kernel-install",
    "95-garuda-secureboot-sdboot",
    "99-grub-install",
    "99-update-grub",
    "zz-sbctl",
)
HOOK_DIR = "etc/systemd-claude/pacman-hooks"


class Garuda(Distro):
    socket_proxyd = Path("/usr/lib/systemd/systemd-socket-proxyd")
    update_command = ("garuda-update",)
    files = {  # noqa: RUF012
        "mcp.json": "/etc/systemd-claude/mcp.json",
        "desktop.service": "/etc/systemd/user/systemd-claude-desktop.service",
        "kwin.conf": "/etc/systemd/user/plasma-kwin_wayland.service.d/50-systemd-claude.conf",
    }
    prompt = (
        "The system is Garuda Linux, which is based on Arch Linux. Install packages with "
        "sudo pacman -S --needed --noconfirm <package>."
    )

    def install(self) -> None:
        self._unpack()
        self._disable_boot_hooks()
        self._install_packages()
        self._create_user()
        self._install_kwin_mcp()
        self._configure_units()

    def build_package_command(self) -> list[str]:
        if not self.machine.packages:
            return []
        # Arch Linux does not support installing packages without a full upgrade
        return ["sudo", "pacman", "-Syu", "--needed", "--noconfirm", *self.machine.packages]

    def _unpack(self) -> None:
        image, root = Path(self.machine.image), self.machine.root
        if (image / "usr").is_dir():
            run("cp", "--archive", "--reflink=auto", f"{image}/.", root)
        elif image.is_file():
            run("tar", "--extract", "--numeric-owner", "--xattrs", "--xattrs-include=*",
                "--preserve-permissions", "--file", image, "--directory", root)  # fmt: skip
        else:
            raise Error(f"{image} is neither a root directory nor a tar archive")
        if not (root / "etc/os-release").exists():
            raise Error(f"{image} has no etc/os-release")

    def _disable_boot_hooks(self) -> None:
        root = self.machine.root
        hooks = root / HOOK_DIR
        hooks.mkdir(parents=True)
        for name in BOOT_HOOKS:
            (hooks / f"{name}.hook").symlink_to("/dev/null")
        # Packages own files in /etc/pacman.d/hooks, a later HookDir wins over them
        directories = f"HookDir = /etc/pacman.d/hooks/\nHookDir = /{HOOK_DIR}/\n"
        config = root / "etc/pacman.conf"
        config.write_text(config.read_text().replace("[options]\n", f"[options]\n{directories}", 1))

    def _install_packages(self) -> None:
        self._run("pacman-key", "--init")
        self._run("pacman-key", "--populate")
        self._run("pacman", "-Syu", "--noconfirm", "--needed", *PACKAGES)

    def _create_user(self) -> None:
        user = self.machine.guest_user
        self._run("groupadd", "--gid", str(GUEST_ID), user)
        self._run("useradd", "--create-home", "--uid", str(GUEST_ID), "--gid", str(GUEST_ID),
                  "--groups", "wheel", "--shell", "/bin/bash", user)  # fmt: skip
        self._write(
            "etc/sudoers.d/50-systemd-claude", f"{user} ALL=(ALL:ALL) NOPASSWD: ALL\n", 0o440
        )
        self._write(f"var/lib/systemd/linger/{user}", "")

    def _install_kwin_mcp(self) -> None:
        self._run("python", "-m", "venv", "--system-site-packages", KWIN_MCP_VENV)
        archive = f"https://github.com/isac322/kwin-mcp/archive/{KWIN_MCP_REVISION}.tar.gz"
        self._run(f"{KWIN_MCP_VENV}/bin/pip", "install", f"kwin-mcp @ {archive}")
        self._run("ln", "--symbolic", f"{KWIN_MCP_VENV}/bin/kwin-mcp", "/usr/local/bin/kwin-mcp")

    def _configure_units(self) -> None:
        root = self.machine.root
        # systemctl fails on this alias if the image has no display manager enabled
        (root / "etc/systemd/system/display-manager.service").unlink(missing_ok=True)
        self._run("systemctl", "disable", "NetworkManager.service")
        self._run("systemctl", "mask", "systemd-firstboot.service")
        self._run("systemctl", "enable", "systemd-networkd.service", "systemd-resolved.service")
        resolv = root / "etc/resolv.conf"
        resolv.unlink(missing_ok=True)
        resolv.symlink_to("../run/systemd/resolve/stub-resolv.conf")

    def _run(self, *command: str) -> None:
        run("systemd-nspawn", "--quiet", "--pipe", f"--machine={self.machine.name}",
            f"--directory={self.machine.root}",
            f"--private-users={self.machine.uid_base}:{UID_RANGE}",
            "--private-users-ownership=map", "--resolv-conf=replace-host", "--register=no",
            # The systemd-nspawn of NixOS only sets a path in its own Nix store
            "--setenv=PATH=/usr/local/sbin:/usr/local/bin:/usr/bin",
            *command)  # fmt: skip

    def _write(self, path: str, content: str, mode: int = 0o644) -> None:
        target = self.machine.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
        target.chmod(mode)
