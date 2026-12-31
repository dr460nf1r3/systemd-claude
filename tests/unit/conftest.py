import os
import pwd
import subprocess
from collections.abc import Callable

import pytest

from systemd_claude import config, run


class Commands:
    """Records commands instead of running them."""

    def __init__(self):
        self.calls: list[list[str]] = []
        self.failing: list[str] = []
        self.outputs: dict[str, str] = {}
        self.inputs: list[str | None] = []

    def __call__(self, argv, **options):
        self.calls.append(argv)
        self.inputs.append(options.get("input"))
        line = " ".join(argv)
        status = 1 if any(part in line for part in self.failing) else 0
        return subprocess.CompletedProcess(argv, status, self.outputs.get(argv[0], ""), "")

    def lines(self) -> list[str]:
        return [" ".join(argv) for argv in self.calls]


@pytest.fixture
def commands(monkeypatch) -> Commands:
    recorder = Commands()
    monkeypatch.setattr(run.subprocess, "run", recorder)
    return recorder


@pytest.fixture
def host(monkeypatch, tmp_path):
    """Moves every host directory of the tool below tmp_path."""
    for name in ("DECLARED_DIR", "CREATED_DIR", "MACHINES_DIR", "RUNTIME_DIR"):
        directory = tmp_path / name.lower()
        directory.mkdir()
        monkeypatch.setattr(config, name, directory)
    return tmp_path


@pytest.fixture(autouse=True)
def identity(monkeypatch) -> None:
    """The tests do not run as root, which may change the user of the process."""
    monkeypatch.setattr(os, "getgrouplist", lambda _name, gid: [gid])
    for name in ("seteuid", "setegid", "setgroups"):
        monkeypatch.setattr(os, name, lambda _id: None)


@pytest.fixture
def owner(monkeypatch) -> Callable[[int, int], None]:
    def set_ids(uid: int, gid: int) -> None:
        entry = pwd.struct_passwd(("alice", "x", uid, gid, "", "/home/alice", "/bin/sh"))
        monkeypatch.setattr(pwd, "getpwnam", lambda _name: entry)

    return set_ids
