import shutil
from pathlib import Path

import pytest

from systemd_claude import config, run, snapshots
from systemd_claude.config import Error, Machine


@pytest.fixture
def target(host) -> Machine:
    machine = Machine(name="test", distro="nixos", image="/infra#claude", owner="alice")
    machine.root.mkdir()
    (machine.root / "file").write_text("old")
    return machine


@pytest.fixture
def machinectl(commands, monkeypatch):
    def call(argv, **options):
        result = commands(argv, **options)
        if argv[:2] == ["machinectl", "clone"]:
            shutil.copytree(config.MACHINES_DIR / argv[2], config.MACHINES_DIR / argv[3])
        if argv[:2] == ["machinectl", "remove"]:
            shutil.rmtree(config.MACHINES_DIR / argv[2])
        return result

    monkeypatch.setattr(run.subprocess, "run", call)
    return commands


def test_restore_brings_back_the_content(target, machinectl):
    snapshots.create(target, "before")
    (target.root / "file").write_text("new")
    snapshots.restore(target, "before")
    assert (target.root / "file").read_text() == "old"
    assert snapshots.find_labels(target) == ["before"]
    assert {path.name for path in config.MACHINES_DIR.iterdir()} == {"test", "test@before"}


def test_failed_restore_keeps_the_machine(target, machinectl):
    snapshots.create(target, "before")
    (target.root / "file").write_text("new")
    machinectl.failing.append("machinectl clone")
    with pytest.raises(Error):
        snapshots.restore(target, "before")
    assert (target.root / "file").read_text() == "new"


def test_updates_keep_three_automatic_snapshots(target, machinectl, monkeypatch):
    snapshots.create(target, "mine")
    for number in range(5):
        monkeypatch.setattr(snapshots, "build_label", lambda number=number: str(number))
        snapshots.create_automatic(target)
    assert snapshots.find_labels(target) == ["mine", "update-2", "update-3", "update-4"]


def test_other_file_systems_are_refused(target, machinectl):
    machinectl.failing.append("btrfs")
    with pytest.raises(Error, match="need Btrfs"):
        snapshots.create(target, "before")
    snapshots.create_automatic(target)
    assert snapshots.find_labels(target) == []


@pytest.mark.parametrize("label", ["", "../other", ".hidden", "a b", "a" * 41])
def test_rejects_labels(target, label):
    with pytest.raises(Error, match="must match"):
        snapshots.get_path(target, label)


def test_snapshots_of_other_machines_are_separate(target, machinectl):
    Path(config.MACHINES_DIR / "test-2@other").mkdir()
    snapshots.create(target, "one")
    snapshots.remove_all(target)
    assert {path.name for path in config.MACHINES_DIR.iterdir()} == {"test", "test-2@other"}


def test_duplicate_and_missing_labels(target, machinectl):
    snapshots.create(target, "one")
    with pytest.raises(Error, match="already has"):
        snapshots.create(target, "one")
    with pytest.raises(Error, match="no snapshot"):
        snapshots.remove(target, "two")


def test_list_shows_the_creation_time(target, machinectl, capsys):
    snapshots.create(target, "one")
    machinectl.outputs["btrfs"] = "\tName: test@one\n\tCreation time: \t2026-12-25 12:00:00 +0100\n"
    snapshots.print_list(target)
    assert capsys.readouterr().out.split() == ["one", "2026-12-25", "12:00:00", "+0100"]
