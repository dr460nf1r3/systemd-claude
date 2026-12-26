from abc import ABC, abstractmethod
from pathlib import Path
from typing import ClassVar

from systemd_claude.config import Machine


class Distro(ABC):
    """Everything about a machine that depends on its distribution."""

    # Paths in the machine
    socket_proxyd: ClassVar[Path]
    systemd_run: ClassVar[Path]
    # Tells Claude Code how to install packages
    prompt: ClassVar[str]
    # Whether the machine sees the store of the host, which files of Home Manager link to
    uses_host_store: ClassVar[bool] = True
    # Files in the package data with their path in the machine, mounted on every start, so
    # that an update of systemd-claude reaches existing machines
    files: ClassVar[dict[str, str]] = {}
    # Updates the machine from inside, without it the image is built and installed again
    update_command: ClassVar[tuple[str, ...]] = ()

    def __init__(self, machine: Machine) -> None:
        self.machine = machine

    def build_image(self) -> str:
        """Runs as the owner and returns the image that install() gets as root."""
        return self.machine.image

    @abstractmethod
    def install(self) -> None:
        """Installs the image into the root directory, which exists."""

    def build_package_command(self) -> list[str]:
        """Return the command that installs the packages, run as the guest user."""
        return []

    def is_declared(self) -> bool:
        """Whether the start of the machine keeps it in sync with the image."""
        return False

    def is_installed(self) -> bool:
        return True
