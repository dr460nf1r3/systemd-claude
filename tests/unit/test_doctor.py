from systemd_claude import doctor, machine, wayland
from systemd_claude.config import Error, Machine


def test_missing_programs_are_problems(host, commands, monkeypatch, capsys):
    monkeypatch.setattr(doctor.shutil, "which", lambda name: None if name == "dnsmasq" else name)
    commands.outputs["stat"] = "btrfs"
    assert not doctor.run_checks()
    output = capsys.readouterr().out
    assert "problem  dnsmasq is missing" in output
    assert "snapshots work" in output


def test_optional_features_are_notes(host, commands, monkeypatch, capsys):
    def fail():
        raise Error("no socket")

    monkeypatch.setattr(doctor.shutil, "which", lambda name: name)
    monkeypatch.setattr(wayland, "check_compositor", fail)
    monkeypatch.setattr(machine, "find_automatic_render_node", lambda: None)
    monkeypatch.setattr(machine, "KVM", host / "kvm")
    commands.outputs["stat"] = "tmpfs"
    assert doctor.run_checks()
    output = capsys.readouterr().out
    assert "note     the desktop does not open here: no socket" in output
    assert "lost after a reboot" in output


def test_a_missing_share_is_a_problem(host, commands):
    target = Machine(
        name="test", distro="nixos", image="x", owner="alice",
        shares=[str(host / "missing")], render_node="none",
    )  # fmt: skip
    results = list(doctor._check_machine(target))
    assert [result.state for result in results] == ["problem"]
