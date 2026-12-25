"""Packages and the setup script, applied in the machine after it has started."""

import hashlib
import shlex
import subprocess
import sys

from .config import Machine
from .distros import get_distro
from .run import run

# The machine keeps the checksums, so they follow snapshots, clones and temporary copies
STEP = """
state=~/.local/state/systemd-claude/$1
[ "$(cat "$state" 2>/dev/null)" != "$2" ] || exit 0
echo "$4: applying $1"
# The network can come up after the user manager
timeout 20 bash -c 'until ip -4 route show default | grep -q .; do sleep 0.5; done' || true
bash -e -c "$3" && mkdir -p "${state%/*}" && echo "$2" >"$state"
"""


def find_steps(machine: Machine) -> dict[str, str]:
    steps = {}
    if command := get_distro(machine).build_package_command():
        steps["packages"] = shlex.join(command)
    if machine.setup.strip():
        steps["setup"] = machine.setup
    return steps


def apply(machine: Machine) -> None:
    """Run the steps that have changed since they last succeeded."""
    for name, script in find_steps(machine).items():
        checksum = hashlib.sha256(script.encode()).hexdigest()
        status = run(
            "systemd-run", f"--machine={machine.guest_user}@{machine.name}", "--user",
            "--quiet", "--collect", "--wait", "--pipe", "--expand-environment=no",
            "--", "/usr/bin/env", "bash", "-lc", STEP, "bash", name, checksum, script, machine.name,
            check=False, stdin=subprocess.DEVNULL,
        ).returncode  # fmt: skip
        if status != 0:
            print(
                f"systemd-claude: {name} of {machine.name} failed with status {status}, "
                "it is repeated at the next start",
                file=sys.stderr,
            )
