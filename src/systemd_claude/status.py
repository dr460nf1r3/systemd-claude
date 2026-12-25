"""What a machine is and what runs in it."""

from pathlib import Path

from . import desktop, machine, snapshots
from .config import GUEST_ID, Machine
from .run import capture_output

PROC = Path("/proc")


def find_activity(target: Machine) -> list[str]:
    """Everything that a restart of the machine would interrupt."""
    units = capture_output(
        "systemctl", f"--machine={target.guest_user}@{target.name}", "--user", "list-units",
        "--plain", "--no-legend", "--state=active,activating", "run-*.service", desktop.UNIT,
    ).splitlines()  # fmt: skip
    names = [line.split()[0] for line in units if line.strip()]
    activity = []
    if desktop.UNIT in names:
        names.remove(desktop.UNIT)
        if not desktop.is_headless(target):
            activity.append("the desktop")
    if names:
        activity.append(f"{len(names)} session(s)")
    if _has_background_jobs(target, names):
        activity.append("Claude Code in the background")
    return activity


def _has_background_jobs(target: Machine, sessions: list[str]) -> bool:
    uid = target.uid_base + GUEST_ID
    for entry in PROC.glob("[0-9]*"):
        try:
            if entry.stat().st_uid != uid:
                continue
            command = (entry / "cmdline").read_bytes().split(b"\0")
            cgroup = (entry / "cgroup").read_text().strip().split("/")
        except (FileNotFoundError, ProcessLookupError):
            continue
        name = Path(command[0].decode(errors="replace")).name.lstrip(".")
        # The supervisor keeps running for a while after its last job
        is_claude = name.startswith("claude") and b"daemon" not in command
        if is_claude and not set(sessions) & set(cgroup):
            return True
    return False


def print_status(target: Machine) -> None:
    is_running = machine.is_running(target)
    rows = {
        "State": "running" if is_running else "stopped",
        "System": target.distro,
        "Active": ", ".join(find_activity(target)) or "nothing" if is_running else "",
        "Configuration": "changed, applies after a restart" if machine.is_outdated(target) else "",
        "Address": str(target.guest_address.ip) if is_running else "",
        "Shares": "\n".join(target.shares),
        "Read-only": "\n".join(target.read_only_shares),
        "Ports": ", ".join(str(port) for port in target.ports),
        "Snapshots": ", ".join(snapshots.find_labels(target)),
        "Disk space": _measure_disk_space(target),
    }
    for title, value in rows.items():
        for index, line in enumerate(value.splitlines()):
            print(f"{title if index == 0 else '':14} {line}")


def _measure_disk_space(target: Machine) -> str:
    if not target.root.exists():
        return ""
    output = capture_output("du", "--summarize", "--human-readable", target.root)
    return output.partition("\t")[0]
