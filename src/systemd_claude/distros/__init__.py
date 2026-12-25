from systemd_claude.config import Machine

from .base import Distro
from .garuda import Garuda
from .nixos import NixOS

DISTROS: dict[str, type[Distro]] = {"garuda": Garuda, "nixos": NixOS}


def get_distro(machine: Machine) -> Distro:
    return DISTROS[machine.distro](machine)
