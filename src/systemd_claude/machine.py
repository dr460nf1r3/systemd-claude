"""Runtime state of a machine: units, shares, ports and start and stop hooks."""

import os
import shutil
import stat
import time
from collections.abc import Generator
from contextlib import contextmanager
from importlib import resources
from pathlib import Path

from . import network, portfilter, protection, rootfs
from .config import CLAUDE_CONFIG_PATTERN, GUEST_ID, UID_RANGE, Error, Machine
from .distros import DISTROS, get_distro
from .run import is_successful, run

NSPAWN_DIR = Path("/run/systemd/nspawn")
UNIT_DIR = Path("/run/systemd/system")
HOST_PROXYD = tuple(distro.socket_proxyd for distro in DISTROS.values())
RENDER_DRIVERS = ("amdgpu", "i915", "xe")
DEV = Path("/dev")
DRM_CLASS = Path("/sys/class/drm")
KVM = Path("/dev/kvm")
BOOT_TIMEOUT = 60
NIX_STORE = Path("/nix/store")
GUEST_CLAUDE_CONFIG = "/run/systemd-claude-config"
# Docker may only mount sysfs if a complete one is visible, and nspawn hides parts of /sys
GUEST_SYSFS = "/run/systemd-claude-sysfs"


def is_running(machine: Machine) -> bool:
    return is_successful("systemctl", "is-active", "--quiet", machine.unit)


def is_outdated(machine: Machine) -> bool:
    if not (is_running(machine) and machine.applied_config.exists()):
        return False
    return machine.applied_config.read_text() != machine.to_toml()


def find_render_node(machine: Machine) -> Path | None:
    if machine.render_node == "none":
        return None
    if machine.render_node == "auto":
        return find_automatic_render_node()
    if machine.render_node == "nvidia":
        node = _find_node_by_driver("nvidia")
        if node is None:
            raise Error("no NVIDIA card with a render node was found")
        return node
    node = Path(machine.render_node)
    if not node.exists():
        raise Error(f"render node {node} does not exist")
    return node


def find_automatic_render_node() -> Path | None:
    return _find_node_by_driver(*RENDER_DRIVERS)


def _find_node_by_driver(*drivers: str) -> Path | None:
    for entry in sorted(DRM_CLASS.glob("renderD*")):
        if _get_driver(entry) in drivers:
            return DEV / "dri" / entry.name
    return None


def _get_driver(node: Path) -> str:
    return (DRM_CLASS / node.name / "device/driver").resolve().name


def find_card_nodes(machine: Machine) -> list[Path]:
    """The NVIDIA driver ignores a render node without its card node, but never opens that one."""
    node = find_render_node(machine)
    if node is None or _get_driver(node) != "nvidia":
        return []
    cards = sorted((DRM_CLASS / node.name / "device/drm").glob("card*"))
    return [DEV / "dri" / card.name for card in cards]


def find_devices(machine: Machine) -> list[Path]:
    node = find_render_node(machine)
    devices = [node] if node else []
    if node and _get_driver(node) == "nvidia":
        devices += [DEV / "nvidiactl", *sorted(DEV.glob("nvidia[0-9]*"))]
    if machine.kvm:
        if not KVM.exists():
            raise Error(f"{KVM} does not exist, turn on virtualization in the firmware setup")
        devices.append(KVM)
    return devices


def build_idmap(machine: Machine) -> str:
    """Maps the owner to the guest user. Everything else is unmapped, so the guest can't write it.

    The kernel refuses writes to files with an unmapped group, so files of further groups
    need their GID in share_gids.
    """
    owner = machine.owner_entry
    base = machine.uid_base
    gids = [owner.pw_gid]
    for gid in (owner.pw_uid, *machine.share_gids):
        if gid not in gids:
            gids.append(gid)
    guest_gids = [GUEST_ID, *range(60000, 60000 + len(gids) - 1)]
    entries = [f"u:{owner.pw_uid}:{base + GUEST_ID}:1"]
    entries += [f"g:{gid}:{base + guest}:1" for gid, guest in zip(gids, guest_gids, strict=True)]
    return " ".join(entries)


def render_nspawn_config(machine: Machine, devices: list[Path]) -> str:
    runtime = machine.runtime
    guest_units = "/run/systemd/system"
    lines = [
        "[Exec]",
        "Boot=yes",
        f"PrivateUsers={machine.uid_base}:{UID_RANGE}",
        "ResolvConf=off",
        # Docker and Podman in the machine need them
        "SystemCallFilter=@keyring bpf",
        # Without it, programs with this file capability (btop) do not start, not even as root
        "Capability=CAP_PERFMON",
        f"Ephemeral={'yes' if machine.ephemeral else 'no'}",
        "",
        "[Files]",
        "PrivateUsersOwnership=map",
        f"Bind={machine.exchange}:/run/systemd-claude",
        f"BindReadOnly={runtime}/host0.network:/run/systemd/network/10-systemd-claude.network",
        f"BindReadOnly={runtime}/sysfs:{GUEST_SYSFS}",
    ]
    for index, path in enumerate(machine.all_shares):
        key = "BindReadOnly" if path in machine.read_only_shares else "Bind"
        lines.append(f"{key}={runtime}/shares/{index}:{path}")
    lines += protection.render_protection(machine)
    if machine.claude_config or machine.claude_shares:
        lines.append(f"BindReadOnly={runtime}/claude.conf:/run/tmpfiles.d/systemd-claude.conf")
    if machine.claude_config and get_distro(machine).uses_host_store and NIX_STORE.is_dir():
        lines.append(f"BindReadOnly={NIX_STORE}")
    lines += [
        f"BindReadOnly={runtime}/claude/{entry}:{GUEST_CLAUDE_CONFIG}/{entry}"
        for entry in machine.claude_config
    ]
    lines += [
        f"Bind={runtime}/claude/{entry}:/home/{machine.guest_user}/.claude/{entry}"
        for entry in machine.claude_shares
    ]
    lines += [
        f"BindReadOnly={runtime}/files/{name}:{path}"
        for name, path in get_distro(machine).files.items()
    ]
    for port in machine.ports:
        for suffix in ("socket", "service"):
            unit = f"systemd-claude-port-{port}.{suffix}"
            lines.append(f"BindReadOnly={runtime}/guest/{unit}:{guest_units}/{unit}")
    if machine.ports:
        dropin = "sockets.target.d/50-systemd-claude.conf"
        lines.append(f"BindReadOnly={runtime}/guest/sockets.conf:{guest_units}/{dropin}")
    lines += [f"Bind={device}" for device in devices]
    return "\n".join([*lines, "", "[Network]", "VirtualEthernet=yes", ""])


def render_claude_links(machine: Machine) -> str:
    """tmpfiles.d configuration, so that systemd in the machine creates the links safely."""
    user = machine.guest_user
    directory = f"/home/{user}/.claude"
    lines = [f"d {directory} 0700 {user} {user}"]
    links = []
    for entry in machine.claude_config:
        source = _get_claude_directory(machine) / entry
        if source.is_dir():
            # The machine keeps its own entries, such as skills that Claude Code installs there
            lines.append(f"d {directory}/{entry} 0755 {user} {user}")
            names = sorted(child.name for child in source.iterdir())
            links += [f"{entry}/{name}" for name in names if CLAUDE_CONFIG_PATTERN.fullmatch(name)]
        else:
            links.append(entry)
    lines += [f"L {directory}/{link} - - - - {GUEST_CLAUDE_CONFIG}/{link}" for link in links]
    return "\n".join([*lines, ""])


def _get_claude_directory(machine: Machine) -> Path:
    return Path(machine.owner_entry.pw_dir) / ".claude"


def find_mounts(machine: Machine) -> list[tuple[Path, Path]]:
    """Directories and files of the owner with their mount points on the host."""
    shares = [
        (Path(share), machine.runtime / "shares" / str(index))
        for index, share in enumerate(machine.all_shares)
    ]
    entries = [*machine.claude_config, *machine.claude_shares]
    if not entries:
        return shares
    config = _get_claude_directory(machine)
    return shares + [(config / entry, machine.runtime / "claude" / entry) for entry in entries]


def render_service_dropin(machine: Machine, devices: list[Path], program: str) -> str:
    lines = [
        "[Service]",
        f"ExecStartPre={program} hook prepare {machine.name}",
        f"ExecStartPost={program} hook network {machine.name}",
        f"ExecStopPost={program} hook cleanup {machine.name}",
    ]
    lines += [f"DeviceAllow={device} rw" for device in devices]
    if machine.memory:
        lines.append(f"MemoryMax={machine.memory}")
    if machine.cpus:
        lines.append(f"CPUQuota={machine.cpus * 100}%")
    if machine.tasks:
        lines.append(f"TasksMax={machine.tasks}")
    return "\n".join([*lines, ""])


def _render_socket_unit(listen: str, mode: str = "") -> str:
    return f"[Socket]\nListenStream={listen}\n{mode}"


def _render_proxy_unit(command: str, extra: str = "") -> str:
    return f"[Service]\nExecStart={command}\n{extra}"


def _write_ports(machine: Machine, program: str) -> list[str]:
    if not machine.ports:
        return []
    host_proxyd = next((path for path in HOST_PROXYD if path.exists()), None)
    if host_proxyd is None:
        raise Error("systemd-socket-proxyd not found on this host")

    guest = machine.runtime / "guest"
    guest.mkdir(exist_ok=True)
    sockets = []
    for port in machine.ports:
        path = f"{machine.exchange}/port-{port}.sock"
        host_unit = f"systemd-claude-{machine.name}-port-{port}"
        (UNIT_DIR / f"{host_unit}.socket").write_text(
            _render_socket_unit(path, "SocketMode=0666\n")
        )
        command = f"{host_proxyd} 127.0.0.1:{port}"
        if portfilter.find_rules(machine, port):
            command = f"{program} hook filter {machine.name} {port}"
        (UNIT_DIR / f"{host_unit}.service").write_text(
            _render_proxy_unit(command, "DynamicUser=yes\n")
        )
        sockets.append(f"{host_unit}.socket")

        guest_unit = f"systemd-claude-port-{port}"
        (guest / f"{guest_unit}.socket").write_text(_render_socket_unit(f"127.0.0.1:{port}"))
        (guest / f"{guest_unit}.service").write_text(
            _render_proxy_unit(
                f"{get_distro(machine).socket_proxyd} /run/systemd-claude/port-{port}.sock"
            )
        )
    wants = " ".join(f"systemd-claude-port-{port}.socket" for port in machine.ports)
    (guest / "sockets.conf").write_text(f"[Unit]\nWants={wants}\n")
    return sockets


def _make_runtime(machine: Machine) -> None:
    """Root writes to the runtime directory, so the owner can only enter it, not plant links."""
    owner = machine.owner_entry
    runtime = machine.runtime
    runtime.parent.mkdir(mode=0o755, exist_ok=True)
    # Up to version 1.2.0 it belonged to the owner
    if runtime.exists() and runtime.stat().st_uid != os.geteuid():
        runtime.rename(runtime.with_name(f".{machine.name}.old"))
    runtime.mkdir(mode=0o700, exist_ok=True)
    run("setfacl", "--modify", f"user:{owner.pw_uid}:r-x", runtime)
    machine.exchange.mkdir(exist_ok=True)
    machine.exchange.chmod(0o755)
    os.chown(machine.exchange, owner.pw_uid, owner.pw_gid)


def start(machine: Machine, program: str) -> None:
    if is_running(machine):
        return
    rootfs.sync_declared(machine)
    if not (machine.root / "etc").is_dir():
        raise Error(f"{machine.name} has no root file system, run: systemd-claude create")
    for share in machine.all_shares:
        if not Path(share).is_dir():
            raise Error(f"share {share} is not a directory")
    for entry in machine.claude_shares:
        if not (_get_claude_directory(machine) / entry).is_dir():
            raise Error(f"claude_shares {entry!r} is not a directory")
    for source, _ in find_mounts(machine):
        if not source.exists():
            raise Error(f"{source} does not exist, but is in claude_config")

    devices = find_devices(machine)
    _make_runtime(machine)
    machine.applied_config.write_text(machine.to_toml())
    sockets = _write_ports(machine, program)
    NSPAWN_DIR.mkdir(parents=True, exist_ok=True)
    # Card nodes are not in DeviceAllow, so the machine sees them but cannot open them
    nodes = [*devices, *find_card_nodes(machine)]
    (NSPAWN_DIR / f"{machine.name}.nspawn").write_text(render_nspawn_config(machine, nodes))
    (UNIT_DIR / network.get_dns_unit(machine)).write_text(network.render_dns_unit(machine))
    dropin = UNIT_DIR / f"{machine.unit}.d"
    dropin.mkdir(parents=True, exist_ok=True)
    (dropin / "50-systemd-claude.conf").write_text(render_service_dropin(machine, devices, program))

    run("systemctl", "daemon-reload")
    if sockets:
        # systemd refuses to start a socket while its service still runs, for example after a crash
        services = [socket.replace(".socket", ".service") for socket in sockets]
        run("systemctl", "stop", *sockets, *services)
        run("systemctl", "start", *sockets)
    run("systemctl", "start", machine.unit)
    _wait_until_booted(machine)


def _wait_until_booted(machine: Machine) -> None:
    """The unit is active as soon as the boot begins, sessions need the user manager."""
    guest = f"--machine={machine.session}"
    for _ in range(BOOT_TIMEOUT):
        if is_successful("systemctl", guest, "--user", "is-active", "default.target"):
            return
        time.sleep(1)
    raise Error(
        f"{machine.name} did not boot in {BOOT_TIMEOUT} seconds, "
        f"see: sudo journalctl --machine={machine.name}"
    )


def stop(machine: Machine) -> None:
    run("systemctl", "stop", machine.unit)
    # The ports in the configuration may have changed since the start
    units = sorted(UNIT_DIR.glob(f"systemd-claude-{machine.name}-port-*"))
    if units:
        run("systemctl", "stop", *(unit.name for unit in units), check=False)
    for unit in units:
        unit.unlink()
    (NSPAWN_DIR / f"{machine.name}.nspawn").unlink(missing_ok=True)
    (UNIT_DIR / network.get_dns_unit(machine)).unlink(missing_ok=True)
    shutil.rmtree(UNIT_DIR / f"{machine.unit}.d", ignore_errors=True)
    run("systemctl", "daemon-reload")


@contextmanager
def _as_owner(machine: Machine) -> Generator[None]:
    """The owner can turn shares into links, which must not lead to what only root can reach."""
    owner = machine.owner_entry
    groups = os.getgroups()
    os.setgroups(os.getgrouplist(machine.owner, owner.pw_gid))
    os.setegid(owner.pw_gid)
    os.seteuid(owner.pw_uid)
    try:
        yield
    finally:
        os.seteuid(0)
        os.setegid(0)
        os.setgroups(groups)


def prepare(machine: Machine) -> None:
    cleanup(machine)
    (machine.runtime / "host0.network").write_text(network.render_guest_network(machine))
    files = machine.runtime / "files"
    files.mkdir(exist_ok=True)
    for name in get_distro(machine).files:
        content = resources.files("systemd_claude").joinpath("data", name).read_text()
        (files / name).write_text(content)
    sysfs = machine.runtime / "sysfs"
    sysfs.mkdir(exist_ok=True)
    # An empty network namespace, so that it does not list the interfaces of the host
    run("unshare", "--net", "mount", "--types", "sysfs", "sysfs", sysfs)
    with _as_owner(machine):
        links = render_claude_links(machine)
        mounts = [(os.open(source, os.O_PATH), target) for source, target in find_mounts(machine)]
    (machine.runtime / "claude.conf").write_text(links)
    options = f"X-mount.idmap={build_idmap(machine)}"
    for source, target in mounts:
        target.parent.mkdir(exist_ok=True)
        if stat.S_ISDIR(os.fstat(source).st_mode):
            target.mkdir(exist_ok=True)
        else:
            target.touch()
        # Canonicalizing would look up the path again, as root
        descriptor = f"/proc/self/fd/{source}"
        run(
            *("mount", "--no-canonicalize", "--bind", "-o", options, descriptor, target),
            pass_fds=[source],
        )
        os.close(source)


def cleanup(machine: Machine) -> None:
    network.remove_rules(machine)
    # The mounts in the configuration may have changed since the start
    targets = [*machine.runtime.glob("shares/*"), *machine.runtime.glob("claude/*")]
    for target in (*targets, machine.runtime / "sysfs"):
        while os.path.ismount(target):
            run("umount", target)
