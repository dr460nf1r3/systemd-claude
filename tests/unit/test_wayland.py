import socket
import struct
import threading

import pytest

from systemd_claude import wayland
from systemd_claude.config import Error


def event(target: int, opcode: int, payload: bytes = b"") -> bytes:
    return struct.pack("=II", target, (len(payload) + 8) << 16 | opcode) + payload


def compositor(path, globals_: list[str], received: list[tuple[int, int, int]]):
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(str(path))
    server.listen()

    def serve():
        client, _ = server.accept()
        with server, client:
            while message := socket.recv_fds(client, 4096, 4):
                data, fds, _flags, _address = message
                if not data:
                    return
                while data:
                    target, header = struct.unpack_from("=II", data)
                    received.append((target, header & 0xFFFF, len(fds)))
                    payload, data = data[8 : header >> 16], data[header >> 16 :]
                    if (target, header & 0xFFFF) == (1, 1):
                        for name, interface in enumerate(globals_):
                            body = struct.pack("=I", name) + wayland._string(interface)
                            client.sendall(event(2, 0, body + struct.pack("=I", 1)))
                    if (target, header & 0xFFFF) == (1, 0):
                        client.sendall(event(struct.unpack("=I", payload)[0], 0, b"\0" * 4))

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    return thread


def test_restrict_hands_over_both_descriptors(tmp_path):
    received: list[tuple[int, int, int]] = []
    thread = compositor(tmp_path / "host", ["wl_shm", wayland.MANAGER], received)
    with socket.socket(socket.AF_UNIX) as listener:
        connection = wayland.Connection(tmp_path / "host")
        wayland.restrict_listener(connection, listener, listener.fileno(), "test")
        connection._socket.close()
    thread.join(timeout=5)
    assert [target for target, opcode, _ in received if (target, opcode) == (5, 4)] == [5]
    assert sum(fds for _, _, fds in received) >= 2


def test_restrict_fails_without_the_protocol(tmp_path):
    compositor(tmp_path / "host", ["wl_shm"], [])
    with socket.socket(socket.AF_UNIX) as listener, pytest.raises(Error, match="does not offer"):
        wayland.restrict_listener(wayland.Connection(tmp_path / "host"), listener, 0, "test")
