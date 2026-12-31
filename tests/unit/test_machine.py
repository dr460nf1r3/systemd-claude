from dataclasses import replace

import pytest

from factory import make_machine
from systemd_claude import machine
from systemd_claude.config import Error, Machine


@pytest.fixture
def units(monkeypatch, host):
    monkeypatch.setattr(machine, "NSPAWN_DIR", host / "nspawn")
    monkeypatch.setattr(machine, "UNIT_DIR", host / "units")
    (host / "units").mkdir()
    monkeypatch.setattr(machine.os, "chown", lambda *_: None)
    proxyd = host / "proxyd"
    proxyd.touch()
    monkeypatch.setattr(machine, "HOST_PROXYD", (proxyd,))
    monkeypatch.setattr(machine.network.shutil, "which", lambda name: f"/bin/{name}")
    return host


def set_owner_home(monkeypatch, home):
    entry = make_machine().owner_entry
    entry = type(entry)((*entry[:5], str(home), entry[6]))
    monkeypatch.setattr(Machine, "owner_entry", entry)


def test_idmap_maps_owner_and_groups_to_distinct_guest_ids(owner):
    owner(1000, 100)
    test = make_machine(share_gids=[65534])
    base = test.uid_base
    assert machine.build_idmap(test).split() == [
        f"u:1000:{base + 1000}:1",
        f"g:100:{base + 1000}:1",
        f"g:1000:{base + 60000}:1",
        f"g:65534:{base + 60001}:1",
    ]


def test_idmap_has_no_duplicate_when_uid_equals_gid(owner):
    owner(1000, 1000)
    assert machine.build_idmap(make_machine()).count("g:") == 1


def test_nspawn_config_without_gpu_binds_no_device(host):
    text = machine.render_nspawn_config(make_machine(shares=["/data"]), [])
    assert "/dev/" not in text
    assert "/test/shares/0:/data\n" in text


def test_render_node_rejects_missing_device(tmp_path):
    with pytest.raises(Error, match="does not exist"):
        machine.find_render_node(make_machine(render_node=str(tmp_path / "renderD9")))


def test_render_node_can_be_turned_off():
    assert machine.find_render_node(make_machine(render_node="none")) is None


@pytest.fixture
def gpus(tmp_path, monkeypatch):
    """An AMD card and an NVIDIA card, the latter with the higher render node."""
    for card, node, driver in (
        ("card1", "renderD128", "amdgpu"),
        ("card0", "renderD129", "nvidia"),
    ):
        device = tmp_path / "devices" / driver
        (device / "drm" / card).mkdir(parents=True)
        (tmp_path / "drivers" / driver).mkdir(parents=True)
        (device / "driver").symlink_to(tmp_path / "drivers" / driver)
        (tmp_path / "drm" / node).mkdir(parents=True)
        (tmp_path / "drm" / node / "device").symlink_to(device)
    dev = tmp_path / "dev"
    dev.mkdir()
    for name in ("nvidia0", "nvidiactl", "nvidia-uvm"):
        (dev / name).touch()
    monkeypatch.setattr(machine, "DRM_CLASS", tmp_path / "drm")
    monkeypatch.setattr(machine, "DEV", dev)
    return dev


def test_the_automatic_render_node_is_not_nvidia(gpus):
    target = make_machine()
    assert machine.find_devices(target) == [gpus / "dri/renderD128"]
    assert machine.find_card_nodes(target) == []


def test_nvidia_needs_further_device_nodes(gpus):
    target = make_machine(render_node="nvidia")
    assert machine.find_devices(target) == [
        gpus / "dri/renderD129",
        gpus / "nvidiactl",
        gpus / "nvidia0",
    ]


def test_the_nvidia_card_node_is_visible_but_not_allowed(gpus, units, owner, commands):
    owner(1000, 100)
    commands.failing.append("is-active --quiet")
    target = make_machine(render_node="nvidia")
    (target.root / "etc").mkdir(parents=True)
    machine.start(target, "/bin/systemd-claude")
    dropin = units / "units/systemd-nspawn@test.service.d/50-systemd-claude.conf"
    assert f"Bind={gpus}/dri/card0\n" in (units / "nspawn/test.nspawn").read_text()
    assert "card0" not in dropin.read_text()


def test_nvidia_without_a_card_is_an_error(gpus, monkeypatch, tmp_path):
    monkeypatch.setattr(machine, "DRM_CLASS", tmp_path / "missing")
    with pytest.raises(Error, match="no NVIDIA card"):
        machine.find_render_node(make_machine(render_node="nvidia"))


def test_kvm_is_passed_to_the_machine(tmp_path, monkeypatch):
    kvm = tmp_path / "kvm"
    monkeypatch.setattr(machine, "KVM", kvm)
    target = make_machine(render_node="none", kvm=True)
    with pytest.raises(Error, match="does not exist"):
        machine.find_devices(target)

    kvm.touch()
    devices = machine.find_devices(target)
    assert f"Bind={kvm}\n" in machine.render_nspawn_config(target, devices)
    assert f"DeviceAllow={kvm} rw\n" in machine.render_service_dropin(target, devices, "program")


def test_kvm_is_off_by_default():
    assert machine.find_devices(make_machine(render_node="none")) == []


def test_start_writes_units_before_starting(units, owner, commands):
    owner(1000, 100)
    commands.failing.append("is-active --quiet")
    share = units / "share"
    share.mkdir()
    test = make_machine(shares=[str(share)], ports=[8123], render_node="none")
    (test.root / "etc").mkdir(parents=True)

    machine.start(test, "/bin/systemd-claude")

    dropin = units / "units/systemd-nspawn@test.service.d/50-systemd-claude.conf"
    assert "ExecStartPre=/bin/systemd-claude hook prepare test" in dropin.read_text()
    assert "PrivateUsersOwnership=map" in (units / "nspawn/test.nspawn").read_text()
    assert "Capability=CAP_PERFMON\n" in (units / "nspawn/test.nspawn").read_text()
    assert "127.0.0.1:8123" in (units / "units/systemd-claude-test-port-8123.service").read_text()
    port = "systemd-claude-test-port-8123"
    assert commands.lines()[-5:] == [
        "systemctl daemon-reload",
        f"systemctl stop {port}.socket {port}.service",
        f"systemctl start {port}.socket",
        "systemctl start systemd-nspawn@test.service",
        "systemctl --machine=claude@test --user is-active default.target",
    ]

    machine.stop(test)
    assert not dropin.exists()
    assert not list((units / "units").glob("*port*"))


def test_the_owner_can_only_enter_the_runtime_directory(units, owner, commands, monkeypatch):
    owner(1000, 100)
    owners = {}
    monkeypatch.setattr(machine.os, "chown", lambda path, uid, _gid: owners.update({path: uid}))
    commands.failing.append("is-active --quiet")
    test = make_machine(render_node="none")
    (test.root / "etc").mkdir(parents=True)

    machine.start(test, "/bin/systemd-claude")

    assert f"setfacl --modify user:1000:r-x {test.runtime}" in commands.lines()
    assert owners == {test.exchange: 1000}


def test_a_runtime_directory_of_the_owner_is_replaced(units, owner, commands, monkeypatch):
    owner(1000, 100)
    commands.failing.append("is-active --quiet")
    test = make_machine(render_node="none")
    (test.root / "etc").mkdir(parents=True)
    test.runtime.mkdir()
    (test.runtime / "applied.toml").symlink_to(units / "target")
    monkeypatch.setattr(machine.os, "geteuid", lambda: -1)

    machine.start(test, "/bin/systemd-claude")

    assert not (units / "target").exists()
    assert not test.applied_config.is_symlink()


def test_start_does_nothing_when_running(units, commands):
    machine.start(make_machine(), "/bin/systemd-claude")
    assert commands.lines() == ["systemctl is-active --quiet systemd-nspawn@test.service"]


def test_start_needs_a_root_file_system(units, commands):
    commands.failing.append("is-active")
    with pytest.raises(Error, match="no root file system"):
        machine.start(make_machine(), "/bin/systemd-claude")


def test_prepare_mounts_shares_with_idmap(units, owner, commands):
    owner(1000, 100)
    commands.failing.append("iptables")
    test = make_machine(shares=[str(units)])
    test.runtime.mkdir()

    machine.prepare(test)

    mount = commands.calls[-1]
    assert mount[:4] == ["mount", "--no-canonicalize", "--bind", "-o"]
    assert mount[4].startswith("X-mount.idmap=u:1000:")
    assert mount[5].startswith("/proc/self/fd/")
    assert mount[6] == str(test.runtime / "shares/0")
    assert "Gateway=" in (test.runtime / "host0.network").read_text()
    assert f"unshare --net mount --types sysfs sysfs {test.runtime}/sysfs" in commands.lines()


def test_ports_with_rules_go_through_the_filter(units, owner, commands):
    owner(1000, 100)
    commands.failing.append("is-active --quiet")
    test = make_machine(ports=[8123, 8124], port_rules=["8124 GET /"], render_node="none")
    (test.root / "etc").mkdir(parents=True)
    machine.start(test, "/bin/systemd-claude")
    services = [
        (units / f"units/systemd-claude-test-port-{port}.service").read_text()
        for port in test.ports
    ]
    assert "127.0.0.1:8123" in services[0]
    assert "ExecStart=/bin/systemd-claude hook filter test 8124\n" in services[1]


def test_start_reports_a_machine_that_does_not_boot(units, owner, commands, monkeypatch):
    owner(1000, 100)
    commands.failing.append("is-active")
    monkeypatch.setattr(machine.time, "sleep", lambda _seconds: None)
    test = make_machine(render_node="none")
    (test.root / "etc").mkdir(parents=True)
    with pytest.raises(Error, match="did not boot"):
        machine.start(test, "/bin/systemd-claude")


def test_read_only_shares_are_bound_read_only(host):
    target = make_machine(shares=["/data"], read_only_shares=["/docs"])
    lines = machine.render_nspawn_config(target, []).splitlines()
    assert f"Bind={target.runtime}/shares/0:/data" in lines
    assert f"BindReadOnly={target.runtime}/shares/1:/docs" in lines


def test_a_share_is_either_writable_or_read_only():
    with pytest.raises(Error, match="read_only_shares"):
        make_machine(shares=["/data"], read_only_shares=["/data"])


def test_limits():
    text = machine.render_service_dropin(make_machine(memory="16G", cpus=4, tasks=2000), [], "x")
    assert text.endswith("MemoryMax=16G\nCPUQuota=400%\nTasksMax=2000\n")
    assert "Max" not in machine.render_service_dropin(make_machine(), [], "x")


@pytest.mark.parametrize("values", [{"memory": "lots"}, {"memory": "0"}, {"cpus": -1}])
def test_rejects_limits(values):
    with pytest.raises(Error):
        make_machine(**values)


def test_claude_config_is_mounted_and_linked(units, owner, commands, monkeypatch):
    owner(1000, 100)
    commands.failing.append("iptables")
    home = units / "home"
    (home / ".claude/skills/one").mkdir(parents=True)
    (home / ".claude/skills/.hidden").touch()
    (home / ".claude/CLAUDE.md").touch()
    set_owner_home(monkeypatch, home)
    test = make_machine(claude_config=["skills", "CLAUDE.md"])
    test.runtime.mkdir()

    machine.prepare(test)

    assert (test.runtime / "claude/skills").is_dir()
    assert (test.runtime / "claude/CLAUDE.md").is_file()
    assert commands.calls[-1][-1] == str(test.runtime / "claude/CLAUDE.md")
    assert (test.runtime / "claude.conf").read_text().splitlines() == [
        "d /home/claude/.claude 0700 claude claude",
        "d /home/claude/.claude/skills 0755 claude claude",
        "L /home/claude/.claude/skills/one - - - - /run/systemd-claude-config/skills/one",
        "L /home/claude/.claude/CLAUDE.md - - - - /run/systemd-claude-config/CLAUDE.md",
    ]


def test_claude_shares_are_writable_in_the_home_of_the_guest_user(units, owner, monkeypatch):
    owner(1000, 100)
    set_owner_home(monkeypatch, units)
    test = make_machine(claude_shares=["projects"], guest_user="bob")

    lines = machine.render_nspawn_config(test, []).splitlines()
    assert f"Bind={test.runtime}/claude/projects:/home/bob/.claude/projects" in lines
    assert any(line.endswith(":/run/tmpfiles.d/systemd-claude.conf") for line in lines)
    assert machine.render_claude_links(test) == "d /home/bob/.claude 0700 bob bob\n"
    assert machine.find_mounts(test) == [
        (units / ".claude/projects", test.runtime / "claude/projects")
    ]


def test_only_other_distros_see_the_store_of_the_host(host, monkeypatch):
    monkeypatch.setattr(machine, "NIX_STORE", host)
    nixos = make_machine(claude_config=["skills"])
    garuda = replace(nixos, distro="garuda")
    assert f"BindReadOnly={host}\n" not in machine.render_nspawn_config(nixos, [])
    assert f"BindReadOnly={host}\n" in machine.render_nspawn_config(garuda, [])
    without = replace(garuda, claude_config=[])
    assert f"BindReadOnly={host}\n" not in machine.render_nspawn_config(without, [])


@pytest.mark.parametrize("entry", [".credentials.json", "../.ssh", "a/b", ""])
def test_rejects_claude_config(entry):
    with pytest.raises(Error, match="claude_config"):
        make_machine(claude_config=[entry])
    with pytest.raises(Error, match="claude_shares"):
        make_machine(claude_shares=[entry])


def test_rejects_an_entry_that_is_read_only_and_writable():
    with pytest.raises(Error, match="in claude_config and claude_shares"):
        make_machine(claude_config=["skills"], claude_shares=["skills"])
