import json
import sys

import pytest

from factory import make_machine
from systemd_claude import cli, config, rootfs
from systemd_claude.config import Error, Machine


@pytest.fixture
def call(host, commands, monkeypatch):
    monkeypatch.setattr(cli, "find_program", lambda: "/bin/systemd-claude")
    monkeypatch.setattr(cli.os, "geteuid", lambda: 1000)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)

    def run_command(*arguments: str):
        monkeypatch.setattr(sys, "argv", ["systemd-claude", *arguments])
        with pytest.raises(SystemExit) as exit_info:
            cli.main()
        return exit_info.value.code

    return run_command


def declare(name="test", **values) -> Machine:
    target = make_machine(name, **values)
    (config.DECLARED_DIR / f"{name}.toml").write_text(target.to_toml())
    return target


def test_create_stores_the_configuration_before_the_root(call, commands, tmp_path):
    commands.outputs.update(id="alice", nix="/nix/store/system")
    code = call("create", "test", "--image", "/infra#claude", "--share", str(tmp_path))
    assert code is None
    assert commands.lines()[-2:] == [
        "sudo /bin/systemd-claude hook configure test",
        "sudo /bin/systemd-claude hook create test /nix/store/system",
    ]
    assert f'shares = ["{tmp_path}"]' in commands.inputs[-2]


def test_failed_create_drops_the_configuration(call, commands):
    commands.outputs["id"] = "alice"
    commands.failing.append("hook create")
    assert "failed" in call("create", "test", "--image", "/images/garuda")
    assert commands.lines()[-1] == "sudo /bin/systemd-claude hook unconfigure test"


def test_create_refuses_a_shared_uid_range(call, commands, monkeypatch):
    declare("one")
    declare("two")
    monkeypatch.setattr(Machine, "slot", 7)
    assert "UID range of one" in call("create", "two")


def test_run_needs_a_share(call, tmp_path, monkeypatch):
    declare(shares=["/elsewhere"])
    monkeypatch.chdir(tmp_path)
    assert "is not in a share" in call("run", "test")


def test_run_passes_arguments_to_claude(call, commands, tmp_path, monkeypatch):
    declare(shares=[str(tmp_path)], claude_args=["--model", "opus"], notifications=False)
    monkeypatch.chdir(tmp_path)
    assert call("run", "test", "--resume") == 0
    program, mcp, prompt, *arguments = commands.calls[-1][-6:]
    assert (program, mcp) == ("claude", "--mcp-config=/etc/systemd-claude/mcp.json")
    assert prompt.startswith("--append-system-prompt=")
    assert str(tmp_path) in prompt
    assert arguments == ["--model", "opus", "--resume"]


def test_update_refuses_a_running_machine(call):
    declare()
    assert "is running" in call("update", "test")


def test_garuda_updates_from_inside(call, commands, tmp_path, monkeypatch):
    declare(distro="garuda")
    commands.failing.append("is-active")
    monkeypatch.chdir(tmp_path)
    assert call("update", "test") == 0
    assert "sudo /bin/systemd-claude hook snapshot-update test" in commands.lines()
    assert json.loads(commands.calls[-1][5])["directory"] == "/"
    assert commands.calls[-1][-1] == "garuda-update"


def test_update_takes_a_snapshot_after_the_build(call, commands):
    declare(image="/nix/store/system")
    commands.failing.append("is-active")
    assert call("update", "test") is None
    assert commands.lines()[-2:] == [
        "sudo /bin/systemd-claude hook snapshot-update test",
        "sudo /bin/systemd-claude hook update test /nix/store/system",
    ]


@pytest.mark.parametrize("command", [("snapshot",), ("restore", "one")])
def test_snapshots_need_a_stopped_machine(call, command):
    declare()
    name, *label = command
    assert "is running" in call(name, "test", *label)


def test_snapshot_passes_the_label(call, commands):
    declare()
    commands.failing.append("is-active")
    assert call("snapshot", "test", "before") is None
    assert commands.lines()[-1] == "sudo /bin/systemd-claude hook snapshot test before"
    assert "for the snapshots of update" in call("snapshot", "test", "update-1")


def test_restore_asks_first(call, commands, monkeypatch):
    declare()
    commands.failing.append("is-active")
    monkeypatch.setattr("builtins.input", lambda _prompt: "")
    call("restore", "test", "before")
    assert not any("hook restore" in line for line in commands.lines())
    call("restore", "--yes", "test", "before")
    assert commands.lines()[-1] == "sudo /bin/systemd-claude hook restore test before"


def test_prompt_is_printed(call, capsys):
    declare(prompt="Answer in German.")
    assert call("prompt", "test") is None
    assert capsys.readouterr().out.endswith("Answer in German.\n")


def test_remove_asks_first(call, commands, monkeypatch):
    declare()
    monkeypatch.setattr("builtins.input", lambda _prompt: "")
    call("remove", "test")
    assert commands.calls == []


def test_remove_stops_the_machine(call, commands):
    declare()
    call("remove", "--yes", "test")
    assert commands.lines()[-2:] == [
        "sudo /bin/systemd-claude stop test",
        "sudo /bin/systemd-claude hook remove test",
    ]


def test_list_shows_state(call, commands, capsys):
    declare()
    commands.failing.append("is-active")
    call("list")
    assert capsys.readouterr().out.split() == ["test", "nixos", "stopped"]


def test_desktop_without_socket_fails_with_a_hint(call, monkeypatch, tmp_path):
    declare(render_node=str(tmp_path))
    monkeypatch.setattr(cli.time, "sleep", lambda _seconds: None)
    assert "journalctl --user" in call("desktop", "test")


def test_unknown_machine(call):
    assert "no machine 'missing'" in call("start", "missing")


def test_configure_and_unconfigure(call, monkeypatch):
    monkeypatch.setattr(sys, "stdin", type("Input", (), {"read": lambda _self: "distro = 1\n"})())
    call("hook", "configure", "test")
    path = config.CREATED_DIR / "test.toml"
    assert path.read_text() == "distro = 1\n"
    call("hook", "unconfigure", "test")
    assert not path.exists()


def test_desktop_needs_a_render_node(call):
    declare(render_node="none")
    assert "needs a GPU" in call("desktop", "test")


def test_clone_copies_the_configuration(call, commands):
    declare(shares=["/data"])
    commands.failing.append("is-active")
    assert call("clone", "test", "copy") is None
    assert commands.lines()[-2:] == [
        "sudo /bin/systemd-claude hook configure copy",
        "sudo /bin/systemd-claude hook clone copy test@",
    ]
    assert 'shares = ["/data"]' in commands.inputs[-2]


def test_clone_needs_a_stopped_machine_or_a_snapshot(call, commands):
    declare()
    assert "is running" in call("clone", "test", "copy")
    assert call("clone", "test", "copy", "--snapshot", "before") is None
    assert commands.lines()[-1] == "sudo /bin/systemd-claude hook clone copy test@before"


def test_failed_clone_drops_the_configuration(call, commands):
    declare()
    commands.failing += ["is-active", "hook clone"]
    assert "failed" in call("clone", "test", "copy")
    assert commands.lines()[-1] == "sudo /bin/systemd-claude hook unconfigure copy"


def test_clone_gets_a_new_machine_id(call, commands):
    declare()
    copy = declare("copy")
    commands.failing.append("machinectl")
    assert "failed" in call("hook", "clone", "copy", "test@")
    (copy.root / "etc").mkdir(parents=True)
    (copy.root / "etc/machine-id").write_text("0123")
    assert "already exists" in call("hook", "clone", "copy", "test@")
    rootfs.reset_identity(copy.root)
    assert (copy.root / "etc/machine-id").read_text() == ""


@pytest.fixture
def outdated(call, commands):
    target = declare()
    target.runtime.mkdir()
    target.applied_config.write_text("changed")
    return target


def test_run_applies_a_changed_configuration(call, commands, outdated):
    call("start", "test")
    assert commands.lines()[-1] == "sudo /bin/systemd-claude hook refresh test"


def test_refresh_restarts_an_idle_machine(call, commands, outdated, monkeypatch):
    steps = []
    monkeypatch.setattr(cli.machine, "stop", lambda _target: steps.append("stop"))
    monkeypatch.setattr(cli.machine, "start", lambda _target, _program: steps.append("start"))
    monkeypatch.setattr(cli.status, "find_activity", lambda _target: [])
    assert call("hook", "refresh", "test") is None
    assert steps == ["stop", "start"]


def test_refresh_does_not_interrupt_sessions(call, commands, outdated, capsys):
    commands.outputs["systemctl"] = "run-u1.service loaded active running x\n"
    assert call("hook", "refresh", "test") is None
    assert "1 session(s) would be interrupted" in capsys.readouterr().out
    assert not any("systemctl stop" in line for line in commands.lines())


def test_refresh_ignores_an_unchanged_machine(call, commands, outdated):
    outdated.applied_config.write_text(outdated.to_toml())
    assert call("hook", "refresh", "test") is None
    assert commands.lines() == ["systemctl is-active --quiet systemd-nspawn@test.service"]


def test_logs_of_a_stopped_machine_come_from_its_files(call, commands):
    target = declare()
    call("logs", "test", "--boot")
    assert commands.lines()[-1] == "sudo journalctl --machine=test --boot"
    commands.failing.append("is-active")
    call("logs", "test")
    assert commands.lines()[-1] == f"sudo journalctl --directory={target.root}/var/log/journal"


def test_ephemeral_run_deletes_the_copy(call, commands, tmp_path, monkeypatch):
    declare(shares=[str(tmp_path)], notifications=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli.secrets, "token_hex", lambda _size: "abcdef")
    monkeypatch.setattr(cli.signal, "signal", lambda *_: None)
    commands.failing.append("--mcp-config")
    assert call("run", "test", "--ephemeral", "--resume") == 1
    root = [
        line for line in commands.lines() if line.startswith("sudo /bin") and "session" not in line
    ]
    assert root == [
        "sudo /bin/systemd-claude hook configure tmp-abcdef",
        "sudo /bin/systemd-claude hook clone tmp-abcdef test@",
        "sudo /bin/systemd-claude stop tmp-abcdef",
        "sudo /bin/systemd-claude hook remove tmp-abcdef",
    ]
    claude = next(argv for argv in commands.calls if "claude" in argv)
    assert claude[2:5] == ["hook", "session", "tmp-abcdef"]
    assert claude[-1] == "--resume"
    assert "--ephemeral" not in claude


@pytest.fixture
def project(tmp_path):
    for name in ("app/.git", "app/src", "plain/src", "docs/.git"):
        (tmp_path / name).mkdir(parents=True)
    return tmp_path


@pytest.mark.parametrize(
    ("directory", "shares", "read_only"),
    [
        ("app/src", ["app"], []),
        ("plain/src", ["plain/src"], []),
        ("docs", [], ["docs"]),
    ],
)
def test_project_only_narrows_the_shares(project, directory, shares, read_only):
    target = make_machine(
        shares=[str(project)], read_only_shares=[str(project / "docs")], claude_shares=["projects"]
    )
    narrowed = cli.share_only_project(target, project / directory)
    assert narrowed.shares == [str(project / name) for name in shares]
    assert narrowed.read_only_shares == [str(project / name) for name in read_only]
    assert narrowed.claude_shares == []


def test_project_only_does_not_leave_the_share(project):
    target = make_machine(shares=[str(project / "app/src")])
    assert cli.share_only_project(target, project / "app/src").shares == target.shares


@pytest.mark.parametrize("arguments", [["--ephemeral", "--project-only"], ["--project-only"], []])
def test_project_only_runs_in_a_copy(call, commands, project, monkeypatch, arguments):
    declare(shares=[str(project)], notifications=False, project_only=not arguments)
    monkeypatch.chdir(project / "app")
    monkeypatch.setattr(cli.signal, "signal", lambda *_: None)
    assert call("run", "test", *arguments, "--resume") == 0
    configuration = next(text for text in commands.inputs if text)
    assert f'shares = ["{project}/app"]' in configuration
    claude = next(argv for argv in commands.calls if "claude" in argv)
    assert claude[4].startswith("tmp-")
    assert claude[-1] == "--resume"
    assert "--project-only" not in claude


def test_ephemeral_machines_are_not_updated(call, commands):
    declare(ephemeral=True)
    commands.failing.append("is-active")
    assert "would lose the update" in call("update", "test")


def test_screenshot_needs_a_desktop(call, commands, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    declare()
    commands.failing.append("desktop.service")
    assert "no desktop" in call("screenshot", "test")
    assert list(tmp_path.glob("*.png")) == []


def test_failed_screenshot_leaves_no_file(call, commands, tmp_path):
    declare()
    commands.failing.append("spectacle")
    assert "did not take" in call("screenshot", "test", str(tmp_path / "x.png"))
    assert not (tmp_path / "x.png").exists()


def test_run_starts_the_notification_helper(call, commands, tmp_path, monkeypatch):
    declare(shares=[str(tmp_path)], render_node="none")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli.time, "sleep", lambda _seconds: None)
    assert "no notify socket" in call("run", "test")
    assert commands.calls[-1][-3:] == ["hook", "notify", "test"]


def test_background_jobs_outlive_the_command(call, commands, tmp_path, monkeypatch):
    declare(shares=[str(tmp_path)], notifications=False)
    monkeypatch.chdir(tmp_path)
    assert call("run", "test", "--bg", "fix it") == 0
    assert "cannot run background jobs" in call("run", "test", "--ephemeral", "--bg", "fix it")


def test_a_session_runs_only_in_the_machine(call, monkeypatch):
    declare()
    started = []
    monkeypatch.setattr(cli.os, "execvp", lambda _file, argv: started.extend(argv))
    options = json.dumps({"directory": "/data", "terminal": False, "keep_processes": False})
    call("hook", "session", "test", options, "claude", "--machine=.host", "--", "--system")

    separator = started.index("--")
    assert started[:3] == ["systemd-run", "--machine=claude@test", "--user"]
    assert started[separator + 6 :] == ["claude", "--machine=.host", "--", "--system"]
    assert {"--pipe", "--property=KillMode=control-group", "--working-directory=/data"} <= set(
        started[:separator]
    )
    launcher = "/run/current-system/sw/bin/systemd-run --user --scope --quiet --collect --"
    assert f"--setenv=CLAUDE_CODE_PROCESS_WRAPPER={launcher}" in started[:separator]


def test_variables_are_passed_as_settings(call, commands, tmp_path, monkeypatch):
    declare(shares=[str(tmp_path)], notifications=False)
    monkeypatch.chdir(tmp_path)
    assert call("run", "--env", "A=1=2", "--env", "B=", "test") == 0
    assert '--settings={"env": {"A": "1=2", "B": ""}}' in commands.calls[-1]
    assert call("run", "--env", "A", "test") == 2


@pytest.mark.parametrize(
    ("ids", "command"),
    [(["abc"], ["claude", "attach", "abc"]), (["abc", "def"], ["claude", "agents", "--cwd={}"])],
)
def test_attach_finds_the_job_of_the_directory(call, tmp_path, monkeypatch, ids, command):
    declare(shares=[str(tmp_path)])
    monkeypatch.chdir(tmp_path)
    started = []

    def run_in_guest(_target, arguments, _directory, stdout=None):
        if stdout:
            entries = [{"id": name, "kind": "background", "cwd": str(tmp_path)} for name in ids]
            stdout.write(json.dumps(entries).encode())
        else:
            started.append(arguments)
        return 0

    monkeypatch.setattr(cli, "run_in_guest", run_in_guest)
    assert call("attach", "test") == 0
    assert started == [[part.format(tmp_path) for part in command]]


def test_attach_without_a_job(call, tmp_path, monkeypatch):
    declare(shares=[str(tmp_path)])
    monkeypatch.chdir(tmp_path)

    def run_in_guest(_target, _arguments, _directory, stdout):
        stdout.write(b"[]")
        return 0

    monkeypatch.setattr(cli, "run_in_guest", run_in_guest)
    assert "no background job" in call("attach", "test")


def test_attach_with_an_id_works_everywhere(call, commands):
    declare()
    assert call("attach", "test", "abc") == 0
    assert commands.calls[-1][-3:] == ["claude", "attach", "abc"]


def test_jobs(call, commands):
    declare()
    assert call("jobs", "test") == 0
    assert commands.calls[-1][-2:] == ["claude", "agents"]
    assert call("jobs", "test", "attach", "abc") == 0
    assert commands.calls[-1][-3:] == ["claude", "attach", "abc"]
    assert "needs the ID" in call("jobs", "test", "stop")


def test_changes_are_listed_when_claude_fails(call, commands, tmp_path, monkeypatch, capsys):
    declare(shares=[str(tmp_path)], notifications=False, audit_files=[".envrc"])
    monkeypatch.chdir(tmp_path)

    def run_in_guest(*_arguments, **_options):
        (tmp_path / ".envrc").touch()
        raise Error("failed")

    monkeypatch.setattr(cli, "run_in_guest", run_in_guest)
    assert call("run", "test") == "systemd-claude: failed"
    assert f"new      {tmp_path}/.envrc" in capsys.readouterr().err


def test_a_wrapper_starts_claude(call, commands, tmp_path, monkeypatch):
    declare(shares=[str(tmp_path)], notifications=False)
    monkeypatch.chdir(tmp_path)
    assert call("run", "--wrapper", 'export A=1; "$@"', "test", "--resume") == 0
    command = commands.calls[-1]
    start = command.index('export A=1; "$@"')
    assert command[start - 2 : start + 3] == ["bash", "-c", 'export A=1; "$@"', "bash", "claude"]
    assert command[-1] == "--resume"


@pytest.mark.parametrize("name", ["remote-control", "rc"])
def test_remote_control_gets_a_settings_file(call, commands, tmp_path, monkeypatch, name):
    target = declare(shares=[str(tmp_path)], claude_args=["--model", "opus"], notifications=False)
    target.exchange.mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    assert call("run", "--env", "A=1", "test", name, "--spawn", "worktree") == 0
    claude, server, option, *arguments = commands.calls[-1][-5:]
    assert (claude, server, arguments) == ("claude", name, ["--spawn", "worktree"])
    assert "claude mcp add-json --scope user kwin" in commands.calls[-1][-7]
    path = option.removeprefix("--settings=/run/systemd-claude/")
    settings = json.loads((target.exchange / path).read_text())
    assert settings["env"] == {"A": "1"}
    assert str(tmp_path) in settings["hooks"]["SessionStart"][0]["hooks"][0]["command"]
