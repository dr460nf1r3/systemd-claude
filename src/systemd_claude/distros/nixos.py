import os
from pathlib import Path

from systemd_claude.config import Error
from systemd_claude.run import capture_output
from systemd_claude.untrusted import require_real_directory, run_confined

from .base import Distro

SYSTEM_PROFILE = "nix/var/nix/profiles/system"

NIX = ("nix", "--extra-experimental-features", "nix-command flakes")


class NixOS(Distro):
    socket_proxyd = Path("/run/current-system/systemd/lib/systemd/systemd-socket-proxyd")
    systemd_run = Path("/run/current-system/sw/bin/systemd-run")
    uses_host_store = False
    prompt = (
        "The system is NixOS with its own Nix store. Get further programs with "
        "nix shell nixpkgs#<package>. Its configuration is on the host, so ask the user for "
        "permanent changes to the system."
    )

    def build_image(self) -> str:
        """Runs as the owner, so Nix uses the owner's Git access and settings."""
        if self.is_declared():
            return self.machine.image
        flake, separator, name = self.machine.image.partition("#")
        if not separator:
            raise Error(f"image {self.machine.image!r} must be <flake>#<nixosConfiguration>")
        attribute = f"{flake}#nixosConfigurations.{name}.config.system.build.toplevel"
        return capture_output(*NIX, "build", "--no-link", "--print-out-paths", attribute)

    def install(self) -> None:
        root, system = self.machine.root, Path(self.machine.image)
        run_confined(root, *NIX, "copy", "--no-check-sigs", "--to", f"local?root={root}", system)
        profile = root / SYSTEM_PROFILE
        run_confined(root, "nix-env", "--store", root, "--profile", profile, "--set", system)
        for directory in ("etc", "sbin", "usr", "var", "root"):
            require_real_directory(root / directory)
            (root / directory).mkdir(exist_ok=True)
        init = root / "sbin/init"
        init.unlink(missing_ok=True)
        init.symlink_to(f"/{SYSTEM_PROFILE}/init")
        # nspawn refuses a tree without os-release, activation replaces this file on the first boot
        release = root / "etc/os-release"
        if not os.path.lexists(release):
            release.write_text((system / "etc/os-release").read_text())

    def build_package_command(self) -> list[str]:
        # The NixOS module of the host adds them to the system
        if self.is_declared() or not self.machine.packages:
            return []
        return [*NIX, "profile", "add", *(f"nixpkgs#{name}" for name in self.machine.packages)]

    def is_declared(self) -> bool:
        return self.machine.image.startswith("/nix/store/")

    def is_installed(self) -> bool:
        profile = self.machine.root / SYSTEM_PROFILE
        if not profile.is_symlink():
            return False
        return (profile.parent / profile.readlink()).readlink() == Path(self.machine.image)
