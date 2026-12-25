"""Creates a Wayland socket whose clients the compositor treats as sandboxed.

Speaks the few messages of security-context-v1 directly, so the host needs no Wayland library.
https://wayland.app/protocols/security-context-v1
"""

import array
import os
import signal
import socket
import struct
from collections.abc import Iterator
from pathlib import Path

from .config import Error

DISPLAY_ID = 1
REGISTRY_ID = 2
FIRST_SYNC_ID = 3
MANAGER_ID = 4
CONTEXT_ID = 5
SECOND_SYNC_ID = 6

MANAGER = "wp_security_context_manager_v1"


def _string(value: str) -> bytes:
    data = value.encode() + b"\0"
    return struct.pack("=I", len(data)) + data.ljust((len(data) + 3) & ~3, b"\0")


def _read_string(data: bytes, offset: int) -> str:
    (length,) = struct.unpack_from("=I", data, offset)
    return data[offset + 4 : offset + 3 + length].decode()


class Connection:
    def __init__(self, path: Path) -> None:
        self._socket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            self._socket.connect(str(path))
        except OSError as error:
            raise Error(f"cannot connect to the Wayland socket {path}: {error}") from error

    def send(
        self, target: int, opcode: int, payload: bytes = b"", fds: tuple[int, ...] = ()
    ) -> None:
        message = struct.pack("=II", target, (len(payload) + 8) << 16 | opcode) + payload
        ancillary = [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array("i", fds))] if fds else []
        self._socket.sendmsg([message], ancillary)

    def _receive(self, size: int) -> bytes:
        data = b""
        while len(data) < size:
            chunk = self._socket.recv(size - len(data))
            if not chunk:
                raise Error("the compositor closed the connection")
            data += chunk
        return data

    def events_until_sync(self, callback: int) -> Iterator[tuple[int, int, bytes]]:
        self.send(DISPLAY_ID, 0, struct.pack("=I", callback))
        while True:
            target, header = struct.unpack("=II", self._receive(8))
            opcode, payload = header & 0xFFFF, self._receive((header >> 16) - 8)
            if target == DISPLAY_ID and opcode == 0:
                raise Error(f"Wayland protocol error: {_read_string(payload, 8)}")
            if target == callback:
                return
            yield target, opcode, payload


def find_host_socket() -> Path:
    display = os.environ.get("WAYLAND_DISPLAY")
    if not display:
        raise Error("WAYLAND_DISPLAY is not set, run this inside your Wayland session")
    return Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / display


def find_manager(connection: Connection) -> int:
    connection.send(DISPLAY_ID, 1, struct.pack("=I", REGISTRY_ID))
    manager = None
    for target, opcode, payload in connection.events_until_sync(FIRST_SYNC_ID):
        if target == REGISTRY_ID and opcode == 0 and _read_string(payload, 4) == MANAGER:
            (manager,) = struct.unpack_from("=I", payload)
    if manager is None:
        raise Error(f"the compositor does not offer {MANAGER}")
    return manager


def check_compositor() -> None:
    find_manager(Connection(find_host_socket()))


def restrict_listener(
    connection: Connection, listener: socket.socket, close_fd: int, instance: str
) -> None:
    manager = find_manager(connection)

    bind = struct.pack("=I", manager) + _string(MANAGER) + struct.pack("=II", 1, MANAGER_ID)
    connection.send(REGISTRY_ID, 0, bind)
    connection.send(MANAGER_ID, 1, struct.pack("=I", CONTEXT_ID), (listener.fileno(), close_fd))
    connection.send(CONTEXT_ID, 1, _string("systemd-claude"))
    connection.send(CONTEXT_ID, 2, _string("systemd-claude"))
    connection.send(CONTEXT_ID, 3, _string(instance))
    connection.send(CONTEXT_ID, 4)
    for _ in connection.events_until_sync(SECOND_SYNC_ID):
        pass


def serve_socket(path: Path, instance: str) -> None:
    """Keeps the socket open until SIGTERM or SIGINT."""
    signals = {signal.SIGTERM, signal.SIGINT}
    signal.pthread_sigmask(signal.SIG_BLOCK, signals)
    connection = Connection(find_host_socket())
    # The compositor stops accepting clients when the write end closes with this process
    close_read, _close_write = os.pipe()

    pending = path.with_suffix(".new")
    pending.unlink(missing_ok=True)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
        listener.bind(str(pending))
        # The machine's user has a shifted UID. Other host users can't enter the runtime directory
        pending.chmod(0o666)
        listener.listen()
        restrict_listener(connection, listener, close_read, instance)
        pending.rename(path)
        try:
            signal.sigwait(signals)
        finally:
            path.unlink(missing_ok=True)
