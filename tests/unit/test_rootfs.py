import pytest

from systemd_claude import rootfs
from systemd_claude.config import Error, Machine


def make_machine(image, distro="garuda") -> Machine:
    return Machine(name="test", distro=distro, image=str(image), owner="alice")


@pytest.fixture
def image(tmp_path):
    path = tmp_path / "image"
    (path / "usr").mkdir(parents=True)
    return path


def test_build_uses_the_flake_attribute(commands):
    commands.outputs["nix"] = "/nix/store/system\n"
    system = rootfs.build_nixos(make_machine("/infra#claude", "nixos"))
    assert str(system) == "/nix/store/system"
    assert commands.calls[0][-1].startswith("/infra#nixosConfigurations.claude.config")


def test_build_keeps_store_paths(commands):
    assert str(rootfs.build_nixos(make_machine("/nix/store/x", "nixos"))) == "/nix/store/x"
    assert commands.calls == []


def test_build_rejects_images_without_attribute():
    with pytest.raises(Error, match="must be"):
        rootfs.build_nixos(make_machine("/infra", "nixos"))


def test_nixos_root_boots_the_system_profile(host, commands, tmp_path):
    system = tmp_path / "system"
    (system / "etc").mkdir(parents=True)
    (system / "etc/os-release").write_text("ID=nixos\n")
    commands.failing.append("btrfs")
    target = make_machine("/infra#claude", "nixos")

    rootfs.create(target, system)

    assert str((target.root / "sbin/init").readlink()) == "/nix/var/nix/profiles/system/init"
    assert (target.root / "etc/os-release").read_text() == "ID=nixos\n"


def test_garuda_is_provisioned(host, commands, image, monkeypatch):
    commands.failing.append("btrfs")
    monkeypatch.setattr(rootfs, "_unpack", lambda _image, root: (root / "etc").mkdir())
    target = make_machine(image)

    rootfs.create(target, None)

    root = target.root
    assert "NOPASSWD" in (root / "etc/sudoers.d/50-systemd-claude").read_text()
    assert "kwin-mcp" in (root / "etc/systemd-claude/mcp.json").read_text()
    assert (root / "etc/resolv.conf").is_symlink()
    inside = [line for line in commands.lines() if line.startswith("systemd-nspawn")]
    assert all(f"--private-users={target.uid_base}:65536" in line for line in inside)


def test_failed_create_leaves_no_root(host, commands, image):
    commands.failing += ["btrfs", "machinectl"]
    target = make_machine(image)
    with pytest.raises(Error, match="os-release"):
        rootfs.create(target, None)
    assert not target.root.exists()


def test_create_refuses_an_existing_root(host, commands, image):
    target = make_machine(image)
    target.root.mkdir()
    with pytest.raises(Error, match="already exists"):
        rootfs.create(target, None)
    assert target.root.exists()


def test_unpack_rejects_other_files(tmp_path):
    with pytest.raises(Error, match="neither"):
        rootfs._unpack(tmp_path / "missing", tmp_path)


def test_declared_system_is_installed_once(host, commands, monkeypatch):
    installed = []

    def install(target, system):
        installed.append(str(system))
        profiles = (target.root / rootfs.SYSTEM_PROFILE).parent
        profiles.mkdir(parents=True, exist_ok=True)
        generation = profiles / f"system-{len(installed)}-link"
        generation.symlink_to(system)
        (profiles / "system").unlink(missing_ok=True)
        (profiles / "system").symlink_to(generation.name)

    commands.failing.append("btrfs")
    monkeypatch.setattr(rootfs, "install_nixos", install)
    for image in ("/nix/store/one", "/nix/store/one", "/nix/store/two"):
        rootfs.sync_declared(make_machine(image, "nixos"))

    assert installed == ["/nix/store/one", "/nix/store/two"]


def test_flake_images_are_not_installed_on_start(host, commands):
    rootfs.sync_declared(make_machine("/infra#claude", "nixos"))
    assert commands.calls == []
