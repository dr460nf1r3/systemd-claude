from systemd_claude import status
from systemd_claude.config import Machine


def test_background_jobs_are_found_by_user_and_name(host, monkeypatch):
    monkeypatch.setattr(status, "PROC", host)
    target = Machine(name="test", distro="nixos", image="x", owner="alice")
    monkeypatch.setattr(Machine, "uid_base", (host.stat().st_uid - 1000))
    process = host / "42"
    process.mkdir()
    (process / "cmdline").write_bytes(b"/nix/store/x/bin/.claude-wrapped\0--resume")
    (process / "cgroup").write_text("0::/user.slice/run-u1.service\n")
    assert status._has_background_jobs(target, [])
    assert not status._has_background_jobs(target, ["run-u1.service"])
    (process / "cmdline").write_bytes(b"/nix/store/x/bin/claude\0daemon")
    assert not status._has_background_jobs(target, [])


def test_status_names_what_is_active(host, commands, capsys):
    target = Machine(name="test", distro="nixos", image="x", owner="alice", ports=[8123])
    commands.outputs["systemctl"] = "systemd-claude-desktop.service loaded active running x\n"
    status.print_status(target)
    output = capsys.readouterr().out
    assert "the desktop" in output
    assert "8123" in output
