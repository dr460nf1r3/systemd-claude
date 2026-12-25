from typing import Any

from systemd_claude.config import Machine


def make_machine(name="test", **values) -> Machine:
    defaults: dict[str, Any] = {"distro": "nixos", "image": "/infra#claude", "owner": "alice"}
    return Machine(name=name, **{**defaults, **values})
