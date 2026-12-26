import subprocess

import pytest

from factory import make_machine
from systemd_claude import setup
from systemd_claude.config import Error, Machine


def build(distro="garuda", image="/image", **values) -> Machine:
    return make_machine(distro=distro, image=image, **values)


def test_nothing_to_do(commands):
    setup.apply(build())
    assert commands.calls == []


def test_packages_come_before_the_script():
    steps = setup.find_steps(build(packages=["rustup"], setup="rustup default stable"))
    assert steps == {
        "packages": "sudo pacman -Syu --needed --noconfirm rustup",
        "setup": "rustup default stable",
    }


def test_nixos_installs_packages_only_without_the_module():
    assert (
        "nixpkgs#rustup"
        in setup.find_steps(build("nixos", "/x#y", packages=["rustup"]))["packages"]
    )
    assert setup.find_steps(build("nixos", "/nix/store/x", packages=["rustup"])) == {}


def test_a_failure_is_only_a_warning(commands, capsys):
    commands.failing.append("systemd-run")
    setup.apply(build(setup="false"))
    assert "repeated at the next start" in capsys.readouterr().err


def test_package_names_are_not_options():
    with pytest.raises(Error, match="name of a package"):
        build(packages=["--config=x"])


@pytest.fixture
def step(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    fake = tmp_path / "ip"
    fake.write_text("#!/bin/sh\necho default\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=":")

    def run_step(script: str) -> int:
        command = ["bash", "-c", setup.STEP, "bash", "setup", str(hash(script)), script, "test"]
        return subprocess.run(command, check=False, capture_output=True).returncode

    return run_step


def test_a_step_runs_until_it_succeeds_and_after_changes(step, tmp_path):
    script = "echo run >> ~/runs; test -e ~/allowed; true"
    assert step(script) == 1
    (tmp_path / "allowed").touch()
    assert [step(script), step(script), step(f"{script} ")] == [0, 0, 0]
    assert (tmp_path / "runs").read_text() == "run\n" * 3
