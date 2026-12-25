from importlib import resources

import pytest

from systemd_claude import config
from systemd_claude.cli import build_parser
from systemd_claude.completion import SHELLS, find_candidates


@pytest.fixture
def complete(host):
    machine = config.Machine(name="garden", distro="nixos", image="x", owner="alice")
    (config.DECLARED_DIR / "garden.toml").write_text(machine.to_toml())
    return lambda *words: find_candidates(build_parser(), list(words))


def test_commands_without_the_internal_ones(complete):
    names = complete("")
    assert {"run", "clipboard", "completion"} <= names.keys()
    assert "hook" not in names


@pytest.mark.parametrize(
    "words",
    [("start", ""), ("create", "--kvm", ""), ("create", "--memory", "1G", ""), ("clone", "")],
)
def test_machine_names(complete, words):
    assert complete(*words) == {"garden": "nixos"}


def test_choices(complete):
    assert complete("clipboard", "garden", "").keys() == {"push", "pull"}
    assert complete("create", "--distro", "").keys() == {"garuda", "nixos"}


def test_options(complete):
    options = complete("create", "garden", "-")
    assert "--share-read-only" in options
    assert "50%" in options["--memory"]


def test_only_the_first_argument_of_claude(complete):
    assert complete("run", "garden", "").keys() == {"--ephemeral"}
    assert complete("run", "garden", "--resume", "-") == {}


@pytest.mark.parametrize(
    "words",
    [
        ("unknown", ""),
        ("start", "garden", ""),
        ("create", "--share", ""),
    ],
)
def test_nothing_else(complete, words):
    assert complete(*words) == {}


@pytest.mark.parametrize("shell", SHELLS)
def test_scripts_exist(shell):
    script = resources.files("systemd_claude") / "data" / f"completion.{shell}"
    assert "systemd-claude complete" in script.read_text()
